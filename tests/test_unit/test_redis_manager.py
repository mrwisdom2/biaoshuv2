"""
RedisManager 单元测试

覆盖: 正常发布/订阅、client 为 None 跳过、非 message 事件忽略、
      JSON 解析降级、ConnectionError 恢复、close 关闭
"""

import json
import pytest
from unittest.mock import MagicMock, patch, PropertyMock

pytest.importorskip("redis")
import redis

_RedisConnectionError = redis.ConnectionError


# ── Fixtures ────────────────────────────────────────────────


@pytest.fixture
def mock_redis_settings():
    settings = MagicMock()
    settings.redis_host = "localhost"
    settings.redis_port = 6379
    settings.redis_password = ""
    settings.redis_channel = "test_channel"
    return settings


@pytest.fixture
def mock_redis_client():
    """Mock redis.Redis 和 PubSub"""
    with patch("app.infrastructure.messaging.redis_manager.redis") as mock_redis_mod:
        mock_client = MagicMock()
        mock_pubsub = MagicMock()

        mock_redis_mod.Redis.return_value = mock_client
        mock_redis_mod.ConnectionError = _RedisConnectionError
        mock_client.pubsub.return_value = mock_pubsub
        mock_client.ping.return_value = True

        yield mock_redis_mod, mock_client, mock_pubsub


@pytest.fixture
def redis_manager(mock_redis_settings, mock_redis_client):
    """创建 RedisManager 实例"""
    with patch("app.infrastructure.messaging.redis_manager.get_settings",
               return_value=mock_redis_settings):
        from app.infrastructure.messaging.redis_manager import RedisManager
        return RedisManager()


# ── 发布测试 ────────────────────────────────────────────────


class TestRedisPublish:
    """RedisManager.publish() 测试"""

    def test_normal_publish(self, redis_manager, mock_redis_client):
        """正常发布 JSON 序列化消息"""
        _, mock_client, _ = mock_redis_client

        redis_manager.publish("test_ch", {"task_id": "T1"})

        mock_client.publish.assert_called_once()
        call_args = mock_client.publish.call_args
        assert call_args[0][0] == "test_ch"
        payload = json.loads(call_args[0][1])
        assert payload["task_id"] == "T1"

    def test_publish_client_none_skips(self, redis_manager):
        """client 为 None 时跳过发布"""
        redis_manager._client = None

        # 不应抛出
        redis_manager.publish("ch", {"msg": "test"})

    def test_publish_error_raises(self, redis_manager, mock_redis_client):
        """publish 异常被 re-raise"""
        _, mock_client, _ = mock_redis_client
        mock_client.publish.side_effect = RuntimeError("publish failed")

        with pytest.raises(RuntimeError, match="publish failed"):
            redis_manager.publish("ch", {"msg": "test"})


# ── 订阅测试 ────────────────────────────────────────────────


class TestRedisSubscribe:
    """RedisManager.subscribe() 测试"""

    def test_normal_subscribe_returns_message(self, redis_manager, mock_redis_client):
        """正常订阅返回解析后的消息字典"""
        _, _, mock_pubsub = mock_redis_client
        mock_pubsub.listen.return_value = iter([
            {"type": "message", "data": json.dumps({"task_id": "T1"})},
        ])

        result = redis_manager.subscribe("test_ch")

        assert result == {"task_id": "T1"}

    def test_subscribe_ignores_non_message_events(self, redis_manager, mock_redis_client):
        """跳过 subscribe/unsubscribe 确认事件"""
        _, _, mock_pubsub = mock_redis_client
        mock_pubsub.listen.return_value = iter([
            {"type": "subscribe", "data": None},
            {"type": "message", "data": json.dumps({"task_id": "T2"})},
        ])

        result = redis_manager.subscribe("test_ch")

        assert result == {"task_id": "T2"}

    def test_subscribe_json_parse_failure_fallback(self, redis_manager, mock_redis_client):
        """JSON 解析失败时降级为 {"raw": data}"""
        _, _, mock_pubsub = mock_redis_client
        mock_pubsub.listen.return_value = iter([
            {"type": "message", "data": "not-json-data"},
        ])

        result = redis_manager.subscribe("test_ch")

        assert result == {"raw": "not-json-data"}

    def test_subscribe_connection_error_resets_pubsub(self, redis_manager, mock_redis_client):
        """ConnectionError 时重置 _pubsub"""
        _, _, mock_pubsub = mock_redis_client
        mock_pubsub.listen.side_effect = _RedisConnectionError("connection lost")

        result = redis_manager.subscribe("test_ch")

        assert result is None
        assert redis_manager._pubsub is None

    def test_subscribe_generic_error_resets_pubsub(self, redis_manager, mock_redis_client):
        """其他异常也重置 _pubsub"""
        _, _, mock_pubsub = mock_redis_client
        mock_pubsub.listen.side_effect = RuntimeError("unexpected")

        result = redis_manager.subscribe("test_ch")

        assert result is None
        assert redis_manager._pubsub is None

    def test_subscribe_client_none_returns_none(self, redis_manager):
        """client 为 None 时返回 None"""
        redis_manager._client = None

        result = redis_manager.subscribe("test_ch")

        assert result is None


# ── 关闭测试 ────────────────────────────────────────────────


class TestRedisClose:
    """RedisManager.close() 测试"""

    def test_close_closes_pubsub_and_client(self, redis_manager, mock_redis_client):
        """close 依次关闭 pubsub 和 client"""
        _, mock_client, mock_pubsub = mock_redis_client
        # 先触发 subscribe 创建 pubsub
        mock_pubsub.listen.return_value = iter([])
        redis_manager._pubsub = mock_pubsub

        redis_manager.close()

        mock_pubsub.unsubscribe.assert_called_once()
        mock_pubsub.close.assert_called_once()
        mock_client.close.assert_called_once()

    def test_close_pubsub_error_doesnt_block(self, redis_manager, mock_redis_client):
        """pubsub 关闭失败不影响 client 关闭"""
        _, mock_client, mock_pubsub = mock_redis_client
        mock_pubsub.unsubscribe.side_effect = RuntimeError("pubsub close fail")
        redis_manager._pubsub = mock_pubsub

        # 不应抛出
        redis_manager.close()

        mock_client.close.assert_called_once()

    def test_close_when_no_pubsub(self, redis_manager, mock_redis_client):
        """未订阅时 close 不报错"""
        _, mock_client, _ = mock_redis_client
        redis_manager._pubsub = None

        redis_manager.close()

        mock_client.close.assert_called_once()
