"""
数据库连接池模块

基于 pymysql + DBUtils.PooledDB 实现连接池管理。
最大连接数由 DB_POOL_MAX_CONNECTIONS 环境变量控制。
"""

import time
from contextlib import contextmanager
from typing import Generator

import pymysql
from dbutils.pooled_db import PooledDB

from app.core.config import get_settings
from app.core.exceptions import DatabaseError
from app.core.logger import logger


class ConnectionPool:
    """MySQL 连接池封装"""

    def __init__(self):
        settings = get_settings()
        self._pool = PooledDB(
            creator=pymysql,
            maxconnections=settings.db_pool_max_connections,
            mincached=2,
            maxcached=10,
            blocking=True,
            maxusage=None,
            setsession=["SET AUTOCOMMIT = 1"],
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password,
            database=settings.db_name,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
        )
        logger.info(
            "数据库连接池已初始化 (max=%d)",
            settings.db_pool_max_connections,
        )

    @contextmanager
    def get_connection(self) -> Generator:
        """
        获取数据库连接的上下文管理器

        使用方式:
            with pool.get_connection() as conn:
                with conn.cursor() as cursor:
                    cursor.execute(sql)

        防死锁铁律: 严禁在 with 块内发起 LLM 请求或 Qdrant 检索。
        """
        conn = None
        try:
            conn = self._pool.connection()
            yield conn
        except pymysql.Error as e:
            raise DatabaseError(
                f"数据库操作失败: {e}",
                detail=str(e),
            ) from e
        finally:
            if conn:
                conn.close()

    @contextmanager
    def get_transaction(self) -> Generator:
        """
        获取带事务的数据库连接

        自动 commit / rollback。
        使用 START TRANSACTION 开启事务，不影响连接池的 autocommit 设置。
        """
        conn = None
        try:
            conn = self._pool.connection()
            with conn.cursor() as cur:
                cur.execute("START TRANSACTION")
            yield conn
            with conn.cursor() as cur:
                cur.execute("COMMIT")
        except Exception:
            if conn:
                try:
                    with conn.cursor() as cur:
                        cur.execute("ROLLBACK")
                except Exception:
                    pass
            raise
        finally:
            if conn:
                conn.close()


# 全局连接池单例
_pool_instance: ConnectionPool | None = None


def get_pool() -> ConnectionPool:
    """获取全局连接池单例（带指数退避重试）"""
    global _pool_instance
    if _pool_instance is None:
        max_attempts = 10
        delay = 2
        for attempt in range(1, max_attempts + 1):
            try:
                _pool_instance = ConnectionPool()
                return _pool_instance
            except Exception as e:
                if attempt == max_attempts:
                    raise RuntimeError(
                        f"MySQL连接失败，已重试{max_attempts}次: {e}"
                    ) from e
                logger.warning(
                    "MySQL连接失败 (%d/%d): %s, %ds后重试",
                    attempt, max_attempts, e, delay,
                )
                time.sleep(delay)
                delay = min(delay * 2, 30)
    return _pool_instance


# ── 外部数据库连接池 ──────────────────────────────────────────


class ExternalConnectionPool:
    """外部业务系统数据库连接池"""

    def __init__(self):
        settings = get_settings()
        if not settings.ext_db_host:
            raise DatabaseError(
                "外部数据库未配置: 请在 .env 中设置 EXT_DB_HOST 等参数",
            )
        self._pool = PooledDB(
            creator=pymysql,
            maxconnections=5,
            mincached=1,
            maxcached=3,
            blocking=True,
            maxusage=None,
            setsession=["SET AUTOCOMMIT = 1"],
            host=settings.ext_db_host,
            port=settings.ext_db_port,
            user=settings.ext_db_user,
            password=settings.ext_db_password,
            database=settings.ext_db_name or None,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
        )
        logger.info(
            "外部数据库连接池已初始化 (host=%s, port=%d)",
            settings.ext_db_host,
            settings.ext_db_port,
        )

    @contextmanager
    def get_connection(self) -> Generator:
        """获取外部数据库连接"""
        conn = None
        try:
            conn = self._pool.connection()
            yield conn
        except pymysql.Error as e:
            raise DatabaseError(
                f"外部数据库操作失败: {e}",
                detail=str(e),
            ) from e
        finally:
            if conn:
                conn.close()


# 外部连接池单例
_ext_pool_instance: ExternalConnectionPool | None = None


def get_external_pool() -> ExternalConnectionPool:
    """获取外部数据库连接池单例"""
    global _ext_pool_instance
    if _ext_pool_instance is None:
        _ext_pool_instance = ExternalConnectionPool()
    return _ext_pool_instance
