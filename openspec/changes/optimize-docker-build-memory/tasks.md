## 1. 重构 Dockerfile

- [x] 1.1 创建 `sys-deps` stage：python:3.11-slim + 阿里云镜像源 + gcc/libxml2/libxslt/curl/nano
- [x] 1.2 创建 `torch-deps` stage（FROM sys-deps）：BuildKit 缓存挂载安装 PyTorch（sentence-transformers 依赖）
- [x] 1.3 创建 `app-deps` stage（FROM torch-deps）：BuildKit 缓存挂载安装其余 Python 依赖（pyproject.toml 中非 torch 部分）
- [x] 1.4 创建 `model-cache` stage（FROM app-deps）：2 个独立 RUN 分别下载 bge-large-zh-v1.5 和 bge-reranker-base
- [x] 1.5 创建 `runtime` stage（FROM model-cache）：COPY . . + 创建目录
- [x] 1.6 更新 `api` target：FROM runtime（替代 FROM base）
- [x] 1.7 更新 `worker` target：FROM runtime（替代 FROM base）

## 2. WSL2 内存配置

- [x] 2.1 创建 `scripts/setup-wsl2-memory.sh`：检测 Windows 环境，生成 `%USERPROFILE%\.wslconfig`（memory=10GB, swap=4GB）
- [x] 2.2 脚本包含幂等性检查：已有 .wslconfig 时提示而非覆盖

## 3. 更新部署脚本

- [x] 3.1 `scripts/deploy.sh` 开头添加 `DOCKER_BUILDKIT=1` 环境变量设置
- [x] 3.2 添加 WSL2 内存配置前置检查：检测 .wslconfig 是否存在，不存在时调用 setup 脚本或给出提示

## 4. 验证

- [x] 4.1 执行 `bash scripts/setup-wsl2-memory.sh` 配置 WSL2 内存限制
- [x] 4.2 重启 Docker Desktop 使 WSL2 配置生效
- [x] 4.3 执行 `bash scripts/deploy.sh` 验证构建成功且无内存崩溃
- [ ] 4.4 验证镜像功能正常：生产服务器 `docker compose pull worker && docker compose up -d worker` + 服务健康检查通过（等待服务器端验证）
