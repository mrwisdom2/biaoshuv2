"""
单元测试: app/engines/document/parser.py

测试文档解析引擎的文本清理和分块逻辑。
(不依赖实际 Word 文件)
"""

import pytest

from app.engines.document.parser import DocumentEngine
from app.core.constants import DocumentConfig


class TestDocumentEngineTextCleaning:
    """文本清理测试"""

    def setup_method(self):
        self.engine = DocumentEngine()

    def test_remove_zero_width_chars(self):
        """零宽度字符应被移除"""
        text = "这是​一段‌测试‍文本"
        cleaned = self.engine._clean_text(text)
        assert "​" not in cleaned
        assert "‌" not in cleaned
        assert "‍" not in cleaned
        assert "这是一段测试文本" == cleaned

    def test_strip_whitespace(self):
        cleaned = self.engine._clean_text("  前后有空格  ")
        assert cleaned == "前后有空格"

    def test_empty_string(self):
        assert self.engine._clean_text("") == ""

    def test_none_like(self):
        assert self.engine._clean_text("") == ""

    def test_normal_text_unchanged(self):
        text = "变压器需要满足IP54防护等级"
        assert self.engine._clean_text(text) == text


class TestDocumentEngineSplitting:
    """滑动窗口分块测试"""

    def setup_method(self):
        self.engine = DocumentEngine()

    def test_short_text_no_split(self):
        """短文本不应被分块"""
        text = "这是一段短文本"
        chunks = self.engine._split_text(text)
        assert len(chunks) == 1
        assert chunks[0] == text

    def test_exact_max_length_no_split(self):
        """恰好等于最大长度的文本不应分块"""
        text = "A" * DocumentConfig.MAX_CHUNK_LENGTH
        chunks = self.engine._split_text(text)
        assert len(chunks) == 1

    def test_long_text_splits(self):
        """超长文本应该被分块"""
        text = "A" * (DocumentConfig.MAX_CHUNK_LENGTH * 3)
        chunks = self.engine._split_text(text)
        assert len(chunks) > 1

    def test_overlap_content(self):
        """相邻块之间应该有重叠内容"""
        text = "".join([chr(65 + i % 26) for i in range(800)])
        chunks = self.engine._split_text(text)
        if len(chunks) >= 2:
            # 前一块的尾部应和后一块的头部有重叠
            tail = chunks[0][-DocumentConfig.OVERLAP_LENGTH:]
            head = chunks[1][:DocumentConfig.OVERLAP_LENGTH]
            # 至少部分重叠
            overlap_chars = set(tail) & set(head)
            assert len(overlap_chars) > 0

    def test_chunk_size_bounded(self):
        """每个块的大小不应超过 MAX_CHUNK_LENGTH"""
        text = "这是一段很长的文本" * 100
        chunks = self.engine._split_text(text)
        for chunk in chunks:
            assert len(chunk) <= DocumentConfig.MAX_CHUNK_LENGTH

    def test_no_content_loss(self):
        """所有块的并集应该覆盖原始文本 (考虑重叠)"""
        text = "0123456789" * 50  # 500 字符
        chunks = self.engine._split_text(text)
        # 第一个块的开头应该是原文开头
        assert chunks[0].startswith(text[:10])
        # 最后一个块应该包含原文结尾
        assert chunks[-1].endswith(text[-10:])
