"""
异步任务队列服务层

编排任务创建、入队、进度查询的完整流程。
API 端调用 submit_task() 提交任务，Worker 端通过 Redis 队列消费。
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from app.core.config import get_settings
from app.core.logger import logger
from app.infrastructure.db.async_task_dao import AsyncTaskDAO
from app.infrastructure.messaging.redis_manager import RedisManager


class TaskQueueService:
    """异步任务队列服务 — 连接 API 与 Worker 的桥梁"""

    def __init__(self, redis_manager: RedisManager):
        self._redis = redis_manager
        self._queue_key = get_settings().redis_queue_key

    def submit_task(
        self,
        task_type: str,
        params: Optional[dict] = None,
        total: int = 0,
    ) -> str:
        """
        提交异步任务

        流程:
        1. 生成 UUID task_id
        2. 写入 MySQL async_task 表 (status=pending)
        3. 推入 Redis List 队列
        4. 写入 Redis 进度缓存

        Returns:
            task_id: 任务唯一标识
        """
        task_id = str(uuid.uuid4())

        # 持久化到 MySQL
        AsyncTaskDAO.create(
            task_id=task_id,
            task_type=task_type,
            params=params,
            total=total,
        )

        # 推入 Redis 队列
        self._redis.enqueue(self._queue_key, task_id)

        # 写入进度缓存 (供快速查询)
        self._redis.set_task_progress(task_id, {
            "task_id": task_id,
            "task_type": task_type,
            "status": "pending",
            "progress": 0,
            "total": total,
        })

        logger.info(
            "异步任务已提交: task_id=%s, type=%s, total=%d",
            task_id, task_type, total,
        )
        return task_id

    def get_task_status(self, task_id: str) -> Optional[dict[str, Any]]:
        """
        查询任务状态和进度

        MySQL 为权威数据源，Redis 缓存仅用于加速已完成/已失败的任务。
        处理中 (pending/processing) 的任务每次都回查 MySQL 以确保实时性。

        Returns:
            包含 task_id, task_type, status, progress, total,
            progress_percent, result/error_message 的字典;
            任务不存在时返回 None
        """
        # 1. 尝试 Redis 缓存 (仅信任终态: completed/failed)
        cached = self._redis.get_task_progress(task_id)
        if cached and cached.get("status") in ("completed", "failed"):
            return self._enrich_status(cached)

        # 2. 回退到 MySQL (权威数据源)
        task = AsyncTaskDAO.get_by_task_id(task_id)
        if task is None:
            return None

        # 3. 回填 Redis 缓存
        self._redis.set_task_progress(task_id, {
            "task_id": task["task_id"],
            "task_type": task["task_type"],
            "status": task["status"],
            "progress": task["progress"],
            "total": task["total"],
        })

        return self._enrich_status(task)

    def list_tasks(
        self,
        task_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """查询任务列表（分页）"""
        tasks = AsyncTaskDAO.list_tasks(
            task_type=task_type,
            status=status,
            limit=limit,
            offset=offset,
        )
        return [self._enrich_status(t) for t in tasks]

    def update_task_progress(self, task_id: str, progress: int) -> None:
        """
        更新任务进度（Worker 端调用）

        同时更新 Redis 缓存和 MySQL。
        """
        # MySQL
        AsyncTaskDAO.update_progress(task_id, progress)

        # Redis 缓存
        task = AsyncTaskDAO.get_by_task_id(task_id)
        if task:
            self._redis.set_task_progress(task_id, {
                "task_id": task_id,
                "task_type": task["task_type"],
                "status": task["status"],
                "progress": progress,
                "total": task["total"],
            })

    @staticmethod
    def _enrich_status(task: dict[str, Any]) -> dict[str, Any]:
        """为任务状态添加 progress_percent 字段"""
        total = task.get("total", 0)
        progress = task.get("progress", 0)

        if total > 0:
            pct = round((progress / total) * 100, 1)
        else:
            pct = 0.0

        result = {
            "task_id": task.get("task_id", ""),
            "task_type": task.get("task_type", ""),
            "status": task.get("status", ""),
            "progress": progress,
            "total": total,
            "progress_percent": pct,
        }

        # 已完成的任务附带 result
        if task.get("result") is not None:
            result["result"] = task["result"]

        # 失败的任务附带 error_message
        if task.get("error_message"):
            result["error_message"] = task["error_message"]

        return result
