"""
QdrantVectorStore 单元测试

覆盖: encode、ensure_collection（新建/跳过）、search、sync_rules、
      delete_by_rule_id、get_all_rule_ids 分页
mock SentenceTransformer 和 QdrantClient
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
import numpy as np


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_settings():
    s = MagicMock()
    s.qdrant_host = "localhost"
    s.qdrant_port = 6333
    s.qdrant_api_key = ""
    s.qdrant_https = False
    s.qdrant_embedding_model = "BAAI/bge-large-zh-v1.5"
    s.qdrant_embedding_dim = 1024
    s.qdrant_embedding_device = "cpu"
    return s


@pytest.fixture
def mock_deps():
    """Mock SentenceTransformer 和 QdrantClient"""
    with patch("app.infrastructure.vector.qdrant_client.SentenceTransformer") as mock_st, \
         patch("app.infrastructure.vector.qdrant_client._QdrantClient") as mock_qc:

        mock_model = MagicMock()
        mock_st.return_value = mock_model

        mock_client = MagicMock()
        mock_qc.return_value = mock_client

        yield mock_model, mock_client


@pytest.fixture
def vector_store(mock_settings, mock_deps):
    """创建 QdrantVectorStore 实例"""
    mock_model, mock_client = mock_deps
    with patch("app.infrastructure.vector.qdrant_client.get_settings", return_value=mock_settings):
        from app.infrastructure.vector.qdrant_client import QdrantVectorStore
        store = QdrantVectorStore()
        return store, mock_model, mock_client


# ── encode 测试 ─────────────────────────────────────────────


class TestEncode:
    def test_encode_returns_normalized_vectors(self, vector_store):
        store, mock_model, _ = vector_store
        mock_model.encode.return_value = np.array([[0.1, 0.2, 0.3]])

        result = store.encode(["test text"])

        assert isinstance(result, list)
        assert len(result) == 1
        mock_model.encode.assert_called_once_with(
            ["test text"], normalize_embeddings=True, show_progress_bar=False
        )


# ── ensure_collection 测试 ──────────────────────────────────


class TestEnsureCollection:
    def test_create_new_collection(self, vector_store):
        store, _, mock_client = vector_store
        mock_col = MagicMock()
        mock_col.name = "other_collection"
        mock_client.get_collections.return_value.collections = [mock_col]

        store.ensure_collection("test_collection")

        mock_client.create_collection.assert_called_once()

    def test_skip_existing_collection(self, vector_store):
        store, _, mock_client = vector_store
        mock_col = MagicMock()
        mock_col.name = "test_collection"
        mock_client.get_collections.return_value.collections = [mock_col]

        store.ensure_collection("test_collection")

        mock_client.create_collection.assert_not_called()

    def test_ensure_collection_error_raises_vector_store_error(self, vector_store):
        from app.core.exceptions import VectorStoreError
        store, _, mock_client = vector_store
        mock_client.get_collections.side_effect = RuntimeError("connection failed")

        with pytest.raises(VectorStoreError):
            store.ensure_collection("test_collection")


# ── search 测试 ─────────────────────────────────────────────


class TestSearch:
    def test_search_returns_top_k(self, vector_store):
        store, mock_model, mock_client = vector_store
        mock_model.encode.return_value = np.array([[0.1, 0.2]])

        mock_point = MagicMock()
        mock_point.payload = {"rule_id": "R001"}
        mock_point.score = 0.95
        mock_response = MagicMock()
        mock_response.points = [mock_point]
        mock_client.query_points.return_value = mock_response

        results = store.search("test_col", "query text", top_k=5)

        assert len(results) == 1
        assert results[0]["rule_id"] == "R001"
        assert results[0]["vector_score"] == 0.95
        assert results[0]["payload"] == {"rule_id": "R001"}

    def test_search_error_raises_vector_store_error(self, vector_store):
        from app.core.exceptions import VectorStoreError
        store, mock_model, mock_client = vector_store
        mock_model.encode.return_value = np.array([[0.1]])
        mock_client.query_points.side_effect = RuntimeError("search failed")

        with pytest.raises(VectorStoreError):
            store.search("col", "query")


# ── sync_rules 测试 ─────────────────────────────────────────


class TestSyncRules:
    def test_sync_rules_batch(self, vector_store):
        store, mock_model, mock_client = vector_store
        mock_model.encode.return_value = np.array([[0.1, 0.2], [0.3, 0.4]])
        mock_client.get_collections.return_value.collections = []

        rules = [
            {"rule_id": "R1", "rule_content": "content 1", "standard_opinion": "", "keywords": ""},
            {"rule_id": "R2", "rule_content": "content 2", "standard_opinion": "", "keywords": ""},
        ]

        count = store.sync_rules("test_col", rules)

        assert count == 2
        mock_client.upsert.assert_called()

    def test_sync_rules_empty_text_returns_zero(self, vector_store):
        store, mock_model, mock_client = vector_store
        mock_client.get_collections.return_value.collections = []

        rules = [{"rule_id": "R1", "rule_content": "", "standard_opinion": "", "keywords": ""}]

        count = store.sync_rules("test_col", rules)

        assert count == 0


# ── delete_by_rule_id 测试 ──────────────────────────────────


class TestDeleteByRuleId:
    def test_delete_existing_rule(self, vector_store):
        store, _, mock_client = vector_store
        mock_point = MagicMock()
        mock_point.id = 42
        mock_client.scroll.return_value = ([mock_point], None)

        count = store.delete_by_rule_id("test_col", "R001")

        assert count == 1
        mock_client.delete.assert_called_once()

    def test_delete_nonexistent_rule(self, vector_store):
        store, _, mock_client = vector_store
        mock_client.scroll.return_value = ([], None)

        count = store.delete_by_rule_id("test_col", "R999")

        assert count == 0
        mock_client.delete.assert_not_called()

    def test_delete_error_raises_vector_store_error(self, vector_store):
        from app.core.exceptions import VectorStoreError
        store, _, mock_client = vector_store
        mock_client.scroll.side_effect = RuntimeError("scroll failed")

        with pytest.raises(VectorStoreError):
            store.delete_by_rule_id("col", "R001")


# ── get_all_rule_ids 测试 ───────────────────────────────────


class TestGetAllRuleIds:
    def test_pagination(self, vector_store):
        store, _, mock_client = vector_store

        p1 = MagicMock()
        p1.payload = {"rule_id": "R1"}
        p2 = MagicMock()
        p2.payload = {"rule_id": "R2"}
        p3 = MagicMock()
        p3.payload = {"rule_id": "R3"}

        # 两页数据
        mock_client.scroll.side_effect = [
            ([p1, p2], "offset_1"),
            ([p3], None),
        ]

        result = store.get_all_rule_ids("test_col")

        assert result == {"R1", "R2", "R3"}
        assert mock_client.scroll.call_count == 2

    def test_error_returns_empty_set(self, vector_store):
        store, _, mock_client = vector_store
        mock_client.scroll.side_effect = RuntimeError("failed")

        result = store.get_all_rule_ids("test_col")

        assert result == set()
