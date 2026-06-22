## Why

当前 Dockerfile 使用单一 `base` stage 完成所有构建步骤（系统依赖 + PyTorch + 全部 Python 依赖 + 嵌入模型下载），构建峰值内存消耗约 5-6GB。在 16GB 内存的 Windows 开发机上，WSL2 默认占用 50% 系统内存（8GB），Docker 构建高峰时几乎占满 WSL2 配额，导致 Windows 侧 Bun/Claude Code 进程因系统内存不足触发 JSC `MemoryExhaustion` 崩溃，`bash scripts/deploy.sh` 执行失败。

需要将构建过程拆分为细粒度多阶段，降低单步峰值内存，同时配置 WSL2 内存上限，为 Windows 侧进程保留足够空间。

## What Changes

- **BREAKING**: 重构 `Dockerfile`，将单一 `base` stage 拆分为 4 个独立 stage（sys-deps → torch-deps → app-deps → model-cache），api/worker 均 FROM model-cache
- 启用 BuildKit 缓存挂载（`--mount=type=cache`），pip 安装不重复下载
- 嵌入模型下载拆为 2 个独立 RUN 层，每个模型单独缓存，失败不互相影响
- 创建 `scripts/setup-wsl2-memory.sh`，自动生成 `~/.wslconfig` 限制 WSL2 内存为 10GB
- 更新 `scripts/deploy.sh`，在构建前检查并提示 WSL2 内存配置

## Capabilities

### New Capabilities
- `wsl2-memory-config`: WSL2 内存限制配置脚本，防止 Docker 构建占满系统内存

### Modified Capabilities
- `docker-build`: Dockerfile 重构为细粒度多阶段构建，峰值内存从 ~5.5GB 降至 ~2.5GB
- `deploy`: deploy.sh 增加 WSL2 内存配置前置检查

## Impact

- **代码**: `Dockerfile` 完全重写（多阶段），`scripts/deploy.sh` 增加检查逻辑，新增 `scripts/setup-wsl2-memory.sh`
- **构建性能**: 代码变更只触发最轻的 runtime 层重建（~10MB），日常迭代构建速度大幅提升
- **内存**: 构建峰值内存降低约 55%（5.5GB → 2.5GB），WSL2 内存上限从默认 8GB 调整为 10GB
- **部署**: 生产镜像内容不变（模型仍烘焙在镜像内），部署流程无影响
- **前置条件**: 需要 Docker Desktop 启用 BuildKit（默认已启用）
