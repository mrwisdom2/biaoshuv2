"""
HybridRetriever 单元测试

覆盖: 双通道成功、向量失败降级、BM25 失败降级、双通道失败返回空
"""

import pytest
from unittest.mock import MagicMock, patch


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_context():
    ctx = MagicMock()
    ctx.qdrant_collection = "test_collection"
    ctx.bm25_index_key = "technical"
    ctx.stopwords_path = None
    return ctx


@pytest.fixture
def mock_stores():
    """返回 mock 的 vector_store 和 bm25_manager"""
    vector_store = MagicMock()
    bm25_manager = MagicMock()
    return vector_store, bm25_manager


@pytest.fixture
def retriever(mock_stores):
    """创建 HybridRetriever 实例"""
    vector_store, bm25_manager = mock_stores
    from app.engines.retrieval.retriever import HybridRetriever
    return HybridRetriever(vector_store, bm25_manager), vector_store, bm25_manager


# ── 双通道成功 ──────────────────────────────────────────────


class TestHybridRetrieverBothChannels:
    def test_both_channels_fuse(self, retriever, mock_context):
        ret, vector_store, bm25_manager = retriever

        vector_store.search.return_value = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {"rule_id": "R1"}},
            {"rule_id": "R2", "vector_score": 0.8, "payload": {"rule_id": "R2"}},
        ]
        bm25_manager.search.return_value = [
            {"rule_id": "R1", "bm25_score": 5.0, "payload": {"rule_id": "R1"}},
            {"rule_id": "R3", "bm25_score": 3.0, "payload": {"rule_id": "R3"}},
        ]

        results = ret.retrieve("query text", mock_context, top_k=10)

        # R1 出现在两个通道，RRF 分数应最高
        assert len(results) == 3
        assert results[0]["rule_id"] == "R1"
        # R1 的 rrf_score 应大于其他
        assert results[0]["rrf_score"] > results[1]["rrf_score"]


# ── 降级测试 ────────────────────────────────────────────────


class TestHybridRetrieverDegradation:
    def test_vector_failure_uses_bm25_only(self, retriever, mock_context):
        """向量检索失败时仅使用 BM25 结果"""
        ret, vector_store, bm25_manager = retriever
        vector_store.search.side_effect = RuntimeError("qdrant down")
        bm25_manager.search.return_value = [
            {"rule_id": "R1", "bm25_score": 5.0, "payload": {}},
        ]

        results = ret.retrieve("query", mock_context)

        assert len(results) == 1
        assert results[0]["rule_id"] == "R1"

    def test_bm25_failure_uses_vector_only(self, retriever, mock_context):
        """BM25 检索失败时仅使用向量结果"""
        ret, vector_store, bm25_manager = retriever
        vector_store.search.return_value = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {}},
        ]
        bm25_manager.search.side_effect = RuntimeError("bm25 error")

        results = ret.retrieve("query", mock_context)

        assert len(results) == 1
        assert results[0]["rule_id"] == "R1"

    def test_both_failures_return_empty(self, retriever, mock_context):
        """双通道均失败返回空列表"""
        ret, vector_store, bm25_manager = retriever
        vector_store.search.side_effect = RuntimeError("qdrant down")
        bm25_manager.search.side_effect = RuntimeError("bm25 down")

        results = ret.retrieve("query", mock_context)

        assert results == []

    def test_top_k_truncation(self, retriever, mock_context):
        """top_k 截断在融合后生效"""
        ret, vector_store, bm25_manager = retriever
        vector_store.search.return_value = [
            {"rule_id": f"R{i}", "vector_score": 0.9 - i * 0.01, "payload": {}}
            for i in range(10)
        ]
        bm25_manager.search.return_value = []

        results = ret.retrieve("query", mock_context, top_k=3)

        assert len(results) == 3
