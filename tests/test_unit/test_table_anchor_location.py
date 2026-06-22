"""
单元测试: 表格锚点定位逻辑 (table anchor location)

覆盖场景:
- 普通表格定位 (无合并、无嵌套, baseline)
- SDT 包裹表格 (table_idx 对齐)
- gridSpan 合并单元格 (逻辑列 → 物理单元格映射)
- 多层表格 (40+ 个, 大索引值)
- col_idx 越界 (gridSpan 累加范围外返回 None)

运行方式:
    pytest tests/test_unit/test_table_anchor_location.py -v
"""

import pytest
from lxml import etree

from app.core.schemas import DocumentAnchor
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.comment_builder import W


# ── Helpers ────────────────────────────────────────────────────

def _ns(tag: str) -> str:
    """快捷构造带命名空间的标签"""
    return f"{{{W}}}{tag}"


def _make_table(rows: int, cols: int, cell_texts: list[list[str]] | None = None) -> etree._Element:
    """
    构造一个简单的 <w:tbl> 元素。

    Args:
        rows: 行数
        cols: 列数
        cell_texts: 单元格文本 (可选, 默认 "r{r}c{c}")
    """
    tbl = etree.Element(_ns("tbl"))
    for r in range(rows):
        tr = etree.SubElement(tbl, _ns("tr"))
        for c in range(cols):
            tc = etree.SubElement(tr, _ns("tc"))
            p = etree.SubElement(tc, _ns("p"))
            text = cell_texts[r][c] if cell_texts else f"r{r}c{c}"
            run = etree.SubElement(p, _ns("r"))
            t = etree.SubElement(run, _ns("t"))
            t.text = text
    return tbl


def _make_table_with_gridspan(
    rows: int,
    col_specs: list[list[tuple[int, str]]],
) -> etree._Element:
    """
    构造带 gridSpan 的 <w:tbl>。

    col_specs: 每行的单元格规格列表, 每项为 (gridSpan, text)。
    例如: [[(1, "a"), (3, "b"), (1, "c")]] 表示一行有 3 个物理单元格,
          第 2 个跨 3 列。
    """
    tbl = etree.Element(_ns("tbl"))
    for r in range(rows):
        tr = etree.SubElement(tbl, _ns("tr"))
        for span, text in col_specs[r]:
            tc = etree.SubElement(tr, _ns("tc"))
            tc_pr = etree.SubElement(tc, _ns("tcPr"))
            gs = etree.SubElement(tc_pr, _ns("gridSpan"))
            gs.set(_ns("val"), str(span))
            p = etree.SubElement(tc, _ns("p"))
            run = etree.SubElement(p, _ns("r"))
            t = etree.SubElement(run, _ns("t"))
            t.text = text
    return tbl


def _wrap_body(*children: etree._Element) -> etree._Element:
    """将子元素包裹在 <w:body> 中, 再包一层 <w:document>"""
    doc = etree.Element(_ns("document"))
    body = etree.SubElement(doc, _ns("body"))
    for child in children:
        body.append(child)
    return doc


def _wrap_in_sdt(tbl: etree._Element) -> etree._Element:
    """将 <w:tbl> 包裹在 <w:sdt><w:sdtContent> 中"""
    sdt = etree.Element(_ns("sdt"))
    content = etree.SubElement(sdt, _ns("sdtContent"))
    content.append(tbl)
    return sdt


# ── Fixtures ───────────────────────────────────────────────────


@pytest.fixture
def engine():
    return AnnotationEngine()


# ── 3.1 普通表格定位 (baseline) ───────────────────────────────


class TestPlainTable:
    """普通表格: 无合并、无嵌套"""

    def test_find_table_cell(self, engine):
        """定位 2x3 表格的 [1][2] 单元格"""
        tbl = _make_table(rows=2, cols=3)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=1,
            col_idx=2,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)

        assert result is not None
        # 验证找到的是正确的段落
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem is not None
        assert t_elem.text == "r1c2"

    def test_find_first_cell(self, engine):
        """定位 [0][0] 单元格"""
        tbl = _make_table(rows=3, cols=3)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)

        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "r0c0"

    def test_table_idx_not_found(self, engine):
        """table_idx 超出范围返回 None"""
        tbl = _make_table(rows=2, cols=2)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=5,  # 只有 1 个表格
            row_idx=0,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is None

    def test_row_idx_out_of_range(self, engine):
        """row_idx 超出范围返回 None"""
        tbl = _make_table(rows=2, cols=2)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=10,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is None


# ── 3.2 SDT 包裹表格 ─────────────────────────────────────────


class TestSDTWrappedTable:
    """被 <w:sdt> 包裹的表格应被正确索引"""

    def test_sdt_table_indexed(self, engine):
        """SDT 包裹的表格应出现在 table_map 中"""
        tbl = _make_table(rows=2, cols=2)
        sdt = _wrap_in_sdt(tbl)
        doc_xml = _wrap_body(sdt)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        assert 0 in table_map

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is not None

    def test_mixed_sdt_and_plain_tables(self, engine):
        """混合 SDT 和普通表格, 索引应按文档顺序对齐"""
        tbl_plain = _make_table(rows=1, cols=1, cell_texts=[["plain0"]])
        tbl_sdt = _make_table(rows=1, cols=1, cell_texts=[["sdt1"]])
        tbl_plain2 = _make_table(rows=1, cols=1, cell_texts=[["plain2"]])

        sdt = _wrap_in_sdt(tbl_sdt)
        doc_xml = _wrap_body(tbl_plain, sdt, tbl_plain2)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        assert len(table_map) == 3

        # 验证每个索引指向正确的表格
        for idx, expected_text in [(0, "plain0"), (1, "sdt1"), (2, "plain2")]:
            anchor = DocumentAnchor(
                anchor_type="table",
                table_idx=idx,
                row_idx=0,
                col_idx=0,
                cell_para_idx=0,
            )
            result = engine._find_paragraph(doc_xml, anchor, table_map)
            assert result is not None
            t_elem = result.find(f".//{_ns('t')}")
            assert t_elem.text == expected_text


# ── 3.3 gridSpan 合并单元格 ──────────────────────────────────


class TestGridSpan:
    """gridSpan 合并单元格定位"""

    def test_gridspan_resolve_cell(self, engine):
        """gridSpan=3 的行, 逻辑 col_idx=2 应映射到第 2 个物理 tc"""
        # 行结构: [span=1 "a"] [span=3 "b"] [span=1 "c"]
        # 逻辑列:  col0=a, col1=b, col2=b, col3=b, col4=c
        tbl = _make_table_with_gridspan(
            rows=1,
            col_specs=[[(1, "a"), (3, "b"), (1, "c")]],
        )
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        # col_idx=2 应该落在 gridSpan=3 的 "b" 单元格
        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=2,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "b"

    def test_gridspan_first_cell(self, engine):
        """col_idx=0 应该映射到第 1 个物理 tc (span=1)"""
        tbl = _make_table_with_gridspan(
            rows=1,
            col_specs=[[(1, "a"), (3, "b"), (1, "c")]],
        )
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "a"

    def test_gridspan_last_cell(self, engine):
        """col_idx=4 应该映射到最后一个物理 tc (span=1, text=c)"""
        tbl = _make_table_with_gridspan(
            rows=1,
            col_specs=[[(1, "a"), (3, "b"), (1, "c")]],
        )
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=4,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "c"

    def test_resolve_cell_by_col_directly(self, engine):
        """直接测试 _resolve_cell_by_col 辅助方法"""
        tbl = _make_table_with_gridspan(
            rows=1,
            col_specs=[[(1, "a"), (3, "b"), (1, "c")]],
        )
        tr = tbl.find(_ns("tr"))

        # col_idx 0 → 第 1 个 tc (a)
        cell = engine._resolve_cell_by_col(tr, 0)
        assert cell is not None
        assert cell.find(f".//{_ns('t')}").text == "a"

        # col_idx 1,2,3 → 第 2 个 tc (b, gridSpan=3)
        for col in [1, 2, 3]:
            cell = engine._resolve_cell_by_col(tr, col)
            assert cell is not None
            assert cell.find(f".//{_ns('t')}").text == "b"

        # col_idx 4 → 第 3 个 tc (c)
        cell = engine._resolve_cell_by_col(tr, 4)
        assert cell is not None
        assert cell.find(f".//{_ns('t')}").text == "c"

    def test_no_gridspan_fallback(self, engine):
        """无 gridSpan 属性的行, 应按物理顺序直接匹配"""
        tbl = _make_table(rows=1, cols=3)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        for col in range(3):
            anchor = DocumentAnchor(
                anchor_type="table",
                table_idx=0,
                row_idx=0,
                col_idx=col,
                cell_para_idx=0,
            )
            result = engine._find_paragraph(doc_xml, anchor, table_map)
            assert result is not None


# ── 3.4 多层表格 (40+) ───────────────────────────────────────


class TestManyTables:
    """大量表格的大索引值场景"""

    def test_40_tables(self, engine):
        """40 个表格, 定位最后一个 (table_idx=39)"""
        tables = []
        for i in range(40):
            tbl = _make_table(
                rows=1, cols=1,
                cell_texts=[[f"table_{i}"]],
            )
            tables.append(tbl)

        doc_xml = _wrap_body(*tables)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        assert len(table_map) == 40

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=39,
            row_idx=0,
            col_idx=0,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "table_39"

    def test_40_tables_with_sdt_mixed(self, engine):
        """40 个表格, 部分被 SDT 包裹, 验证索引对齐"""
        elements = []
        for i in range(40):
            tbl = _make_table(
                rows=1, cols=1,
                cell_texts=[[f"table_{i}"]],
            )
            if i % 5 == 0:
                elements.append(_wrap_in_sdt(tbl))
            else:
                elements.append(tbl)

        doc_xml = _wrap_body(*elements)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        assert len(table_map) == 40

        # 验证所有表格可定位
        for i in range(40):
            anchor = DocumentAnchor(
                anchor_type="table",
                table_idx=i,
                row_idx=0,
                col_idx=0,
                cell_para_idx=0,
            )
            result = engine._find_paragraph(doc_xml, anchor, table_map)
            assert result is not None
            t_elem = result.find(f".//{_ns('t')}")
            assert t_elem.text == f"table_{i}"


# ── 3.5 col_idx 越界 ─────────────────────────────────────────


class TestColIdxOutOfBounds:
    """col_idx 超出 gridSpan 累加范围"""

    def test_col_idx_beyond_gridspan_sum(self, engine):
        """col_idx=5 超出总 gridSpan=5 (1+3+1), 应返回 None"""
        tbl = _make_table_with_gridspan(
            rows=1,
            col_specs=[[(1, "a"), (3, "b"), (1, "c")]],
        )
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=5,  # 总 span=5, 索引 0-4 有效
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is None

    def test_col_idx_way_beyond(self, engine):
        """col_idx=100 远超实际列数, 应返回 None"""
        tbl = _make_table(rows=1, cols=3)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        table_map = engine._build_table_index_map(body)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=0,
            col_idx=100,
            cell_para_idx=0,
        )
        result = engine._find_paragraph(doc_xml, anchor, table_map)
        assert result is None

    def test_resolve_cell_by_col_returns_none(self, engine):
        """_resolve_cell_by_col 直接返回 None"""
        tbl = _make_table(rows=1, cols=2)
        tr = tbl.find(_ns("tr"))

        result = engine._resolve_cell_by_col(tr, 10)
        assert result is None


# ── 段落定位回归测试 ─────────────────────────────────────────


class TestParagraphRegression:
    """确保段落定位不受表格修改影响"""

    def test_paragraph_still_works(self, engine):
        """段落定位仍然正常"""
        p1 = etree.Element(_ns("p"))
        r1 = etree.SubElement(p1, _ns("r"))
        t1 = etree.SubElement(r1, _ns("t"))
        t1.text = "para_0"

        p2 = etree.Element(_ns("p"))
        r2 = etree.SubElement(p2, _ns("r"))
        t2 = etree.SubElement(r2, _ns("t"))
        t2.text = "para_1"

        doc_xml = _wrap_body(p1, p2)

        anchor = DocumentAnchor(
            anchor_type="paragraph",
            para_idx=1,
        )
        result = engine._find_paragraph(doc_xml, anchor)
        assert result is not None
        t_elem = result.find(f".//{_ns('t')}")
        assert t_elem.text == "para_1"

    def test_paragraph_idx_out_of_range(self, engine):
        """段落 para_idx 越界返回 None"""
        p = etree.Element(_ns("p"))
        doc_xml = _wrap_body(p)

        anchor = DocumentAnchor(
            anchor_type="paragraph",
            para_idx=5,
        )
        result = engine._find_paragraph(doc_xml, anchor)
        assert result is None


# ── build_table_index_map 单元测试 ────────────────────────────


class TestBuildTableIndexMap:
    """测试 _build_table_index_map 方法"""

    def test_empty_body(self, engine):
        """空 body 返回空字典"""
        doc_xml = _wrap_body()
        body = doc_xml.find(_ns("body"))
        result = engine._build_table_index_map(body)
        assert result == {}

    def test_single_table(self, engine):
        """单个表格"""
        tbl = _make_table(rows=1, cols=1)
        doc_xml = _wrap_body(tbl)
        body = doc_xml.find(_ns("body"))
        result = engine._build_table_index_map(body)
        assert len(result) == 1
        assert 0 in result

    def test_sdt_table_counted(self, engine):
        """SDT 包裹的表格被计数"""
        tbl = _make_table(rows=1, cols=1)
        sdt = _wrap_in_sdt(tbl)
        doc_xml = _wrap_body(sdt)
        body = doc_xml.find(_ns("body"))
        result = engine._build_table_index_map(body)
        assert len(result) == 1
        assert 0 in result
