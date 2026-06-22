"""
检索过滤器模块 (Pipes and Filters)

所有过滤器继承 BaseFilter 抽象类，实现 process() 方法。
引擎通过编排这些过滤器形成流水线，支持灵活插拔与动态降级。

过滤器链路:
    SimilarityGateFilter → MMRFilter → CrossEncoderFilter → OpinionDeduplicator
"""

from __future__ import annotations

import math
import os
import threading
from abc import ABC, abstractmethod
from typing import Any

# HuggingFace 镜像配置 (必须在 sentence_transformers 导入之前)
if "HF_ENDPOINT" not in os.environ:
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import numpy as np
from sentence_transformers import CrossEncoder

from app.core.constants import PipelineConfig, RetrievalConfig
from app.core.context import ReviewContext
from app.core.logger import logger


# ── 过滤器基类 ──────────────────────────────────────────────


class BaseFilter(ABC):
    """过滤器抽象基类"""

    @abstractmethod
    def process(
        self,
        candidates: list[dict[str, Any]],
        clause_text: str,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        """
        处理候选集，返回过滤/重排后的结果

        Args:
            candidates: 候选规则列表
            clause_text: 原文条款文本
            context: 全局上下文
        """
        pass


# ── Filter 1: 向量相似度门控 ────────────────────────────────


class SimilarityGateFilter(BaseFilter):
    """
    向量相似度门控过滤器

    目的: 性能保护，拦截毫无语义关联的条款。
    逻辑: 检查 RRF 列表 Top-1 的 vector_score，
          若 < SIMILARITY_GATE_THRESHOLD 则返回空集。
    """

    def process(
        self,
        candidates: list[dict[str, Any]],
        clause_text: str,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []

        # 取 Top-1 的 vector_score
        top1 = candidates[0]
        top1_score = top1.get("vector_score", 0.0)

        if top1_score < RetrievalConfig.SIMILARITY_GATE_THRESHOLD:
            logger.warning(
                "[诊断-SimGate] ✗ 门控拦截: top1_score=%.4f < threshold=%.2f "
                "| top1_rule=%s | 全部 %d 条候选被丢弃",
                top1_score,
                RetrievalConfig.SIMILARITY_GATE_THRESHOLD,
                top1.get("rule_id", "?"),
                len(candidates),
            )
            return []

        logger.info(
            "[诊断-SimGate] ✓ 门控通过: top1_score=%.4f >= threshold=%.2f",
            top1_score,
            RetrievalConfig.SIMILARITY_GATE_THRESHOLD,
        )
        return candidates


# ── Filter 2: MMR 多样性优化 ────────────────────────────────


class MMRFilter(BaseFilter):
    """
    MMR (Maximal Marginal Relevance) 多样性过滤器

    目的: 打破同义词霸屏，提升候选池的知识广度。
    公式: MMR(d) = λ·sim(d,q) - (1-λ)·max_{d'∈S} sim(d,d')
    """

    def __init__(
        self,
        lambda_param: float = RetrievalConfig.MMR_LAMBDA,
        top_k: int = RetrievalConfig.MMR_TOP_K,
    ):
        self._lambda = lambda_param
        self._top_k = top_k

    def process(
        self,
        candidates: list[dict[str, Any]],
        clause_text: str,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        if not candidates or len(candidates) <= self._top_k:
            return candidates

        n = len(candidates)

        # 提取相关性分数 (归一化到 [0,1])
        relevance_scores = np.array([
            c.get("rrf_score", c.get("vector_score", 0.0))
            for c in candidates
        ])
        max_score = relevance_scores.max() if relevance_scores.max() > 0 else 1.0
        relevance_scores = relevance_scores / max_score

        # 构建候选文本列表，用于计算相似度
        candidate_texts = []
        for c in candidates:
            payload = c.get("payload", {})
            text = payload.get("rule_content", "") or payload.get("standard_opinion", "")
            candidate_texts.append(text)

        # 简化版: 基于文本字符集合的 Jaccard 相似度 (避免重新 Embedding)
        char_sets = [set(t) for t in candidate_texts]

        def jaccard_sim(s1: set, s2: set) -> float:
            if not s1 and not s2:
                return 1.0
            intersection = len(s1 & s2)
            union = len(s1 | s2)
            return intersection / union if union > 0 else 0.0

        # MMR 贪心选择
        selected_indices: list[int] = []
        remaining = set(range(n))

        # 第一个选最相关的
        first_idx = int(np.argmax(relevance_scores))
        selected_indices.append(first_idx)
        remaining.discard(first_idx)

        while len(selected_indices) < self._top_k and remaining:
            best_mmr = -float("inf")
            best_idx = -1

            for idx in remaining:
                # 相关性项
                rel = relevance_scores[idx]

                # 多样性项: 与已选集合的最大相似度
                max_sim = max(
                    jaccard_sim(char_sets[idx], char_sets[s])
                    for s in selected_indices
                )

                mmr_score = self._lambda * rel - (1 - self._lambda) * max_sim

                if mmr_score > best_mmr:
                    best_mmr = mmr_score
                    best_idx = idx

            if best_idx == -1:
                break

            selected_indices.append(best_idx)
            remaining.discard(best_idx)

        result = [candidates[i] for i in selected_indices]
        logger.debug("MMR 过滤: %d → %d", n, len(result))
        return result


# ── Filter 3: 交叉编码器精排 ────────────────────────────────


class CrossEncoderFilter(BaseFilter):
    """
    Cross-Encoder 精排过滤器

    目的: 最昂贵但最精准的深度语义判定。
    逻辑:
    1. 拼接 Pair: (clause_text, rule_content + keywords + synonyms)
    2. 输入截断: 规则侧文本截断为 MAX_ENRICHED_LEN 字符
    3. 调用 bge-reranker-base 获取 cross_score
    4. 阈值截断 + 数量截断
    """

    # 类级别的锁，确保多线程环境下只加载一次模型
    _model_lock = threading.Lock()
    _shared_model: CrossEncoder | None = None

    def __init__(self):
        self._model: CrossEncoder | None = None

    def _ensure_model(self) -> CrossEncoder:
        """懒加载 Cross-Encoder 模型 (线程安全)"""
        if self._model is None:
            with self._model_lock:
                # 双重检查锁定模式
                if self._shared_model is None:
                    logger.info("正在加载 Cross-Encoder 模型: bge-reranker-base ...")
                    self._shared_model = CrossEncoder("BAAI/bge-reranker-base")
                    logger.info("Cross-Encoder 模型加载完成")
                self._model = self._shared_model
        return self._model

    def process(
        self,
        candidates: list[dict[str, Any]],
        clause_text: str,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []

        model = self._ensure_model()

        # 构建 Pair 对
        pairs = []
        for c in candidates:
            payload = c.get("payload", {})
            rule_text = payload.get("rule_content", "")

            # 拼接关键词和同义词
            extra_parts = []
            keywords = payload.get("keywords", "")
            if keywords:
                extra_parts.append(keywords)
            synonyms = payload.get("synonyms", "")
            if synonyms:
                extra_parts.append(synonyms)

            if extra_parts:
                rule_text += " [" + ", ".join(extra_parts) + "]"

            # 规则侧文本截断
            rule_text = rule_text[:PipelineConfig.MAX_ENRICHED_LEN]
            pairs.append([clause_text, rule_text])

        # 批量推理
        try:
            scores = model.predict(pairs)
            # sigmoid 归一化为概率
            if hasattr(scores, '__len__'):
                cross_scores = [
                    1.0 / (1.0 + math.exp(-float(s)))
                    for s in scores
                ]
            else:
                cross_scores = [1.0 / (1.0 + math.exp(-float(scores)))]
        except Exception as e:
            logger.error("Cross-Encoder 推理失败: %s", e)
            return candidates[:RetrievalConfig.FINAL_TOP_K]

        # 附加分数并排序
        for i, c in enumerate(candidates):
            c["cross_score"] = cross_scores[i] if i < len(cross_scores) else 0.0

        # 阈值截断
        filtered = [
            c for c in candidates
            if c.get("cross_score", 0.0) >= RetrievalConfig.CROSS_ENCODER_THRESHOLD
        ]

        # 按分数降序排列
        filtered.sort(key=lambda x: x.get("cross_score", 0.0), reverse=True)

        # 数量截断
        result = filtered[:RetrievalConfig.FINAL_TOP_K]

        # 详细诊断：输出每个候选的 cross_score 和通过/失败状态
        for c in candidates:
            rule_id = c.get("rule_id", "?")
            score = c.get("cross_score", 0.0)
            passed = score >= RetrievalConfig.CROSS_ENCODER_THRESHOLD
            logger.info(
                "[诊断-CrossEnc]   rule=%s, cross_score=%.4f %s (阈值=%.2f)",
                rule_id, score,
                "✓通过" if passed else "✗拦截",
                RetrievalConfig.CROSS_ENCODER_THRESHOLD,
            )

        logger.info(
            "[诊断-CrossEnc] %s %d → %d (阈值=%.2f, FINAL_TOP_K=%d)",
            "✓" if result else "✗",
            len(candidates),
            len(result),
            RetrievalConfig.CROSS_ENCODER_THRESHOLD,
            RetrievalConfig.FINAL_TOP_K,
        )
        return result


# ── Filter 4: 业务意见去重 ──────────────────────────────────


class OpinionDeduplicator(BaseFilter):
    """
    业务意见去重过滤器

    目的: 降低 LLM Token 消耗，防止选择困难症。
    逻辑: 按序遍历通过精排的规则，
          基于 standard_opinion 字段进行 Set 去重。
    """

    def process(
        self,
        candidates: list[dict[str, Any]],
        clause_text: str,
        context: ReviewContext,
    ) -> list[dict[str, Any]]:
        if not candidates:
            return []

        seen_opinions: set[str] = set()
        deduped: list[dict[str, Any]] = []

        for c in candidates:
            payload = c.get("payload", {})
            opinion = (payload.get("standard_opinion", "") or "").strip()

            if not opinion:
                # 没有意见的规则保留
                deduped.append(c)
                continue

            # 归一化: 去除空白差异
            opinion_key = opinion.replace(" ", "").replace("\n", "")

            if opinion_key not in seen_opinions:
                seen_opinions.add(opinion_key)
                deduped.append(c)

        removed = len(candidates) - len(deduped)
        if removed > 0:
            logger.debug("意见去重: 移除 %d 条重复意见", removed)

        return deduped
