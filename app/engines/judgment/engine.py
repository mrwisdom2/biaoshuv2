"""
智能判决引擎 (Intelligent Judgment Engine)

系统的"中央大脑"。
接收检索引擎送来的高优候选规则集与原文条款，
动态组装提示词 (Prompt)，调用大模型进行逻辑推理，
输出标准化的 JudgmentResult。

核心模式: 策略模式 (Strategy Pattern)
引擎通过 context.strategy_type 动态选择策略实例，
不引入任何 if-else 硬编码分支。
"""

from __future__ import annotations

from typing import Any

from app.core.context import ReviewContext, StrategyType
from app.core.exceptions import JudgmentError, PromptParseError
from app.core.logger import logger
from app.core.schemas import JudgmentResult
from app.engines.judgment.strategies import (
    STRATEGY_MAP,
    BasePromptStrategy,
)
from app.infrastructure.llm.client import LLMClient


class JudgmentEngine:
    """
    LLM 判决引擎

    核心方法:
        evaluate(clause_text, candidates, context) → JudgmentResult

    无状态设计，支持 ThreadPoolExecutor 并发调用。
    """

    def __init__(self, llm_client: LLMClient):
        self._llm_client = llm_client

    def evaluate(
        self,
        clause_text: str,
        candidates: list[dict[str, Any]],
        context: ReviewContext,
    ) -> JudgmentResult:
        """
        对单个条款执行 LLM 判决

        Args:
            clause_text: 原文条款文本
            candidates: 精排去重后的候选规则列表
            context: 全局上下文

        Returns:
            标准化的 JudgmentResult
        """
        clause_preview = clause_text[:50].replace("\n", " ")
        logger.info(
            "[诊断-判决] ▶ 开始判决 | 文本预览: %s... | 候选数=%d",
            clause_preview, len(candidates),
        )

        if not candidates:
            logger.info("[诊断-判决] ✗ 无候选规则 → is_violation=False")
            return JudgmentResult(is_violation=False, thought="无候选规则")

        # 1. 获取策略实例
        strategy = self._get_strategy(context.strategy_type)
        strategy_name = type(strategy).__name__
        logger.info("[诊断-判决]   策略: %s", strategy_name)

        # 2. 构建 Prompt
        system_prompt, user_prompt = strategy.build_prompt(
            clause_text, candidates
        )

        # 空 user_prompt 意味着策略认为无需判决
        if not user_prompt:
            logger.warning(
                "[诊断-判决] ✗ 策略构建 prompt 为空（候选规则未满足策略条件）"
                " → is_violation=False | clause=%s",
                clause_preview,
            )
            return JudgmentResult(is_violation=False, thought="策略构建 prompt 为空")

        # 3. 调用 LLM
        logger.info("[诊断-判决]   调用 LLM...")
        try:
            raw_response = self._llm_client.call(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
        except Exception as e:
            logger.error("[诊断-判决] ✗ LLM 调用失败: %s", e)
            return JudgmentResult(
                is_violation=False,
                thought=f"LLM调用失败: {e}",
            )

        logger.info(
            "[诊断-判决]   LLM 原始回复 (%d 字): %s...",
            len(raw_response), raw_response[:120].replace("\n", " "),
        )

        # 4. 解析响应
        try:
            result = strategy.parse_response(raw_response)
        except Exception as e:
            logger.error("[诊断-判决] ✗ 响应解析失败: %s, raw=%s", e, raw_response[:200])
            return JudgmentResult(
                is_violation=False,
                thought=f"响应解析失败: {e}",
            )

        logger.info(
            "[诊断-判决] %s is_violation=%s, matched_rule=%s, thought=%s",
            "✓" if result.is_violation else "✗",
            result.is_violation,
            result.matched_rule_id,
            result.thought[:80].replace("\n", " ") if result.thought else "(空)",
        )

        # 5. 补充 matched_opinion (从候选规则中查找)
        if result.is_violation and not result.matched_opinion:
            result = self._enrich_opinion(result, candidates)

        return result

    def _get_strategy(self, strategy_type: StrategyType) -> BasePromptStrategy:
        """根据策略类型获取策略实例"""
        strategy_cls = STRATEGY_MAP.get(strategy_type)
        if strategy_cls is None:
            raise JudgmentError(
                f"未知的策略类型: {strategy_type}",
            )
        return strategy_cls()

    @staticmethod
    def _enrich_opinion(
        result: JudgmentResult,
        candidates: list[dict[str, Any]],
    ) -> JudgmentResult:
        """
        从候选规则中补充 matched_opinion

        当策略未返回 matched_opinion 时，
        从候选规则中查找匹配的规则并提取 standard_opinion。
        """
        if result.matched_rule_id:
            # 按 rule_id 精确匹配
            for c in candidates:
                payload = c.get("payload", c)
                if payload.get("rule_id") == result.matched_rule_id:
                    opinion = payload.get("standard_opinion", "")
                    if opinion:
                        return result.model_copy(
                            update={"matched_opinion": opinion}
                        )

        # 无法精确匹配时，取第一个候选的 standard_opinion + rule_id
        if candidates:
            payload = candidates[0].get("payload", candidates[0])
            opinion = payload.get("standard_opinion", "")
            rule_id = payload.get("rule_id", "")
            update_fields: dict[str, Any] = {}
            if opinion:
                update_fields["matched_opinion"] = opinion
            if rule_id and not result.matched_rule_id:
                update_fields["matched_rule_id"] = rule_id
            if update_fields:
                return result.model_copy(update=update_fields)

        return result
