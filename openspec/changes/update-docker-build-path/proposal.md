## Why

Docker data-root 目录已迁移至新路径，原有部署脚本 `scripts/deploy.sh` 中的 insecure-registries 配置指引仅适用于 Linux 环境（引用 `/etc/docker/daemon.json` 和 `systemctl restart docker`），无法指导 Windows Docker Desktop 环境下的正确操作。迁移后 insecure-registries 配置丢失，导致构建和推送流程无法正常运行。需要更新部署脚本以适配新的 Docker 环境配置，并确保构建流程能正常执行。

## What Changes

- 更新 `scripts/deploy.sh` 的 insecure-registries 前置检查逻辑，支持 Windows Docker Desktop 环境（Docker Desktop Settings → Docker Engine JSON 配置方式）
- 更新脚本中 insecure-registries 未配置时的引导说明，同时覆盖 Linux daemon.json 和 Windows Docker Desktop 两种配置路径
- 验证并修复因 Docker data-root 迁移导致的构建和推送流程问题
- 重新执行一次完整的镜像构建和标签流程，确保迁移后环境正常

## Capabilities

### New Capabilities
- `cross-platform-deploy`: 部署脚本支持跨平台（Linux / Windows Docker Desktop）的 insecure-registries 前置检查和配置指引

### Modified Capabilities
- `internal-registry-push`: 更新 deploy.sh 的前置检查逻辑和配置指引，适配 Docker data-root 迁移后的环境

## Impact

- **代码**: `scripts/deploy.sh` 需要更新 insecure-registries 检查逻辑和错误提示信息
- **依赖**: 无新增外部依赖
- **系统**: Docker daemon 需要重新配置 insecure-registries（通过 Docker Desktop GUI 或 daemon.json）
- **操作**: 需要重新构建并打标签所有镜像（api、worker），因 data-root 迁移后旧镜像已不可用
