"""
Qdrant 向量库交互模块

封装 Qdrant Server 的向量检索与写入操作。
内部集成 sentence-transformers 进行本地 Embedding 计算。
强制 normalize_embeddings=True 以保证余弦相似度准确性。
"""

from __future__ import annotations

import os
from typing import Any, Optional

# HuggingFace 镜像配置 (中国大陆加速)
# 必须在 sentence_transformers / transformers 导入之前设置
if "HF_ENDPOINT" not in os.environ:
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

from qdrant_client import QdrantClient as _QdrantClient
from qdrant_client.http.models import (
    Distance,
    PointStruct,
    VectorParams,
    Filter,
    FieldCondition,
    MatchValue,
)
from sentence_transformers import SentenceTransformer

from app.core.config import get_settings
from app.core.constants import RetrievalConfig
from app.core.exceptions import VectorStoreError
from app.core.logger import logger


class QdrantVectorStore:
    """Qdrant 向量存储与检索"""

    def __init__(self):
        settings = get_settings()

        # 先加载 Embedding 模型 (耗时 30~60s)
        # 必须在 Qdrant 客户端之前，否则模型加载期间 Qdrant 连接会超时关闭
        logger.info("正在加载 Embedding 模型: %s ...", settings.qdrant_embedding_model)
        self._embedding_model = SentenceTransformer(
            settings.qdrant_embedding_model,
            device=settings.qdrant_embedding_device,
            trust_remote_code=True,
        )
        self._embedding_dim = settings.qdrant_embedding_dim
        logger.info("Embedding 模型加载完成 (dim=%d)", self._embedding_dim)

        # 后初始化 Qdrant 客户端
        # QDRANT_HOST 留空时降级为本地文件模式 (无需 Docker)
        if not settings.qdrant_host:
            from app.core.config import BASE_DIR
            qdrant_path = str(BASE_DIR / "local_storage" / "qdrant_data")
            logger.info("Qdrant 本地文件模式: %s", qdrant_path)
            self._client = _QdrantClient(path=qdrant_path)
        else:
            self._client = _QdrantClient(
                host=settings.qdrant_host,
                port=settings.qdrant_port,
                api_key=settings.qdrant_api_key or None,
                https=settings.qdrant_https,
                check_compatibility=False,
                timeout=60,
            )

    def encode(self, texts: list[str]) -> list[list[float]]:
        """
        将文本列表编码为向量列表

        强制 normalize=True 以保证余弦相似度准确性。
        """
        embeddings = self._embedding_model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return embeddings.tolist()

    def ensure_collection(self, collection_name: str) -> None:
        """确保 Collection 存在，不存在则创建"""
        try:
            collections = [c.name for c in self._client.get_collections().collections]
            if collection_name not in collections:
                self._client.create_collection(
                    collection_name=collection_name,
                    vectors_config=VectorParams(
                        size=self._embedding_dim,
                        distance=Distance.COSINE,
                    ),
                )
                logger.info("已创建 Qdrant Collection: %s", collection_name)
        except Exception as e:
            raise VectorStoreError(
                f"Qdrant Collection 操作失败: {e}",
                detail=str(e),
            ) from e

    def upsert(
        self,
        collection_name: str,
        points: list[dict[str, Any]],
    ) -> None:
        """
        批量写入向量点

        Args:
            collection_name: Collection 名称
            points: 点列表，每个点包含:
                - id: 点 ID (int)
                - vector: 向量 (list[float])
                - payload: 附加数据 (dict)
        """
        try:
            point_structs = [
                PointStruct(
                    id=p["id"],
                    vector=p["vector"],
                    payload=p.get("payload", {}),
                )
                for p in points
            ]

            # 分批写入，每批 100 条
            batch_size = 100
            for i in range(0, len(point_structs), batch_size):
                batch = point_structs[i:i + batch_size]
                self._client.upsert(
                    collection_name=collection_name,
                    points=batch,
                )

            logger.info(
                "已写入 %d 条向量到 %s",
                len(point_structs),
                collection_name,
            )
        except Exception as e:
            raise VectorStoreError(
                f"Qdrant 写入失败: {e}",
                detail=str(e),
            ) from e

    def search(
        self,
        collection_name: str,
        query_text: str,
        top_k: int = RetrievalConfig.HYBRID_SEARCH_TOP_K,
    ) -> list[dict[str, Any]]:
        """
        向量相似度检索

        Args:
            collection_name: Collection 名称
            query_text: 查询文本 (内部自动编码为向量)
            top_k: 返回结果数

        Returns:
            检索结果列表，每项包含:
                - rule_id: 规则 ID
                - score: 相似度得分
                - payload: 规则完整数据
        """
        try:
            # 编码查询文本
            query_vector = self.encode([query_text])[0]

            response = self._client.query_points(
                collection_name=collection_name,
                query=query_vector,
                limit=top_k,
            )

            return [
                {
                    "rule_id": r.payload.get("rule_id", ""),
                    "vector_score": r.score,
                    "payload": r.payload,
                }
                for r in response.points
            ]
        except Exception as e:
            raise VectorStoreError(
                f"Qdrant 检索失败: {e}",
                detail=str(e),
            ) from e

    def sync_rules(
        self,
        collection_name: str,
        rules: list[dict[str, Any]],
        text_field: str = "rule_content",
    ) -> int:
        """
        从规则列表同步向量到 Qdrant

        分批编码 + 分批写入，避免大批量一次性处理导致长时间无响应。

        Args:
            collection_name: Collection 名称
            rules: 规则列表 (来自 MySQL)
            text_field: 用于向量化的文本字段名

        Returns:
            成功同步的规则数量
        """
        import time as _time

        self.ensure_collection(collection_name)

        # 提取可向量化的文本
        texts = []
        valid_rules = []
        for idx, rule in enumerate(rules):
            text = rule.get(text_field, "")
            if not text:
                for fallback in ["standard_opinion", "rule_content", "rectification_guidance"]:
                    text = rule.get(fallback, "")
                    if text:
                        break
            if text:
                texts.append(text)
                valid_rules.append((idx, rule))

        if not texts:
            logger.warning("没有可向量化的规则文本")
            return 0

        total = len(texts)
        logger.info(
            "开始同步 %d 条规则到 Qdrant: collection=%s",
            total, collection_name,
        )

        # 分批编码 + 分批写入 (每批 200 条)
        encode_batch_size = 200
        synced = 0
        t0 = _time.monotonic()

        for batch_start in range(0, total, encode_batch_size):
            batch_end = min(batch_start + encode_batch_size, total)
            batch_texts = texts[batch_start:batch_end]
            batch_rules = valid_rules[batch_start:batch_end]

            # 编码
            t_enc = _time.monotonic()
            vectors = self.encode(batch_texts)
            enc_ms = int((_time.monotonic() - t_enc) * 1000)

            # 构建 points
            points = []
            for i, (orig_idx, rule) in enumerate(batch_rules):
                payload = {
                    "rule_id": rule.get("rule_id", f"rule_{orig_idx}"),
                    "rule_content": rule.get("rule_content", ""),
                    "standard_opinion": rule.get("standard_opinion", ""),
                    "keywords": rule.get("keywords", ""),
                }
                for opt_field in ("rectification_guidance",
                                   "synonyms", "category"):
                    val = rule.get(opt_field, "")
                    if val:
                        payload[opt_field] = val

                points.append({
                    "id": batch_start + i + 1,
                    "vector": vectors[i],
                    "payload": payload,
                })

            # 写入 Qdrant
            t_up = _time.monotonic()
            self.upsert(collection_name, points)
            up_ms = int((_time.monotonic() - t_up) * 1000)

            synced += len(points)
            elapsed = _time.monotonic() - t0
            logger.info(
                "同步进度: collection=%s, %d/%d (encode=%dms, upsert=%dms, elapsed=%.1fs)",
                collection_name, synced, total, enc_ms, up_ms, elapsed,
            )

        total_ms = int((_time.monotonic() - t0) * 1000)
        logger.info(
            "Qdrant 同步完成: collection=%s, synced=%d, total_time=%dms",
            collection_name, synced, total_ms,
        )
        return synced

    def upsert_single(
        self,
        collection_name: str,
        point_id: int,
        rule: dict[str, Any],
        text_field: str = "rule_content",
    ) -> None:
        """
        写入单条规则向量

        Args:
            collection_name: Collection 名称
            point_id: Qdrant 点 ID (使用 MySQL 自增 id)
            rule: 规则字典 (来自 MySQL)
            text_field: 用于向量化的文本字段名
        """
        self.ensure_collection(collection_name)

        # 提取向量化文本
        text = rule.get(text_field, "")
        if not text:
            for fallback in ["standard_opinion", "rule_content", "rectification_guidance"]:
                text = rule.get(fallback, "")
                if text:
                    break

        if not text:
            raise VectorStoreError(
                "规则无可向量化的文本内容",
                detail=f"rule_id={rule.get('rule_id', '')}",
            )

        vectors = self.encode([text])

        payload = {
            "rule_id": rule.get("rule_id", ""),
            "rule_content": rule.get("rule_content", ""),
            "standard_opinion": rule.get("standard_opinion", ""),
            "keywords": rule.get("keywords", ""),
        }
        # 仅写入非空的可选字段
        for opt_field in ("rectification_guidance",
                           "synonyms", "category"):
            val = rule.get(opt_field, "")
            if val:
                payload[opt_field] = val

        points = [{
            "id": point_id,
            "vector": vectors[0],
            "payload": payload,
        }]

        self.upsert(collection_name, points)
        logger.info(
            "单条向量已写入: collection=%s, point_id=%d, rule_id=%s",
            collection_name,
            point_id,
            rule.get("rule_id", ""),
        )

    def delete_by_rule_id(
        self,
        collection_name: str,
        rule_id: str,
    ) -> int:
        """
        根据 rule_id 删除 Qdrant 中的向量点

        通过 payload 过滤器 scroll 找到匹配点，然后删除。

        Args:
            collection_name: Collection 名称
            rule_id: 业务规则 ID

        Returns:
            删除的点数
        """
        try:
            # 通过 payload 过滤查找匹配的点
            scroll_filter = Filter(
                must=[
                    FieldCondition(
                        key="rule_id",
                        match=MatchValue(value=rule_id),
                    )
                ]
            )

            # scroll 获取匹配的点
            points, _ = self._client.scroll(
                collection_name=collection_name,
                scroll_filter=scroll_filter,
                limit=10,
            )

            if not points:
                logger.warning(
                    "Qdrant 中未找到 rule_id=%s 的点",
                    rule_id,
                )
                return 0

            # 提取点 ID 列表
            point_ids = [p.id for p in points]

            # 删除
            self._client.delete(
                collection_name=collection_name,
                points_selector=point_ids,
            )

            logger.info(
                "Qdrant 已删除 %d 个点: collection=%s, rule_id=%s",
                len(point_ids),
                collection_name,
                rule_id,
            )
            return len(point_ids)

        except Exception as e:
            raise VectorStoreError(
                f"Qdrant 删除失败: {e}",
                detail=f"rule_id={rule_id}",
            ) from e

    def get_all_rule_ids(self, collection_name: str) -> set[str]:
        """
        获取 collection 中所有 point 的 rule_id（用于一致性检查）

        Returns:
            rule_id 集合
        """
        rule_ids: set[str] = set()
        try:
            offset = None
            while True:
                points, next_offset = self._client.scroll(
                    collection_name=collection_name,
                    limit=100,
                    offset=offset,
                    with_payload=["rule_id"],
                )
                for p in points:
                    rid = p.payload.get("rule_id") if p.payload else None
                    if rid:
                        rule_ids.add(str(rid))
                if next_offset is None:
                    break
                offset = next_offset
        except Exception as e:
            logger.warning("Qdrant get_all_rule_ids 失败: %s", e)
        return rule_ids

    def delete_by_point_ids(self, collection_name: str, point_ids: list) -> None:
        """根据 point ID 列表批量删除"""
        if not point_ids:
            return
        self._client.delete(
            collection_name=collection_name,
            points_selector=point_ids,
        )

    def get_point_id_by_rule_id(
        self,
        collection_name: str,
        rule_id: str,
    ) -> Optional[int]:
        """
        根据 rule_id 查找对应的 Qdrant point ID

        用于更新操作时定位需要覆写的点。

        Returns:
            point ID (int) 或 None (未找到)
        """
        try:
            scroll_filter = Filter(
                must=[
                    FieldCondition(
                        key="rule_id",
                        match=MatchValue(value=rule_id),
                    )
                ]
            )

            points, _ = self._client.scroll(
                collection_name=collection_name,
                scroll_filter=scroll_filter,
                limit=1,
            )

            if not points:
                return None

            return points[0].id

        except Exception as e:
            logger.warning("Qdrant scroll 失败: %s", e)
            return None
