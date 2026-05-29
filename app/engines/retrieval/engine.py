"""
检索与排序引擎 (Retrieval & Ranking Engine)

系统的"规则召回与精炼车间"。
接收 Clause，通过层层漏斗提取出最相关的 1~2 条候选规则。

管道编排:
    HybridRetriever → SimilarityGate → MMR → CrossEncoder → OpinionDedup
"""

from __future__ import annotations

from typing import Any

from app.core.context import ReviewContext
from app.core.logger import logger
from app.core.schemas import Clause
from app.engines.retrieval.filters import (
    BaseFilter,
    CrossEncoderFilter,
    MMRFilter,
    OpinionDeduplicator,
    SimilarityGateFilter,
)
from app.engines.retrieval.retriever import HybridRetriever


class RetrievalEngine:
    """
    检索与排序引擎

    核心方法:
        search(clause, context) → List[Dict]

    管道与过滤器架构，支持灵活插拔。
    短路保护: 候选集为空时立即终止后续计算。
    """

    def __init__(
        self,
        hybrid_retriever: HybridRetriever,
        filters: list[BaseFilter] | None = None,
    ):
        self._retriever = hybrid_retriever

        # 默认过滤器链
        if filters is None:
            self._filters: list[BaseFilter] = [
                SimilarityGateFilter(),
                MMRFilter(),
                CrossEncoderFilter(),
                OpinionDeduplicator(),
            ]
        else:
            self._filters = filters

    def search(
        self,
        clause: Clause,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        """
        检索与排序主入口

        Args:
            clause: 待检索的条款 (含文本和物理锚点)
            context: 全局上下文

        Returns:
            精炼后的候选规则字典列表
        """
        # Step 1: 双路混合召回
        candidates = self._retriever.retrieve(
            query_text=clause.text,
            context=context,
        )

        if not candidates:
            return []

        # Step 2: 依次通过过滤器链
        for f in self._filters:
            candidates = f.process(candidates, clause.text, context)

            # 短路保护: 候选集为空立即退出
            if not candidates:
                logger.debug(
                    "管道短路: %s 后候选集为空 (clause=%s)",
                    type(f).__name__,
                    clause.clause_id,
                )
                return []

        return candidates
