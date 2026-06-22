"""
单元测试: app/engines/judgment/strategies.py

测试 Prompt 策略的构建和解析逻辑。
覆盖: TechPromptStrategy (V1 双轨制) 和 BizPromptStrategy (V2 自动化评审)。
"""

import pytest

from app.engines.judgment.strategies import (
    _extract_json,
    TechPromptStrategy,
    BizPromptStrategy,
    STRATEGY_MAP,
)
from app.core.context import StrategyType
from app.core.schemas import JudgmentResult


class TestExtractJson:
    """JSON 容错解析工具测试"""

    def test_pure_json(self):
        data = _extract_json('{"key": "value", "num": 42}')
        assert data == {"key": "value", "num": 42}

    def test_markdown_code_block(self):
        text = '```json\n{"is_violation": true}\n```'
        data = _extract_json(text)
        assert data is not None
        assert data["is_violation"] is True

    def test_markdown_without_lang(self):
        text = '```\n{"key": "val"}\n```'
        data = _extract_json(text)
        assert data is not None

    def test_json_with_surrounding_text(self):
        text = '以下是结果：{"result": "ok"} 以上是结果。'
        data = _extract_json(text)
        assert data is not None
        assert data["result"] == "ok"

    def test_nested_json(self):
        text = '{"outer": {"inner": "value"}, "list": [1,2,3]}'
        data = _extract_json(text)
        assert data is not None
        assert data["outer"]["inner"] == "value"

    def test_invalid_json(self):
        data = _extract_json("这不是JSON")
        assert data is None

    def test_empty_string(self):
        data = _extract_json("")
        assert data is None

    def test_none_input(self):
        data = _extract_json(None)
        assert data is None


class TestTechPromptStrategy:
    """V1 技术评审策略测试"""

    def setup_method(self):
        self.strategy = TechPromptStrategy()

    def test_system_prompt(self):
        assert "风电行业" in TechPromptStrategy.SYSTEM_PROMPT
        assert "严谨" in TechPromptStrategy.SYSTEM_PROMPT

    # ── 规则分类测试 ─────────────────────────────────────

    def test_classify_audit_rules(self):
        """standard_opinion 包含'核增'的规则应归入 audit_rules"""
        rules = [
            {"payload": {"standard_opinion": "注意核增：确认变压器数量"}},
            {"payload": {"standard_opinion": "必须提供检测报告"}},
        ]
        audit, error = self.strategy._classify_rules(rules)
        assert len(audit) == 1
        assert len(error) == 1

    def test_classify_with_attention_keyword(self):
        """standard_opinion 包含'注意'的规则也应归入 audit_rules"""
        rules = [
            {"payload": {"standard_opinion": "注意确认设备参数"}},
        ]
        audit, error = self.strategy._classify_rules(rules)
        assert len(audit) == 1

    def test_classify_empty_rectification_guidance(self):
        """rectification_guidance 为空时不影响分类 (V1 实际数据)"""
        rules = [
            {"payload": {"standard_opinion": "注意核增：户外防护", "rectification_guidance": ""}},
            {"payload": {"standard_opinion": "提供检测报告", "rectification_guidance": ""}},
        ]
        audit, error = self.strategy._classify_rules(rules)
        assert len(audit) == 1
        assert len(error) == 1

    # ── 关键词过滤已移除 (deprecated) ──────────────────────

    def test_build_prompt_bypasses_keyword_filter(self):
        """关键词过滤层已移除: 关键词不匹配的规则仍应传入 build_prompt"""
        from unittest.mock import patch

        rules = [
            {"payload": {
                "rule_id": "R1",
                "rule_content": "齿轮箱问题",
                "standard_opinion": "齿轮箱整改",
                "rectification_guidance": "",
                "keywords": "齿轮箱",
                "synonyms": "",
            }},
        ]
        with patch.object(
            TechPromptStrategy, '_filter_by_keywords'
        ) as mock_filter:
            self.strategy.build_prompt("变压器相关问题", rules)
            mock_filter.assert_not_called()

    # ── Prompt 构建测试 ──────────────────────────────────

    def test_build_error_match_prompt(self, sample_v1_rules):
        # 取非核增规则
        error_rules = [sample_v1_rules[0]]  # TECH-001 不含核增
        sp, up = self.strategy.build_prompt("变压器需要提供出厂检测报告", error_rules)
        assert "candidate_patterns" in up
        assert "TECH-001" in up

    def test_build_audit_prompt(self):
        """核增规则应走 audit_prompt (核增关键词在 standard_opinion 中)"""
        audit_rules = [
            {"payload": {
                "rule_id": "TECH-002",
                "rule_content": "现场发现设备不满足户外条件",
                "standard_opinion": "注意核增：确认户外防护箱体是否需要增加",
                "rectification_guidance": "",
                "keywords": "防护",
                "synonyms": "",
            }},
        ]
        # 子句文本必须包含关键词 "防护" 才能通过过滤器
        sp, up = self.strategy.build_prompt("变压器安装在户外，需要防护箱体", audit_rules)
        assert "核增" in up
        assert "锁定主体" in up

    def test_build_prompt_includes_rules_regardless_of_keywords(self):
        """关键词过滤已移除: 关键词不匹配的规则仍应生成非空 prompt"""
        rules = [
            {"payload": {
                "rule_id": "R1",
                "rule_content": "齿轮箱问题",
                "standard_opinion": "齿轮箱整改",
                "rectification_guidance": "",
                "keywords": "齿轮箱",
                "synonyms": "",
            }},
        ]
        sp, up = self.strategy.build_prompt("变压器相关问题", rules)
        # 关键词过滤已移除，规则通过 _classify_rules 分入 error_rules，生成非空 prompt
        assert up != ""
        assert "R1" in up

    # ── 响应解析测试 ─────────────────────────────────────

    def test_parse_deviation(self):
        resp = '{"thought": "原文未提供检测报告", "judgment": "偏离", "matched_rule_id": "TECH-001", "suggested_annotation": "请补充检测报告"}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is True
        assert result.matched_rule_id == "TECH-001"
        assert result.matched_opinion == "请补充检测报告"

    def test_parse_compliant(self):
        resp = '{"thought": "已提供完整报告", "judgment": "符合", "matched_rule_id": null, "suggested_annotation": null}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is False

    def test_parse_irrelevant(self):
        resp = '{"thought": "与规则无关", "judgment": "不相关", "matched_rule_id": null}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is False

    def test_parse_needs_annotation(self):
        """judgment='需批注' 也应映射为 is_violation=True"""
        resp = '{"thought": "需要标注", "judgment": "需批注", "matched_rule_id": "R1"}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is True

    def test_parse_empty_response(self):
        result = self.strategy.parse_response("")
        assert result.is_violation is False

    def test_parse_invalid_json(self):
        result = self.strategy.parse_response("这不是JSON")
        assert result.is_violation is False
        assert "JSON解析失败" in result.thought


class TestBizPromptStrategy:
    """V2 商务评审策略测试"""

    def setup_method(self):
        self.strategy = BizPromptStrategy()

    def test_system_prompt(self):
        assert "风电" in BizPromptStrategy.SYSTEM_PROMPT
        assert "语义穿透" in BizPromptStrategy.SYSTEM_PROMPT
        assert "克制发散" in BizPromptStrategy.SYSTEM_PROMPT

    # ── Prompt 构建测试 ──────────────────────────────────

    def test_build_prompt(self, sample_v2_rules):
        sp, up = self.strategy.build_prompt("质保期为5年", sample_v2_rules)
        assert "审查规则" in up
        assert "BIZ-001" in up
        assert "质保期" in up

    def test_build_prompt_bypasses_keyword_filter(self):
        """关键词过滤已移除: 关键词不匹配的规则仍应生成非空 prompt"""
        from unittest.mock import patch

        rules = [
            {"payload": {
                "rule_id": "BIZ-X",
                "rule_content": "违约金相关",
                "standard_opinion": "违约金意见",
                "expected_clause": "",
                "keywords": "违约金",
                "synonyms": "罚金",
                "category": "商务",
            }},
        ]
        with patch.object(
            BizPromptStrategy, '_filter_by_keywords'
        ) as mock_filter:
            sp, up = self.strategy.build_prompt("质保期为5年", rules)
            mock_filter.assert_not_called()
        # 关键词过滤已移除，所有候选规则直接传入，prompt 非空
        assert up != ""
        assert "BIZ-X" in up

    def test_build_prompt_synonym_match(self):
        """同义词匹配时应保留规则"""
        rules = [
            {"payload": {
                "rule_id": "BIZ-Y",
                "rule_content": "质保期超标",
                "standard_opinion": "质保期不应超过3年",
                "expected_clause": "质保期3年",
                "keywords": "质保期",
                "synonyms": "保修期,质量保证",
                "category": "商务",
            }},
        ]
        sp, up = self.strategy.build_prompt("保修期为5年", rules)
        assert up != ""
        assert "BIZ-Y" in up

    # ── 响应解析测试 ─────────────────────────────────────

    def test_parse_violation(self):
        resp = '{"analysis": "原文规定质保期5年，超出标准", "is_violation": true, "violation_summary": "质保期超标"}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is True
        assert result.thought == "原文规定质保期5年，超出标准"

    def test_parse_compliant(self):
        resp = '{"analysis": "质保期在标准范围内", "is_violation": false, "violation_summary": null}'
        result = self.strategy.parse_response(resp)
        assert result.is_violation is False
        assert "标准范围" in result.thought

    def test_parse_empty_response(self):
        result = self.strategy.parse_response("")
        assert result.is_violation is False

    def test_parse_invalid_json(self):
        result = self.strategy.parse_response("无法解析的内容")
        assert result.is_violation is False


class TestStrategyMap:
    """策略路由注册表测试"""

    def test_tech_registered(self):
        assert StrategyType.TECH in STRATEGY_MAP
        assert STRATEGY_MAP[StrategyType.TECH] == TechPromptStrategy

    def test_biz_registered(self):
        assert StrategyType.BIZ in STRATEGY_MAP
        assert STRATEGY_MAP[StrategyType.BIZ] == BizPromptStrategy

    def test_all_strategy_types_mapped(self):
        for st in StrategyType:
            assert st in STRATEGY_MAP, f"StrategyType.{st.name} 未注册"
