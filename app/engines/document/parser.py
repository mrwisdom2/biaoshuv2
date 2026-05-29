"""
文档解析引擎 (Document Parser)

系统的"眼睛"。以只读模式扫描 Word 文档，提取条款文本，
并为每个条款绑定全局唯一的"三维物理坐标 (DocumentAnchor)"。

核心原则:
- 彻底抛弃文本级模糊匹配，一切定位基于物理指针
- 递归解析嵌套表格 (最大深度 MAX_TABLE_DEPTH)
- 安全跳过无法读取的合并单元格
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Optional

from docx import Document
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from app.core.constants import DocumentConfig
from app.core.exceptions import DocumentParseError
from app.core.logger import logger
from app.core.schemas import Clause, DocumentAnchor


# 零宽度字符正则
_ZERO_WIDTH_CHARS = re.compile(
    r'[​‌‍‎‏‪-‮⁠-⁤﻿]'
)


class DocumentEngine:
    """
    文档解析引擎

    核心方法:
        extract_clauses(file_path) → (doc_obj, List[Clause])
    """

    def extract_clauses(
        self,
        file_path: str,
    ) -> tuple[Any, list[Clause]]:
        """
        解析 Word 文档，提取所有条款及其物理锚点

        Args:
            file_path: Word 文档路径 (.docx)

        Returns:
            (doc_obj, clauses) 元组:
            - doc_obj: 缓存的 Document 实例 (供批注引擎复用)
            - clauses: Clause 列表，每个带有 DocumentAnchor

        Raises:
            DocumentParseError: 文档解析失败
        """
        try:
            doc = Document(file_path)
        except Exception as e:
            raise DocumentParseError(
                f"文档加载失败: {file_path}",
                detail=str(e),
            ) from e

        clauses: list[Clause] = []
        clause_counter = 0

        # ── 1. 遍历常规段落 ──────────────────────────────────
        for para_idx, para in enumerate(doc.paragraphs):
            text = self._clean_text(para.text)
            if not text:
                continue

            # 如果文本超过 MAX_CHUNK_LENGTH，执行滑动窗口分块
            chunks = self._split_text(text)

            for chunk_idx, chunk_text in enumerate(chunks):
                anchor = DocumentAnchor(
                    anchor_type="paragraph",
                    para_idx=para_idx,
                )
                clause = Clause(
                    clause_id=f"para_{para_idx}_{chunk_idx}",
                    text=chunk_text,
                    anchor=anchor,
                )
                clauses.append(clause)
                clause_counter += 1

        # ── 2. 遍历表格 ─────────────────────────────────────
        for table_idx, table in enumerate(doc.tables):
            table_clauses = self._extract_table_clauses(
                table, table_idx, depth=0
            )
            clauses.extend(table_clauses)
            clause_counter += len(table_clauses)

        logger.info(
            "文档解析完成: %s, 总条款数=%d",
            file_path,
            clause_counter,
        )
        return doc, clauses

    def _extract_table_clauses(
        self,
        table: Table,
        table_idx: int,
        depth: int = 0,
    ) -> list[Clause]:
        """
        递归提取表格中的条款

        Args:
            table: docx Table 对象
            table_idx: 表格外层索引
            depth: 当前嵌套深度
        """
        clauses: list[Clause] = []

        if depth > DocumentConfig.MAX_TABLE_DEPTH:
            logger.warning(
                "嵌套表格深度超限: table_idx=%d, depth=%d",
                table_idx,
                depth,
            )
            return clauses

        for row_idx, row in enumerate(table.rows):
            for col_idx, cell in enumerate(row.cells):
                try:
                    # 处理嵌套表格
                    nested_tables = cell.tables
                    if nested_tables and depth < DocumentConfig.MAX_TABLE_DEPTH:
                        for nested_table in nested_tables:
                            nested_clauses = self._extract_table_clauses(
                                nested_table, table_idx, depth + 1
                            )
                            clauses.extend(nested_clauses)

                    # 处理单元格内段落
                    for cell_para_idx, para in enumerate(cell.paragraphs):
                        text = self._clean_text(para.text)
                        if not text:
                            continue

                        chunks = self._split_text(text)
                        for chunk_idx, chunk_text in enumerate(chunks):
                            anchor = DocumentAnchor(
                                anchor_type="table",
                                table_idx=table_idx,
                                row_idx=row_idx,
                                col_idx=col_idx,
                                cell_para_idx=cell_para_idx,
                            )
                            clause = Clause(
                                clause_id=(
                                    f"table_{table_idx}_{row_idx}_"
                                    f"{col_idx}_{cell_para_idx}_{chunk_idx}"
                                ),
                                text=chunk_text,
                                anchor=anchor,
                            )
                            clauses.append(clause)

                except (IndexError, AttributeError) as e:
                    # 安全跳过无法读取的合并单元格
                    logger.debug(
                        "跳过异常单元格: table=%d, row=%d, col=%d, error=%s",
                        table_idx, row_idx, col_idx, e,
                    )
                    continue

        return clauses

    @staticmethod
    def _clean_text(text: str) -> str:
        """清理文本: 去除零宽字符、多余空白"""
        if not text:
            return ""
        text = _ZERO_WIDTH_CHARS.sub("", text)
        text = text.strip()
        return text

    @staticmethod
    def _split_text(text: str) -> list[str]:
        """
        滑动窗口分块

        当文本超过 MAX_CHUNK_LENGTH 时，按窗口切分并保留重叠。
        """
        max_len = DocumentConfig.MAX_CHUNK_LENGTH
        overlap = DocumentConfig.OVERLAP_LENGTH

        if len(text) <= max_len:
            return [text]

        chunks = []
        start = 0
        while start < len(text):
            end = start + max_len
            chunk = text[start:end]
            chunks.append(chunk)

            # 下一个窗口起点 = 当前终点 - 重叠长度
            start = end - overlap
            if start >= len(text):
                break

        return chunks
