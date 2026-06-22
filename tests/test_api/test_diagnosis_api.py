"""
API 接口测试: 诊断模块

覆盖诊断任务的提交和报告查询接口:
- POST /api/v1/diagnosis/submit
- GET /api/v1/diagnosis/{task_id}/report

运行方式:
    pytest tests/test_api/test_diagnosis_api.py -v
"""

import json
import sys
import tempfile
import threading
import time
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


@pytest.fixture
def temp_docx_file(tmp_path):
    """创建临时 docx 文件用于测试"""
    docx_path = tmp_path / "test.docx"
    docx_path.write_bytes(b"fake docx content")
    return str(docx_path)


# ── POST /api/v1/diagnosis/submit ────────────────────────────


class TestSubmitDiagnosis:
    """诊断任务提交接口测试"""

    def test_submit_valid_request(self, client, temp_docx_file):
        """提交有效的诊断请求应返回 task_id"""
        with patch("app.api.router._run_diagnosis_task"):
            response = client.post(
                "/api/v1/diagnosis/submit",
                json={
                    "file_path": temp_docx_file,
                    "lib_type": "technical",
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert "task_id" in data
            assert data["status"] == "processing"
            assert "message" in data

    def test_submit_with_expected_findings(self, client, temp_docx_file):
        """提交包含 expected_findings 的请求应成功"""
        with patch("app.api.router._run_diagnosis_task"):
            response = client.post(
                "/api/v1/diagnosis/submit",
                json={
                    "file_path": temp_docx_file,
                    "lib_type": "technical",
                    "expected_findings": [
                        {
                            "clause_keyword": "变压器",
                            "expected_rule_id": "TECH-001",
                            "description": "此条款应被检出",
                        },
                    ],
                },
            )

            assert response.status_code == 200
            data = response.json()
            assert "task_id" in data

    def test_submit_invalid_lib_type(self, client, temp_docx_file):
        """无效的 lib_type 应返回 400"""
        response = client.post(
            "/api/v1/diagnosis/submit",
            json={
                "file_path": temp_docx_file,
                "lib_type": "invalid_type",
            },
        )

        assert response.status_code == 400
        assert "未知" in response.json()["detail"] or "lib_type" in response.json()["detail"]

    def test_submit_file_not_exists(self, client):
        """文件不存在应返回 400"""
        response = client.post(
            "/api/v1/diagnosis/submit",
            json={
                "file_path": "/nonexistent/path/test.docx",
                "lib_type": "technical",
            },
        )

        assert response.status_code == 400
        assert "不存在" in response.json()["detail"]

    def test_submit_missing_required_fields(self, client):
        """缺少必填字段应返回 422"""
        response = client.post(
            "/api/v1/diagnosis/submit",
            json={"lib_type": "technical"},  # missing file_path
        )

        assert response.status_code == 422

    def test_submit_empty_json(self, client):
        """空 JSON 应返回 422"""
        response = client.post(
            "/api/v1/diagnosis/submit",
            json={},
        )

        assert response.status_code == 422


# ── GET /api/v1/diagnosis/{task_id}/report ───────────────────


class TestGetDiagnosisReport:
    """诊断报告查询接口测试"""

    def test_get_report_processing(self, client, temp_docx_file):
        """任务处理中时应返回 processing 状态"""
        with patch("app.api.router._run_diagnosis_task"):
            # 提交任务
            submit_resp = client.post(
                "/api/v1/diagnosis/submit",
                json={
                    "file_path": temp_docx_file,
                    "lib_type": "technical",
                },
            )
            task_id = submit_resp.json()["task_id"]

            # 查询报告
            response = client.get(f"/api/v1/diagnosis/{task_id}/report")

            assert response.status_code == 200
            data = response.json()
            assert data["status"] == "processing"

    def test_get_report_not_found(self, client):
        """查询不存在的任务应返回 404"""
        response = client.get("/api/v1/diagnosis/nonexistent-task-id/report")

        assert response.status_code == 404
        assert "不存在" in response.json()["detail"]

    def test_get_report_completed(self, client, tmp_path):
        """已完成的任务应返回报告内容"""
        # 创建模拟报告文件
        report_data = {
            "summary": {
                "total_clauses": 5,
                "detected": 2,
                "missed": 3,
            },
            "missed_findings": [],
            "matched_findings": [],
            "unmatched_expectations": [],
            "all_traces": [],
        }

        report_file = tmp_path / "test-task-123_diagnosis.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report_data, f, ensure_ascii=False)

        # 手动设置任务状态为 completed
        from app.api.router import _diagnosis_tasks
        _diagnosis_tasks.complete("test-task-123", str(report_file))

        response = client.get("/api/v1/diagnosis/test-task-123/report")

        assert response.status_code == 200
        data = response.json()
        assert "summary" in data
        assert data["summary"]["total_clauses"] == 5

    def test_get_report_failed(self, client):
        """失败的任务应返回错误信息"""
        from app.api.router import _diagnosis_tasks

        _diagnosis_tasks.create("failed-task-001")
        _diagnosis_tasks.fail("failed-task-001", "TestError: 测试失败")

        response = client.get("/api/v1/diagnosis/failed-task-001/report")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "failed"
        assert "TestError" in data["error"]

    def test_get_report_from_filesystem(self, client, tmp_path):
        """内存中无任务状态但文件系统有报告时应返回报告"""
        # 使用临时目录作为 storage
        report_data = {
            "summary": {"total_clauses": 10, "detected": 5, "missed": 5},
            "missed_findings": [],
            "matched_findings": [],
            "unmatched_expectations": [],
            "all_traces": [],
        }

        # 模拟从文件系统查找
        with patch("app.api.router.get_settings") as mock_settings, \
             patch("app.api.router.BASE_DIR", tmp_path):

            mock_settings.return_value.local_storage_dir = "storage"

            # 创建报告文件
            output_dir = tmp_path / "storage" / "output"
            output_dir.mkdir(parents=True)
            report_file = output_dir / "old-task-001_diagnosis.json"
            with open(report_file, "w", encoding="utf-8") as f:
                json.dump(report_data, f, ensure_ascii=False)

            response = client.get("/api/v1/diagnosis/old-task-001/report")

            assert response.status_code == 200
            data = response.json()
            assert data["summary"]["total_clauses"] == 10


# ── 集成场景测试 ──────────────────────────────────────────────


class TestDiagnosisIntegration:
    """诊断 API 集成场景"""

    def test_submit_and_poll_until_complete(self, client, tmp_path):
        """提交任务并轮询直到完成"""
        from app.core.schemas import DiagnosisReport

        # 创建一个快速完成的 mock pipeline
        mock_report = DiagnosisReport(
            summary={"total_clauses": 1, "detected": 1, "missed": 0},
            missed_findings=[],
            matched_findings=[],
            unmatched_expectations=[],
            all_traces=[],
        )

        report_file = tmp_path / "integration-task_diagnosis.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(mock_report.model_dump(), f, ensure_ascii=False)

        def mock_run(task_id, file_path, lib_type, expected_findings):
            """模拟诊断任务执行"""
            from app.api.router import _diagnosis_tasks
            time.sleep(0.1)  # 模拟短暂延迟
            _diagnosis_tasks.complete(task_id, str(report_file))

        with patch("app.api.router._run_diagnosis_task", side_effect=mock_run):
            # 提交任务
            submit_resp = client.post(
                "/api/v1/diagnosis/submit",
                json={
                    "file_path": str(tmp_path / "fake.docx"),
                    "lib_type": "technical",
                },
            )

            # 需要先创建文件以通过验证
            (tmp_path / "fake.docx").write_bytes(b"fake")

            submit_resp = client.post(
                "/api/v1/diagnosis/submit",
                json={
                    "file_path": str(tmp_path / "fake.docx"),
                    "lib_type": "technical",
                },
            )
            task_id = submit_resp.json()["task_id"]

            # 等待任务完成
            time.sleep(0.3)

            # 查询报告
            response = client.get(f"/api/v1/diagnosis/{task_id}/report")
            assert response.status_code == 200
