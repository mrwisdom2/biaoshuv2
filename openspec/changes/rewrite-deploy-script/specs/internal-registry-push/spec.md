## MODIFIED Requirements

### Requirement: 部署脚本支持一键构建和推送
系统 SHALL 提供 `scripts/deploy.sh` 部署脚本，对 api 和 worker 两个服务执行 `docker build` 本地构建 + `docker save` 导出 + `crane push --insecure` 流式推送到 `10.1.26.200:31500`，仅支持 `latest` 标签。不使用 `docker push` 以避免内存溢出。

#### Scenario: 执行部署脚本完成一键推送
- **WHEN** 执行 `bash scripts/deploy.sh`
- **THEN** 脚本构建 api 和 worker 镜像并通过 crane 流式推送到 `10.1.26.200:31500`，镜像标签为 `10.1.26.200:31500/bidding-review/api:latest` 和 `10.1.26.200:31500/bidding-review/worker:latest`

### Requirement: 部署脚本执行前置检查
`scripts/deploy.sh` SHALL 在推送前检查 Docker daemon 是否已配置 `insecure-registries` 包含 `10.1.26.200:31500`，未配置时根据操作系统平台输出对应的配置指引并终止执行。

#### Scenario: insecure-registries 未配置时终止并提示（Windows）
- **WHEN** insecure-registries 未包含 `10.1.26.200:31500` 且在 Windows 环境执行 `bash scripts/deploy.sh`
- **THEN** 脚本输出 Docker Desktop 配置指引，并以非零退出码终止

#### Scenario: insecure-registries 未配置时终止并提示（Linux）
- **WHEN** insecure-registries 未包含 `10.1.26.200:31500` 且在 Linux 环境执行 `bash scripts/deploy.sh`
- **THEN** 脚本输出 `/etc/docker/daemon.json` 配置指引和 `sudo systemctl restart docker` 命令，并以非零退出码终止

#### Scenario: insecure-registries 已配置时正常执行
- **WHEN** insecure-registries 已包含 `10.1.26.200:31500` 且执行 `bash scripts/deploy.sh`
- **THEN** 脚本正常执行构建和推送流程

### Requirement: 推送脚本显示进度和结果
`scripts/deploy.sh` SHALL 在每个关键步骤（前置检查、构建推送）输出进度信息，并在成功或失败时输出明确的最终状态。

#### Scenario: 推送成功时输出成功信息
- **WHEN** 所有镜像构建和推送成功完成
- **THEN** 脚本输出包含推送镜像列表和仓库地址的成功摘要

#### Scenario: 推送失败时输出错误信息
- **WHEN** 任一镜像推送失败
- **THEN** 脚本输出失败原因，清理临时 tar 文件，并以非零退出码终止

### Requirement: 部署脚本检查 crane 工具可用性
`scripts/deploy.sh` SHALL 在构建前检查 `crane` 命令是否可用，不可用时输出安装指引（https://github.com/google/go-containerregistry/releases）并以非零退出码终止。

#### Scenario: crane 未安装
- **WHEN** `crane` 命令不可用
- **THEN** 脚本输出 crane 安装链接并以非零退出码终止

#### Scenario: crane 已安装
- **WHEN** `crane` 命令可用
- **THEN** 脚本输出 crane 版本信息并继续执行构建推送流程

## REMOVED Requirements

### Requirement: 生产环境 Compose 覆盖文件
**Reason**: 不再使用 compose overlay 方式管理生产镜像引用，改为 docker-compose.yml 内嵌 image 字段
**Migration**: 在 docker-compose.yml 的 api 和 worker 服务中添加 `image:` 字段，删除 `docker-compose.prod.yml`

### Requirement: 生产 Compose 不重复定义基础服务
**Reason**: docker-compose.prod.yml 已被删除，该约束不再适用
**Migration**: 无需迁移，所有服务配置统一在 docker-compose.yml 中管理
