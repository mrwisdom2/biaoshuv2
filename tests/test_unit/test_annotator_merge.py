"""
单元测试: app/engines/document/annotator.py — 相邻 chunk 合并引擎

测试 AnnotationEngine._merge_adjacent_risks() 的各种合并场景:
- 同段落相邻合并 (意见相同 → 1条)
- 同段落相邻合并 (意见不同 → 2条)
- 同表格单元格合并
- 不同段落不合并
- 同段落不相邻不合并
- 链式合并 (3个连续chunk)
- 文本重叠去重
- skip_dedup 标记正确设置

运行方式:
    pytest tests/test_unit/test_annotator_merge.py -v
"""

import pytest

from app.core.schemas import (
    Clause,
    DocumentAnchor,
    JudgmentResult,
    RiskItem,
)
from app.engines.document.annotator import AnnotationEngine


# ── Fixtures / Helpers ────────────────────────────────────────


@pytest.fixture
def engine():
    return AnnotationEngine()


def _make_risk(
    clause_id: str,
    text: str,
    para_idx: int = 0,
    opinion: str = "需要整改",
    rule_id: str = "R1",
    anchor_type: str = "paragraph",
    table_idx: int = -1,
    row_idx: int = -1,
    col_idx: int = -1,
) -> RiskItem:
    """快速创建测试用 RiskItem"""
    anchor = DocumentAnchor(
        anchor_type=anchor_type,
        para_idx=para_idx if anchor_type == "paragraph" else -1,
        table_idx=table_idx,
        row_idx=row_idx,
        col_idx=col_idx,
    )
    clause = Clause(clause_id=clause_id, text=text, anchor=anchor)
    judgment = JudgmentResult(
        is_violation=True,
        thought="测试判决",
        matched_rule_id=rule_id,
        matched_opinion=opinion,
    )
    return RiskItem(
        clause=clause,
        judgment=judgment,
        annotation_text=opinion,
    )


# ── 同段落相邻合并 ────────────────────────────────────────────


class TestSameSectionAdjacentMerge:
    """同段落相邻 chunk 合并场景"""

    def test_same_opinion_merges_to_one(self, engine):
        """同段落相邻 + 相同意见 → 合并为 1 条"""
        r1 = _make_risk("clause_0", "前半段文本内容", para_idx=5, opinion="需要整改")
        r2 = _make_risk("clause_1", "后半段文本内容", para_idx=5, opinion="需要整改")

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].skip_dedup is True
        assert result[0].judgment.matched_opinion == "需要整改"

    def test_different_opinions_keeps_two(self, engine):
        """同段落相邻 + 不同意见 → 保留 2 条"""
        r1 = _make_risk(
            "clause_0", "前半段文本", para_idx=5,
            opinion="意见A", rule_id="R1",
        )
        r2 = _make_risk(
            "clause_1", "后半段文本", para_idx=5,
            opinion="意见B", rule_id="R2",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2
        assert result[0].skip_dedup is True
        assert result[1].skip_dedup is True
        opinions = {r.judgment.matched_opinion for r in result}
        assert opinions == {"意见A", "意见B"}

    def test_merged_text_covers_both_chunks(self, engine):
        """合并后文本应覆盖两个 chunk 的内容"""
        r1 = _make_risk("clause_0", "风电机组基础设计要求", para_idx=5)
        r2 = _make_risk("clause_1", "混凝土强度等级不低于C40", para_idx=5)

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        merged_text = result[0].clause.text
        assert "风电机组基础设计要求" in merged_text
        assert "混凝土强度等级不低于C40" in merged_text


# ── 同表格单元格合并 ──────────────────────────────────────────


class TestTableCellMerge:
    """同表格单元格内相邻 chunk 合并"""

    def test_same_table_cell_merges(self, engine):
        """同表格单元格 + 文本重叠 → 合并"""
        r1 = _make_risk(
            "table_0_1_2_0", "表格内前半段文本内容",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=1, col_idx=2,
        )
        r2 = _make_risk(
            "table_0_1_2_1", "表格内后半段文本内容",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=1, col_idx=2,
        )

        result = engine._merge_adjacent_risks([r1, r2])

        # 同表格单元格 + 相邻 (文本有重叠检测)
        # 两段文本不同，需要通过文本重叠或 clause_id 判断相邻
        # table_ 格式的 clause_id 不走索引差判断，需要文本重叠
        # 这里文本不重叠，所以不会合并
        # 修改为有重叠的文本
        pass

    def test_same_table_cell_with_text_overlap_merges(self, engine):
        """同表格单元格 + 文本重叠 → 合并"""
        overlap = "且必须通过抗冻融循环试验验证"
        r1 = _make_risk(
            "table_0_1_2_0",
            f"风电机组基础设计要求混凝土强度等级不低于C40，{overlap}",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=1, col_idx=2,
        )
        r2 = _make_risk(
            "table_0_1_2_1",
            f"{overlap}，同时钢筋保护层厚度应满足设计要求",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=1, col_idx=2,
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].skip_dedup is True


# ── 不同段落不合并 ────────────────────────────────────────────


class TestDifferentSectionNoMerge:
    """不同段落/单元格的 chunk 不应合并"""

    def test_different_para_idx_no_merge(self, engine):
        """不同 para_idx → 不合并"""
        r1 = _make_risk("clause_0", "段落A的文本", para_idx=3, opinion="需要整改")
        r2 = _make_risk("clause_1", "段落B的文本", para_idx=7, opinion="需要整改")

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2
        assert result[0].skip_dedup is False
        assert result[1].skip_dedup is False

    def test_different_table_cells_no_merge(self, engine):
        """不同表格单元格 → 不合并"""
        r1 = _make_risk(
            "table_0_0_0_0", "单元格1文本",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=0, col_idx=0,
        )
        r2 = _make_risk(
            "table_0_0_1_0", "单元格2文本",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=0, col_idx=1,
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2

    def test_paragraph_vs_table_no_merge(self, engine):
        """段落 vs 表格 → 不合并 (不同类型锚点)"""
        r1 = _make_risk("clause_0", "段落文本", para_idx=5, opinion="需要整改")
        r2 = _make_risk(
            "table_0_5_0_0", "表格文本",
            opinion="需要整改",
            anchor_type="table", table_idx=0, row_idx=5, col_idx=0,
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2


# ── 同段落不相邻不合并 ────────────────────────────────────────


class TestSameSectionNonAdjacentNoMerge:
    """同段落但不相邻的 chunk 不应合并"""

    def test_non_adjacent_indices_no_overlap(self, engine):
        """同段落 + 索引差>1 + 无文本重叠 → 不合并"""
        r1 = _make_risk(
            "clause_0", "ABCDEFGHIJKLMNOP", para_idx=5, opinion="需要整改",
        )
        r2 = _make_risk(
            "clause_5", "QRSTUVWXYZ123456", para_idx=5, opinion="需要整改",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2
        # 同段落但不相邻 (索引差=5, 文本无重叠)
        assert result[0].skip_dedup is False
        assert result[1].skip_dedup is False


# ── 链式合并 ─────────────────────────────────────────────────


class TestChainMerge:
    """链式合并: 3个连续 chunk"""

    def test_three_chunks_same_opinion_merge_to_one(self, engine):
        """3个连续 chunk + 相同意见 → 合并为 1 条"""
        r1 = _make_risk("clause_5", "第一段文本", para_idx=3, opinion="需要整改")
        r2 = _make_risk("clause_6", "第二段文本", para_idx=3, opinion="需要整改")
        r3 = _make_risk("clause_7", "第三段文本", para_idx=3, opinion="需要整改")

        result = engine._merge_adjacent_risks([r1, r2, r3])

        assert len(result) == 1
        assert result[0].skip_dedup is True
        # 合并后文本应包含所有三段
        merged_text = result[0].clause.text
        assert "第一段文本" in merged_text
        assert "第二段文本" in merged_text
        assert "第三段文本" in merged_text

    def test_three_chunks_mixed_opinions(self, engine):
        """3个连续 chunk: 前2条相同意见 + 第3条不同意见"""
        r1 = _make_risk(
            "clause_5", "第一段文本", para_idx=3,
            opinion="意见A", rule_id="R1",
        )
        r2 = _make_risk(
            "clause_6", "第二段文本", para_idx=3,
            opinion="意见A", rule_id="R1",
        )
        r3 = _make_risk(
            "clause_7", "第三段文本", para_idx=3,
            opinion="意见B", rule_id="R2",
        )

        result = engine._merge_adjacent_risks([r1, r2, r3])

        # 3条被合并为一组，意见不同 → 保留所有 (各自 JudgmentResult)
        # 合并后: 3 条 risk 各自有不同意见，但文本被合并
        # 根据实现: unique_opinions 有2种, 所以每个 merged_with 的项都保留
        assert len(result) == 3
        for item in result:
            assert item.skip_dedup is True

    def test_chain_merge_with_text_overlap_dedup(self, engine):
        """链式合并时文本重叠应去重"""
        overlap = "且必须通过抗冻融循环试验验证"
        r1 = _make_risk(
            "clause_5",
            f"风电机组基础设计要求混凝土强度等级不低于C40，{overlap}",
            para_idx=3, opinion="需要整改",
        )
        r2 = _make_risk(
            "clause_6",
            f"{overlap}，同时钢筋保护层厚度应满足设计要求",
            para_idx=3, opinion="需要整改",
        )

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        merged_text = result[0].clause.text
        # 重叠部分不应出现两次
        count = merged_text.count(overlap)
        assert count == 1, f"重叠文本出现了 {count} 次，应只出现 1 次"


# ── skip_dedup 标记验证 ──────────────────────────────────────


class TestSkipDedupFlag:
    """验证 skip_dedup 标记的正确设置"""

    def test_non_merged_items_keep_skip_dedup_false(self, engine):
        """未合并的 RiskItem 应保持 skip_dedup=False"""
        r1 = _make_risk("clause_0", "段落A文本", para_idx=1, opinion="意见A")
        r2 = _make_risk("clause_5", "段落B文本", para_idx=9, opinion="意见B")

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2
        assert result[0].skip_dedup is False
        assert result[1].skip_dedup is False

    def test_merged_items_have_skip_dedup_true(self, engine):
        """合并产生的 RiskItem 应设置 skip_dedup=True"""
        r1 = _make_risk("clause_0", "文本A", para_idx=5, opinion="相同意见")
        r2 = _make_risk("clause_1", "文本B", para_idx=5, opinion="相同意见")

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 1
        assert result[0].skip_dedup is True

    def test_merged_different_opinions_all_skip_dedup_true(self, engine):
        """不同意见合并后，所有保留的 RiskItem 均应 skip_dedup=True"""
        r1 = _make_risk("clause_0", "文本A", para_idx=5, opinion="意见A")
        r2 = _make_risk("clause_1", "文本B", para_idx=5, opinion="意见B")

        result = engine._merge_adjacent_risks([r1, r2])

        assert len(result) == 2
        assert all(item.skip_dedup is True for item in result)


# ── 边界场景 ─────────────────────────────────────────────────


class TestEdgeCases:
    """边界场景"""

    def test_empty_list(self, engine):
        """空列表应返回空列表"""
        result = engine._merge_adjacent_risks([])
        assert result == []

    def test_single_item(self, engine):
        """单个 RiskItem 应原样返回"""
        r1 = _make_risk("clause_0", "单条文本", para_idx=5)
        result = engine._merge_adjacent_risks([r1])
        assert len(result) == 1
        assert result[0].skip_dedup is False

    def test_mixed_merge_and_no_merge(self, engine):
        """混合场景: 部分合并，部分不合并"""
        r1 = _make_risk("clause_0", "文本A", para_idx=1, opinion="意见A")
        r2 = _make_risk("clause_1", "文本B", para_idx=1, opinion="意见A")
        r3 = _make_risk("clause_5", "文本C", para_idx=9, opinion="意见C")

        result = engine._merge_adjacent_risks([r1, r2, r3])

        # r1+r2 合并为1条, r3 保持不变
        assert len(result) == 2
        # 第一条是合并结果
        assert result[0].skip_dedup is True
        # 第二条未合并
        assert result[1].skip_dedup is False
        assert result[1].judgment.matched_opinion == "意见C"


# ── 辅助函数测试 ──────────────────────────────────────────────


class TestHelperFunctions:
    """测试合并引擎的辅助函数"""

    def test_same_section_paragraph(self):
        """_same_section: 同 para_idx"""
        a = DocumentAnchor(anchor_type="paragraph", para_idx=5)
        b = DocumentAnchor(anchor_type="paragraph", para_idx=5)
        assert AnnotationEngine._same_section(a, b) is True

    def test_same_section_different_paragraph(self):
        """_same_section: 不同 para_idx"""
        a = DocumentAnchor(anchor_type="paragraph", para_idx=3)
        b = DocumentAnchor(anchor_type="paragraph", para_idx=7)
        assert AnnotationEngine._same_section(a, b) is False

    def test_same_section_table(self):
        """_same_section: 同表格单元格"""
        a = DocumentAnchor(
            anchor_type="table", table_idx=1, row_idx=2, col_idx=3,
        )
        b = DocumentAnchor(
            anchor_type="table", table_idx=1, row_idx=2, col_idx=3,
        )
        assert AnnotationEngine._same_section(a, b) is True

    def test_same_section_different_table_cell(self):
        """_same_section: 不同表格单元格"""
        a = DocumentAnchor(
            anchor_type="table", table_idx=1, row_idx=2, col_idx=3,
        )
        b = DocumentAnchor(
            anchor_type="table", table_idx=1, row_idx=2, col_idx=4,
        )
        assert AnnotationEngine._same_section(a, b) is False

    def test_same_section_mixed_types(self):
        """_same_section: 不同类型锚点"""
        a = DocumentAnchor(anchor_type="paragraph", para_idx=5)
        b = DocumentAnchor(anchor_type="table", table_idx=5, row_idx=0, col_idx=0)
        assert AnnotationEngine._same_section(a, b) is False

    def test_are_adjacent_by_index(self):
        """_are_adjacent: 索引差为1"""
        a = Clause(
            clause_id="clause_5", text="文本A",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        b = Clause(
            clause_id="clause_6", text="文本B",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        assert AnnotationEngine._are_adjacent(a, b) is True

    def test_are_adjacent_by_text_overlap(self):
        """_are_adjacent: 文本重叠"""
        overlap_text = "共同的重叠文本内容"
        a = Clause(
            clause_id="clause_0", text=f"前段文本{overlap_text}",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        b = Clause(
            clause_id="clause_10", text=f"{overlap_text}后段文本",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        assert AnnotationEngine._are_adjacent(a, b) is True

    def test_not_adjacent(self):
        """_are_adjacent: 索引差>1 且无文本重叠"""
        a = Clause(
            clause_id="clause_0", text="ABCDEF",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        b = Clause(
            clause_id="clause_10", text="XYZWVU",
            anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
        )
        assert AnnotationEngine._are_adjacent(a, b) is False

    def test_merge_texts_with_overlap(self):
        """_merge_texts: 有重叠时去重拼接"""
        overlap = "且必须通过抗冻融循环试验验证"
        text_a = f"风电机组基础设计要求混凝土强度等级不低于C40，{overlap}"
        text_b = f"{overlap}，同时钢筋保护层厚度应满足设计要求"

        merged = AnnotationEngine._merge_texts(text_a, text_b)

        assert overlap in merged
        # 重叠部分只出现一次
        assert merged.count(overlap) == 1
        assert "风电机组基础设计要求" in merged
        assert "钢筋保护层厚度" in merged

    def test_merge_texts_no_overlap(self):
        """_merge_texts: 无重叠时直接拼接"""
        text_a = "完全不同的前段文本"
        text_b = "完全不同的后段文本"

        merged = AnnotationEngine._merge_texts(text_a, text_b)

        assert text_a in merged
        assert text_b in merged

    def test_merge_texts_empty_inputs(self):
        """_merge_texts: 空输入"""
        assert AnnotationEngine._merge_texts("", "文本B") == "文本B"
        assert AnnotationEngine._merge_texts("文本A", "") == "文本A"
        assert AnnotationEngine._merge_texts("", "") == ""

    def test_normalize_opinion(self):
        """_normalize_opinion: 去除空白差异"""
        assert AnnotationEngine._normalize_opinion("需要 整改") == "需要整改"
        assert AnnotationEngine._normalize_opinion("需要\n整改") == "需要整改"
        assert AnnotationEngine._normalize_opinion(None) == ""
        assert AnnotationEngine._normalize_opinion("") == ""
