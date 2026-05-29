# ============================================================
# 智能化标书评审系统 V2.0 - Docker 镜像
# ============================================================
# 构建: docker build -t bidding-review:latest .
# 运行: docker-compose up

FROM python:3.11-slim AS base

# 系统依赖
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libxml2-dev \
    libxslt1-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 安装 Python 依赖
COPY pyproject.toml .
RUN pip install --no-cache-dir -e ".[dev]" || pip install --no-cache-dir .

# 复制应用代码
COPY . .

# 创建必要目录
RUN mkdir -p local_storage/input local_storage/output local_storage/bm25_cache

# ============================================================
# API 服务
# ============================================================
FROM base AS api

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

# ============================================================
# Worker 服务
# ============================================================
FROM base AS worker

CMD ["python", "worker.py"]
