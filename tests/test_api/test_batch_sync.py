"""
API 接口测试: 批量规则同步

使用 FastAPI TestClient 进行 HTTP 层测试。
Mock 基础设施层 (MySQL, Qdrant, BM25)。

运行方式:
    pytest tests/test_api/test_batch_sync.py -v
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from main import app


@pytest.fixture
def client():
    """FastAPI TestClient"""
    return TestClient(app)


class TestBatchSyncRules:
    """POST /api/v1/sync/rules 批量同步测试"""

    @patch("app.infrastructure.index.bm25_manager.BM25Manager")
    @patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore")
    @patch("app.api.router.RuleDAO")
    def test_sync_multiple_libs_success(self, mock_dao, mock_qdrant, mock_bm25, client):
        """多库同步成功"""
        # Mock: 返回规则数据
        mock_dao.get_all_rules.return_value = [
            {"id": 1, "rule_id": "R1", "content": "test1"},
            {"id": 2, "rule_id": "R2", "content": "test2"},
        ]
        mock_qdrant.return_value.sync_rules.return_value = 2
        mock_bm25.return_value.full_sync.return_value = 2

        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": ["technical", "business"]},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["overall_status"] == "success"
        assert data["success_count"] == 2
        assert data["failed_count"] == 0
        assert len(data["results"]) == 2

        # 验证每个库的结果
        for result in data["results"]:
            assert result["status"] == "success"
            assert result["rule_count"] == 2
            assert result["qdrant_count"] == 2
            assert result["bm25_count"] == 2

        # 验证调用次数（每个库各调用一次）
        assert mock_dao.get_all_rules.call_count == 2
        assert mock_qdrant.return_value.sync_rules.call_count == 2
        assert mock_bm25.return_value.full_sync.call_count == 2

    @patch("app.infrastructure.index.bm25_manager.BM25Manager")
    @patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore")
    @patch("app.api.router.RuleDAO")
    def test_sync_single_lib_success(self, mock_dao, mock_qdrant, mock_bm25, client):
        """单库同步成功"""
        mock_dao.get_all_rules.return_value = [
            {"id": 1, "rule_id": "R1", "content": "test1"},
        ]
        mock_qdrant.return_value.sync_rules.return_value = 1
        mock_bm25.return_value.full_sync.return_value = 1

        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": ["technical"]},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["overall_status"] == "success"
        assert data["success_count"] == 1
        assert data["failed_count"] == 0
        assert len(data["results"]) == 1
        assert data["results"][0]["lib_type"] == "technical"

    def test_sync_partial_success(self, client):
        """部分成功：一个有效库 + 一个无效库"""
        with patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_qdrant, \
             patch("app.infrastructure.index.bm25_manager.BM25Manager") as mock_bm25:

            mock_dao.get_all_rules.return_value = [
                {"id": 1, "rule_id": "R1", "content": "test1"},
            ]
            mock_qdrant.return_value.sync_rules.return_value = 1
            mock_bm25.return_value.full_sync.return_value = 1

            response = client.post(
                "/api/v1/sync/rules",
                json={"lib_types": ["technical", "unknown_type"]},
            )

            assert response.status_code == 200
            data = response.json()
            assert data["overall_status"] == "partial"
            assert data["success_count"] == 1
            assert data["failed_count"] == 1
            assert len(data["results"]) == 2

            # 验证结果顺序
            tech_result = next(r for r in data["results"] if r["lib_type"] == "technical")
            unknown_result = next(r for r in data["results"] if r["lib_type"] == "unknown_type")

            assert tech_result["status"] == "success"
            assert unknown_result["status"] == "failed"
            assert "无效" in unknown_result["message"]

    @patch("app.infrastructure.index.bm25_manager.BM25Manager")
    @patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore")
    def test_sync_all_failed(self, mock_qdrant, mock_bm25, client):
        """全部失败：所有库类型无效"""
        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": ["unknown1", "unknown2"]},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["overall_status"] == "failed"
        assert data["success_count"] == 0
        assert data["failed_count"] == 2
        assert len(data["results"]) == 2

        for result in data["results"]:
            assert result["status"] == "failed"

    def test_sync_empty_lib_types(self, client):
        """空数组应返回 422"""
        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": []},
        )

        assert response.status_code == 422
        assert "at least 1" in response.json()["detail"][0]["msg"].lower()

    @patch("app.infrastructure.index.bm25_manager.BM25Manager")
    @patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore")
    @patch("app.api.router.RuleDAO")
    def test_sync_empty_rules_table(self, mock_dao, mock_qdrant, mock_bm25, client):
        """规则表为空时标记为 empty"""
        mock_dao.get_all_rules.return_value = []

        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": ["technical"]},
        )

        assert response.status_code == 200
        data = response.json()
        # 空规则表视为失败（无法同步）
        assert data["overall_status"] == "failed"
        assert data["success_count"] == 0
        assert data["failed_count"] == 1
        assert data["results"][0]["status"] == "empty"
        assert data["results"][0]["rule_count"] == 0

    @patch("app.infrastructure.index.bm25_manager.BM25Manager")
    @patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore")
    def test_sync_invalid_lib_type_single(self, mock_qdrant, mock_bm25, client):
        """单个无效库类型"""
        response = client.post(
            "/api/v1/sync/rules",
            json={"lib_types": ["invalid_type"]},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["overall_status"] == "failed"
        assert data["failed_count"] == 1
        assert data["results"][0]["status"] == "failed"
        assert "无效" in data["results"][0]["message"]
