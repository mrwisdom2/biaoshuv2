"""
异步任务数据访问对象 (Data Access Object)

封装 async_task 表的 CRUD 操作。
遵循现有 DAO 模式 (ReviewTaskDAO / RuleDAO)，使用 get_pool() 获取连接。
"""

from __future__ import annotations

import json
from typing import Any, Optional

from app.core.logger import logger
from app.infrastructure.db.pool import get_pool


class AsyncTaskDAO:
    """异步任务表 (async_task) 数据访问"""

    @staticmethod
    def create(
        task_id: str,
        task_type: str,
        params: Optional[dict] = None,
        total: int = 0,
    ) -> None:
        """创建一条 pending 状态的异步任务"""
        sql = """
            INSERT INTO async_task (task_id, task_type, status, progress, total, params, created_at, updated_at)
            VALUES (%s, %s, 'pending', 0, %s, %s, NOW(), NOW())
        """
        params_json = json.dumps(params, ensure_ascii=False) if params else None
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (task_id, task_type, total, params_json))
            conn.commit()
        logger.info("异步任务已创建: task_id=%s, type=%s", task_id, task_type)

    @staticmethod
    def update_status(
        task_id: str,
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        """更新任务状态"""
        if error_message is not None:
            sql = """
                UPDATE async_task
                SET status = %s, error_message = %s, updated_at = NOW()
                WHERE task_id = %s
            """
            params = (status, error_message[:5000], task_id)
        else:
            sql = """
                UPDATE async_task
                SET status = %s, updated_at = NOW()
                WHERE task_id = %s
            """
            params = (status, task_id)

        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
            conn.commit()
        logger.debug("异步任务状态更新: task_id=%s → %s", task_id, status)

    @staticmethod
    def update_progress(task_id: str, progress: int) -> None:
        """原子更新任务进度"""
        sql = """
            UPDATE async_task
            SET progress = %s, updated_at = NOW()
            WHERE task_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (progress, task_id))
            conn.commit()

    @staticmethod
    def complete(task_id: str, result: Optional[dict] = None) -> None:
        """标记任务完成，存储结果"""
        result_json = json.dumps(result, ensure_ascii=False) if result else None
        sql = """
            UPDATE async_task
            SET status = 'completed', progress = total, result = %s, updated_at = NOW()
            WHERE task_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (result_json, task_id))
            conn.commit()
        logger.info("异步任务已完成: task_id=%s", task_id)

    @staticmethod
    def fail(task_id: str, error_message: str) -> None:
        """标记任务失败"""
        sql = """
            UPDATE async_task
            SET status = 'failed', error_message = %s, updated_at = NOW()
            WHERE task_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (error_message[:5000], task_id))
            conn.commit()
        logger.error("异步任务已失败: task_id=%s, error=%s", task_id, error_message[:200])

    @staticmethod
    def get_by_task_id(task_id: str) -> Optional[dict[str, Any]]:
        """根据 task_id 查询任务记录"""
        sql = """
            SELECT task_id, task_type, status, progress, total,
                   params, result, error_message,
                   created_at, updated_at
            FROM async_task
            WHERE task_id = %s
        """
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, (task_id,))
                row = cursor.fetchone()
                if row is None:
                    return None
                # 解析 JSON 字段
                for field in ("params", "result"):
                    if row.get(field) and isinstance(row[field], str):
                        try:
                            row[field] = json.loads(row[field])
                        except (json.JSONDecodeError, TypeError):
                            pass
                return row

    @staticmethod
    def list_tasks(
        task_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """分页查询任务列表，支持 task_type 和 status 过滤"""
        conditions = []
        params: list[Any] = []

        if task_type:
            conditions.append("task_type = %s")
            params.append(task_type)
        if status:
            conditions.append("status = %s")
            params.append(status)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        sql = f"""
            SELECT task_id, task_type, status, progress, total,
                   params, result, error_message,
                   created_at, updated_at
            FROM async_task
            {where}
            ORDER BY created_at DESC
            LIMIT %s OFFSET %s
        """
        params.extend([limit, offset])

        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                rows = cursor.fetchall()
                for row in rows:
                    for field in ("params", "result"):
                        if row.get(field) and isinstance(row[field], str):
                            try:
                                row[field] = json.loads(row[field])
                            except (json.JSONDecodeError, TypeError):
                                pass
                return rows
