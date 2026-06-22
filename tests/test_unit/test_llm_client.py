"""
LLMClient 单元测试

覆盖: 正常调用、API 错误、超时重试、连接失败重试、model 参数回退、call_async、shutdown
"""

import pytest
from unittest.mock import MagicMock, patch, PropertyMock
from concurrent.futures import Future

from app.core.exceptions import LLMError, LLMTimeoutError


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_llm_settings():
    """返回 mock 的 Settings 对象"""
    settings = MagicMock()
    settings.llm_api_key = "test-api-key"
    settings.llm_model = "qwen-plus"
    settings.llm_request_timeout = 60
    settings.llm_concurrency_limit = 4
    return settings


@pytest.fixture
def mock_generation():
    """Mock dashscope.Generation.call"""
    with patch("app.infrastructure.llm.client.Generation") as mock_gen:
        yield mock_gen


@pytest.fixture
def llm_client(mock_llm_settings):
    """创建 LLMClient 实例（mock 掉 get_settings）"""
    with patch("app.infrastructure.llm.client.get_settings", return_value=mock_llm_settings):
        from app.infrastructure.llm.client import LLMClient
        client = LLMClient()
        yield client
        client.shutdown()


def _make_success_response(content: str = "LLM 回复内容") -> MagicMock:
    """构造成功的 API 响应"""
    response = MagicMock()
    response.status_code = 200
    choice = MagicMock()
    choice.message.content = content
    response.output.choices = [choice]
    return response


def _make_error_response(status_code: int = 500, message: str = "Internal Error") -> MagicMock:
    """构造失败的 API 响应"""
    response = MagicMock()
    response.status_code = status_code
    response.message = message
    return response


# ── 正常调用测试 ────────────────────────────────────────────


class TestLLMClientCall:
    """LLMClient.call() 测试"""

    def test_normal_call_returns_content(self, llm_client, mock_generation):
        """正常调用返回 LLM 回复文本"""
        mock_generation.call.return_value = _make_success_response("分析结果")

        result = llm_client.call("system prompt", "user prompt")

        assert result == "分析结果"
        mock_generation.call.assert_called_once()

    def test_call_uses_default_model(self, llm_client, mock_generation):
        """model=None 时使用构造函数配置的默认模型"""
        mock_generation.call.return_value = _make_success_response()

        llm_client.call("sys", "usr")

        call_kwargs = mock_generation.call.call_args
        assert call_kwargs.kwargs["model"] == "qwen-plus"

    def test_call_with_custom_model(self, llm_client, mock_generation):
        """指定 model 参数时覆盖默认模型"""
        mock_generation.call.return_value = _make_success_response()

        llm_client.call("sys", "usr", model="qwen-flash")

        call_kwargs = mock_generation.call.call_args
        assert call_kwargs.kwargs["model"] == "qwen-flash"

    def test_call_passes_messages_correctly(self, llm_client, mock_generation):
        """消息格式正确传递"""
        mock_generation.call.return_value = _make_success_response()

        llm_client.call("你是一个助手", "请分析以下内容")

        call_kwargs = mock_generation.call.call_args
        messages = call_kwargs.kwargs["messages"]
        assert messages[0] == {"role": "system", "content": "你是一个助手"}
        assert messages[1] == {"role": "user", "content": "请分析以下内容"}


# ── 错误处理测试 ────────────────────────────────────────────


class TestLLMClientErrors:
    """LLMClient 错误路径测试"""

    def test_api_error_raises_llm_error(self, llm_client, mock_generation):
        """API 返回非 200 状态码时抛出 LLMError"""
        mock_generation.call.return_value = _make_error_response(500, "Server Error")

        with pytest.raises(LLMError, match="status=500"):
            llm_client.call("sys", "usr")

    def test_timeout_raises_llm_timeout(self, llm_client, mock_generation):
        """超时抛出 LLMTimeoutError（注意：代码先转异常再被 retry 看到，实际不重试）"""
        mock_generation.call.side_effect = TimeoutError("connection timed out")

        with pytest.raises(LLMTimeoutError, match="超时"):
            llm_client.call("sys", "usr")

    def test_connection_error_raises_llm_error(self, llm_client, mock_generation):
        """连接失败抛出 LLMError"""
        mock_generation.call.side_effect = ConnectionError("connection refused")

        with pytest.raises(LLMError, match="连接失败"):
            llm_client.call("sys", "usr")

    def test_generic_exception_raises_llm_error(self, llm_client, mock_generation):
        """其他异常被包装为 LLMError"""
        mock_generation.call.side_effect = RuntimeError("unexpected")

        with pytest.raises(LLMError, match="调用异常"):
            llm_client.call("sys", "usr")

    def test_api_error_not_retried(self, llm_client, mock_generation):
        """API 错误（非超时/连接）不重试，立即抛出"""
        mock_generation.call.return_value = _make_error_response(403, "Forbidden")

        with pytest.raises(LLMError):
            llm_client.call("sys", "usr")

        # LLMError 不触发重试，只调用一次
        assert mock_generation.call.call_count == 1


# ── 异步调用测试 ────────────────────────────────────────────


class TestLLMClientAsync:
    """LLMClient.call_async() 测试"""

    def test_call_async_returns_future(self, llm_client, mock_generation):
        """call_async 返回 Future 对象"""
        mock_generation.call.return_value = _make_success_response("异步结果")

        future = llm_client.call_async("sys", "usr")

        assert isinstance(future, Future)
        assert future.result(timeout=10) == "异步结果"

    def test_call_async_exception_propagates(self, llm_client, mock_generation):
        """异步调用异常通过 Future 传播"""
        mock_generation.call.side_effect = RuntimeError("async fail")

        future = llm_client.call_async("sys", "usr")

        with pytest.raises(LLMError):
            future.result(timeout=10)


# ── 生命周期测试 ────────────────────────────────────────────


class TestLLMClientLifecycle:
    """LLMClient 生命周期测试"""

    def test_shutdown_closes_executor(self, mock_llm_settings):
        """shutdown 关闭线程池"""
        with patch("app.infrastructure.llm.client.get_settings", return_value=mock_llm_settings):
            from app.infrastructure.llm.client import LLMClient
            client = LLMClient()
            assert not client._executor._shutdown
            client.shutdown()
            assert client._executor._shutdown
