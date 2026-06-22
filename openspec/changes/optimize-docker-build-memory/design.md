# 设计: Docker 构建内存优化

## 问题根因

```
16GB 系统内存分配（当前）:
┌─────────────────────────────────────────────────────┐
│ WSL2 (默认 50% = 8GB)        │ Windows 侧 (8GB)    │
│ ┌──────────────────────┐     │ ┌──────────────────┐ │
│ │ Docker Build 5-6GB   │     │ │ 系统      3-4GB  │ │
│ │  PyTorch  ~2GB       │     │ │ Bun/CC   1-2GB   │ │
│ │  Models   ~2.5GB     │     │ │ 其他      ~1GB   │ │
│ │  pip/编译 ~1GB       │     │ │                  │ │
│ └──────────────────────┘     │ │ 峰值时不足       │ │
│                              │ │ → JSC OOM 崩溃   │ │
│ WSL2 几乎占满                 │ └──────────────────┘ │
└─────────────────────────────────────────────────────┘
```

## 解决方案

### 1. Dockerfile 多阶段拆分

**设计原则**: 按变化频率分层，高频变化层放最后

```
变化频率: 极低 → 低 → 中 → 高

sys-deps ──▶ torch-deps ──▶ app-deps ──▶ model-cache ──▶ runtime
  │              │              │              │             │
python+gcc    PyTorch      其余依赖      2个嵌入模型    COPY . .
  ~350MB       ~2.5GB        ~500MB        ~2.5GB        ~10MB
```

**目标 Dockerfile 结构**:

```dockerfile
# syntax=docker/dockerfile:1

FROM docker.1ms.run/library/python:3.11-slim AS sys-deps
RUN sed -i 's|deb.debian.org|mirrors.aliyun.com|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || true \
    && apt-get update \
    && apt-get install -y --no-install-recommends gcc libxml2-dev libxslt1-dev curl nano \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

FROM sys-deps AS torch-deps
RUN pip config set global.index-url https://pypi.tuna.tsinghua.edu.cn/simple \
    && pip config set global.trusted-host pypi.tuna.tsinghua.edu.cn
COPY pyproject.toml .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install torch --index-url https://download.pytorch.org/whl/cpu
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install sentence-transformers

FROM torch-deps AS app-deps
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --no-cache-dir --no-deps -e ".[dev]"

FROM app-deps AS model-cache
ENV HF_HOME=/app/.cache/huggingface \
    TRANSFORMERS_CACHE=/app/.cache/transformers \
    HF_ENDPOINT=https://hf-mirror.com
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-large-zh-v1.5')"
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-reranker-base')"

FROM model-cache AS runtime
COPY . .
RUN mkdir -p local_storage/input local_storage/output /app/bm25_cache

FROM runtime AS api
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --retries=3 --start-period=30s \
    CMD curl -f http://localhost:8000/health || exit 1
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS worker
CMD ["python", "worker.py"]
```

**PyTorch 安装策略**:
- 使用 `torch` CPU 版本（非 GPU），从 PyTorch 官方 CPU wheel 源安装
- 先单独安装 torch，再安装 sentence-transformers（避免 pip 解析依赖时内存峰值）
- 使用 `--no-deps` 安装项目包，避免重复安装已处理的依赖

### 2. WSL2 内存配置

**目标**: 限制 WSL2 最大内存为 10GB，为 Windows 侧保留 6GB

**配置文件**: `%USERPROFILE%\.wslconfig`

```ini
[wsl2]
memory=10GB
swap=4GB
processors=4
```

**配置脚本逻辑**:
1. 检测是否在 Windows 环境（`uname -s` 匹配 MINGW/MSYS/CYGWIN）
2. 检查 `~/.wslconfig` 是否已存在
3. 不存在则创建，存在则提示用户手动检查
4. 提示用户重启 Docker Desktop

### 3. deploy.sh 增强

```bash
# 确保 BuildKit 启用
export DOCKER_BUILDKIT=1

# WSL2 内存检查（仅 Windows）
if is_windows; then
    wslconfig="$USERPROFILE/.wslconfig"
    if [[ ! -f "$wslconfig" ]] || ! grep -q "memory=" "$wslconfig"; then
        warn "未检测到 WSL2 内存限制配置"
        warn "建议运行: bash scripts/setup-wsl2-memory.sh"
    fi
fi
```

## 内存优化效果预估

| 场景 | 当前 | 优化后 | 降幅 |
|------|------|--------|------|
| 首次构建峰值 | ~5.5GB | ~2.5GB | -55% |
| 代码变更重建 | ~5.5GB | ~0.1GB | -98% |
| 依赖变更重建 | ~5.5GB | ~2.5GB | -55% |
| 模型变更重建 | ~5.5GB | ~2.5GB | -55% |

## 风险与缓解

| 风险 | 缓解措施 |
|------|---------|
| BuildKit 未启用 | deploy.sh 显式设置 `DOCKER_BUILDKIT=1` |
| WSL2 配置后需重启 | 脚本提示用户重启 Docker Desktop |
| PyTorch CPU 版本不兼容 | 验证 sentence-transformers 与 CPU torch 版本兼容性 |
| 模型下载网络超时 | 使用 hf-mirror.com 国内镜像（已有） |
