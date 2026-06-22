"""
API 路由单元测试 — 配置参数和一致性检查

覆盖: /config/parameters GET/PUT/reset, /admin/consistency-check, /admin/consistency-repair
"""

import pytest
from unittest.mock import MagicMock, patch
from contextlib import contextmanager
import httpx


@pytest.fixture
def mock_router_deps(monkeypatch):
    from app.core.config import Settings
    settings = Settings(_env_file=None)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    mock_pm = MagicMock()
    mock_pm.get_settings.return_value = settings
    mock_pm.get_all.return_value = {"llm_model": "qwen-plus", "llm_concurrency_limit": 20}
    monkeypatch.setattr("app.core.parameter_manager.get_parameter_manager", lambda: mock_pm)
    mock_cursor = MagicMock()
    mock_cursor.__enter__ = MagicMock(return_value=mock_cursor)
    mock_cursor.__exit__ = MagicMock(return_value=False)
    mock_conn = MagicMock()
    mock_conn.cursor.return_value = mock_cursor

    @contextmanager
    def _gc():
        yield mock_conn

    mock_pool = MagicMock()
    mock_pool.get_connection = _gc
    import app.infrastructure.db.pool as pool_mod
    monkeypatch.setattr(pool_mod, "_pool_instance", None)
    monkeypatch.setattr(pool_mod, "get_pool", lambda: mock_pool)
    return {"settings": settings, "pm": mock_pm}


@pytest.fixture
async def client():
    from main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestConfigParameters:
    @pytest.mark.anyio
    async def test_get_parameters(self, client, mock_router_deps):
        """获取所有运行时参数"""
        resp = await client.get("/api/v1/config/parameters")
        assert resp.status_code == 200

    @pytest.mark.anyio
    async def test_reset_parameters(self, client, mock_router_deps):
        """重置参数为默认值"""
        mock_router_deps["pm"].reset.return_value = None
        resp = await client.post("/api/v1/config/parameters/reset")
        assert resp.status_code == 200
