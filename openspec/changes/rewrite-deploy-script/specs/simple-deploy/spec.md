## ADDED Requirements

### Requirement: 部署脚本使用 docker build + crane push 流式推送
`scripts/deploy.sh` SHALL 对 api 和 worker 两个服务分别执行：
1. `docker build --target <service> -t <image> .` 本地构建
2. `docker save <image> -o <tarball>` 导出 tar
3. `crane push <tarball> <image> --insecure` 流式推送到内网仓库

不使用 `docker push`（内存溢出风险）和 `docker compose build`。

#### Scenario: 执行部署脚本完成构建和推送
- **WHEN** 执行 `bash scripts/deploy.sh`
- **THEN** 脚本依次对 api 和 worker 执行 docker build → docker save → crane push，两个镜像均构建并推送到内网仓库，推送完成后自动清理临时 tar 文件

#### Scenario: 推送成功后输出摘要
- **WHEN** 两个服务的构建和推送均成功完成
- **THEN** 脚本输出包含已推送镜像列表和仓库地址的成功摘要

### Requirement: 部署脚本执行 insecure-registries 前置检查
`scripts/deploy.sh` SHALL 在构建前检查 Docker daemon 的 `insecure-registries` 是否包含 `10.1.26.200:31500`，使用 `uname -s` 检测操作系统平台，未配置时输出对应平台的配置指引并以非零退出码终止。

#### Scenario: Windows 环境下 insecure-registries 未配置
- **WHEN** insecure-registries 未包含 `10.1.26.200:31500` 且在 Windows Git Bash 环境执行脚本
- **THEN** 脚本输出 Docker Desktop 配置指引（Settings → Docker Engine → 添加 insecure-registries → Apply & Restart），并以非零退出码终止

#### Scenario: Linux 环境下 insecure-registries 未配置
- **WHEN** insecure-registries 未包含 `10.1.26.200:31500` 且在 Linux 环境执行脚本
- **THEN** 脚本输出 Linux 配置指引（编辑 `/etc/docker/daemon.json` + `sudo systemctl restart docker`），并以非零退出码终止

#### Scenario: insecure-registries 已配置时正常执行
- **WHEN** insecure-registries 已包含 `10.1.26.200:31500`
- **THEN** 脚本跳过检查，正常执行构建和推送流程

### Requirement: 构建失败时终止并提示
`scripts/deploy.sh` SHALL 在任一服务的 `docker build --push` 命令失败时立即终止后续步骤，输出失败原因并以非零退出码终止。

#### Scenario: api 服务构建失败
- **WHEN** api 服务的 `docker build --push` 命令返回非零退出码
- **THEN** 脚本输出 api 构建失败的错误信息，不继续执行 worker 构建，以非零退出码终止
