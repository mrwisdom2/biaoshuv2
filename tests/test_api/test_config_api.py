"""
API 接口测试: 运行时参数管理

测试 GET/PUT/POST /api/v1/config/parameters 端点。

运行方式:
    pytest tests/test_api/test_config_api.py -v
"""

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from main import app
from app.core.parameter_manager import get_parameter_manager


@pytest.fixture
def client():
    """FastAPI TestClient"""
    return TestClient(app)


@pytest.fixture(autouse=True)
def _reset_pm():
    """每个测试前后重置 ParameterManager"""
    pm = get_parameter_manager()
    pm.reset()
    yield
    pm.reset()


# ── GET /api/v1/config/parameters ──────────────────────────


class TestGetParameters:
    """查询参数端点测试"""

    def test_get_all_parameters(self, client):
        """返回全部 18 个可调参数"""
        resp = client.get("/api/v1/config/parameters")
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["parameters"]) == 18

    def test_parameter_structure(self, client):
        """每个参数包含必要字段"""
        resp = client.get("/api/v1/config/parameters")
        param = resp.json()["parameters"][0]
        assert "name" in param
        assert "current_value" in param
        assert "default_value" in param
        assert "type" in param
        assert "is_overridden" in param
        assert "group" in param

    def test_no_overrides_by_default(self, client):
        """默认无覆盖"""
        resp = client.get("/api/v1/config/parameters")
        for p in resp.json()["parameters"]:
            assert p["is_overridden"] is False
            assert p["current_value"] == p["default_value"]

    def test_shows_override(self, client):
        """显示已覆盖的参数"""
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.8)

        resp = client.get("/api/v1/config/parameters")
        overridden = [
            p for p in resp.json()["parameters"] if p["is_overridden"]
        ]
        assert len(overridden) == 1
        assert overridden[0]["name"] == "RetrievalConfig.MMR_LAMBDA"
        assert overridden[0]["current_value"] == 0.8
        assert overridden[0]["default_value"] == 0.6


# ── PUT /api/v1/config/parameters ──────────────────────────


class TestUpdateParameters:
    """更新参数端点测试"""

    def test_single_param_update(self, client):
        """单个参数更新"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8},
            ],
        })
        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "success"
        assert len(data["updated"]) == 1
        assert data["updated"][0]["name"] == "RetrievalConfig.MMR_LAMBDA"
        assert data["updated"][0]["value"] == 0.8

    def test_batch_param_update(self, client):
        """批量参数更新"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8},
                {"name": "PipelineConfig.CHUNK_SIZE", "value": 100},
                {"name": "DocumentConfig.MAX_TABLE_DEPTH", "value": 5},
            ],
        })
        assert resp.status_code == 200
        assert len(resp.json()["updated"]) == 3

    def test_update_reflected_in_constants(self, client):
        """更新后 constants 立即反映新值"""
        from app.core.constants import RetrievalConfig

        client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.9},
            ],
        })
        assert RetrievalConfig.MMR_LAMBDA == 0.9

    def test_update_reflected_in_settings(self, client):
        """更新 Settings 参数后 get_settings() 反映新值"""
        from app.core.config import get_settings

        client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "Settings.llm_concurrency_limit", "value": 50},
            ],
        })
        s = get_settings()
        assert s.llm_concurrency_limit == 50

    def test_reject_unknown_param(self, client):
        """拒绝未知参数名"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.NON_EXISTENT", "value": 1},
            ],
        })
        assert resp.status_code == 400
        assert "未知或不可修改" in str(resp.json()["detail"])

    def test_reject_protected_param(self, client):
        """拒绝受保护的参数"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "Settings.db_password", "value": "hacked"},
            ],
        })
        assert resp.status_code == 400

    def test_reject_wrong_type(self, client):
        """拒绝类型错误的值"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": "not_a_number"},
            ],
        })
        assert resp.status_code == 400
        assert "类型错误" in str(resp.json()["detail"])

    def test_reject_out_of_range(self, client):
        """拒绝超出范围的值"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.SIMILARITY_GATE_THRESHOLD", "value": 5.0},
            ],
        })
        assert resp.status_code == 400
        assert "超过最大值" in str(resp.json()["detail"])

    def test_atomic_failure(self, client):
        """批量更新中任一参数失败，全部不应用"""
        from app.core.constants import RetrievalConfig

        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8},
                {"name": "RetrievalConfig.NON_EXISTENT", "value": 1},
            ],
        })
        assert resp.status_code == 400
        # 合法的也不应该被应用
        assert RetrievalConfig.MMR_LAMBDA == 0.6

    def test_reject_empty_parameters_list(self, client):
        """空参数列表返回 422"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [],
        })
        assert resp.status_code == 422

    def test_int_accepted_for_float_param(self, client):
        """int 值可赋给 float 参数"""
        resp = client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 1},
            ],
        })
        assert resp.status_code == 200


# ── POST /api/v1/config/parameters/reset ───────────────────


class TestResetParameters:
    """重置参数端点测试"""

    def test_reset_clears_overrides(self, client):
        """重置清除所有覆盖"""
        from app.core.constants import RetrievalConfig

        # 先设置覆盖
        client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8},
                {"name": "PipelineConfig.CHUNK_SIZE", "value": 100},
            ],
        })

        # 重置
        resp = client.post("/api/v1/config/parameters/reset")
        assert resp.status_code == 200
        assert resp.json()["cleared_count"] == 2

        # 验证恢复默认
        assert RetrievalConfig.MMR_LAMBDA == 0.6

    def test_reset_idempotent(self, client):
        """无覆盖时重置也返回成功"""
        resp = client.post("/api/v1/config/parameters/reset")
        assert resp.status_code == 200
        assert resp.json()["cleared_count"] == 0
        assert "默认值" in resp.json()["message"]

    def test_reset_reflected_in_get(self, client):
        """重置后 GET 显示全部未覆盖"""
        client.put("/api/v1/config/parameters", json={
            "parameters": [
                {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8},
            ],
        })
        client.post("/api/v1/config/parameters/reset")

        resp = client.get("/api/v1/config/parameters")
        for p in resp.json()["parameters"]:
            assert p["is_overridden"] is False
