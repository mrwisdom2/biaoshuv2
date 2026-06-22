"""
API 路由单元测试 — 上传、审查任务提交/状态/下载

覆盖: /upload, /review/submit, /review/{id}/status, /review/{id}/download,
      /review/{id}/download-json
"""

import json
import pytest
from unittest.mock import MagicMock, patch, AsyncMock
from contextlib import contextmanager
import httpx


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_router_deps(monkeypatch):
    """Mock 路由层的通用外部依赖"""
    from app.core.config import Settings
    settings = Settings(_env_file=None)

    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(
        "app.core.parameter_manager.get_parameter_manager",
        lambda: type("PM", (), {"get_settings": lambda: settings})(),
    )

    # Mock pool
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

    return {"settings": settings, "cursor": mock_cursor, "conn": mock_conn, "pool": mock_pool}


@pytest.fixture
async def client():
    """创建 httpx 异步测试客户端"""
    from main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ── /review/submit 测试 ────────────────────────────────────


class TestSubmitReview:
    @pytest.mark.anyio
    async def test_submit_success(self, client, mock_router_deps):
        """正常提交审查任务"""
        mock_ctx = MagicMock()
        with patch("app.api.router.ReviewContextFactory", return_value=mock_ctx), \
             patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.create_task.return_value = None

            resp = await client.post("/api/v1/review/submit", json={
                "document_id": "D1", "lib_type": "technical"
            })

            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "pending"
            assert "task_id" in data

    @pytest.mark.anyio
    async def test_submit_invalid_lib_type(self, client, mock_router_deps):
        """无效 lib_type 返回 400"""
        mock_factory = MagicMock()
        mock_factory.create.side_effect = ValueError("invalid lib_type")
        with patch("app.api.router.ReviewContextFactory", return_value=mock_factory):
            resp = await client.post("/api/v1/review/submit", json={
                "document_id": "D1", "lib_type": "invalid"
            })
            assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_submit_redis_failure_no_block(self, client, mock_router_deps):
        """Redis 通知失败不阻塞任务创建"""
        pytest.importorskip("redis")
        mock_ctx = MagicMock()
        with patch("app.api.router.ReviewContextFactory", return_value=mock_ctx), \
             patch("app.api.router.ReviewTaskDAO") as mock_dao, \
             patch("app.infrastructure.messaging.redis_manager.RedisManager") as mock_rm:
            mock_dao.create_task.return_value = None
            mock_rm.return_value.publish.side_effect = RuntimeError("redis down")

            resp = await client.post("/api/v1/review/submit", json={
                "document_id": "D1", "lib_type": "technical"
            })

            assert resp.status_code == 200


# ── /review/{id}/status 测试 ───────────────────────────────


class TestTaskStatus:
    @pytest.mark.anyio
    async def test_status_found(self, client, mock_router_deps):
        """查询存在的任务"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.get_task.return_value = {
                "task_id": "T1", "document_id": "D1", "lib_type": "technical",
                "status": "completed", "stats_json": '{"total": 10}',
                "error_message": None,
            }

            resp = await client.get("/api/v1/review/T1/status")

            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "completed"
            assert data["stats"]["total"] == 10

    @pytest.mark.anyio
    async def test_status_not_found(self, client, mock_router_deps):
        """查询不存在的任务返回 404"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.get_task.return_value = None

            resp = await client.get("/api/v1/review/T999/status")

            assert resp.status_code == 404


# ── /review/{id}/download 测试 ─────────────────────────────


class TestDownload:
    @pytest.mark.anyio
    async def test_download_completed(self, client, mock_router_deps):
        """下载已完成任务的结果"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao, \
             patch("app.infrastructure.storage.oss_manager.OSSManager") as mock_oss:
            mock_dao.get_task.return_value = {
                "task_id": "T1", "status": "completed",
                "result_oss_key": "results/T1.docx",
            }
            mock_oss.return_value.generate_signed_url.return_value = "https://signed-url"

            resp = await client.get("/api/v1/review/T1/download")

            assert resp.status_code == 200
            assert "signed-url" in resp.json()["download_url"]

    @pytest.mark.anyio
    async def test_download_not_completed(self, client, mock_router_deps):
        """任务未完成返回 400"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.get_task.return_value = {"task_id": "T1", "status": "processing"}

            resp = await client.get("/api/v1/review/T1/download")

            assert resp.status_code == 400

    @pytest.mark.anyio
    async def test_download_task_not_found(self, client, mock_router_deps):
        """任务不存在返回 404"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.get_task.return_value = None

            resp = await client.get("/api/v1/review/T999/download")

            assert resp.status_code == 404

    @pytest.mark.anyio
    async def test_download_empty_oss_key(self, client, mock_router_deps):
        """result_oss_key 为空返回 404"""
        with patch("app.api.router.ReviewTaskDAO") as mock_dao:
            mock_dao.get_task.return_value = {
                "task_id": "T1", "status": "completed", "result_oss_key": "",
            }

            resp = await client.get("/api/v1/review/T1/download")

            assert resp.status_code == 404
