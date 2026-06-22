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
        clause_id = clause.clause_id
        clause_preview = clause.text[:60].replace("\n", " ")

        # Step 1: 双路混合召回
        logger.info(
            "[诊断-检索] ▶ 开始检索 clause=%s | 文本预览: %s...",
            clause_id, clause_preview,
        )
        candidates = self._retriever.retrieve(
            query_text=clause.text,
            context=context,
        )

        if not candidates:
            logger.warning(
                "[诊断-检索] ✗ 混合召回返回 0 条候选 → clause=%s 将被跳过",
                clause_id,
            )
            return []

        logger.info(
            "[诊断-检索]   混合召回返回 %d 条候选: %s",
            len(candidates),
            [c.get("rule_id", "?") for c in candidates],
        )

        # Step 2: 依次通过过滤器链
        for f in self._filters:
            filter_name = type(f).__name__
            before_count = len(candidates)

            # 记录过滤器前的关键分数
            if filter_name == "SimilarityGateFilter" and candidates:
                top1_score = candidates[0].get("vector_score", 0.0)
                top1_rrf = candidates[0].get("rrf_score", 0.0)
                logger.info(
                    "[诊断-检索]   → %s 前: top1_vector=%.4f, top1_rrf=%.4f",
                    filter_name, top1_score, top1_rrf,
                )

            candidates = f.process(candidates, clause.text, context)

            after_count = len(candidates)
            logger.info(
                "[诊断-检索]   → %s: %d → %d 条",
                filter_name, before_count, after_count,
            )

            # 记录过滤器后的关键分数
            if filter_name == "CrossEncoderFilter" and candidates:
                for i, c in enumerate(candidates):
                    logger.info(
                        "[诊断-检索]     [%d] rule=%s, cross_score=%.4f",
                        i, c.get("rule_id", "?"), c.get("cross_score", 0.0),
                    )

            # 短路保护: 候选集为空立即退出
            if not candidates:
                logger.warning(
                    "[诊断-检索] ✗ %s 过滤后候选集为空 → clause=%s 将被跳过",
                    filter_name, clause_id,
                )
                return []

        logger.info(
            "[诊断-检索] ✓ 最终通过 %d 条候选 → clause=%s 进入判决",
            len(candidates), clause_id,
        )
        return candidates
