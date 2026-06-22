# ============================================================
# 智能化标书评审系统 V2.0 - Docker 镜像 (多阶段构建)
# ============================================================
# 构建: docker build --target api -t bidding-review/api:latest .
# 运行: docker compose up -d
#
# 阶段说明:
#   sys-deps     → 系统依赖 (变化频率: 极低)
#   torch-deps   → PyTorch + sentence-transformers (变化频率: 低)
#   app-deps     → 其余 Python 依赖 (变化频率: 中)
#   model-cache  → 嵌入模型预下载 (变化频率: 低)
#   runtime      → 应用代码 (变化频率: 高)
# ============================================================

# ── Stage 1: 系统依赖 ──────────────────────────────────────
FROM docker.1ms.run/library/python:3.11-slim AS sys-deps

RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || \
    sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list 2>/dev/null || true \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc \
        libxml2-dev \
        libxslt1-dev \
        curl \
        nano \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# pip 全局镜像源配置
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    && pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn

# ── Stage 2: 基础科学计算 + PyTorch + 嵌入模型框架 ─────────
FROM sys-deps AS torch-deps

# 基础科学计算库 (锁死版本，避开 X86_V2 指令集限制)
# 必须在 torch/sentence-transformers 之前安装，防止 pip 拉高版本
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install numpy==1.24.4 scipy==1.11.4

# PyTorch CPU 版本 (避免 CUDA 库，减少 ~1.5GB)
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch --index-url https://download.pytorch.org/whl/cpu

# sentence-transformers 及其依赖 (复用已安装的 torch/numpy/scipy)
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install sentence-transformers

# ── Stage 3: 其余 Python 依赖 ──────────────────────────────
# 注意: 此列表需与 pyproject.toml [project.dependencies] 保持同步
# torch 和 sentence-transformers 已在 torch-deps 安装，此处不再包含
FROM torch-deps AS app-deps

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-cache-dir \
        "fastapi>=0.104.0" \
        "uvicorn[standard]>=0.24.0" \
        "python-multipart>=0.0.6" \
        "pymysql>=1.1.0" \
        "dbutils>=3.0.0" \
        "qdrant-client>=1.7.0" \
        "rank-bm25>=0.2.2" \
        "jieba>=0.42.1" \
        "dashscope>=1.14.0" \
        "tenacity>=8.2.0" \
        "python-docx>=1.1.0" \
        "lxml>=4.9.0" \
        "oss2>=2.18.0" \
        "kafka-python>=2.0.0" \
        "redis>=5.0.0" \
        "pydantic-settings>=2.1.0" \
        "python-dotenv>=1.0.0" \
        "filelock>=3.13.0" \
        "pytest>=7.4.0" \
        "pytest-asyncio>=0.23.0" \
        "httpx>=0.25.0" \
        "ruff>=0.1.0"

# ── Stage 4: 嵌入模型预下载 (每个模型独立层，独立缓存) ────
FROM app-deps AS model-cache

ENV HF_HOME=/app/.cache/huggingface \
    TRANSFORMERS_CACHE=/app/.cache/transformers \
    HF_ENDPOINT=https://hf-mirror.com

# 模型 A: bge-large-zh-v1.5 (~1.3GB)
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-large-zh-v1.5')"

# 模型 B: bge-reranker-base (~1.1GB)
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-reranker-base')"

# ── Stage 5: 应用代码 (代码变更仅重建此层) ─────────────────
FROM model-cache AS runtime

# 生产环境离线模式：模型已在 model-cache 阶段下载，禁止运行时联网
ENV TRANSFORMERS_OFFLINE=1 \
    HF_HUB_OFFLINE=1

COPY . .
RUN mkdir -p local_storage/input local_storage/output /app/bm25_cache

# ============================================================
# API 服务
# ============================================================
FROM runtime AS api

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=30s \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

# ============================================================
# Worker 服务
# ============================================================
FROM runtime AS worker

CMD ["python", "worker.py"]
