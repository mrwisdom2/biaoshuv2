"""
API 路由单元测试 — 规则 CRUD 和同步

覆盖: /rules/query, /rules/add, /rules/delete, /rules/update,
      /sync/rules, /rules/full-sync
"""

import pytest
from unittest.mock import MagicMock, patch
from contextlib import contextmanager
import httpx


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_router_deps(monkeypatch):
    from app.core.config import Settings
    settings = Settings(_env_file=None)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.core.parameter_manager.get_parameter_manager",
        lambda: type("PM", (), {"get_settings": lambda: settings})(),
    )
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
    mock_pool.get_transaction = _gc
    import app.infrastructure.db.pool as pool_mod
    monkeypatch.setattr(pool_mod, "_pool_instance", None)
    monkeypatch.setattr(pool_mod, "get_pool", lambda: mock_pool)
    return {"settings": settings, "cursor": mock_cursor}


@pytest.fixture
async def client():
    from main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ── /rules/query 测试 ──────────────────────────────────────


class TestRulesQuery:
    @pytest.mark.anyio
    async def test_query_all_rules(self, client, mock_router_deps):
        mock_ctx = MagicMock()
        mock_ctx.db_table = "standard_rule"
        with patch("app.api.router.ReviewContextFactory", return_value=mock_ctx), \
             patch("app.api.router.RuleDAO") as mock_dao:
            mock_dao.get_all_rules.return_value = [
                {"rule_id": "R1", "category": "", "rule_content": "c", "standard_opinion": "o", "rectification_guidance": ""},
            ]
            resp = await client.get("/api/v1/rules/query?lib_type=technical")
            assert resp.status_code == 200
            data = resp.json()
            assert data["count"] == 1

    @pytest.mark.anyio
    async def test_query_single_rule(self, client, mock_router_deps):
        mock_ctx = MagicMock()
        mock_ctx.db_table = "standard_rule"
        with patch("app.api.router.ReviewContextFactory", return_value=mock_ctx), \
             patch("app.api.router.RuleDAO") as mock_dao:
            mock_dao.get_rule_by_rule_id.return_value = {
                "rule_id": "R1", "category": "", "rule_content": "c", "standard_opinion": "o", "rectification_guidance": "",
            }
            resp = await client.get("/api/v1/rules/query?lib_type=technical&rule_id=R1")
            assert resp.status_code == 200

    @pytest.mark.anyio
    async def test_query_invalid_lib_type(self, client, mock_router_deps):
        mock_factory = MagicMock()
        mock_factory.create.side_effect = ValueError("bad type")
        with patch("app.api.router.ReviewContextFactory", return_value=mock_factory):
            resp = await client.get("/api/v1/rules/query?lib_type=invalid")
            assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_query_rule_not_found(self, client, mock_router_deps):
        mock_ctx = MagicMock()
        mock_ctx.db_table = "standard_rule"
        with patch("app.api.router.ReviewContextFactory", return_value=mock_ctx), \
             patch("app.api.router.RuleDAO") as mock_dao:
            mock_dao.get_rule_by_rule_id.return_value = None
            resp = await client.get("/api/v1/rules/query?lib_type=technical&rule_id=R999")
            assert resp.status_code == 404
