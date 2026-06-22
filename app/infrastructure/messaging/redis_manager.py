"""
Redis 消息通知管理模块

封装 Redis Pub/Sub、List 队列、Hash 缓存，实现:
- API 到 Worker 的即时任务通知 (Pub/Sub)
- 规则任务队列分发 (List: LPUSH/BRPOP)
- 任务进度缓存 (Hash: HSET/HGETALL + TTL)
"""

from __future__ import annotations

import json
from typing import Any, Optional

import redis

from app.core.config import get_settings
from app.core.logger import logger

# 进度缓存 TTL: 24 小时
_PROGRESS_TTL = 86400


class RedisManager:
    """Redis 管理器 — Pub/Sub 通知 + List 队列 + Hash 进度缓存"""

    def __init__(self):
        settings = get_settings()
        self._host = settings.redis_host
        self._port = settings.redis_port
        self._password = settings.redis_password or None
        self._channel = settings.redis_channel
        self._client: Optional[redis.Redis] = None
        self._pubsub: Optional[redis.client.PubSub] = None

        self._connect()

    def _connect(self) -> None:
        """根据配置创建 Redis 连接"""
        try:
            self._client = redis.Redis(
                host=self._host,
                port=self._port,
                password=self._password,
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
            )
            # 验证连接
            self._client.ping()
            logger.info(
                "Redis 连接成功 (host=%s, port=%d)",
                self._host,
                self._port,
            )
        except Exception as e:
            logger.error("Redis 连接失败: %s", e)
            raise

    def publish(self, channel: str, message: dict[str, Any]) -> None:
        """
        发布消息到指定频道

        Args:
            channel: 频道名称
            message: 消息字典，将被 JSON 序列化后发送
        """
        if self._client is None:
            logger.warning("Redis 未连接，跳过 publish")
            return

        try:
            payload = json.dumps(message, ensure_ascii=False)
            self._client.publish(channel, payload)
            logger.debug("Redis 消息已发布: channel=%s, message=%s", channel, message)
        except Exception as e:
            logger.warning("Redis publish 失败: channel=%s, error=%s", channel, e)
            raise

    def subscribe(self, channel: str) -> Optional[dict[str, Any]]:
        """
        阻塞式订阅指定频道，等待下一条消息

        Args:
            channel: 频道名称

        Returns:
            解析后的消息字典，连接异常时返回 None
        """
        if self._client is None:
            logger.error("Redis 未连接，无法 subscribe")
            return None

        try:
            if self._pubsub is None:
                self._pubsub = self._client.pubsub()
                self._pubsub.subscribe(channel)
                logger.info("Redis 已订阅频道: %s", channel)

            # 阻塞等待消息
            for message in self._pubsub.listen():
                if message["type"] == "message":
                    data = message["data"]
                    try:
                        parsed = json.loads(data)
                    except (json.JSONDecodeError, TypeError):
                        parsed = {"raw": data}
                    logger.debug("Redis 收到消息: %s", parsed)
                    return parsed

        except redis.ConnectionError as e:
            logger.error("Redis 连接断开: %s", e)
            self._pubsub = None
            return None
        except Exception as e:
            logger.error("Redis subscribe 异常: %s", e)
            self._pubsub = None
            return None

        return None

    # ── List 队列操作 (规则任务分发) ─────────────────────────

    def enqueue(self, queue_key: str, task_id: str) -> None:
        """
        将 task_id 推入 Redis List 队列 (LPUSH)

        Args:
            queue_key: 队列 key 名称
            task_id: 任务 ID
        """
        if self._client is None:
            logger.warning("Redis 未连接，跳过 enqueue")
            return

        try:
            self._client.lpush(queue_key, task_id)
            logger.debug("任务已入队: queue=%s, task_id=%s", queue_key, task_id)
        except Exception as e:
            logger.error("Redis enqueue 失败: queue=%s, error=%s", queue_key, e)
            raise

    def dequeue(self, queue_key: str, timeout: int = 5) -> Optional[str]:
        """
        从 Redis List 队列阻塞式取出 task_id (BRPOP)

        Args:
            queue_key: 队列 key 名称
            timeout: 阻塞等待秒数，0 表示无限等待

        Returns:
            task_id 字符串，超时返回 None
        """
        if self._client is None:
            logger.error("Redis 未连接，无法 dequeue")
            return None

        try:
            result = self._client.brpop(queue_key, timeout=timeout)
            if result is None:
                return None  # 超时
            # result 格式: (queue_key, value)
            _, task_id = result
            logger.debug("任务已出队: queue=%s, task_id=%s", queue_key, task_id)
            return task_id
        except redis.ConnectionError as e:
            logger.error("Redis 连接断开 (dequeue): %s", e)
            return None
        except Exception as e:
            logger.error("Redis dequeue 异常: %s", e)
            return None

    # ── Hash 进度缓存操作 ────────────────────────────────────

    def set_task_progress(self, task_id: str, data: dict[str, Any]) -> None:
        """
        缓存任务进度到 Redis Hash，设置 24h TTL

        Args:
            task_id: 任务 ID
            data: 进度数据字典 (status, progress, total 等)
        """
        if self._client is None:
            return

        key = f"task_progress:{task_id}"
        try:
            # 将所有值转为字符串存储
            str_data = {k: json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
                        for k, v in data.items()}
            self._client.hset(key, mapping=str_data)
            self._client.expire(key, _PROGRESS_TTL)
        except Exception as e:
            logger.warning("Redis set_task_progress 失败: task_id=%s, error=%s", task_id, e)

    def get_task_progress(self, task_id: str) -> Optional[dict[str, Any]]:
        """
        从 Redis Hash 读取任务进度缓存

        Args:
            task_id: 任务 ID

        Returns:
            进度数据字典，缓存未命中返回 None
        """
        if self._client is None:
            return None

        key = f"task_progress:{task_id}"
        try:
            raw = self._client.hgetall(key)
            if not raw:
                return None
            # 尝试反序列化 JSON 值
            result = {}
            for k, v in raw.items():
                try:
                    result[k] = json.loads(v)
                except (json.JSONDecodeError, TypeError):
                    result[k] = v
            return result
        except Exception as e:
            logger.warning("Redis get_task_progress 失败: task_id=%s, error=%s", task_id, e)
            return None

    def close(self) -> None:
        """关闭订阅和连接"""
        if self._pubsub:
            try:
                self._pubsub.unsubscribe()
                self._pubsub.close()
                logger.info("Redis PubSub 已关闭")
            except Exception as e:
                logger.warning("Redis PubSub 关闭失败: %s", e)
            self._pubsub = None

        if self._client:
            try:
                self._client.close()
                logger.info("Redis 连接已关闭")
            except Exception as e:
                logger.warning("Redis 连接关闭失败: %s", e)
            self._client = None
