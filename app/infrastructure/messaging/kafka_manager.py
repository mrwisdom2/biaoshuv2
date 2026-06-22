"""
Kafka 消息队列管理模块 — 即时短连接模式

每次事件发布时临时实例化 KafkaProducer，执行完毕立即销毁。
不再在 Worker 启动时持有长驻连接，彻底消除：
  - 60 秒元数据卡死（max_block_ms=60000 → 3000）
  - 文件描述符泄漏（finally 兜底 close）
  - Kafka 故障污染业务状态（异常完全吞没）

当 KAFKA_ENABLE=false 时，静默跳过所有发布操作。
"""

from __future__ import annotations

import json
from typing import Any

from app.core.config import get_settings
from app.core.logger import logger


class KafkaManager:
    """Kafka 即时短连接发布管理器"""

    def __init__(self):
        settings = get_settings()
        self._enabled = settings.kafka_enable
        self._topic = settings.kafka_topic_review_events
        self._bootstrap_servers = settings.kafka_bootstrap_servers

        if self._enabled:
            logger.info(
                "Kafka 即时短连接模式已启用 (servers=%s, topic=%s)",
                self._bootstrap_servers,
                self._topic,
            )
        else:
            logger.info("Kafka 事件发布已禁用")

    def publish_event(
        self,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """
        即时短连接发布评审事件

        每次调用临时实例化 KafkaProducer，执行严格的
        send → flush → get → close 序列，随后立即销毁连接。
        所有异常在本方法内部被完全吞没，绝不向调用方传播。

        Args:
            event_type: 事件类型 ("task_completed" | "task_failed")
            payload: 事件数据
        """
        if not self._enabled:
            logger.debug("Kafka 事件已跳过 (disabled): %s", event_type)
            return

        producer = None
        logger.info(
            "临时初始化 Kafka Producer，准备发送事件: %s", event_type,
        )

        try:
            from kafka import KafkaProducer
            from kafka.errors import KafkaError

            # 1. 即时实例化，严格的 timeout 参数压碎任何潜在的长时间阻塞
            producer = KafkaProducer(
                bootstrap_servers=self._bootstrap_servers,
                max_block_ms=3000,        # 元数据获取最大阻塞 3 秒（默认 60 秒）
                request_timeout_ms=5000,  # 单次请求超时 5 秒
                retries=2,                # 内部重试 2 次
                value_serializer=lambda v: json.dumps(
                    v, ensure_ascii=False,
                ).encode("utf-8"),
            )

            event = {
                "event_type": event_type,
                **payload,
            }

            # 2. 异步投递，获取 Future 对象
            future = producer.send(self._topic, value=event)

            # 3. 强制刷盘：把内存缓冲区的数据推到网络链路
            #    不调用 flush 直接 close 会导致消息静默蒸发
            producer.flush(timeout=5)

            # 4. 等待 Broker 确认
            record_metadata = future.get(timeout=5)
            logger.info(
                "Kafka 事件发布成功: topic=%s, partition=%d, offset=%d",
                record_metadata.topic,
                record_metadata.partition,
                record_metadata.offset,
            )

        except Exception as ke:
            # 【防御】哪怕 Kafka 彻底瘫痪，也只打日志，
            # 绝对不向上抛出异常，不影响业务主流程
            logger.error(
                "Kafka 即时发布异常（已吞没）: event=%s, error=%s",
                event_type, ke,
            )
        finally:
            # 5. 【铁律】强行断开连接，释放 TCP Socket 和文件描述符
            if producer is not None:
                try:
                    producer.close(timeout=2)
                    logger.debug("Kafka 临时 Producer 连接已安全销毁释放")
                except Exception as ce:
                    logger.warning("销毁 Kafka Producer 失败: %s", ce)

    def close(self) -> None:
        """
        关闭管理器

        即时短连接模式下无持久化 Producer 需要关闭，
        保留方法签名以兼容 ReviewWorker._shutdown() 调用。
        """
        logger.debug("Kafka 即时短连接管理器 — 无持久化 Producer 需要关闭")
