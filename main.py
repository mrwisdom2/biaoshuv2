"""
FastAPI 应用启动入口

启动方式:
    uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import router as review_router
from app.core.logger import logger

app = FastAPI(
    title="智能化标书评审系统 V2.0",
    description="基于 LLM 的标书/商务文件自动化评审 API",
    version="2.0.0",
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


@app.on_event("startup")
async def startup_event():
    logger.info("=== 标书评审系统 API 启动 ===")


@app.on_event("shutdown")
async def shutdown_event():
    logger.info("=== 标书评审系统 API 关闭 ===")
