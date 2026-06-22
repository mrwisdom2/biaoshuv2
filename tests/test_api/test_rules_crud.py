"""
API 接口测试: 规则批量增删改 + 文件上传

使用 FastAPI TestClient 进行 HTTP 层测试。
Mock 基础设施层 (MySQL, Qdrant, BM25, OSS)。

运行方式:
    pytest tests/test_api/test_rules_crud.py -v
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


# ── 文件上传测试 ────────────────────────────────────────────


class TestUploadFile:
    """POST /api/v1/upload 文件上传测试"""

    @patch("app.api.router.DocumentDAO")
    def test_upload_docx_success(self, mock_dao, client, tmp_path):
        """上传 .docx 文件成功"""
        mock_dao.create_document.return_value = None

        # 创建测试文件
        test_file = tmp_path / "test.docx"
        test_file.write_bytes(b"PK\x03\x04fake docx content")

        with open(test_file, "rb") as f:
            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )

        assert response.status_code == 200
        data = response.json()
        # API 只返回 document_id 和 message (不含 file_name)
        assert data["document_id"]
        assert "message" in data
        mock_dao.create_document.assert_called_once()

    def test_upload_invalid_type(self, client, tmp_path):
        """上传 .txt 文件应返回 400"""
        test_file = tmp_path / "test.txt"
        test_file.write_text("hello")

        with open(test_file, "rb") as f:
            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.txt", f, "text/plain")},
            )

        assert response.status_code == 400
        assert "不支持的文件类型" in response.json()["detail"]

    def test_upload_doc_success(self, client, tmp_path):
        """上传 .doc 文件成功"""
        test_file = tmp_path / "old.doc"
        test_file.write_bytes(b"\xd0\xcf\x11\xe0fake doc content")

        with patch("app.api.router.DocumentDAO") as mock_dao:
            mock_dao.create_document.return_value = None
            with open(test_file, "rb") as f:
                response = client.post(
                    "/api/v1/upload",
                    files={"file": ("old.doc", f, "application/msword")},
                )

        assert response.status_code == 200

    @patch("app.api.router.DocumentDAO")
    def test_upload_db_failure(self, mock_dao, client, tmp_path):
        """数据库写入失败应返回 500"""
        mock_dao.create_document.side_effect = Exception("DB connection lost")

        test_file = tmp_path / "test.docx"
        test_file.write_bytes(b"PK\x03\x04fake docx content")

        with open(test_file, "rb") as f:
            response = client.post(
                "/api/v1/upload",
                files={"file": ("test.docx", f, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
            )

        assert response.status_code == 500
        assert "数据库写入失败" in response.json()["detail"]


# ── 规则批量新增测试 ──────────────────────────────────────────


class TestAddRule:
    """POST /api/v1/rules/add 批量新增规则测试"""

    def _build_request(self, lib_type="technical", rules=None):
        """构建批量新增请求体 (符合 BatchAddRulesRequest 格式)"""
        if rules is None:
            rules = [
                {
                    "rule_id": "TECH-NEW-001",
                    "rule_content": "投标方未提供变压器出厂检测报告",
                    "standard_opinion": "必须提供变压器出厂检测报告",
                    "rectification_guidance": "",
                    "category": "",
                }
            ]
        return {"lib_type": lib_type, "rules": rules}

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router._extract_keywords_synonyms", return_value=("变压器,检测报告", "变电设备"))
    @patch("app.api.router.RuleDAO")
    def test_add_rule_success(self, mock_dao, mock_kw, mock_bm25, client):
        """新增 V1 规则成功 (三写: MySQL + Qdrant + BM25)"""
        mock_dao.get_rule_by_rule_id.return_value = None  # 不存在
        mock_dao.insert_rule.return_value = 42  # MySQL 自增 ID
        mock_bm25.return_value = 10

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/add",
                json=self._build_request(),
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["results"][0]["rule_id"] == "TECH-NEW-001"
        assert data["results"][0]["mysql_id"] == 42
        assert data["bm25_synced"] is True

    def test_add_rule_invalid_lib_type(self, client):
        """无效 lib_type 应返回 400"""
        response = client.post(
            "/api/v1/rules/add",
            json=self._build_request(lib_type="unknown_type"),
        )
        assert response.status_code == 400

    @patch("app.api.router.RuleDAO")
    def test_add_rule_duplicate(self, mock_dao, client):
        """重复 rule_id 应标记为 skipped"""
        mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "TECH-NEW-001"}

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs_cls.return_value = MagicMock()

            response = client.post(
                "/api/v1/rules/add",
                json=self._build_request(),
            )

        assert response.status_code == 200
        data = response.json()
        # 已存在的规则被跳过，整体状态为 failed (0 成功)
        assert data["results"][0]["status"] == "skipped"
        assert "已存在" in data["results"][0]["message"]

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router._extract_keywords_synonyms", return_value=("质保期", ""))
    @patch("app.api.router.RuleDAO")
    def test_add_rule_v2(self, mock_dao, mock_kw, mock_bm25, client):
        """新增 V2 商务规则"""
        mock_dao.get_rule_by_rule_id.return_value = None
        mock_dao.insert_rule.return_value = 100
        mock_bm25.return_value = 5

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/add",
                json=self._build_request(
                    lib_type="business",
                    rules=[
                        {
                            "rule_id": "BIZ-NEW-001",
                            "rule_content": "业主要求质保期5年",
                            "standard_opinion": "质保期不应超过3年",
                            "rectification_guidance": "质保期3年",
                            "category": "商务条款",
                        }
                    ],
                ),
            )

        assert response.status_code == 200
        data = response.json()
        assert data["results"][0]["rule_id"] == "BIZ-NEW-001"
        assert data["results"][0]["mysql_id"] == 100

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router._extract_keywords_synonyms", return_value=("变压器", ""))
    @patch("app.api.router.RuleDAO")
    def test_add_rule_qdrant_failure(self, mock_dao, mock_kw, mock_bm25, client):
        """Qdrant 单条写入失败不影响 MySQL 写入 (降级)"""
        mock_dao.get_rule_by_rule_id.return_value = None
        mock_dao.insert_rule.return_value = 43
        mock_bm25.return_value = 10

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs.upsert_single.side_effect = Exception("Qdrant 写入失败")
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/add",
                json=self._build_request(),
            )

        # Qdrant 单条写入失败被降级处理，MySQL 写入仍然成功
        assert response.status_code == 200
        data = response.json()
        assert data["results"][0]["status"] == "success"
        assert data["results"][0]["mysql_id"] == 43


# ── 规则批量删除测试 ──────────────────────────────────────────


class TestDeleteRule:
    """POST /api/v1/rules/delete 批量删除规则测试"""

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router.RuleDAO")
    def test_delete_rule_success(self, mock_dao, mock_bm25, client):
        """删除规则成功"""
        mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "TECH-001"}
        mock_dao.delete_rule.return_value = True
        mock_bm25.return_value = 9

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs.delete_by_rule_id.return_value = 1
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/delete",
                json={"lib_type": "technical", "rule_ids": ["TECH-001"]},
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["results"][0]["rule_id"] == "TECH-001"
        assert data["results"][0]["status"] == "success"
        mock_dao.delete_rule.assert_called_once_with("standard_rule", "TECH-001")

    def test_delete_rule_invalid_lib_type(self, client):
        """无效 lib_type 应返回 400"""
        response = client.post(
            "/api/v1/rules/delete",
            json={"lib_type": "unknown", "rule_ids": ["R1"]},
        )
        assert response.status_code == 400

    @patch("app.api.router.RuleDAO")
    def test_delete_rule_not_found(self, mock_dao, client):
        """规则不存在应标记为 skipped"""
        mock_dao.get_rule_by_rule_id.return_value = None

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs_cls.return_value = MagicMock()

            response = client.post(
                "/api/v1/rules/delete",
                json={"lib_type": "technical", "rule_ids": ["NOT-EXIST"]},
            )

        assert response.status_code == 200
        data = response.json()
        # 不存在的规则被跳过
        assert data["results"][0]["status"] == "skipped"

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router.RuleDAO")
    def test_delete_rule_qdrant_failure(self, mock_dao, mock_bm25, client):
        """Qdrant 删除失败不影响 MySQL 删除 (降级)"""
        mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "TECH-002"}
        mock_dao.delete_rule.return_value = True
        mock_bm25.return_value = 8

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs.delete_by_rule_id.side_effect = Exception("Qdrant timeout")
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/delete",
                json={"lib_type": "technical", "rule_ids": ["TECH-002"]},
            )

        # Qdrant 删除失败被降级处理，MySQL 删除仍然成功
        assert response.status_code == 200
        data = response.json()
        assert data["results"][0]["status"] == "success"
        assert data["results"][0]["rule_id"] == "TECH-002"


# ── 规则批量更新测试 ──────────────────────────────────────────


class TestUpdateRule:
    """POST /api/v1/rules/update 批量更新规则测试"""

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router._extract_keywords_synonyms", return_value=("变压器,检测报告", ""))
    @patch("app.api.router.RuleDAO")
    def test_update_rule_success(self, mock_dao, mock_kw, mock_bm25, client):
        """更新规则成功"""
        mock_dao.get_rule_by_rule_id.return_value = {
            "id": 1,
            "rule_id": "TECH-001",
            "rule_content": "原始内容",
            "standard_opinion": "原始意见",
            "rectification_guidance": "",
            "keywords": "变压器",
            "synonyms": "",
            "category": "技术",
        }
        mock_dao.update_rule.return_value = True
        mock_bm25.return_value = 10

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs.get_point_id_by_rule_id.return_value = 1
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/update",
                json={
                    "lib_type": "technical",
                    "rules": [
                        {
                            "rule_id": "TECH-001",
                            "standard_opinion": "更新后的审查意见",
                        }
                    ],
                },
            )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert data["results"][0]["rule_id"] == "TECH-001"
        assert data["results"][0]["status"] == "success"

    def test_update_rule_invalid_lib_type(self, client):
        """无效 lib_type 应返回 400"""
        response = client.post(
            "/api/v1/rules/update",
            json={
                "lib_type": "invalid",
                "rules": [{"rule_id": "R1", "standard_opinion": "new opinion"}],
            },
        )
        assert response.status_code == 400

    @patch("app.api.router.RuleDAO")
    def test_update_rule_not_found(self, mock_dao, client):
        """规则不存在应标记为 skipped"""
        mock_dao.get_rule_by_rule_id.return_value = None

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs_cls.return_value = MagicMock()

            response = client.post(
                "/api/v1/rules/update",
                json={
                    "lib_type": "technical",
                    "rules": [{"rule_id": "NOT-EXIST", "standard_opinion": "new opinion"}],
                },
            )

        assert response.status_code == 200
        data = response.json()
        assert data["results"][0]["status"] == "skipped"

    def test_update_rule_no_fields(self, client):
        """未提供更新字段应标记为 skipped"""
        with patch("app.api.router.RuleDAO") as mock_dao, \
             patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_dao.get_rule_by_rule_id.return_value = {"rule_id": "TECH-001"}
            mock_vs_cls.return_value = MagicMock()

            response = client.post(
                "/api/v1/rules/update",
                json={
                    "lib_type": "technical",
                    "rules": [{"rule_id": "TECH-001"}],
                },
            )

        assert response.status_code == 200
        data = response.json()
        # 没有提供更新字段，该规则被跳过
        assert data["results"][0]["status"] == "skipped"
        assert "没有提供" in data["results"][0]["message"]

    @patch("app.api.router._rebuild_bm25")
    @patch("app.api.router._extract_keywords_synonyms", return_value=("质保期", ""))
    @patch("app.api.router.RuleDAO")
    def test_update_rule_partial_fields(self, mock_dao, mock_kw, mock_bm25, client):
        """只更新部分字段"""
        mock_dao.get_rule_by_rule_id.return_value = {
            "id": 1,
            "rule_id": "BIZ-001",
            "rule_content": "原始内容",
            "standard_opinion": "原始意见",
            "rectification_guidance": "原始期望",
            "keywords": "质保期",
            "category": "商务",
        }
        mock_dao.update_rule.return_value = True
        mock_bm25.return_value = 5

        with patch("app.infrastructure.vector.qdrant_client.QdrantVectorStore") as mock_vs_cls:
            mock_vs = MagicMock()
            mock_vs.get_point_id_by_rule_id.return_value = 10
            mock_vs_cls.return_value = mock_vs

            response = client.post(
                "/api/v1/rules/update",
                json={
                    "lib_type": "business",
                    "rules": [
                        {
                            "rule_id": "BIZ-001",
                            "rectification_guidance": "质保期改为3年",
                        }
                    ],
                },
            )

        assert response.status_code == 200
        # 验证只传入了非 None 字段
        call_args = mock_dao.update_rule.call_args
        update_fields = call_args[0][2]  # 第三个参数
        assert "rectification_guidance" in update_fields
        assert "rule_content" not in update_fields  # 未提供的字段不应出现


# ── 请求模型验证测试 ────────────────────────────────────────


class TestRequestValidation:
    """Pydantic 请求模型验证"""

    def test_add_rule_missing_required_fields(self, client):
        """缺少必填字段应返回 422"""
        response = client.post(
            "/api/v1/rules/add",
            json={"rules": [{"rule_content": "some content"}]},  # 缺少 lib_type, rule_id
        )
        assert response.status_code == 422

    def test_delete_rule_missing_rule_ids(self, client):
        """缺少 rule_ids 应返回 422"""
        response = client.post(
            "/api/v1/rules/delete",
            json={"lib_type": "technical"},
        )
        assert response.status_code == 422

    def test_upload_no_file(self, client):
        """未上传文件应返回 422"""
        response = client.post("/api/v1/upload")
        assert response.status_code == 422
