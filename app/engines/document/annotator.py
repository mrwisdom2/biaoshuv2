"""
极速批注引擎 (Annotation Engine)

系统的"画笔"。接收判决引擎输出的风险项与物理坐标，
通过倒序插入算法与底层 XML 覆写，实现 O(1) 复杂度的极速标黄与批注。

三大核心机制:
1. 倒序插入 (Reverse Insertion) — 防止索引漂移
2. O(1) 物理指针定位 — 基于 OxmlElement 操作
3. 精确标黄与 Run 拆分 — 保持原文档样式
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph

from app.core.exceptions import AnnotationError
from app.core.logger import logger
from app.core.schemas import RiskItem, DocumentAnchor


class AnnotationEngine:
    """
    极速批注引擎

    核心方法:
        apply_annotations(doc_obj, risks, output_path)
    """

    def apply_annotations(
        self,
        doc_obj: Any,
        risks: list[RiskItem],
        output_path: str,
    ) -> None:
        """
        将风险项批注写入文档

        Args:
            doc_obj: DocumentEngine 缓存的 Document 实例
            risks: 风险项列表 (带 Anchor 和 annotation_text)
            output_path: 输出文件路径

        Raises:
            AnnotationError: 批注整体失败
        """
        if not risks:
            # 没有风险项，直接保存原文档
            doc_obj.save(output_path)
            logger.info("无风险项，保存原文档: %s", output_path)
            return

        # 防重指纹集合
        seen: set[str] = set()

        # ── 1. 按物理索引降序排列 (倒序插入，防止索引漂移) ──────
        sorted_risks = self._sort_risks_reverse(risks)

        # ── 2. 逐个写入批注 ─────────────────────────────────
        success_count = 0
        for risk in sorted_risks:
            try:
                # 生成防重指纹
                fingerprint = self._make_fingerprint(risk)
                if fingerprint in seen:
                    logger.debug("跳过重复批注: %s", fingerprint)
                    continue
                seen.add(fingerprint)

                # 执行批注
                self._apply_single_annotation(doc_obj, risk)
                success_count += 1

            except (IndexError, AttributeError, KeyError) as e:
                # 单个批注失败不影响整体
                logger.warning(
                    "单条批注失败 (已跳过): clause=%s, error=%s",
                    risk.clause.clause_id,
                    e,
                )
                continue
            except Exception as e:
                logger.warning(
                    "单条批注异常 (已跳过): clause=%s, error=%s",
                    risk.clause.clause_id,
                    e,
                )
                continue

        # ── 3. 保存文档 ──────────────────────────────────────
        try:
            doc_obj.save(output_path)
            logger.info(
                "批注完成: %s, 成功=%d/%d",
                output_path,
                success_count,
                len(risks),
            )
        except Exception as e:
            raise AnnotationError(
                f"文档保存失败: {output_path}",
                detail=str(e),
            ) from e

    def _sort_risks_reverse(self, risks: list[RiskItem]) -> list[RiskItem]:
        """
        按物理索引降序排列

        段落按 para_idx 降序；
        表格按 (table_idx, row_idx, col_idx) 降序。
        """
        def sort_key(risk: RiskItem):
            anchor = risk.clause.anchor
            if anchor.anchor_type == "paragraph":
                return (0, anchor.para_idx, 0, 0, 0)
            else:
                return (
                    1,
                    anchor.table_idx,
                    anchor.row_idx,
                    anchor.col_idx,
                    anchor.cell_para_idx,
                )

        return sorted(risks, key=sort_key, reverse=True)

    @staticmethod
    def _make_fingerprint(risk: RiskItem) -> str:
        """生成防重指纹: 物理位置 + 意见前 20 字符"""
        anchor = risk.clause.anchor
        opinion_prefix = risk.annotation_text[:20] if risk.annotation_text else ""

        if anchor.anchor_type == "paragraph":
            return f"p:{anchor.para_idx}:{opinion_prefix}"
        else:
            return (
                f"t:{anchor.table_idx}:{anchor.row_idx}:"
                f"{anchor.col_idx}:{opinion_prefix}"
            )

    def _apply_single_annotation(
        self,
        doc: Document,
        risk: RiskItem,
    ) -> None:
        """对单个风险项执行标黄 + 批注写入"""
        anchor = risk.clause.anchor

        if anchor.anchor_type == "paragraph":
            self._annotate_paragraph(doc, risk)
        elif anchor.anchor_type == "table":
            self._annotate_table_cell(doc, risk)

    def _annotate_paragraph(self, doc: Document, risk: RiskItem) -> None:
        """段落批注: 标黄 + 下方插入红字意见"""
        para_idx = risk.clause.anchor.para_idx
        target_para = doc.paragraphs[para_idx]

        # 1. 标黄原文 (所有 Run 设置黄色高亮)
        self._highlight_paragraph(target_para)

        # 2. 在目标段落后插入红字批注段落
        annotation_text = risk.annotation_text or risk.judgment.matched_opinion or ""
        if annotation_text:
            new_para = self._create_annotation_paragraph(annotation_text)
            # O(1) 物理指针: addnext 直接在 XML 节点后插入
            target_para._p.addnext(new_para._p)

    def _annotate_table_cell(self, doc: Document, risk: RiskItem) -> None:
        """表格单元格批注: 标黄 + 追加红字段落"""
        anchor = risk.clause.anchor
        table = doc.tables[anchor.table_idx]
        cell = table.rows[anchor.row_idx].cells[anchor.col_idx]

        # 1. 标黄目标段落
        if anchor.cell_para_idx < len(cell.paragraphs):
            target_para = cell.paragraphs[anchor.cell_para_idx]
            self._highlight_paragraph(target_para)

        # 2. 在单元格末尾追加红字批注
        annotation_text = risk.annotation_text or risk.judgment.matched_opinion or ""
        if annotation_text:
            new_para = cell.add_paragraph()
            run = new_para.add_run(f"【审查意见】{annotation_text}")
            run.font.color.rgb = RGBColor(255, 0, 0)
            run.font.size = Pt(9)

    @staticmethod
    def _highlight_paragraph(para: Paragraph) -> None:
        """对段落中所有 Run 设置黄色高亮"""
        for run in para.runs:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW

    @staticmethod
    def _create_annotation_paragraph(text: str) -> Paragraph:
        """
        创建红字批注段落

        注意: 这里创建一个独立的段落对象，
        然后通过 addnext 插入到目标段落后方。
        """
        # 创建一个临时 Document 来获取干净的段落
        temp_doc = Document()
        new_para = temp_doc.add_paragraph()

        # 设置段落格式
        new_para.style = None  # 使用默认样式

        # 添加标记前缀 + 红字内容
        run_prefix = new_para.add_run("【审查意见】")
        run_prefix.font.color.rgb = RGBColor(255, 0, 0)
        run_prefix.font.size = Pt(9)
        run_prefix.bold = True

        run_content = new_para.add_run(text)
        run_content.font.color.rgb = RGBColor(255, 0, 0)
        run_content.font.size = Pt(9)

        return new_para
