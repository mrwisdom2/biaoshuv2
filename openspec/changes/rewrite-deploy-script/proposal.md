## Why

现有部署脚本 `scripts/deploy.sh`（138 行）过于复杂，包含 3 层镜像名 fallback 解析逻辑和 Linux-only 的 insecure-registries 配置指引。Docker data-root 迁移后，该脚本的前置检查无法正常工作。同时 `docker-compose.prod.yml` 作为 compose overlay 层增加了部署认知负担。需要彻底删除旧代码，用极简脚本重写镜像构建和推送流程。

## What Changes

- **BREAKING**: 删除 `scripts/deploy.sh`（138 行），替换为极简版本，使用 `docker build` 本地构建 + `docker save` 导出 + `crane push` 流式推送到内网仓库（避免 `docker push` 内存溢出问题）
- **BREAKING**: 删除 `docker-compose.prod.yml`（20 行），不再使用 compose overlay 方式管理生产镜像引用
- 修改 `docker-compose.yml`，为 api 和 worker 服务添加 `image:` 字段，使 `build:` 和 `image:` 共存，compose 自动根据环境选择构建或拉取
- 仅支持 `latest` 标签，不再支持自定义版本号参数

## Capabilities

### New Capabilities
- `simple-deploy`: 极简部署脚本，使用 docker build + crane push 流式推送，替代旧的 compose build + tag + push 三步流程，解决 docker push 内存溢出问题

### Modified Capabilities
- `internal-registry-push`: 重写整个部署流程，移除旧版 compose overlay 部署模式，改为 docker-compose.yml 内嵌 image 字段方式

## Impact

- **代码**: 删除 `scripts/deploy.sh` 和 `docker-compose.prod.yml`，重写 deploy.sh，修改 docker-compose.yml
- **部署流程**: 生产服务器不再需要 `-f docker-compose.prod.yml` 参数，直接 `docker compose pull && docker compose up -d`
- **兼容性**: 生产服务器上的 docker-compose.yml 需要同步更新（添加 image 字段后才能 pull）
- **废弃**: `update-docker-build-path` change 被本 change 完全替代
