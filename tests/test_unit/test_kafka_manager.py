"""
KafkaManager 单元测试 — 即时短连接模式

覆盖：
  - 即时 Producer 创建与销毁（每次 publish_event 一个完整生命周期）
  - flush-before-close 执行序列铁律
  - finally 兜底（KafkaError、flush 超时、未知异常均触发 close）
  - 异常完全吞没（绝不向调用方传播）
  - 超时参数验证（max_block_ms=3000, request_timeout_ms=5000, retries=2）
  - 禁用状态跳过
  - close() 为 no-op
"""

import pytest
from unittest.mock import MagicMock, patch, call


# ── Helpers ────────────────────────────────────────────────────


def _make_settings(kafka_enable=True, servers="localhost:9092"):
    settings = MagicMock()
    settings.kafka_enable = kafka_enable
    settings.kafka_bootstrap_servers = servers
    settings.kafka_topic_review_events = "test_topic"
    return settings


def _make_manager(kafka_enable=True, servers="localhost:9092"):
    """创建一个 KafkaManager，使用 mocked settings"""
    with patch(
        "app.infrastructure.messaging.kafka_manager.get_settings",
        return_value=_make_settings(kafka_enable=kafka_enable, servers=servers),
    ):
        from app.infrastructure.messaging.kafka_manager import KafkaManager
        return KafkaManager()


def _make_mock_producer():
    """创建一个 mock producer，send() 返回一个可用的 future"""
    mock_producer = MagicMock()
    mock_future = MagicMock()
    mock_metadata = MagicMock()
    mock_metadata.topic = "test_topic"
    mock_metadata.partition = 0
    mock_metadata.offset = 42
    mock_future.get.return_value = mock_metadata
    mock_producer.send.return_value = mock_future
    return mock_producer, mock_future


# ── 即时 Producer 生命周期测试 ─────────────────────────────────


class TestEphemeralProducerLifecycle:
    """每次 publish_event 调用都应完整走完 create → send → flush → get → close"""

    def test_publish_event_creates_and_destroys_producer(self):
        """每次 publish_event 实例化且仅实例化一次 KafkaProducer，close 被调用恰好一次"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()

        # KafkaProducer 是在 publish_event 内部局部 import 的，patch kafka 模块
        with patch("kafka.KafkaProducer", return_value=mock_producer) as mock_cls:
            mgr.publish_event("task_completed", {"task_id": "T1"})

            # 实例化恰好一次
            mock_cls.assert_called_once()
            # close 被调用恰好一次
            mock_producer.close.assert_called_once()

    def test_flush_called_before_close(self):
        """调用顺序必须是 send → flush → close（通过 call_args_list 验证相对顺序）"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_completed", {"task_id": "T1"})

        # 收集所有方法调用顺序
        method_calls = mock_producer.method_calls
        method_names = [c[0] for c in method_calls]

        # send 在 flush 之前
        send_idx = method_names.index("send")
        flush_idx = method_names.index("flush")
        close_idx = method_names.index("close")

        assert send_idx < flush_idx, f"send 应在 flush 之前，实际顺序: {method_names}"
        assert flush_idx < close_idx, f"flush 应在 close 之前，实际顺序: {method_names}"

    def test_flush_uses_timeout_5(self):
        """flush 必须带 timeout=5，防止无限等待"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_completed", {"task_id": "T1"})

        mock_producer.flush.assert_called_once_with(timeout=5)

    def test_future_get_called_after_flush(self):
        """future.get(timeout=5) 在 flush 之后被调用，确认 Broker ACK"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, mock_future = _make_mock_producer()

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_completed", {"task_id": "T1"})

        mock_future.get.assert_called_once_with(timeout=5)


# ── finally 兜底测试 ───────────────────────────────────────────


class TestFinallyGuaranteesClose:
    """无论中间哪一步失败，close() 都必须在 finally 中被调用"""

    def test_close_called_on_kafka_error(self):
        """send() 抛出 KafkaError 时，close() 仍然被调用"""
        from kafka.errors import KafkaError

        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()
        mock_producer.send.side_effect = KafkaError("broker unreachable")

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_failed", {"task_id": "T1"})

        mock_producer.close.assert_called_once()

    def test_close_called_on_flush_timeout(self):
        """flush() 抛出异常（超时）时，close() 仍然被调用"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()
        mock_producer.flush.side_effect = Exception("flush timeout")

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_completed", {"task_id": "T1"})

        mock_producer.close.assert_called_once()

    def test_close_called_on_future_get_failure(self):
        """future.get() 抛出异常时，close() 仍然被调用"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, mock_future = _make_mock_producer()
        mock_future.get.side_effect = Exception("get timeout")

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            mgr.publish_event("task_completed", {"task_id": "T1"})

        mock_producer.close.assert_called_once()

    def test_close_exception_does_not_propagate(self):
        """close() 自身抛出异常时，不向调用方传播"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()
        mock_producer.close.side_effect = RuntimeError("close failed")

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            # 必须正常返回，不抛异常
            mgr.publish_event("task_completed", {"task_id": "T1"})


# ── 异常完全吞没测试 ───────────────────────────────────────────


class TestExceptionSwallowing:
    """所有 Kafka 相关异常都不得向调用方传播"""

    def test_exception_does_not_propagate(self):
        """Producer 的每一个方法都抛异常，publish_event() 仍正常返回"""
        mgr = _make_manager(kafka_enable=True)

        # producer 所有方法都抛异常
        broken_producer = MagicMock()
        broken_producer.send.side_effect = RuntimeError("send exploded")
        broken_producer.flush.side_effect = RuntimeError("flush exploded")
        broken_producer.close.side_effect = RuntimeError("close exploded")

        with patch("kafka.KafkaProducer", return_value=broken_producer):
            # 必须正常返回，不抛出任何异常
            mgr.publish_event("task_failed", {"task_id": "T1"})

    def test_producer_instantiation_failure_does_not_propagate(self):
        """KafkaProducer() 构造函数本身抛异常时，不向调用方传播"""
        mgr = _make_manager(kafka_enable=True)

        with patch("kafka.KafkaProducer", side_effect=RuntimeError("broker down")):
            # 必须正常返回
            mgr.publish_event("task_completed", {"task_id": "T1"})

    def test_kafka_error_swallowed(self):
        """KafkaError（kafka-python 的原生异常）被完全吞没"""
        from kafka.errors import KafkaError

        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()
        mock_producer.send.side_effect = KafkaError("NOT_LEADER_FOR_PARTITION")

        with patch("kafka.KafkaProducer", return_value=mock_producer):
            # 不抛出
            mgr.publish_event("task_completed", {"task_id": "T1"})


# ── 超时参数验证测试 ───────────────────────────────────────────


class TestProducerTimeoutParameters:
    """KafkaProducer 实例化时必须携带严格的超时参数"""

    def test_producer_timeout_parameters(self):
        """max_block_ms=3000, request_timeout_ms=5000, retries=2"""
        mgr = _make_manager(kafka_enable=True, servers="mybroker:9092")
        mock_producer, _ = _make_mock_producer()

        with patch("kafka.KafkaProducer", return_value=mock_producer) as mock_cls:
            mgr.publish_event("task_completed", {"task_id": "T1"})

            mock_cls.assert_called_once()
            kwargs = mock_cls.call_args[1]

            assert kwargs["max_block_ms"] == 3000, (
                f"max_block_ms 应为 3000，实际: {kwargs.get('max_block_ms')}"
            )
            assert kwargs["request_timeout_ms"] == 5000, (
                f"request_timeout_ms 应为 5000，实际: {kwargs.get('request_timeout_ms')}"
            )
            assert kwargs["retries"] == 2, (
                f"retries 应为 2，实际: {kwargs.get('retries')}"
            )
            assert kwargs["bootstrap_servers"] == "mybroker:9092", (
                f"bootstrap_servers 应为 'mybroker:9092'，实际: {kwargs.get('bootstrap_servers')}"
            )

    def test_no_api_version_hardcoded(self):
        """不硬编码 api_version，让 kafka-python 自动协商"""
        mgr = _make_manager(kafka_enable=True)
        mock_producer, _ = _make_mock_producer()

        with patch("kafka.KafkaProducer", return_value=mock_producer) as mock_cls:
            mgr.publish_event("task_completed", {"task_id": "T1"})

            kwargs = mock_cls.call_args[1]
            assert "api_version" not in kwargs, (
                "不应硬编码 api_version，让 kafka-python 自动协商"
            )


# ── 禁用状态测试 ───────────────────────────────────────────────


class TestKafkaDisabled:
    """KAFKA_ENABLE=false 时，不触碰任何 Kafka 资源"""

    def test_disabled_skips_publish(self):
        """Kafka 禁用时，publish_event 不实例化 KafkaProducer"""
        mgr = _make_manager(kafka_enable=False)

        with patch("kafka.KafkaProducer") as mock_cls:
            mgr.publish_event("task_completed", {"task_id": "T1"})

            # KafkaProducer 从未被实例化
            mock_cls.assert_not_called()

    def test_disabled_manager_has_no_producer_attribute(self):
        """即时模式下 KafkaManager 不再持有 _producer 字段"""
        mgr = _make_manager(kafka_enable=False)

        assert not hasattr(mgr, "_producer") or mgr.__dict__.get("_producer") is None


# ── close() no-op 测试 ─────────────────────────────────────────


class TestKafkaClose:
    """close() 在即时短连接模式下为 no-op"""

    def test_close_is_noop(self):
        """close() 正常返回，不抛出异常"""
        mgr = _make_manager(kafka_enable=True)
        # 应正常返回
        mgr.close()

    def test_close_when_disabled(self):
        """禁用状态下 close 不报错"""
        mgr = _make_manager(kafka_enable=False)
        mgr.close()
