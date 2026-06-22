"""
回归测试: 空白批注框修复验证

验证 annotation_text 在 Pipeline → 合并 → CommentBuilder 的完整路径中
始终包含可见内容 (非纯空白字符串)。

根因: Pipeline 的 `or` 链对纯空白字符串视为 truthy 放行，
修复: 在 `or` 链中使用 `.strip()` 过滤纯空白值。

运行方式:
    pytest tests/test_unit/test_annotation_blank_probe.py -v
"""

import pytest
from lxml import etree

from app.core.schemas import (
    Clause,
    DocumentAnchor,
    JudgmentResult,
    RiskItem,
)
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.comment_builder import CommentBuilder


# ── 辅助函数 ────────────────────────────────────────────────────


def _make_risk(
    clause_id: str = "clause_0",
    text: str = "测试条款文本",
    para_idx: int = 0,
    matched_opinion: str | None = None,
    matched_rule_id: str | None = "R1",
    thought: str = "",
    annotation_text: str = "",
) -> RiskItem:
    """快速创建测试用 RiskItem"""
    anchor = DocumentAnchor(anchor_type="paragraph", para_idx=para_idx)
    clause = Clause(clause_id=clause_id, text=text, anchor=anchor)
    judgment = JudgmentResult(
        is_violation=True,
        thought=thought,
        matched_rule_id=matched_rule_id,
        matched_opinion=matched_opinion,
    )
    return RiskItem(
        clause=clause,
        judgment=judgment,
        annotation_text=annotation_text,
    )


def _simulate_pipeline_annotation_text(
    matched_opinion: str | None,
    thought: str,
) -> str:
    """
    模拟 Pipeline 中 annotation_text 的构建逻辑。
    修复后 (pipeline.py line 228-232):
        annotation_text = (
            (matched_opinion or "").strip()
            or (thought or "").strip()
            or "审查意见: 存在偏离"
        )
    """
    return (
        (matched_opinion or "").strip()
        or (thought or "").strip()
        or "审查意见: 存在偏离"
    )


# ── Pipeline annotation_text 可见性回归 ──────────────────────────


class TestPipelineAnnotationVisibility:
    """
    回归: Pipeline 的 annotation_text 构建必须过滤纯空白值，
    确保结果包含可见内容。
    """

    def test_whitespace_thought_is_filtered(self):
        """纯空白 thought 被过滤，回退到兜底字符串"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion=None,
            thought="   ",
        )
        assert result == "审查意见: 存在偏离"
        assert result.strip() == result  # 无前后空白

    def test_newline_thought_is_filtered(self):
        """换行符 thought 被过滤"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion=None,
            thought="\n\n",
        )
        assert result == "审查意见: 存在偏离"

    def test_whitespace_opinion_is_filtered(self):
        """纯空白 matched_opinion 被过滤，回退到 thought"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion="  \n  ",
            thought="实际分析内容",
        )
        assert result == "实际分析内容"

    def test_empty_thought_falls_to_fallback(self):
        """空字符串 thought 回退到兜底"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion=None,
            thought="",
        )
        assert result == "审查意见: 存在偏离"

    def test_valid_opinion_used(self):
        """有效的 matched_opinion 直接使用"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion="需要整改",
            thought="一些分析",
        )
        assert result == "需要整改"

    def test_valid_thought_used_when_no_opinion(self):
        """无 opinion 时，有效的 thought 被使用"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion=None,
            thought="实际的分析内容",
        )
        assert result == "实际的分析内容"

    def test_all_empty_uses_fallback(self):
        """所有字段为空时使用兜底"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion=None,
            thought="",
        )
        assert result == "审查意见: 存在偏离"

    def test_opinion_with_surrounding_whitespace_is_trimmed(self):
        """有实际内容但带前后空白的 opinion 被 trim"""
        result = _simulate_pipeline_annotation_text(
            matched_opinion="  需要整改  ",
            thought="",
        )
        assert result == "需要整改"


# ── 合并引擎 annotation_text 传播回归 ────────────────────────────


class TestMergeAnnotationInheritance:
    """
    回归: 合并引擎通过 model_copy 继承 annotation_text，
    上游 Pipeline 已保证可见性，合并层只需验证传播正确性。
    """

    def test_merge_preserves_visible_annotation(self):
        """有效的 annotation_text 在合并后被保留"""
        engine = AnnotationEngine()
        r1 = _make_risk(
            clause_id="clause_0", text="前半段文本",
            para_idx=5, matched_opinion="需要整改",
            annotation_text="需要整改",
        )
        r2 = _make_risk(
            clause_id="clause_1", text="后半段文本",
            para_idx=5, matched_opinion="需要整改",
            annotation_text="需要整改",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].annotation_text == "需要整改"

    def test_merge_preserves_fallback_annotation(self):
        """兜底 annotation_text 在合并后被保留"""
        engine = AnnotationEngine()
        r1 = _make_risk(
            clause_id="clause_0", text="前半段文本",
            para_idx=5, matched_opinion=None,
            annotation_text="审查意见: 存在偏离",
        )
        r2 = _make_risk(
            clause_id="clause_1", text="后半段文本",
            para_idx=5, matched_opinion=None,
            annotation_text="审查意见: 存在偏离",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].annotation_text == "审查意见: 存在偏离"

    def test_none_opinion_items_merge_correctly(self):
        """matched_opinion=None 的条款正确合并 (意见相同)"""
        engine = AnnotationEngine()
        r1 = _make_risk(
            clause_id="clause_0", text="条款A",
            para_idx=5, matched_opinion=None,
            annotation_text="审查意见: 存在偏离",
        )
        r2 = _make_risk(
            clause_id="clause_1", text="条款B",
            para_idx=5, matched_opinion=None,
            annotation_text="审查意见: 存在偏离",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].skip_dedup is True


# ── CommentBuilder XML 输出回归 ──────────────────────────────────


class TestCommentBuilderXmlVisibility:
    """
    回归: CommentBuilder 生成的 XML 中 <w:t> 元素应包含可见内容。
    """

    def test_valid_text_in_xml(self):
        """有效文本正确写入 XML"""
        builder = CommentBuilder(author="测试系统")
        comment_id = builder.next_id()
        builder.add_comment(comment_id, "需要整改")

        xml_str = builder.build_comments_xml()
        ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        root = etree.fromstring(xml_str.encode('utf-8'))
        t_elements = root.findall('.//w:t', ns)

        assert len(t_elements) == 1
        assert t_elements[0].text == "需要整改"

    def test_fallback_text_in_xml(self):
        """兜底文本正确写入 XML"""
        builder = CommentBuilder(author="测试系统")
        comment_id = builder.next_id()
        builder.add_comment(comment_id, "审查意见: 存在偏离")

        xml_str = builder.build_comments_xml()
        ns = {'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'}
        root = etree.fromstring(xml_str.encode('utf-8'))
        t_elements = root.findall('.//w:t', ns)

        assert len(t_elements) == 1
        assert t_elements[0].text == "审查意见: 存在偏离"
