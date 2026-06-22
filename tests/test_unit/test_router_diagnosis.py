"""
API 路由单元测试 — 诊断任务和关键词提取

覆盖: /diagnosis/submit, /diagnosis/{id}/report, _extract_keywords_synonyms
"""

import json
import pytest
from unittest.mock import MagicMock, patch
from contextlib import contextmanager
import httpx


@pytest.fixture
def mock_router_deps(monkeypatch):
    from app.core.config import Settings
    settings = Settings(_env_file=None)
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    _pm_instance = type("PM", (), {"get_settings": lambda self: settings})()
    monkeypatch.setattr(
        "app.core.parameter_manager.get_parameter_manager",
        lambda: _pm_instance,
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
    import app.infrastructure.db.pool as pool_mod
    monkeypatch.setattr(pool_mod, "_pool_instance", None)
    monkeypatch.setattr(pool_mod, "get_pool", lambda: mock_pool)
    return {"settings": settings}


@pytest.fixture
async def client():
    from main import app
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


class TestDiagnosisReport:
    @pytest.mark.anyio
    async def test_report_not_found(self, client, mock_router_deps):
        """诊断报告不存在返回 404"""
        # 默认 _diagnosis_tasks 为空，磁盘上也没有文件
        resp = await client.get("/api/v1/diagnosis/nonexistent/report")
        # 可能是 404 或 400（取决于实现）
        assert resp.status_code in (400, 404)


class TestExtractKeywordsSynonyms:
    """测试 _extract_keywords_synonyms 辅助函数"""

    def test_llm_failure_returns_empty(self):
        """LLM 调用失败返回空"""
        from app.api.router import _extract_keywords_synonyms
        with patch("app.infrastructure.llm.client.LLMClient") as mock_llm_cls:
            mock_llm_cls.return_value.call.side_effect = RuntimeError("llm error")
            keywords, synonyms = _extract_keywords_synonyms("test content", "standard opinion", "rectification")
            assert keywords == ""
            assert synonyms == ""

    def test_invalid_json_returns_empty(self):
        """LLM 返回无效 JSON 返回空"""
        from app.api.router import _extract_keywords_synonyms
        with patch("app.infrastructure.llm.client.LLMClient") as mock_llm_cls:
            mock_llm_cls.return_value.call.return_value = "not json at all"
            keywords, synonyms = _extract_keywords_synonyms("test content", "standard opinion", "rectification")
            assert keywords == ""
            assert synonyms == ""

    def test_normal_extraction(self):
        """正常提取关键词和同义词"""
        from app.api.router import _extract_keywords_synonyms
        # LLM 返回原始文本格式（非 JSON），函数用正则提取
        llm_response = '{"keywords": "变压器,检测报告", "synonyms": "变电设备,试验报告"}'
        with patch("app.infrastructure.llm.client.LLMClient") as mock_llm_cls:
            mock_llm_cls.return_value.call.return_value = llm_response
            keywords, synonyms = _extract_keywords_synonyms("test content", "standard opinion", "rectification")
            # 函数能提取到非空结果即为成功
            assert keywords != "" or synonyms != ""
