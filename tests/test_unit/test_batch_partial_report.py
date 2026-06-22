"""
单元测试: Batch 操作精确报告 (Task 7.8)

mock Qdrant 写入失败，验证 batch 操作的 partial 响应结构:
- batch_add_rules: Qdrant 失败 → status="partial", per-item 正确标记
- batch_delete_rules: Qdrant 失败 → status="partial", per-item 正确标记
- 全部成功 → status="success"
- 全部失败 → status="failed"

运行方式:
    pytest tests/test_unit/test_batch_partial_report.py -v
"""

import sys
from pathlib import Path

# 预加载 pandas/pyarrow，避免 pytest 测试运行期间 C 扩展延迟加载导致 Windows access violation
try:
    import pandas  # noqa: F401
except ImportError:
    pass

from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from main import app


@pytest.fixture
def client():
    return TestClient(app)


# ── 公共 mock helpers ──────────────────────────────────────────


def _mock_llm_keywords():
    """Mock LLM 关键词提取，返回 (keywords, synonyms)"""
    return patch("app.api.router._extract_keywords_synonyms", return_value=("test_kw", "test_syn"))


# ── batch_add_rules 测试 ───────────────────────────────────────


class TestBatchAddPartialReport:
    """POST /rules/add — Qdrant 写入失败时的 partial 报告"""

    def test_all_qdrant_writes_succeed(self, client):
        """全部 Qdrant 写入成功 → status='success'"""
        with _mock_llm_keywords(), \
             patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs, \
             patch("app.api.router._rebuild_bm25", return_value=3):

            mock_dao.get_rule_by_rule_id.return_value = None  # 规则不存在
            mock_dao.insert_rule.return_value = 100  # mysql_id
            mock_vs.return_value.upsert_single.return_value = None  # 成功

            response = client.post("/api/v1/rules/add", json={
                "lib_type": "technical",
                "rules": [
                    {"rule_id": "R1", "rule_content": "内容1", "standard_opinion": "意见1"},
                    {"rule_id": "R2", "rule_content": "内容2", "standard_opinion": "意见2"},
                    {"rule_id": "R3", "rule_content": "内容3", "standard_opinion": "意见3"},
                ],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["success_count"] == 3
        assert data["failed_count"] == 0
        assert len(data["results"]) == 3
        for item in data["results"]:
            assert item["status"] == "success"
            assert item["mysql_id"] == 100

    def test_some_qdrant_writes_fail(self, client):
        """部分 Qdrant 写入失败 → status='partial', 精确报告每条状态"""
        call_count = 0

        def selective_qdrant_fail(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 2:  # 第 2 条失败
                raise Exception("Qdrant connection timeout")

        with _mock_llm_keywords(), \
             patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs, \
             patch("app.api.router._rebuild_bm25", return_value=2):

            mock_dao.get_rule_by_rule_id.return_value = None
            mysql_ids = iter([101, 102, 103])
            mock_dao.insert_rule.side_effect = lambda *a, **k: next(mysql_ids)
            mock_vs.return_value.upsert_single.side_effect = selective_qdrant_fail

            response = client.post("/api/v1/rules/add", json={
                "lib_type": "technical",
                "rules": [
                    {"rule_id": "R1", "rule_content": "内容1", "standard_opinion": "意见1"},
                    {"rule_id": "R2", "rule_content": "内容2", "standard_opinion": "意见2"},
                    {"rule_id": "R3", "rule_content": "内容3", "standard_opinion": "意见3"},
                ],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "partial"
        assert data["success_count"] == 2
        assert data["failed_count"] == 1
        assert len(data["results"]) == 3

        # 逐条验证
        r1 = next(r for r in data["results"] if r["rule_id"] == "R1")
        r2 = next(r for r in data["results"] if r["rule_id"] == "R2")
        r3 = next(r for r in data["results"] if r["rule_id"] == "R3")

        assert r1["status"] == "success"
        assert r1["mysql_id"] == 101

        assert r2["status"] == "partial"
        assert r2["mysql_id"] == 102
        assert "Qdrant" in r2["message"]

        assert r3["status"] == "success"
        assert r3["mysql_id"] == 103

    def test_all_qdrant_writes_fail(self, client):
        """全部 Qdrant 写入失败 → status='failed'"""
        with _mock_llm_keywords(), \
             patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs:

            mock_dao.get_rule_by_rule_id.return_value = None
            mock_dao.insert_rule.return_value = 200
            mock_vs.return_value.upsert_single.side_effect = Exception("Qdrant down")

            response = client.post("/api/v1/rules/add", json={
                "lib_type": "technical",
                "rules": [
                    {"rule_id": "R1", "rule_content": "内容1", "standard_opinion": "意见1"},
                    {"rule_id": "R2", "rule_content": "内容2", "standard_opinion": "意见2"},
                ],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert data["success_count"] == 0
        assert data["failed_count"] == 2
        for item in data["results"]:
            assert item["status"] == "partial"
            assert "Qdrant" in item["message"]

    def test_duplicate_rule_skipped(self, client):
        """已存在的规则 → status='skipped', 计入 failed_count"""
        with _mock_llm_keywords(), \
             patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs, \
             patch("app.api.router._rebuild_bm25", return_value=1):

            # R1 已存在，R2 不存在
            def get_rule(table, rule_id):
                return {"rule_id": rule_id} if rule_id == "R1" else None

            mock_dao.get_rule_by_rule_id.side_effect = get_rule
            mock_dao.insert_rule.return_value = 300
            mock_vs.return_value.upsert_single.return_value = None

            response = client.post("/api/v1/rules/add", json={
                "lib_type": "technical",
                "rules": [
                    {"rule_id": "R1", "rule_content": "已存在"},
                    {"rule_id": "R2", "rule_content": "新规则"},
                ],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "partial"
        assert data["success_count"] == 1
        assert data["failed_count"] == 1

        r1 = next(r for r in data["results"] if r["rule_id"] == "R1")
        assert r1["status"] == "skipped"
        assert "已存在" in r1["message"]


# ── batch_delete_rules 测试 ─────────────────────────────────────


class TestBatchDeletePartialReport:
    """POST /rules/delete — Qdrant 删除失败时的 partial 报告"""

    def test_qdrant_delete_failure_reports_partial(self, client):
        """部分 Qdrant 删除失败 → per-item status='partial'"""
        call_count = 0

        def selective_delete_fail(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("Qdrant delete timeout")

        with patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs, \
             patch("app.api.router._rebuild_bm25", return_value=1):

            mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "test"}
            mock_dao.delete_rule.return_value = None
            mock_vs.return_value.delete_by_rule_id.side_effect = selective_delete_fail

            response = client.post("/api/v1/rules/delete", json={
                "lib_type": "technical",
                "rule_ids": ["R1", "R2"],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "partial"
        assert data["success_count"] == 1
        assert data["failed_count"] == 1

        r1 = next(r for r in data["results"] if r["rule_id"] == "R1")
        r2 = next(r for r in data["results"] if r["rule_id"] == "R2")

        assert r1["status"] == "partial"
        assert "Qdrant" in r1["message"]

        assert r2["status"] == "success"

    def test_delete_nonexistent_rule_skipped(self, client):
        """不存在的规则 → status='skipped'"""
        with patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore"):

            mock_dao.get_rule_by_rule_id.return_value = None  # 不存在

            response = client.post("/api/v1/rules/delete", json={
                "lib_type": "technical",
                "rule_ids": ["NONEXISTENT"],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert data["failed_count"] == 1
        assert data["results"][0]["status"] == "skipped"
        assert "不存在" in data["results"][0]["message"]

    def test_delete_all_success(self, client):
        """全部删除成功 → status='success'"""
        with patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs, \
             patch("app.api.router._rebuild_bm25", return_value=2):

            mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "test"}
            mock_dao.delete_rule.return_value = None
            mock_vs.return_value.delete_by_rule_id.return_value = None

            response = client.post("/api/v1/rules/delete", json={
                "lib_type": "technical",
                "rule_ids": ["R1", "R2"],
            })

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["success_count"] == 2
        assert data["failed_count"] == 0
