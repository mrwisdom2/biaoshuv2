"""
混合召回器 (Hybrid Retriever) + RRF 融合器

并发调用 Qdrant 向量检索与 BM25 关键词检索，
利用倒数秩融合 (Reciprocal Rank Fusion) 合并双路结果。
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.core.constants import RetrievalConfig
from app.core.context import ReviewContext
from app.core.logger import logger
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore


class RRFFuser:
    """
    倒数秩融合器 (Reciprocal Rank Fusion)

    公式: RRF_score(d) = Σ (1 / (k + rank_r(d)))
    其中 k = RetrievalConfig.RRF_K (默认 60)
    """

    def __init__(self, k: int = RetrievalConfig.RRF_K):
        self._k = k

    def fuse(
        self,
        vector_results: list[dict[str, Any]],
        bm25_results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        融合双路检索结果

        Args:
            vector_results: Qdrant 向量检索结果 (已按分数排序)
            bm25_results: BM25 关键词检索结果 (已按分数排序)

        Returns:
            融合后的结果列表 (按 RRF 分数降序)
        """
        score_map: dict[str, dict[str, Any]] = {}

        # 向量检索排名
        for rank, result in enumerate(vector_results):
            rule_id = result["rule_id"]
            if rule_id not in score_map:
                score_map[rule_id] = {
                    "rule_id": rule_id,
                    "rrf_score": 0.0,
                    "vector_score": 0.0,
                    "bm25_score": 0.0,
                    "payload": result.get("payload", {}),
                }
            score_map[rule_id]["rrf_score"] += 1.0 / (self._k + rank + 1)
            score_map[rule_id]["vector_score"] = result.get("vector_score", 0.0)

        # BM25 检索排名
        for rank, result in enumerate(bm25_results):
            rule_id = result["rule_id"]
            if rule_id not in score_map:
                score_map[rule_id] = {
                    "rule_id": rule_id,
                    "rrf_score": 0.0,
                    "vector_score": 0.0,
                    "bm25_score": 0.0,
                    "payload": result.get("payload", {}),
                }
            score_map[rule_id]["rrf_score"] += 1.0 / (self._k + rank + 1)
            score_map[rule_id]["bm25_score"] = result.get("bm25_score", 0.0)

        # 按 RRF 分数降序排列
        fused = sorted(
            score_map.values(),
            key=lambda x: x["rrf_score"],
            reverse=True,
        )

        return fused


class HybridRetriever:
    """
    混合召回器

    并发调用 Qdrant 向量检索 + BM25 关键词检索，
    通过 RRFFuser 融合结果。
    """

    def __init__(
        self,
        vector_store: QdrantVectorStore,
        bm25_manager: BM25Manager,
    ):
        self._vector_store = vector_store
        self._bm25_manager = bm25_manager
        self._fuser = RRFFuser()

    def retrieve(
        self,
        query_text: str,
        context: ReviewContext,
        top_k: int = RetrievalConfig.HYBRID_SEARCH_TOP_K,
    ) -> list[dict[str, Any]]:
        """
        双路并发召回 + RRF 融合

        Args:
            query_text: 查询文本 (条款内容)
            context: 全局上下文 (含 collection、index_key 等信息)
            top_k: 最终返回数量

        Returns:
            融合后的候选规则列表
        """
        vector_results = []
        bm25_results = []

        # 并发调用双路检索
        with ThreadPoolExecutor(max_workers=2) as executor:
            # Qdrant 向量检索
            vector_future = executor.submit(
                self._vector_store.search,
                context.qdrant_collection,
                query_text,
                top_k,
            )
            # BM25 关键词检索
            bm25_future = executor.submit(
                self._bm25_manager.search,
                query_text,
                context.bm25_index_key,
                context.stopwords_path,
                top_k,
            )

            # 收集结果 (容错)
            try:
                vector_results = vector_future.result(timeout=30)
            except Exception as e:
                logger.warning("向量检索失败: %s", e)

            try:
                bm25_results = bm25_future.result(timeout=30)
            except Exception as e:
                logger.warning("BM25 检索失败: %s", e)

        # RRF 融合
        fused = self._fuser.fuse(vector_results, bm25_results)

        # 截取 Top-K
        result = fused[:top_k]

        logger.debug(
            "混合召回: vector=%d, bm25=%d, fused=%d, top_k=%d",
            len(vector_results),
            len(bm25_results),
            len(fused),
            len(result),
        )

        return result
