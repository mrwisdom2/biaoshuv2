"""
Kafka 消息队列管理模块

封装 Kafka 生产者，将评审流转状态作为事件异步发布。
当 KAFKA_ENABLE=false 时，静默跳过所有发布操作。
"""

from __future__ import annotations

import json
from typing import Any, Optional

from app.core.config import get_settings
from app.core.exceptions import MessagingError
from app.core.logger import logger


class KafkaManager:
    """Kafka 事件发布管理器"""

    def __init__(self):
        settings = get_settings()
        self._enabled = settings.kafka_enable
        self._topic = settings.kafka_topic_review_events
        self._producer = None

        if self._enabled:
            try:
                from kafka import KafkaProducer

                self._producer = KafkaProducer(
                    bootstrap_servers=settings.kafka_bootstrap_servers,
                    value_serializer=lambda v: json.dumps(
                        v, ensure_ascii=False
                    ).encode("utf-8"),
                    retries=3,
                )
                logger.info(
                    "Kafka 生产者已初始化 (servers=%s, topic=%s)",
                    settings.kafka_bootstrap_servers,
                    self._topic,
                )
            except Exception as e:
                logger.warning("Kafka 初始化失败，事件发布将被禁用: %s", e)
                self._enabled = False
        else:
            logger.info("Kafka 事件发布已禁用")

    def publish_event(
        self,
        event_type: str,
        payload: dict[str, Any],
    ) -> None:
        """
        发布评审事件

        Args:
            event_type: 事件类型 ("task_completed" | "task_failed")
            payload: 事件数据
        """
        if not self._enabled or self._producer is None:
            logger.debug("Kafka 事件已跳过 (disabled): %s", event_type)
            return

        try:
            event = {
                "event_type": event_type,
                **payload,
            }
            future = self._producer.send(self._topic, value=event)
            # 异步发送，不阻塞主流程
            future.add_callback(self._on_send_success)
            future.add_errback(self._on_send_error)
            logger.debug("Kafka 事件已发送: %s", event_type)

        except Exception as e:
            # Kafka 发布失败不应影响主流程
            logger.warning("Kafka 事件发布失败: %s, error=%s", event_type, e)

    @staticmethod
    def _on_send_success(record_metadata: Any) -> None:
        """发送成功回调"""
        logger.debug(
            "Kafka 消息发送成功: topic=%s, partition=%d, offset=%d",
            record_metadata.topic,
            record_metadata.partition,
            record_metadata.offset,
        )

    @staticmethod
    def _on_send_error(error: Exception) -> None:
        """发送失败回调"""
        logger.warning("Kafka 消息发送失败: %s", error)

    def close(self) -> None:
        """关闭生产者连接"""
        if self._producer:
            try:
                self._producer.flush(timeout=5)
                self._producer.close(timeout=5)
                logger.info("Kafka 生产者已关闭")
            except Exception as e:
                logger.warning("Kafka 关闭失败: %s", e)
