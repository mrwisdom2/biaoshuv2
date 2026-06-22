"""
FastAPI 应用启动入口

启动方式:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router as review_router
from app.core.logger import logger
from app.infrastructure.db.pool import get_pool


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时：主动初始化数据库连接池 (验证 MySQL 连通性)
    get_pool()
    # 确保 async_task 表存在
    _ensure_async_task_table()
    logger.info("=== 标书评审系统 API 启动 ===")
    yield
    # 关闭时
    logger.info("=== 标书评审系统 API 关闭 ===")


def _ensure_async_task_table() -> None:
    """启动时自动创建 async_task 表（如不存在）"""
    sql = """
        CREATE TABLE IF NOT EXISTS `async_task` (
            `id` BIGINT NOT NULL AUTO_INCREMENT COMMENT '主键',
            `task_id` VARCHAR(64) NOT NULL COMMENT 'UUID 任务ID',
            `task_type` VARCHAR(32) NOT NULL COMMENT '任务类型',
            `status` VARCHAR(16) NOT NULL DEFAULT 'pending' COMMENT '状态: pending/processing/completed/failed',
            `progress` INT NOT NULL DEFAULT 0 COMMENT '已处理数量',
            `total` INT NOT NULL DEFAULT 0 COMMENT '总数量',
            `params` JSON COMMENT '任务参数',
            `result` JSON COMMENT '任务结果',
            `error_message` TEXT COMMENT '失败原因',
            `created_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
            `updated_at` DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
            PRIMARY KEY (`id`),
            UNIQUE KEY `uk_task_id` (`task_id`),
            KEY `idx_status` (`status`),
            KEY `idx_task_type` (`task_type`)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """
    try:
        pool = get_pool()
        with pool.get_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(sql)
            conn.commit()
        logger.info("async_task 表已就绪")
    except Exception as e:
        logger.warning("async_task 表创建检查失败 (不影响启动): %s", e)


app = FastAPI(
    title="智能化标书评审系统 V2.0",
    description="基于 LLM 的标书/商务文件自动化评审 API",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS 中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 注册路由
app.include_router(review_router)


@app.get("/health", tags=["system"])
async def health_check():
    """健康检查接口"""
    return {"status": "ok", "service": "bidding-review-api"}
