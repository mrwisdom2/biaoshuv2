## Requirements

### Requirement: 部署脚本支持一键构建和推送
系统 SHALL 提供 `scripts/deploy.sh` 部署脚本，接受可选版本标签参数（默认 `latest`），按顺序执行镜像构建、标签、推送到内网仓库 `10.1.26.200:31500` 的完整流程。

#### Scenario: 使用默认标签执行部署
- **WHEN** 执行 `bash scripts/deploy.sh`
- **THEN** 脚本构建 api 和 worker 镜像，打上 `10.1.26.200:31500/bidding-review/api:latest` 和 `10.1.26.200:31500/bidding-review/worker:latest` 标签，并推送到内网仓库

#### Scenario: 使用自定义版本标签执行部署
- **WHEN** 执行 `bash scripts/deploy.sh v2.0.1`
- **THEN** 脚本构建 api 和 worker 镜像，打上 `10.1.26.200:31500/bidding-review/api:v2.0.1` 和 `10.1.26.200:31500/bidding-review/worker:v2.0.1` 标签，并推送到内网仓库

### Requirement: 部署脚本执行前置检查
`scripts/deploy.sh` SHALL 在推送前检查 Docker daemon 是否已配置 `insecure-registries` 包含 `10.1.26.200:31500`，未配置时输出明确的配置指引并终止执行。

#### Scenario: insecure-registries 未配置时终止并提示
- **WHEN** Docker daemon 的 `insecure-registries` 未包含 `10.1.26.200:31500` 且执行 `bash scripts/deploy.sh`
- **THEN** 脚本输出配置指引（包含需要添加到 `/etc/docker/daemon.json` 的 JSON 内容和 `systemctl restart docker` 命令），并以非零退出码终止

#### Scenario: insecure-registries 已配置时正常执行
- **WHEN** Docker daemon 的 `insecure-registries` 已包含 `10.1.26.200:31500` 且执行 `bash scripts/deploy.sh`
- **THEN** 脚本正常执行构建和推送流程

### Requirement: 生产环境 Compose 覆盖文件
系统 SHALL 提供 `docker-compose.prod.yml` 覆盖文件，将 api 和 worker 服务的 `build` 指令替换为 `image` 引用，指向内网仓库地址 `10.1.26.200:31500/bidding-review/<service>:latest`。

#### Scenario: 使用覆盖文件拉取生产镜像
- **WHEN** 执行 `docker compose -f docker-compose.yml -f docker-compose.prod.yml pull`
- **THEN** Docker 从 `10.1.26.200:31500` 拉取 `bidding-review/api:latest` 和 `bidding-review/worker:latest` 镜像，以及 redis、qdrant、kafka 公共镜像

#### Scenario: 使用覆盖文件启动生产环境
- **WHEN** 执行 `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d`
- **THEN** 系统使用从内网仓库拉取的 api 和 worker 镜像启动所有服务，行为与本地构建部署一致

### Requirement: 生产 Compose 不重复定义基础服务
`docker-compose.prod.yml` SHALL 仅覆盖 api 和 worker 服务的镜像引用，redis、qdrant、kafka 等基础服务配置 SHALL 完全复用基础 `docker-compose.yml` 中的定义，不在覆盖文件中重复。

#### Scenario: 基础服务配置未被覆盖
- **WHEN** 查看 `docker-compose.prod.yml` 文件内容
- **THEN** 文件中不包含 redis、qdrant、kafka 服务的定义，仅包含 api 和 worker 服务的覆盖配置

### Requirement: 推送脚本显示进度和结果
`scripts/deploy.sh` SHALL 在每个关键步骤（构建、标签、推送）输出进度信息，并在成功或失败时输出明确的最终状态。

#### Scenario: 推送成功时输出成功信息
- **WHEN** 所有镜像构建和推送成功完成
- **THEN** 脚本输出包含推送镜像列表和版本标签的成功摘要

#### Scenario: 推送失败时输出错误信息
- **WHEN** 任一镜像推送失败（如仓库不可达或认证失败）
- **THEN** 脚本输出失败原因并以非零退出码终止
