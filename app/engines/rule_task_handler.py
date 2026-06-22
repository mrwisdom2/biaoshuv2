"""
规则任务处理器 — Worker 端异步规则操作的执行逻辑

从 Redis 队列取出 task_id 后，根据 task_type 分发到对应的 handler。
每个 handler 复用 Worker 已初始化的 Qdrant/BM25/RuleDAO 基础设施。
"""

from __future__ import annotations

import json
import traceback
from typing import Any

from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.infrastructure.db.async_task_dao import AsyncTaskDAO
from app.infrastructure.db.dao import RuleDAO
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore


class RuleTaskHandler:
    """规则异步任务处理器"""

    def __init__(
        self,
        vector_store: QdrantVectorStore,
        bm25_manager: BM25Manager,
        context_factory: ReviewContextFactory,
    ):
        self._vector_store = vector_store
        self._bm25_manager = bm25_manager
        self._context_factory = context_factory

    def dispatch(self, task_id: str, task: dict[str, Any]) -> None:
        """根据 task_type 分发到对应 handler"""
        task_type = task["task_type"]
        params = task.get("params") or {}
        if isinstance(params, str):
            try:
                params = json.loads(params)
            except (json.JSONDecodeError, TypeError):
                params = {}

        handler_map = {
            "rule_sync": self.handle_rule_sync,
            "rule_full_sync": self.handle_rule_full_sync,
            "rule_add": self.handle_rule_add,
            "rule_update": self.handle_rule_update,
            "rule_delete": self.handle_rule_delete,
            "rule_hard_delete": self.handle_rule_hard_delete,
            "consistency_repair": self.handle_consistency_repair,
        }

        handler = handler_map.get(task_type)
        if handler is None:
            AsyncTaskDAO.fail(task_id, f"未知的任务类型: {task_type}")
            return

        try:
            AsyncTaskDAO.update_status(task_id, "processing")
            handler(task_id, params)
        except Exception as e:
            error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            logger.error("规则任务处理失败: task_id=%s, type=%s, error=%s", task_id, task_type, error_msg)
            AsyncTaskDAO.fail(task_id, error_msg)

    # ── rule_sync: MySQL → Qdrant + BM25 ────────────────────

    def handle_rule_sync(self, task_id: str, params: dict) -> None:
        """批量同步规则库: MySQL → Qdrant + BM25"""
        lib_types = params.get("lib_types", [])
        total = len(lib_types)
        results = []
        success_count = 0
        failed_count = 0

        logger.info("开始规则同步: task_id=%s, lib_types=%s", task_id, lib_types)

        for i, lib_type in enumerate(lib_types):
            try:
                logger.info("同步进度 [%d/%d]: lib_type=%s 开始", i + 1, total, lib_type)
                context = self._context_factory.create(lib_type)
                rules = RuleDAO.get_all_rules(context.db_table)
                rule_count = len(rules)

                if not rules:
                    logger.warning("同步跳过: lib_type=%s, 规则表 %s 为空", lib_type, context.db_table)
                    results.append({
                        "lib_type": lib_type, "status": "empty",
                        "message": f"规则表 {context.db_table} 为空",
                        "rule_count": 0, "qdrant_count": 0, "bm25_count": 0,
                    })
                    failed_count += 1
                else:
                    logger.info("同步中: lib_type=%s, 规则数=%d, 开始写入 Qdrant...", lib_type, rule_count)
                    qdrant_count = self._vector_store.sync_rules(context.qdrant_collection, rules)
                    logger.info("Qdrant 写入完成: lib_type=%s, count=%d, 开始重建 BM25...", lib_type, qdrant_count)
                    bm25_count = self._bm25_manager.full_sync(
                        context.bm25_index_key, rules, context.stopwords_path,
                    )
                    logger.info("BM25 重建完成: lib_type=%s, count=%d", lib_type, bm25_count)
                    results.append({
                        "lib_type": lib_type, "status": "success",
                        "message": f"同步完成: {context.db_table}",
                        "rule_count": rule_count,
                        "qdrant_count": qdrant_count,
                        "bm25_count": bm25_count,
                    })
                    success_count += 1
            except Exception as e:
                logger.error("规则同步失败: lib_type=%s, %s", lib_type, e)
                results.append({
                    "lib_type": lib_type, "status": "failed",
                    "message": str(e)[:500],
                    "rule_count": 0, "qdrant_count": 0, "bm25_count": 0,
                })
                failed_count += 1

            AsyncTaskDAO.update_progress(task_id, i + 1)

        if success_count == 0:
            overall = "failed"
        elif failed_count == 0:
            overall = "success"
        else:
            overall = "partial"

        logger.info(
            "规则同步结束: task_id=%s, overall=%s, success=%d, failed=%d",
            task_id, overall, success_count, failed_count,
        )

        result = {
            "overall_status": overall,
            "success_count": success_count,
            "failed_count": failed_count,
            "results": results,
        }

        if overall == "failed":
            AsyncTaskDAO.fail(task_id, json.dumps(result, ensure_ascii=False))
        else:
            AsyncTaskDAO.complete(task_id, result)

    # ── rule_full_sync: 外部DB → 本地 → Qdrant + BM25 ──────

    def handle_rule_full_sync(self, task_id: str, params: dict) -> None:
        """全量同步: 外部数据库 → 本地 MySQL → Qdrant + BM25"""
        lib_type = params.get("lib_type", "")
        AsyncTaskDAO.update_progress(task_id, 0)

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        from app.infrastructure.db.dao import ExternalRuleDAO
        from app.core.config import get_settings

        settings = get_settings()
        # 获取外部表名
        mapping = {
            "technical": settings.ext_table_technical,
            "v2_technical": settings.ext_table_technical,
            "zhaobiaoqian": settings.ext_table_technical,
            "business": settings.ext_table_business,
            "v2_business": settings.ext_table_business,
            "contract": settings.ext_table_business,
            "zhaobiaohou": settings.ext_table_business,
        }
        ext_table = mapping.get(lib_type, "")
        if not ext_table:
            AsyncTaskDAO.fail(task_id, f"lib_type={lib_type} 对应的外部表名未配置")
            return

        AsyncTaskDAO.update_progress(task_id, 1)

        # 1. 从外部数据库读取
        ext_rules = ExternalRuleDAO.get_all_rules(ext_table)
        AsyncTaskDAO.update_progress(task_id, 2)

        # 2. 清空本地表 + 批量写入
        from app.infrastructure.db.pool import get_pool
        pool = get_pool()
        with pool.get_transaction() as conn:
            with conn.cursor() as cursor:
                cursor.execute(f"DELETE FROM {context.db_table}")
                if ext_rules:
                    cols = [
                        "rule_id", "category", "rule_content",
                        "standard_opinion", "rectification_guidance",
                        "keywords", "synonyms", "is_active",
                    ]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_names = ", ".join(cols)
                    for rule in ext_rules:
                        values = tuple(rule.get(c, "") for c in cols)
                        cursor.execute(
                            f"INSERT INTO {context.db_table} ({col_names}) VALUES ({placeholders})",
                            values,
                        )

        AsyncTaskDAO.update_progress(task_id, 3)

        # 3. Qdrant 同步
        local_rules = RuleDAO.get_all_rules(context.db_table)
        qdrant_count = 0
        if local_rules:
            qdrant_count = self._vector_store.sync_rules(context.qdrant_collection, local_rules)

        AsyncTaskDAO.update_progress(task_id, 4)

        # 4. BM25 重建
        bm25_count = 0
        if local_rules:
            bm25_count = self._bm25_manager.full_sync(
                context.bm25_index_key, local_rules, context.stopwords_path,
            )

        result = {
            "lib_type": lib_type,
            "external_count": len(ext_rules),
            "local_count": len(local_rules),
            "qdrant_count": qdrant_count,
            "bm25_count": bm25_count,
            "status": "success",
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── rule_add: 批量新增 ──────────────────────────────────

    def handle_rule_add(self, task_id: str, params: dict) -> None:
        """批量新增规则: MySQL + Qdrant + BM25"""
        lib_type = params.get("lib_type", "")
        rules_data = params.get("rules", [])
        total = len(rules_data)

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        results = []
        success_count = 0
        failed_count = 0

        for i, item in enumerate(rules_data):
            try:
                existing = RuleDAO.get_rule_by_rule_id(context.db_table, item["rule_id"])
                if existing:
                    results.append({"rule_id": item["rule_id"], "status": "skipped", "message": "规则已存在"})
                    failed_count += 1
                else:
                    # LLM 提取关键词
                    keywords, synonyms = self._extract_kw_syn(
                        item.get("rule_content", ""),
                        item.get("standard_opinion", ""),
                        item.get("rectification_guidance", ""),
                    )
                    rule_dict = {**item, "keywords": keywords, "synonyms": synonyms}
                    mysql_id = RuleDAO.insert_rule(context.db_table, rule_dict)

                    try:
                        self._vector_store.upsert_single(
                            collection_name=context.qdrant_collection,
                            point_id=mysql_id,
                            rule=rule_dict,
                        )
                        results.append({"rule_id": item["rule_id"], "status": "success", "message": "规则已新增", "mysql_id": mysql_id})
                        success_count += 1
                    except Exception as e:
                        results.append({"rule_id": item["rule_id"], "status": "partial", "message": f"MySQL已写入，Qdrant失败: {e}"})
                        failed_count += 1
            except Exception as e:
                results.append({"rule_id": item.get("rule_id", ""), "status": "failed", "message": str(e)[:200]})
                failed_count += 1

            AsyncTaskDAO.update_progress(task_id, i + 1)

        # 重建 BM25
        bm25_synced = False
        if success_count > 0:
            bm25_synced = self._rebuild_bm25(context) > 0

        overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
        result = {
            "status": overall,
            "message": f"批量新增完成: 成功 {success_count}, 失败/跳过 {failed_count}",
            "success_count": success_count,
            "failed_count": failed_count,
            "results": results,
            "bm25_synced": bm25_synced,
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── rule_update: 批量更新 ───────────────────────────────

    def handle_rule_update(self, task_id: str, params: dict) -> None:
        """批量更新规则: MySQL + Qdrant 覆写 + BM25 重建"""
        lib_type = params.get("lib_type", "")
        rules_data = params.get("rules", [])
        total = len(rules_data)

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        results = []
        success_count = 0
        failed_count = 0

        for i, item in enumerate(rules_data):
            try:
                existing = RuleDAO.get_rule_by_rule_id(context.db_table, item["rule_id"])
                if not existing:
                    results.append({"rule_id": item["rule_id"], "status": "skipped", "message": "规则不存在"})
                    failed_count += 1
                    continue

                update_fields = {k: v for k, v in item.items() if v is not None and k != "rule_id"}
                if not update_fields:
                    results.append({"rule_id": item["rule_id"], "status": "skipped", "message": "无更新字段"})
                    failed_count += 1
                    continue

                # 如果更新了核心文本，重提取关键词
                need_reextract = any(k in update_fields for k in ("rule_content", "standard_opinion", "rectification_guidance"))
                if need_reextract:
                    merged_content = update_fields.get("rule_content", existing.get("rule_content", ""))
                    merged_opinion = update_fields.get("standard_opinion", existing.get("standard_opinion", ""))
                    merged_guidance = update_fields.get("rectification_guidance", existing.get("rectification_guidance", ""))
                    kw, syn = self._extract_kw_syn(merged_content, merged_opinion, merged_guidance)
                    if kw:
                        update_fields["keywords"] = kw
                    if syn:
                        update_fields["synonyms"] = syn

                RuleDAO.update_rule(context.db_table, item["rule_id"], update_fields)

                qdrant_ok = True
                try:
                    point_id = self._vector_store.get_point_id_by_rule_id(
                        collection_name=context.qdrant_collection, rule_id=item["rule_id"],
                    )
                    full_rule = RuleDAO.get_rule_by_rule_id(context.db_table, item["rule_id"])
                    if full_rule and point_id is not None:
                        self._vector_store.upsert_single(
                            collection_name=context.qdrant_collection,
                            point_id=point_id, rule=full_rule,
                        )
                except Exception as e:
                    qdrant_ok = False
                    logger.warning("Qdrant 更新失败: rule_id=%s, %s", item["rule_id"], e)

                if qdrant_ok:
                    results.append({"rule_id": item["rule_id"], "status": "success", "message": "规则已更新"})
                    success_count += 1
                else:
                    results.append({"rule_id": item["rule_id"], "status": "partial", "message": "MySQL已更新，Qdrant失败"})
                    failed_count += 1
            except Exception as e:
                results.append({"rule_id": item.get("rule_id", ""), "status": "failed", "message": str(e)[:200]})
                failed_count += 1

            AsyncTaskDAO.update_progress(task_id, i + 1)

        bm25_synced = False
        if success_count > 0:
            bm25_synced = self._rebuild_bm25(context) > 0

        overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
        result = {
            "status": overall,
            "message": f"批量更新完成: 成功 {success_count}, 失败/跳过 {failed_count}",
            "success_count": success_count, "failed_count": failed_count,
            "results": results, "bm25_synced": bm25_synced,
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── rule_delete: 批量软删除 ─────────────────────────────

    def handle_rule_delete(self, task_id: str, params: dict) -> None:
        """批量软删除规则: MySQL is_active=0 + Qdrant 删除 + BM25 重建"""
        lib_type = params.get("lib_type", "")
        rule_ids = params.get("rule_ids", [])

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        results = []
        success_count = 0
        failed_count = 0

        for i, rule_id in enumerate(rule_ids):
            try:
                existing = RuleDAO.get_rule_by_rule_id(context.db_table, rule_id)
                if not existing:
                    results.append({"rule_id": rule_id, "status": "skipped", "message": "规则不存在"})
                    failed_count += 1
                    continue

                RuleDAO.delete_rule(context.db_table, rule_id)

                qdrant_ok = True
                try:
                    self._vector_store.delete_by_rule_id(
                        collection_name=context.qdrant_collection, rule_id=rule_id,
                    )
                except Exception as e:
                    qdrant_ok = False
                    logger.warning("Qdrant 删除失败: rule_id=%s, %s", rule_id, e)

                if qdrant_ok:
                    results.append({"rule_id": rule_id, "status": "success", "message": "规则已删除"})
                    success_count += 1
                else:
                    results.append({"rule_id": rule_id, "status": "partial", "message": "MySQL已软删除，Qdrant失败"})
                    failed_count += 1
            except Exception as e:
                results.append({"rule_id": rule_id, "status": "failed", "message": str(e)[:200]})
                failed_count += 1

            AsyncTaskDAO.update_progress(task_id, i + 1)

        bm25_synced = False
        if success_count > 0:
            bm25_synced = self._rebuild_bm25(context) > 0

        overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
        result = {
            "status": overall,
            "message": f"批量删除完成: 成功 {success_count}, 失败/跳过 {failed_count}",
            "success_count": success_count, "failed_count": failed_count,
            "results": results, "bm25_synced": bm25_synced,
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── rule_hard_delete: 批量物理删除 ──────────────────────

    def handle_rule_hard_delete(self, task_id: str, params: dict) -> None:
        """批量物理删除规则: MySQL DELETE + Qdrant 删除 + BM25 重建"""
        lib_type = params.get("lib_type", "")
        rule_ids = params.get("rule_ids", [])

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        results = []
        success_count = 0
        failed_count = 0

        for i, rule_id in enumerate(rule_ids):
            try:
                existing = RuleDAO.get_rule_by_rule_id(context.db_table, rule_id)
                if not existing:
                    results.append({"rule_id": rule_id, "status": "skipped", "message": "规则不存在"})
                    failed_count += 1
                    continue

                RuleDAO.hard_delete_rule(context.db_table, rule_id)

                qdrant_ok = True
                try:
                    self._vector_store.delete_by_rule_id(
                        collection_name=context.qdrant_collection, rule_id=rule_id,
                    )
                except Exception as e:
                    qdrant_ok = False
                    logger.warning("Qdrant 删除失败: rule_id=%s, %s", rule_id, e)

                if qdrant_ok:
                    results.append({"rule_id": rule_id, "status": "success", "message": "规则已物理删除"})
                    success_count += 1
                else:
                    results.append({"rule_id": rule_id, "status": "partial", "message": "MySQL已删除，Qdrant失败"})
                    failed_count += 1
            except Exception as e:
                results.append({"rule_id": rule_id, "status": "failed", "message": str(e)[:200]})
                failed_count += 1

            AsyncTaskDAO.update_progress(task_id, i + 1)

        bm25_synced = False
        if success_count > 0:
            bm25_synced = self._rebuild_bm25(context) > 0

        overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
        result = {
            "status": overall,
            "message": f"批量物理删除完成: 成功 {success_count}, 失败/跳过 {failed_count}",
            "success_count": success_count, "failed_count": failed_count,
            "results": results, "bm25_synced": bm25_synced,
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── consistency_repair: 一致性修复 ──────────────────────

    def handle_consistency_repair(self, task_id: str, params: dict) -> None:
        """修复 MySQL 与 Qdrant 的一致性"""
        lib_type = params.get("lib_type", "")

        try:
            context = self._context_factory.create(lib_type)
        except ValueError as e:
            AsyncTaskDAO.fail(task_id, str(e))
            return

        AsyncTaskDAO.update_progress(task_id, 1)

        mysql_rules = RuleDAO.get_all_rules(context.db_table)
        mysql_rule_ids = {str(r["rule_id"]) for r in mysql_rules}
        qdrant_rule_ids = self._vector_store.get_all_rule_ids(context.qdrant_collection)

        mysql_only = mysql_rule_ids - qdrant_rule_ids
        qdrant_only = qdrant_rule_ids - mysql_rule_ids

        AsyncTaskDAO.update_progress(task_id, 2)

        # 补写 MySQL-only → Qdrant
        qdrant_added = 0
        if mysql_only:
            mysql_rule_map = {str(r["rule_id"]): r for r in mysql_rules}
            for rule_id in mysql_only:
                rule = mysql_rule_map.get(rule_id)
                if rule:
                    try:
                        point_id = rule.get("id") or rule.get("mysql_id")
                        if point_id:
                            self._vector_store.upsert_single(
                                collection_name=context.qdrant_collection,
                                point_id=point_id, rule=rule,
                            )
                            qdrant_added += 1
                    except Exception as e:
                        logger.warning("一致性修复: Qdrant 补写失败 rule_id=%s, %s", rule_id, e)

        AsyncTaskDAO.update_progress(task_id, 3)

        # 删除 Qdrant-only 孤儿
        qdrant_deleted = 0
        if qdrant_only:
            for rule_id in qdrant_only:
                try:
                    self._vector_store.delete_by_rule_id(
                        collection_name=context.qdrant_collection, rule_id=rule_id,
                    )
                    qdrant_deleted += 1
                except Exception as e:
                    logger.warning("一致性修复: Qdrant 删除失败 rule_id=%s, %s", rule_id, e)

        AsyncTaskDAO.update_progress(task_id, 4)

        # 重建 BM25
        bm25_synced = False
        if qdrant_added > 0 or qdrant_deleted > 0:
            bm25_synced = self._rebuild_bm25(context) > 0

        if qdrant_added == 0 and qdrant_deleted == 0:
            status = "success"
            message = "MySQL 与 Qdrant 已一致，无需修复"
        else:
            status = "success"
            message = f"修复完成: 补写 {qdrant_added} 条, 删除 {qdrant_deleted} 条"

        result = {
            "lib_type": lib_type,
            "status": status,
            "qdrant_added": qdrant_added,
            "qdrant_deleted": qdrant_deleted,
            "bm25_synced": bm25_synced,
            "message": message,
        }
        AsyncTaskDAO.complete(task_id, result)

    # ── 内部辅助方法 ─────────────────────────────────────────

    def _rebuild_bm25(self, context) -> int:
        """重建 BM25 索引"""
        try:
            rules = RuleDAO.get_all_rules(context.db_table)
            return self._bm25_manager.full_sync(
                context.bm25_index_key, rules, context.stopwords_path,
            )
        except Exception as e:
            logger.error("BM25 重建失败: %s", e)
            return 0

    @staticmethod
    def _extract_kw_syn(
        rule_content: str,
        standard_opinion: str,
        rectification_guidance: str,
    ) -> tuple[str, str]:
        """调用 LLM 提取关键词和同义词（复用 router 中的逻辑）"""
        try:
            from app.api.router import _extract_keywords_synonyms
            return _extract_keywords_synonyms(rule_content, standard_opinion, rectification_guidance)
        except Exception as e:
            logger.warning("关键词提取失败: %s", e)
            return "", ""
