"""
Word Comment 批注引擎 (Annotation Engine)

系统的"画笔"。接收判决引擎输出的风险项与物理坐标，
通过 Word Comment（批注框）将审查意见写入文档侧边栏，
同时标黄原文条款。

核心机制:
1. python-docx 标黄原文 (原生 API)
2. lxml 二次编辑 .docx ZIP，插入 Word Comment XML
3. 基于 DocumentAnchor 精确定位目标段落
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
import zipfile
from datetime import datetime
from io import BytesIO
from typing import Any

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Pt, RGBColor
from docx.text.paragraph import Paragraph
from lxml import etree

from difflib import SequenceMatcher

from app.core.exceptions import AnnotationError
from app.core.logger import logger
from app.core.schemas import Clause, RiskItem, DocumentAnchor
from app.engines.document.comment_builder import CommentBuilder, W, R


def _safe_rmtree(path: str, retries: int = 3, delay: float = 0.1) -> None:
    """
    跨平台安全删除临时目录。

    Windows 上文件句柄释放有延迟，可能引发 PermissionError，
    因此采用重试机制：最多重试 3 次，每次间隔 100ms。
    """
    for attempt in range(retries):
        try:
            shutil.rmtree(path, ignore_errors=False)
            return
        except PermissionError:
            if attempt < retries - 1:
                time.sleep(delay)
            else:
                # 最终兜底：忽略错误强制继续
                shutil.rmtree(path, ignore_errors=True)


class AnnotationEngine:
    """
    Word Comment 批注引擎

    核心方法:
        apply_annotations(doc_obj, risks, output_path)
    """

    def apply_annotations(
        self,
        doc_obj: Any,
        risks: list[RiskItem],
        output_path: str,
    ) -> dict[str, int]:
        """
        将风险项以 Word Comment 形式写入文档

        Args:
            doc_obj: DocumentEngine 缓存的 Document 实例
            risks: 风险项列表 (带 Anchor 和 annotation_text)
            output_path: 输出文件路径

        Returns:
            统计字典: {"merged": int, "discarded": int}

        Raises:
            AnnotationError: 批注整体失败
        """
        stats = {"merged": 0, "discarded": 0}

        if not risks:
            # 没有风险项，直接保存原文档
            doc_obj.save(output_path)
            logger.info("无风险项，保存原文档: %s", output_path)
            return stats

        # ── 0. 相邻 chunk 合并预处理 ────────────────────────
        risks_before = len(risks)
        risks = self._merge_adjacent_risks(risks)
        stats["merged"] = risks_before - len(risks)

        # ── 1. 去重 (skip_dedup 标记的跳过) ─────────────────
        seen: set[str] = set()
        unique_risks: list[RiskItem] = []

        for risk in risks:
            if risk.skip_dedup:
                unique_risks.append(risk)
                continue
            fingerprint = self._make_fingerprint(risk)
            if fingerprint in seen:
                logger.debug("跳过重复批注: %s", fingerprint)
                stats["discarded"] += 1
                continue
            seen.add(fingerprint)
            unique_risks.append(risk)

        # ── 2. python-docx 标黄 + 收集批注数据 ──────────────
        builder = CommentBuilder(author="标书评审系统")
        comment_data: list[dict] = []

        success_count = 0
        for risk in unique_risks:
            try:
                # 标黄原文
                self._highlight_risk(doc_obj, risk)

                # 分配 comment id 并收集数据
                comment_id = builder.next_id()
                builder.add_comment(comment_id, risk.annotation_text or "")
                comment_data.append({
                    'anchor': risk.clause.anchor,
                    'comment_id': comment_id,
                })
                success_count += 1

            except (IndexError, AttributeError, KeyError) as e:
                logger.warning(
                    "单条标黄失败 (已跳过): clause=%s, error=%s",
                    risk.clause.clause_id, e,
                )
                continue
            except Exception as e:
                logger.warning(
                    "单条标黄异常 (已跳过): clause=%s, error=%s",
                    risk.clause.clause_id, e,
                )
                continue

        # ── 3. 保存临时文件 ─────────────────────────────────
        temp_dir = tempfile.mkdtemp()
        try:
            temp_path = os.path.join(temp_dir, "temp.docx")
            doc_obj.save(temp_path)

            # ── 4. lxml 注入 Word Comment ───────────────────
            self._inject_comments(temp_path, output_path, builder, comment_data)

            logger.info(
                "批注完成: %s, 成功=%d/%d",
                output_path, success_count, len(risks),
            )

        except Exception as e:
            raise AnnotationError(
                f"Comment 注入失败: {output_path}",
                detail=str(e),
            ) from e
        finally:
            _safe_rmtree(temp_dir)

        return stats

    def _highlight_risk(self, doc: Document, risk: RiskItem) -> None:
        """标黄原文条款"""
        anchor = risk.clause.anchor

        if anchor.anchor_type == "paragraph":
            para_idx = anchor.para_idx
            target_para = doc.paragraphs[para_idx]
            self._highlight_paragraph(target_para)

        elif anchor.anchor_type == "table":
            table = doc.tables[anchor.table_idx]
            row = table.rows[anchor.row_idx]
            if anchor.col_idx >= len(row.cells):
                logger.debug(
                    "col_idx 越界 (已跳过): table=%d, row=%d, col=%d, cells=%d",
                    anchor.table_idx, anchor.row_idx, anchor.col_idx, len(row.cells),
                )
                return
            cell = row.cells[anchor.col_idx]
            if anchor.cell_para_idx < len(cell.paragraphs):
                target_para = cell.paragraphs[anchor.cell_para_idx]
                self._highlight_paragraph(target_para)

    @staticmethod
    def _highlight_paragraph(para: Paragraph) -> None:
        """对段落中所有 Run 设置黄色高亮"""
        for run in para.runs:
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW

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

    # ── 相邻 chunk 合并引擎 ────────────────────────────────────

    @staticmethod
    def _same_section(anchor_a: DocumentAnchor, anchor_b: DocumentAnchor) -> bool:
        """判断两个锚点是否属于同一小节 (段落或表格单元格)"""
        if anchor_a.anchor_type != anchor_b.anchor_type:
            return False
        if anchor_a.anchor_type == "paragraph":
            return anchor_a.para_idx == anchor_b.para_idx
        else:
            return (
                anchor_a.table_idx == anchor_b.table_idx
                and anchor_a.row_idx == anchor_b.row_idx
                and anchor_a.col_idx == anchor_b.col_idx
            )

    @staticmethod
    def _are_adjacent(clause_a: Clause, clause_b: Clause) -> bool:
        """
        判断两个条款是否相邻 (索引差为1 或 文本有重叠)

        clause_id 格式: clause_{index} 或 table_{t}_{r}_{c}_{p}
        """
        # 尝试从 clause_id 提取索引
        try:
            if clause_a.clause_id.startswith("clause_") and clause_b.clause_id.startswith("clause_"):
                idx_a = int(clause_a.clause_id.split("_")[1])
                idx_b = int(clause_b.clause_id.split("_")[1])
                if abs(idx_a - idx_b) == 1:
                    return True
        except (ValueError, IndexError):
            pass

        # 回退: 文本重叠检测
        if not clause_a.text or not clause_b.text:
            return False
        ratio = SequenceMatcher(None, clause_a.text, clause_b.text).ratio()
        return ratio > 0.0

    @staticmethod
    def _merge_texts(text_a: str, text_b: str) -> str:
        """
        合并两段文本，去除滑动窗口重叠部分。

        使用 SequenceMatcher 找到最长公共子串，去重后拼接。
        无重叠时直接拼接。
        """
        if not text_a:
            return text_b
        if not text_b:
            return text_a

        sm = SequenceMatcher(None, text_a, text_b)
        match = sm.find_longest_match(0, len(text_a), 0, len(text_b))

        if match.size < 10:
            # 重叠太少 (< 10字符)，直接拼接
            return text_a + text_b

        # text_a 的后缀与 text_b 的前缀有重叠
        # 重叠区: text_a[a:a+size] == text_b[b:b+size]
        if match.a + match.size >= len(text_a) - 5 and match.b <= 5:
            # text_a 的尾部与 text_b 的头部重叠
            return text_a + text_b[match.size:]

        # 通用: 去重叠部分拼接
        return text_a + text_b[match.b + match.size:]

    @staticmethod
    def _normalize_opinion(opinion: str | None) -> str:
        """归一化 opinion 用于比较 (去空白)"""
        if not opinion:
            return ""
        return opinion.replace(" ", "").replace("\n", "").replace("\r", "")

    def _merge_adjacent_risks(self, risks: list[RiskItem]) -> list[RiskItem]:
        """
        相邻 chunk 合并预处理。

        遍历所有 RiskItem，对同小节内相邻的 chunk:
        - 意见相同 → 合并文本，保留一个 RiskItem，标记 skip_dedup=True
        - 意见不同 → 合并文本，保留两个 RiskItem (各自 JudgmentResult)，
                      两者均标记 skip_dedup=True
        """
        if len(risks) < 2:
            return risks

        result: list[RiskItem] = []
        consumed: set[int] = set()

        for i in range(len(risks)):
            if i in consumed:
                continue

            current = risks[i]
            # 向后查找可合并的相邻项
            merged_text = current.clause.text
            merged_with: list[int] = [i]

            for j in range(i + 1, len(risks)):
                if j in consumed:
                    continue
                candidate = risks[j]

                if not self._same_section(current.clause.anchor, candidate.clause.anchor):
                    break  # 不同小节，停止扫描

                if not self._are_adjacent(current.clause, candidate.clause):
                    continue  # 同小节但不相邻，跳过继续找

                # 找到可合并的相邻项
                merged_text = self._merge_texts(merged_text, candidate.clause.text)
                merged_with.append(j)

            if len(merged_with) == 1:
                # 没有合并，原样保留
                result.append(current)
                continue

            # 有合并发生，收集各 opinion
            opinions: list[str] = []
            for idx in merged_with:
                op = self._normalize_opinion(risks[idx].judgment.matched_opinion)
                opinions.append(op)

            unique_opinions = set(opinions)

            if len(unique_opinions) == 1:
                # 意见相同 → 保留一个
                merged_item = risks[merged_with[0]].model_copy(
                    update={"skip_dedup": True},
                    deep=True,
                )
                merged_item.clause = merged_item.clause.model_copy(
                    update={"text": merged_text},
                )
                result.append(merged_item)
                logger.debug(
                    "合并相邻chunk (相同意见): %d 条 → 1 条, text_len=%d",
                    len(merged_with), len(merged_text),
                )
            else:
                # 意见不同 → 每个保留各自的 JudgmentResult
                for idx in merged_with:
                    merged_item = risks[idx].model_copy(
                        update={"skip_dedup": True},
                        deep=True,
                    )
                    merged_item.clause = merged_item.clause.model_copy(
                        update={"text": merged_text},
                    )
                    result.append(merged_item)
                logger.debug(
                    "合并相邻chunk (不同意见): %d 条 → %d 条, text_len=%d",
                    len(merged_with), len(merged_with), len(merged_text),
                )

            for idx in merged_with:
                consumed.add(idx)

        return result

    @staticmethod
    def _build_table_index_map(body: etree._Element) -> dict[int, etree._Element]:
        """
        构建 {table_idx: lxml_tbl_element} 映射字典。

        使用与 python-docx `doc.tables` 相同的 XPath (.//w:tbl) 递归查找
        所有 <w:tbl> 元素，确保索引体系一致。
        """
        tbls = body.findall(f'.//{{{W}}}tbl')
        return {idx: tbl for idx, tbl in enumerate(tbls)}

    @staticmethod
    def _resolve_cell_by_col(row: etree._Element, col_idx: int) -> etree._Element | None:
        """
        根据逻辑列号定位物理 <w:tc> 元素，感知 gridSpan 合并单元格。

        遍历行内 <w:tc>，累加 gridSpan 值，当逻辑 col_idx 落在某个
        物理单元格的 gridSpan 范围内时返回该单元格。
        """
        logical_col = 0
        for tc in row.findall(f'{{{W}}}tc'):
            tc_pr = tc.find(f'{{{W}}}tcPr')
            span = 1
            if tc_pr is not None:
                gs = tc_pr.find(f'{{{W}}}gridSpan')
                if gs is not None:
                    val = gs.get(f'{{{W}}}val')
                    if val is not None:
                        try:
                            span = int(val)
                        except ValueError:
                            span = 1
            if col_idx < logical_col + span:
                return tc
            logical_col += span
        return None

    def _inject_comments(
        self,
        temp_path: str,
        output_path: str,
        builder: CommentBuilder,
        comment_data: list[dict],
    ) -> None:
        """
        用 zipfile + lxml 打开临时 .docx，注入 Word Comment
        """
        # 读取 ZIP 内容到内存
        with zipfile.ZipFile(temp_path, 'r') as zf:
            zip_contents = {name: zf.read(name) for name in zf.namelist()}

        # 解析 document.xml
        doc_xml = etree.fromstring(zip_contents['word/document.xml'])

        # 预构建表格索引映射 (与 python-docx doc.tables 对齐)
        body = doc_xml.find(f'{{{W}}}body')
        table_map = self._build_table_index_map(body) if body is not None else {}

        # 注入 Comment 三元素
        for data in comment_data:
            anchor = data['anchor']
            comment_id = data['comment_id']

            target_p = self._find_paragraph(doc_xml, anchor, table_map)
            if target_p is None:
                logger.warning(
                    "未找到目标段落: anchor=%s, comment_id=%d",
                    anchor, comment_id,
                )
                continue

            # 创建 Comment 元素
            range_start, range_end, ref_run = builder.create_comment_elements(comment_id)

            # 插入: range_start 在段首, range_end + ref_run 在段尾
            target_p.insert(0, range_start)
            target_p.append(range_end)
            target_p.append(ref_run)

        # 更新 document.xml
        zip_contents['word/document.xml'] = etree.tostring(
            doc_xml, xml_declaration=True, encoding='UTF-8', standalone=True
        )

        # 生成 comments.xml 和 people.xml
        zip_contents['word/comments.xml'] = builder.build_comments_xml().encode('utf-8')
        zip_contents['word/people.xml'] = builder.build_people_xml().encode('utf-8')

        # 更新 [Content_Types].xml
        self._update_content_types(zip_contents)

        # 更新 word/_rels/document.xml.rels
        self._update_relationships(zip_contents)

        # 写入最终文件
        with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name, content in zip_contents.items():
                zf.writestr(name, content)

    def _find_paragraph(
        self,
        doc_xml: etree._Element,
        anchor: DocumentAnchor,
        table_map: dict[int, etree._Element] | None = None,
    ) -> etree._Element | None:
        """
        根据 DocumentAnchor 精确定位目标 <w:p> 元素

        Args:
            doc_xml: document.xml 的根元素
            anchor: 文档锚点
            table_map: 预构建的 {table_idx: lxml_tbl} 映射 (由 _build_table_index_map 生成)
        """
        body = doc_xml.find(f'{{{W}}}body')
        if body is None:
            return None

        if anchor.anchor_type == "paragraph":
            # 遍历 body 直接子节点中的 <w:p>（跳过 <w:tbl>）
            para_idx = 0
            for child in body:
                if child.tag == f'{{{W}}}p':
                    if para_idx == anchor.para_idx:
                        return child
                    para_idx += 1
            return None

        elif anchor.anchor_type == "table":
            # 通过预构建映射查找表格 (与 python-docx doc.tables 索引对齐)
            if table_map is None:
                body_elem = doc_xml.find(f'{{{W}}}body')
                table_map = self._build_table_index_map(body_elem) if body_elem is not None else {}

            tbl = table_map.get(anchor.table_idx)
            if tbl is None:
                return None

            rows = tbl.findall(f'{{{W}}}tr')
            if anchor.row_idx >= len(rows):
                return None

            row = rows[anchor.row_idx]
            cell = self._resolve_cell_by_col(row, anchor.col_idx)
            if cell is None:
                return None

            paras = cell.findall(f'{{{W}}}p')
            if anchor.cell_para_idx < len(paras):
                return paras[anchor.cell_para_idx]

            return None

        return None

    def _update_content_types(self, zip_contents: dict) -> None:
        """更新 [Content_Types].xml，注册 comments.xml 和 people.xml"""
        ct_xml = etree.fromstring(zip_contents['[Content_Types].xml'])

        # 检查是否已存在，避免重复添加
        existing_parts = {
            override.get('PartName')
            for override in ct_xml.findall('{*}Override')
        }

        # 注册 comments.xml
        if '/word/comments.xml' not in existing_parts:
            comments_override = etree.SubElement(
                ct_xml,
                'Override',
                PartName='/word/comments.xml',
                ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml'
            )

        # 注册 people.xml
        if '/word/people.xml' not in existing_parts:
            people_override = etree.SubElement(
                ct_xml,
                'Override',
                PartName='/word/people.xml',
                ContentType='application/vnd.openxmlformats-officedocument.wordprocessingml.people+xml'
            )

        zip_contents['[Content_Types].xml'] = etree.tostring(
            ct_xml, xml_declaration=True, encoding='UTF-8', standalone=True
        )

    def _update_relationships(self, zip_contents: dict) -> None:
        """更新 word/_rels/document.xml.rels，添加 comments 和 people 关系"""
        rels_xml = etree.fromstring(zip_contents['word/_rels/document.xml.rels'])

        # 获取现有 Relationship ID，避免重复
        existing_ids = {
            rel.get('Id')
            for rel in rels_xml.findall('{*}Relationship')
        }

        # 获取最大 rId 编号
        max_id = 0
        for rid in existing_ids:
            if rid.startswith('rId'):
                try:
                    num = int(rid[3:])
                    max_id = max(max_id, num)
                except ValueError:
                    pass

        # 检查是否已存在 comments 关系
        has_comments = any(
            'comments' in (rel.get('Target', '').lower())
            for rel in rels_xml.findall('{*}Relationship')
        )

        if not has_comments:
            max_id += 1
            comments_rel = etree.SubElement(
                rels_xml,
                'Relationship',
                Id=f'rId{max_id}',
                Type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments',
                Target='comments.xml'
            )

        # 检查是否已存在 people 关系
        has_people = any(
            'people' in (rel.get('Target', '').lower())
            for rel in rels_xml.findall('{*}Relationship')
        )

        if not has_people:
            max_id += 1
            people_rel = etree.SubElement(
                rels_xml,
                'Relationship',
                Id=f'rId{max_id}',
                Type='http://schemas.microsoft.com/office/2011/relationships/people',
                Target='people.xml'
            )

        zip_contents['word/_rels/document.xml.rels'] = etree.tostring(
            rels_xml, xml_declaration=True, encoding='UTF-8', standalone=True
        )
