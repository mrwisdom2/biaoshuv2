"""
单元测试: app/core/schemas.py

测试所有 Pydantic 数据模型的创建、序列化、默认值。
"""

import pytest

from app.core.schemas import (
    DocumentAnchor,
    Clause,
    JudgmentResult,
    RiskItem,
    PipelineStats,
)


class TestDocumentAnchor:
    """DocumentAnchor 物理坐标锚点测试"""

    def test_paragraph_anchor(self):
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=5)
        assert anchor.anchor_type == "paragraph"
        assert anchor.para_idx == 5
        assert anchor.table_idx == -1  # 默认值

    def test_table_anchor(self):
        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=2,
            row_idx=3,
            col_idx=1,
            cell_para_idx=0,
        )
        assert anchor.anchor_type == "table"
        assert anchor.table_idx == 2
        assert anchor.row_idx == 3

    def test_default_values(self):
        anchor = DocumentAnchor(anchor_type="paragraph")
        assert anchor.para_idx == -1
        assert anchor.table_idx == -1
        assert anchor.cell_para_idx == 0


class TestClause:
    """Clause 基础处理单元测试"""

    def test_create_clause(self):
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=0)
        clause = Clause(clause_id="para_0_0", text="测试文本", anchor=anchor)
        assert clause.clause_id == "para_0_0"
        assert clause.text == "测试文本"
        assert clause.anchor.para_idx == 0

    def test_clause_with_table_anchor(self):
        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=1,
            row_idx=2,
            col_idx=3,
        )
        clause = Clause(
            clause_id="table_1_2_3_0",
            text="表格内容",
            anchor=anchor,
        )
        assert clause.anchor.anchor_type == "table"
        assert clause.anchor.table_idx == 1


class TestJudgmentResult:
    """JudgmentResult 判决结果测试"""

    def test_violation_result(self):
        result = JudgmentResult(
            is_violation=True,
            thought="原文规定了5年质保期",
            matched_rule_id="BIZ-001",
            matched_opinion="质保期不应超过3年",
        )
        assert result.is_violation is True
        assert result.matched_rule_id == "BIZ-001"

    def test_compliant_result(self):
        result = JudgmentResult(is_violation=False, thought="未触犯")
        assert result.is_violation is False
        assert result.matched_rule_id is None

    def test_default_values(self):
        result = JudgmentResult()
        assert result.is_violation is False
        assert result.thought == ""
        assert result.matched_rule_id is None


class TestRiskItem:
    """RiskItem 风险项测试"""

    def test_create_risk_item(self):
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=10)
        clause = Clause(clause_id="para_10_0", text="质保期5年", anchor=anchor)
        judgment = JudgmentResult(
            is_violation=True,
            thought="超出质保期标准",
            matched_rule_id="BIZ-001",
        )
        risk = RiskItem(
            clause=clause,
            judgment=judgment,
            annotation_text="质保期不应超过3年",
        )
        assert risk.clause.clause_id == "para_10_0"
        assert risk.judgment.is_violation is True
        assert risk.annotation_text == "质保期不应超过3年"

    def test_skip_dedup_default_false(self):
        """RiskItem.skip_dedup 默认为 False"""
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=0)
        clause = Clause(clause_id="clause_0", text="文本", anchor=anchor)
        risk = RiskItem(clause=clause, judgment=JudgmentResult())
        assert risk.skip_dedup is False

    def test_skip_dedup_set_true(self):
        """合并产生的 RiskItem 可设置 skip_dedup=True"""
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=0)
        clause = Clause(clause_id="clause_0", text="文本", anchor=anchor)
        risk = RiskItem(
            clause=clause, judgment=JudgmentResult(), skip_dedup=True,
        )
        assert risk.skip_dedup is True


class TestPipelineStats:
    """PipelineStats 管线统计测试"""

    def test_default_stats(self):
        stats = PipelineStats()
        assert stats.total_clauses == 0
        assert stats.llm_deviate == 0

    def test_partial_stats(self):
        stats = PipelineStats(total_clauses=100, recall_hit=80, llm_deviate=15)
        assert stats.total_clauses == 100
        assert stats.recall_hit == 80
        assert stats.llm_deviate == 15
        assert stats.gated_skip == 0  # 未设置的字段保持默认

    def test_serialization(self):
        stats = PipelineStats(total_clauses=50, llm_judged=30, llm_deviate=5)
        data = stats.model_dump()
        assert isinstance(data, dict)
        assert data["total_clauses"] == 50
        assert data["llm_judged"] == 30
        assert "llm_deviate" in data

    # ── 去重统计字段拆分测试 ─────────────────────────────────

    def test_dedup_merged_default(self):
        """dedup_merged 默认为 0"""
        stats = PipelineStats()
        assert stats.dedup_merged == 0

    def test_dedup_discarded_default(self):
        """dedup_discarded 默认为 0"""
        stats = PipelineStats()
        assert stats.dedup_discarded == 0

    def test_dedup_removed_computed_field(self):
        """dedup_removed 是 computed_field，值 = dedup_merged + dedup_discarded"""
        stats = PipelineStats(dedup_merged=3, dedup_discarded=2)
        assert stats.dedup_removed == 5

    def test_dedup_removed_zero_when_both_zero(self):
        """两者均为 0 时 dedup_removed 也为 0"""
        stats = PipelineStats()
        assert stats.dedup_removed == 0

    def test_dedup_fields_in_model_dump(self):
        """model_dump 应包含 dedup_merged、dedup_discarded 和 dedup_removed"""
        stats = PipelineStats(dedup_merged=3, dedup_discarded=2)
        data = stats.model_dump()
        assert "dedup_merged" in data
        assert data["dedup_merged"] == 3
        assert "dedup_discarded" in data
        assert data["dedup_discarded"] == 2
        assert "dedup_removed" in data
        assert data["dedup_removed"] == 5
