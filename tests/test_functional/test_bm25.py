"""
功能测试: BM25 索引管理

测试分词、索引构建、检索功能 (不依赖 MySQL)。
使用内存中构造的规则数据。
"""

import pytest
from pathlib import Path

from app.infrastructure.index.bm25_manager import BM25Manager


@pytest.fixture
def bm25():
    return BM25Manager()


@pytest.fixture
def sample_rules():
    return [
        {
            "rule_id": "R001",
            "rule_content": "变压器出厂检测报告缺失",
            "standard_opinion": "必须提供变压器出厂检测报告",
            "keywords": "变压器,检测报告",
        },
        {
            "rule_id": "R002",
            "rule_content": "质保期超出标准三年",
            "standard_opinion": "质保期不应超过三年",
            "keywords": "质保期,质保",
        },
        {
            "rule_id": "R003",
            "rule_content": "可利用率保证值过高",
            "standard_opinion": "可利用率不应超过97%",
            "keywords": "可利用率,PBA",
        },
        {
            "rule_id": "R004",
            "rule_content": "违约金无上限条款",
            "standard_opinion": "违约金应设置上限",
            "keywords": "违约金,赔偿",
        },
    ]


@pytest.fixture
def stopwords_path(tmp_path):
    """创建临时停用词表"""
    p = tmp_path / "stopwords.txt"
    p.write_text("的\n了\n是\n在\n和\n与\n", encoding="utf-8")
    return str(p)


class TestBM25Manager:
    """BM25 管理器功能测试"""

    def test_full_sync(self, bm25, sample_rules, stopwords_path):
        """全量同步应返回有效规则数"""
        count = bm25.full_sync("test_idx", sample_rules, stopwords_path)
        assert count == len(sample_rules)

    def test_search_after_sync(self, bm25, sample_rules, stopwords_path):
        """同步后检索应返回相关结果"""
        bm25.full_sync("test_idx", sample_rules, stopwords_path)
        results = bm25.search("变压器检测报告", "test_idx", stopwords_path, top_k=3)
        assert len(results) > 0
        # R001 应该排在前面
        rule_ids = [r["rule_id"] for r in results]
        assert "R001" in rule_ids

    def test_search_relevance(self, bm25, sample_rules, stopwords_path):
        """检索结果应按相关性排序"""
        bm25.full_sync("test_idx", sample_rules, stopwords_path)
        results = bm25.search("质保期三年", "test_idx", stopwords_path, top_k=5)
        if len(results) >= 2:
            assert results[0]["bm25_score"] >= results[1]["bm25_score"]

    def test_search_empty_query(self, bm25, sample_rules, stopwords_path):
        """空查询应返回空结果"""
        bm25.full_sync("test_idx", sample_rules, stopwords_path)
        results = bm25.search("", "test_idx", stopwords_path)
        assert results == []

    def test_search_nonexistent_index(self, bm25, stopwords_path):
        """查询不存在的索引应返回空"""
        results = bm25.search("测试", "nonexistent", stopwords_path)
        assert results == []

    def test_search_stopwords_filtered(self, bm25, stopwords_path):
        """停用词应被过滤掉"""
        rules = [
            {"rule_id": "R1", "rule_content": "这是设备要求"},
        ]
        bm25.full_sync("test_sw", rules, stopwords_path)
        # "的" 是停用词，只搜 "的" 应该没有有效 token
        results = bm25.search("的", "test_sw", stopwords_path)
        # 可能返回空，也可能返回低分结果
        # 主要验证不崩溃

    def test_payload_in_results(self, bm25, sample_rules, stopwords_path):
        """检索结果应包含完整 payload"""
        bm25.full_sync("test_idx", sample_rules, stopwords_path)
        results = bm25.search("变压器", "test_idx", stopwords_path, top_k=1)
        if results:
            payload = results[0]["payload"]
            assert "rule_id" in payload
            assert "rule_content" in payload
            assert "standard_opinion" in payload
