"""
判决策略模块 (Strategy Pattern)

所有策略继承 BasePromptStrategy 抽象类，
实现 build_prompt() 和 parse_response() 两个接口。

策略路由:
    StrategyType.TECH → TechPromptStrategy (双轨制: 核增审计 + 错误匹配)
    StrategyType.BIZ  → BizPromptStrategy (自动化评审: 语义穿透 + 意见唯一准绳)
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any, Optional

from app.core.logger import logger
from app.core.schemas import JudgmentResult


# ── 策略基类 ────────────────────────────────────────────────


class BasePromptStrategy(ABC):
    """Prompt 策略抽象基类"""

    @abstractmethod
    def build_prompt(
        self,
        clause_text: str,
        candidates: list[dict[str, Any]],
    ) -> tuple[str, str]:
        """
        构建 (system_prompt, user_prompt) 元组

        Args:
            clause_text: 原文条款文本
            candidates: 候选规则列表

        Returns:
            (system_prompt, user_prompt) 元组
        """
        pass

    @abstractmethod
    def parse_response(self, raw_response: str) -> JudgmentResult:
        """
        将 LLM 原始回复解析为标准 JudgmentResult

        Args:
            raw_response: LLM 原始文本回复

        Returns:
            标准化的 JudgmentResult
        """
        pass


# ── JSON 解析工具 ──────────────────────────────────────────


def _extract_json(text: str) -> dict | None:
    """
    从 LLM 回复中提取 JSON (容错处理)

    支持:
    - 纯 JSON
    - Markdown 代码块包裹的 JSON (```json ... ```)
    - JSON 前后有额外文本
    """
    if not text or not isinstance(text, str):
        return None

    # 尝试直接解析
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        pass

    # 尝试提取 Markdown 代码块
    md_pattern = r'```(?:json)?\s*\n?(.*?)\n?```'
    match = re.search(md_pattern, text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1).strip())
        except (json.JSONDecodeError, TypeError):
            pass

    # 尝试提取花括号包裹的 JSON
    brace_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
    match = re.search(brace_pattern, text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(0))
        except (json.JSONDecodeError, TypeError):
            pass

    return None


# ── V1 技术评审策略 ────────────────────────────────────────


class TechPromptStrategy(BasePromptStrategy):
    """
    V1 技术评审策略 (StrategyType.TECH)

    内部实现"核增审计提醒"与"错误匹配"双轨制。
    通过检查规则 standard_opinion 是否包含
    "核增"/"注意" 字眼，动态决定路由到哪种子提示词模板。

    注意: rectification_guidance 和 category 在 V1 实际数据中恒为空，
    判断逻辑仅依赖 standard_opinion 和 rule_content。
    """

    SYSTEM_PROMPT = (
        "你是一个严肃且极度严谨的风电行业标书风控审查系统。"
        "你的核心任务是严格执行预设的审查逻辑，绝不轻易推断、绝不泛化。"
        "只有在满足特定触发条件时，才允许拦截。"
    )

    def __init__(self):
        self._route: str = ""  # "audit" | "error" | ""
        self._active_candidates: list[dict] = []

    def build_prompt(
        self,
        clause_text: str,
        candidates: list[dict[str, Any]],
    ) -> tuple[str, str]:
        """V1 主入口: 分类判定并构建 Prompt"""
        # 1. 分类规则
        audit_rules, error_rules = self._classify_rules(candidates)

        # 2. 关键词前置过滤
        audit_rules = self._filter_by_keywords(clause_text, audit_rules)
        error_rules = self._filter_by_keywords(clause_text, error_rules)

        # 3. 路由到对应子 Prompt
        if audit_rules and error_rules:
            # 混合规则: 优先处理核增规则
            self._route = "audit"
            self._active_candidates = audit_rules
            user_prompt = self._build_audit_prompt(clause_text, audit_rules)
        elif audit_rules:
            self._route = "audit"
            self._active_candidates = audit_rules
            user_prompt = self._build_audit_prompt(clause_text, audit_rules)
        elif error_rules:
            self._route = "error"
            self._active_candidates = error_rules
            user_prompt = self._build_error_prompt(clause_text, error_rules)
        else:
            self._route = ""
            self._active_candidates = []
            return self.SYSTEM_PROMPT, ""

        return self.SYSTEM_PROMPT, user_prompt

    def parse_response(self, raw_response: str) -> JudgmentResult:
        """解析 V1 LLM 回复"""
        if not raw_response:
            return JudgmentResult(is_violation=False, thought="空回复")

        data = _extract_json(raw_response)
        if data is None:
            logger.warning("V1 JSON 解析失败，原始回复: %s", raw_response[:200])
            return JudgmentResult(
                is_violation=False,
                thought=f"JSON解析失败: {raw_response[:100]}",
            )

        # 映射 judgment 字段
        judgment = data.get("judgment", "")
        is_violation = judgment in ("偏离", "需批注")

        return JudgmentResult(
            is_violation=is_violation,
            thought=data.get("thought", ""),
            matched_rule_id=data.get("matched_rule_id"),
            matched_opinion=data.get("suggested_annotation"),
        )

    @staticmethod
    def _classify_rules(
        rules: list[dict[str, Any]],
    ) -> tuple[list[dict], list[dict]]:
        """
        将规则按核增/非核增分类

        仅检查 standard_opinion (V1 数据中 rectification_guidance 恒为空，
        不参与分类判断)。
        """
        audit_rules = []
        error_rules = []

        for rule in rules:
            payload = rule.get("payload", rule)
            opinion = payload.get("standard_opinion", "") or ""
            audit_keywords = ["核增", "注意"]
            if any(kw in opinion for kw in audit_keywords):
                audit_rules.append(rule)
            else:
                error_rules.append(rule)

        return audit_rules, error_rules

    @staticmethod
    def _filter_by_keywords(
        clause_text: str,
        rules: list[dict[str, Any]],
    ) -> list[dict]:
        """利用关键词和同义词对规则进行前置硬过滤"""
        filtered = []
        for rule in rules:
            payload = rule.get("payload", rule)
            kw_str = payload.get("keywords", "") or ""
            syn_str = payload.get("synonyms", "") or ""
            raw_words = kw_str.split(",") + syn_str.split(",")
            match_pool = {w.strip() for w in raw_words if w.strip()}

            if not match_pool:
                filtered.append(rule)
                continue

            if any(word in clause_text for word in match_pool):
                filtered.append(rule)

        return filtered

    def _build_rules_xml(self, rules: list[dict[str, Any]]) -> str:
        """
        组装候选规则 XML

        字段映射:
            rule_content      → <historical_error>  历史错误示例
            standard_opinion  → <standard_opinion>  标准审查意见
        rectification_guidance 在 V1 实际数据中恒为空，不参与 Prompt 构建。
        """
        xml = "<candidate_patterns>\n"
        for idx, rule in enumerate(rules, 1):
            payload = rule.get("payload", rule)
            historical_error = (
                payload.get("historical_error", "")
                or payload.get("rule_content", "未提供历史错误示例")
            )
            opinion = (
                payload.get("standard_opinion", "")
                or "未提供审查意见"
            )
            kw = payload.get("keywords", "") or "无"
            syn = payload.get("synonyms", "") or "无"

            xml += f"""  <pattern index="{idx}">
    <rule_id>{payload.get('rule_id', '')}</rule_id>
    <historical_error>{historical_error}</historical_error>
    <standard_opinion>{opinion}</standard_opinion>
    <business_context>
      <keywords>{kw}</keywords>
      <synonyms>{syn}</synonyms>
    </business_context>
  </pattern>\n"""
        xml += "</candidate_patterns>"
        return xml

    def _build_error_prompt(
        self,
        clause_text: str,
        rules: list[dict[str, Any]],
    ) -> str:
        """构建【常规要求审核】Prompt"""
        rules_xml = self._build_rules_xml(rules)
        return f"""请严格执行以下校验，对标书原文进行审查：

<clause_text>
{clause_text}
</clause_text>

{rules_xml}

【判定逻辑（严格三分类：偏离 / 符合 / 不相关）】：
请综合对比各 pattern 的 <historical_error>（反面教材）和 <standard_opinion>（标准审查意见）。
- 如果标书原文不仅没有满足 <standard_opinion> 的要求，反而犯了与 <historical_error> 完全相同或高度相似的逻辑错误、遗漏或违规，请立刻判定为【偏离】。
- 如果标书原文讨论了相关主题，遵循了标准意见，且没有犯该历史错误，判定为【符合】。
- 如果标书原文讨论的业务场景与所有候选规则完全无关，判定为【不相关】。

【输出要求】：
直接输出纯 JSON 格式结果，禁止包含 ```json 等任何 markdown 代码块标记及其他解释性文字。JSON 结构必须严格如下：
{{
    "thought": "错误匹配逻辑: (分析原文是否违反了标准审查意见且重现了 historical_error 中的相似错误)",
    "judgment": "偏离",
    "matched_rule_id": "如果偏离，填入对应的 rule_id；否则填 null",
    "suggested_annotation": "如果偏离，直接输出该 pattern 对应的 standard_opinion；否则填 null"
}}"""

    def _build_audit_prompt(
        self,
        clause_text: str,
        rules: list[dict[str, Any]],
    ) -> str:
        """构建【核增要求审核】Prompt"""
        rules_xml = self._build_rules_xml(rules)
        return f"""请严格执行以下校验，对标书原文进行审查：

<clause_text>
{clause_text}
</clause_text>

{rules_xml}

【判定逻辑（严格三分类：偏离 / 符合 / 不相关）】：
当前给定的 pattern 代表【核增/需求增加提醒】。
- 第一步【锁定主体】：请务必结合 <historical_error>（原始业务场景/错误上下文）来精准理解 <standard_opinion> 中要求核查的具体设备或事物。
- 第二步【层级对比】：提取标书原文探讨的核心实体，与上述锁定好的目标实体进行层级对比。
- **允许下义词（具体化）匹配**：如果原文提及的是目标实体的**下义词、更具体的型号或子部件**（例如：结合上下文发现目标是"变压器"，原文写的是"干式变压器"），视为明确提及，判定为【偏离】（代表触发核增拦截）。
- **绝对禁止上义词（泛化）匹配**：如果原文使用的是上位词或泛泛概念（例如：目标是"箱变"，原文仅提及"电气设备"、"技术规范"），坚决不触发偏离。
- 如果原文探讨的实体符合上述要求或完全同一，判定为【偏离】。
- 如果原文仅是泛泛提及上义词，或探讨的是旁系无关实体，判定为【符合】。
- 如果完全未提及相关领域，判定为【不相关】。

【输出要求】：
直接输出纯 JSON 格式结果，禁止包含 ```json 等任何 markdown 代码块标记。JSON 结构必须严格如下：
{{
    "thought": "实体层级核查: (说明结合historical_error后锁定的目标实体是什么，以及原文实体与其是同一词、下义词、还是被禁止的上义词)",
    "judgment": "偏离",
    "matched_rule_id": "如果偏离，填入对应的 rule_id；否则填 null",
    "suggested_annotation": "如果偏离，直接输出该 pattern 对应的 standard_opinion；否则填 null"
}}"""


# ── V2 商务/合同评审策略 ───────────────────────────────────


class BizPromptStrategy(BasePromptStrategy):
    """
    V2 商务/合同评审策略 (StrategyType.BIZ)

    核心防呆原则:
    - 语义穿透 (如 PBA=可利用率)
    - 克制发散，以评审意见为唯一准绳
    - 主动丢弃 LLM 生成的 violation_summary
    """

    SYSTEM_PROMPT = (
        '你是一个专为风电/新能源行业打造的"标书与商务文件自动化评审引擎"。'
        "你精通风电机组采购、新能源电站建设中的技术规范边界"
        "（如云端与节点逻辑、SCADA系统集成）以及苛刻的商务条款"
        "（如质保期超标、发电量/可利用率保证、无上限违约金等）。\n\n"
        "作为严谨的客观裁判，你的核心任务是比对客户标书中的【待审原文片段】"
        "与我司既定的【审查规则】，精准判定原文是否触犯了规则中指出的业务错误或超标风险。\n\n"
        "判定逻辑：\n"
        "1. 理解规则意图：阅读 <系统分类>，明确该规则适用的风电专业领域；"
        "阅读 <历史错误> 和 <错误原因分析>，理解以往业主常提的挖坑条款及其风险本质。\n"
        '2. 核心判定（以"错误原因分析"为唯一准绳）：仔细分析【待审原文】的核心诉求，'
        "对照 <错误原因分析>，判断原文是否实质性地重现了该分析所警示的"
        "禁止性要求、非标配要求或超出我司承担范围的责任。\n"
        "3. 风电行业专项防呆原则：\n"
        "   - 语义穿透：风电标书中同一诉求可能有不同表述"
        '（如"PBA"与"可利用率"，"质保金"与"保留金"），'
        "请基于风电行业常识进行语义等价判定。\n"
        "   - 克制发散：如果原文仅泛泛提及某部件或某流程，"
        "但并未提出 <错误原因分析> 中指出的\"苛刻指标\"或\"违规要求\"，"
        "请一律判定为【合规/未触犯】。绝对不要偏离当前这一条给定的规则去自行脑补其他风险。"
    )

    def build_prompt(
        self,
        clause_text: str,
        candidates: list[dict[str, Any]],
    ) -> tuple[str, str]:
        """V2 主入口: 构建自动化评审 Prompt"""
        # 关键词前置过滤
        filtered = self._filter_by_keywords(clause_text, candidates)
        if not filtered:
            return self.SYSTEM_PROMPT, ""

        rules_str = self._format_rules(filtered)

        user_prompt = f"""请严格根据以下【审查规则】，对标书中截取的【待审原文片段】进行风险判定。

### 【审查规则】
{rules_str}

### 【待审原文片段】
\"\"\"{clause_text}\"\"\"

### 【输出要求】
请先通过分析梳理逻辑，然后以纯JSON格式输出判定结果。不要包含任何额外的Markdown修饰符（如```json）或多余的解释。JSON结构必须如下：

{{
    "analysis": "[简要推理：1. 原文规定了什么具体指标/责任；2. 评审意见禁止/警示了什么；3. 结合风电语境，两者是否构成实质性冲突。不超过80字]",
    "is_violation": true,
    "matched_rule_id": "[如果 is_violation 为 true，填入触犯的审查规则对应的规则ID；如果触犯了多条，填入最主要的一条；如果为 false，填 null]",
    "violation_summary": "[如果 is_violation 为 true，用一句话精炼说明；如果为 false，填 null]"
}}"""

        return self.SYSTEM_PROMPT, user_prompt

    def parse_response(self, raw_response: str) -> JudgmentResult:
        """解析 V2 LLM 回复"""
        if not raw_response:
            return JudgmentResult(is_violation=False, thought="空回复")

        data = _extract_json(raw_response)
        if data is None:
            logger.warning("V2 JSON 解析失败，原始回复: %s", raw_response[:200])
            return JudgmentResult(
                is_violation=False,
                thought=f"JSON解析失败: {raw_response[:100]}",
            )

        # V2 直接提取 is_violation (bool) + analysis → thought
        is_violation = bool(data.get("is_violation", False))

        return JudgmentResult(
            is_violation=is_violation,
            thought=data.get("analysis", ""),
            matched_rule_id=data.get("matched_rule_id"),
            # 注意: 丢弃 violation_summary，最终意见来自 standard_opinion
        )

    @staticmethod
    def _filter_by_keywords(
        clause_text: str,
        rules: list[dict[str, Any]],
    ) -> list[dict]:
        """利用关键词和同义词对规则进行前置硬过滤"""
        filtered = []
        for rule in rules:
            payload = rule.get("payload", rule)
            kw_str = payload.get("keywords", "") or ""
            syn_str = payload.get("synonyms", "") or ""
            raw_words = kw_str.split(",") + syn_str.split(",")
            match_pool = {w.strip() for w in raw_words if w.strip()}

            if not match_pool:
                filtered.append(rule)
                continue

            if any(word in clause_text for word in match_pool):
                filtered.append(rule)

        return filtered

    @staticmethod
    def _format_rules(rules: list[dict[str, Any]]) -> str:
        """
        格式化规则池 (V2 列表式)

        字段语义:
            rule_content      → 历史错误 (业主苛刻条款示例)
            standard_opinion  → 错误原因分析 (解释该条款为何构成风险)
            expected_clause   → 期望条款/修改建议
            category          → 系统分类 (可为空，非判断依据)
        """
        formatted = []
        for i, rule in enumerate(rules, 1):
            payload = rule.get("payload", rule)
            rule_id = payload.get("rule_id", f"rule_{i}")
            category = (payload.get("category", "") or "").strip()
            historical_error = (payload.get("rule_content", "") or "").strip()
            error_analysis = (payload.get("standard_opinion", "") or "").strip()
            expected_clause = (payload.get("expected_clause", "") or "").strip()

            category_line = f"\n- 适用系统分类: {category}" if category else ""

            item = f"""【审查规则 {i}】
- 规则ID: {rule_id}{category_line}
- 历史错误（业主苛刻条款示例）: {historical_error}
- 错误原因分析: {error_analysis}
- 期望条款/修改建议: {expected_clause}"""
            formatted.append(item)

        return "\n\n".join(formatted)


# ── 策略路由注册表 ─────────────────────────────────────────

from app.core.context import StrategyType

STRATEGY_MAP: dict[StrategyType, type[BasePromptStrategy]] = {
    StrategyType.TECH: TechPromptStrategy,
    StrategyType.BIZ: BizPromptStrategy,
}
