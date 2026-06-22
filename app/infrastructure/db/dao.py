"""
数据访问对象 (Data Access Object)

封装所有 MySQL 表的 CRUD 操作。
方法名和参数不包含业务术语，遵循基础设施层的通用化原则。
彻底废弃 rule_type 过滤逻辑，直接根据 ReviewContext 传入的 db_table 执行查询。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Optional

from app.core.exceptions import DatabaseError
from app.core.logger import logger
from app.infrastructure.db.pool import get_pool


class ReviewTaskDAO:
    """评审任务表 (review_task) 数据访问"""

    @staticmethod
    def create_task(
        task_id: str,
        document_id: str,
        lib_type: str,
    ) -> None:
        """创建一条 pending 状态的评审任务"""
        sql = """
            INSERT INTO review_task (task_id, document_id, lib_type, status, created_at, updated_at)
            VALUES (%s, %s, %s, 'pending', NOW(), NOW())
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (task_id, document_id, lib_type))
            conn.commit()
        logger.info("任务已创建: task_id=%s, document_id=%s", task_id, document_id)

    @staticmethod
    def claim_pending_task() -> Optional[dict[str, Any]]:
        """
        悲观锁抢占一条 pending 任务

        使用 FOR UPDATE 实现多 Worker 安全 (MySQL 5.7 兼容)。
        UPDATE 时校验 status 防止竞态条件。
        返回任务字典或 None (无可处理任务时)。
        """
        pool = get_pool()
        with pool.get_transaction() as conn:
            with conn.cursor() as cursor:
                # 锁定一条 pending 任务
                cursor.execute("""
                    SELECT id, task_id, document_id, lib_type
                    FROM review_task
                    WHERE status = 'pending'
                    ORDER BY created_at ASC
                    LIMIT 1
                    FOR UPDATE
                """)
                task = cursor.fetchone()
                if task is None:
                    return None

                # 原子更新状态，WHERE 条件防止竞态
                cursor.execute("""
                    UPDATE review_task
                    SET status = 'processing', updated_at = NOW()
                    WHERE id = %s AND status = 'pending'
                """, (task["id"],))
                if cursor.rowcount == 0:
                    return None

        logger.info("任务已抢占: task_id=%s", task["task_id"])
        return task

    @staticmethod
    def update_status(
        task_id: str,
        status: str,
        error_message: str = "",
        stats_json: dict | None = None,
        result_oss_key: str = "",
        result_json_key: str = "",
    ) -> None:
        """更新任务状态"""
        fields = ["status = %s", "updated_at = NOW()"]
        params: list[Any] = [status]

        if error_message:
            fields.append("error_message = %s")
            params.append(error_message[:5000])

        if stats_json is not None:
            fields.append("stats_json = %s")
            params.append(json.dumps(stats_json, ensure_ascii=False))

        if result_oss_key:
            fields.append("result_oss_key = %s")
            params.append(result_oss_key)

        if result_json_key:
            fields.append("result_json_key = %s")
            params.append(result_json_key)

        params.append(task_id)

        sql = f"UPDATE review_task SET {', '.join(fields)} WHERE task_id = %s"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
            conn.commit()

        logger.debug("任务状态更新: task_id=%s → %s", task_id, status)

    @staticmethod
    def get_task(task_id: str) -> Optional[dict[str, Any]]:
        """根据 task_id 查询任务"""
        sql = """
            SELECT task_id, document_id, lib_type, status,
                   result_oss_key, result_json_key,
                   stats_json, error_message,
                   created_at, updated_at
            FROM review_task
            WHERE task_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (task_id,))
                return cursor.fetchone()


class DocumentDAO:
    """文档表 (document) 数据访问"""

    @staticmethod
    def get_document(document_id: str) -> Optional[dict[str, Any]]:
        """根据 document_id 查询文档信息"""
        sql = """
            SELECT document_id, file_name, oss_key, file_type, created_at
            FROM document
            WHERE document_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (document_id,))
                return cursor.fetchone()

    @staticmethod
    def create_document(
        document_id: str,
        file_name: str,
        oss_key: str,
        file_type: str = "docx",
    ) -> None:
        """创建文档记录"""
        sql = """
            INSERT INTO document (document_id, file_name, oss_key, file_type, created_at)
            VALUES (%s, %s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE
                file_name = VALUES(file_name),
                oss_key = VALUES(oss_key),
                file_type = VALUES(file_type)
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (document_id, file_name, oss_key, file_type))
            conn.commit()
        logger.info("文档记录已创建: document_id=%s", document_id)


class RuleDAO:
    """规则表数据访问 — 通用化设计，不绑定具体业务表名"""

    @staticmethod
    def get_all_rules(table_name: str) -> list[dict[str, Any]]:
        """
        全量查询指定表的启用规则

        Args:
            table_name: 规则表名 (如 "standard_rule", "standard_rule_v2")
        """
        # 表名不能参数化，但由 ReviewContextFactory 控制，安全可控
        sql = f"SELECT * FROM {table_name} WHERE is_active = 1"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)
                return cursor.fetchall()

    @staticmethod
    def get_rule_count(table_name: str) -> int:
        """获取规则总数"""
        sql = f"SELECT COUNT(*) as cnt FROM {table_name} WHERE is_active = 1"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)
                result = cursor.fetchone()
                return result["cnt"] if result else 0

    @staticmethod
    def get_rule_by_rule_id(
        table_name: str,
        rule_id: str,
    ) -> Optional[dict[str, Any]]:
        """根据 rule_id 查询单条规则"""
        sql = f"SELECT * FROM {table_name} WHERE rule_id = %s AND is_active = 1"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (rule_id,))
                return cursor.fetchone()

    @staticmethod
    def insert_rule(
        table_name: str,
        rule: dict[str, Any],
    ) -> int:
        """
        插入单条规则，返回 MySQL 自增 ID

        Args:
            table_name: 规则表名
            rule: 规则字典，必须包含 rule_id

        Returns:
            MySQL 自增 id (可作为 Qdrant point ID)
        """
        fields = ["rule_id", "rule_content", "standard_opinion", "rectification_guidance", "keywords", "category"]
        # 可选字段 (仅在值非空时写入)
        if rule.get("synonyms"):
            fields.append("synonyms")

        placeholders = ", ".join(["%s"] * len(fields))
        columns = ", ".join(fields)
        sql = f"INSERT INTO {table_name} ({columns}) VALUES ({placeholders})"

        values = [rule.get(f, "") for f in fields]

        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, values)
                mysql_id = cursor.lastrowid
            conn.commit()

        logger.info("规则已插入: table=%s, rule_id=%s, mysql_id=%d",
                     table_name, rule.get("rule_id"), mysql_id)
        return mysql_id

    @staticmethod
    def update_rule(
        table_name: str,
        rule_id: str,
        rule: dict[str, Any],
    ) -> bool:
        """
        更新单条规则

        Args:
            table_name: 规则表名
            rule_id: 要更新的规则 ID
            rule: 新的字段值 (只更新传入的字段)

        Returns:
            是否更新了记录 (affected_rows > 0)
        """
        # 可更新字段白名单
        allowed_fields = {
            "rule_content", "standard_opinion", "rectification_guidance",
            "keywords", "synonyms", "category",
        }
        set_parts = []
        values = []
        for key, val in rule.items():
            if key in allowed_fields:
                set_parts.append(f"{key} = %s")
                values.append(val)

        if not set_parts:
            return False

        set_parts.append("updated_at = NOW()")
        values.append(rule_id)

        sql = f"UPDATE {table_name} SET {', '.join(set_parts)} WHERE rule_id = %s"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, values)
                affected = cursor.rowcount
            conn.commit()

        logger.info("规则已更新: table=%s, rule_id=%s, affected=%d",
                     table_name, rule_id, affected)
        return affected > 0

    @staticmethod
    def delete_rule(
        table_name: str,
        rule_id: str,
    ) -> bool:
        """
        删除单条规则 (软删除: is_active=0)

        Returns:
            是否删除了记录
        """
        sql = f"UPDATE {table_name} SET is_active = 0, updated_at = NOW() WHERE rule_id = %s"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (rule_id,))
                affected = cursor.rowcount
            conn.commit()

        logger.info("规则已删除: table=%s, rule_id=%s, affected=%d",
                     table_name, rule_id, affected)
        return affected > 0

    @staticmethod
    def hard_delete_rule(
        table_name: str,
        rule_id: str,
    ) -> bool:
        """
        物理删除单条规则 (DELETE FROM)

        与软删除 (is_active=0) 不同，物理删除会彻底移除数据，不可恢复。

        Returns:
            是否删除了记录
        """
        sql = f"DELETE FROM {table_name} WHERE rule_id = %s"
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (rule_id,))
                affected = cursor.rowcount
            conn.commit()

        logger.info("规则已物理删除: table=%s, rule_id=%s, affected=%d",
                     table_name, rule_id, affected)
        return affected > 0


class ExternalRuleDAO:
    """外部业务系统数据库 — 规则数据读取"""

    @staticmethod
    def get_all_rules(table_name: str) -> list[dict[str, Any]]:
        """
        从外部数据库全量读取规则数据

        字段名与内部表一致 (rule_id, rule_content, standard_opinion,
        rectification_guidance, keywords, synonyms, category, is_active)，
        无需字段映射。

        Args:
            table_name: 外部规则表名 (由 .env 配置)
        """
        from app.infrastructure.db.pool import get_external_pool

        sql = f"SELECT * FROM {table_name}"
        pool = get_external_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)
                rules = cursor.fetchall()

        logger.info("外部规则读取: table=%s, count=%d", table_name, len(rules))
        return rules
