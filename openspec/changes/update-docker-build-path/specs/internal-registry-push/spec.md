## MODIFIED Requirements

### Requirement: 部署脚本执行前置检查
`scripts/deploy.sh` SHALL 在推送前检查 Docker daemon 是否已配置 `insecure-registries` 包含 `10.1.26.200:31500`，未配置时根据当前操作系统平台输出对应的配置指引并终止执行。Linux 环境下指引编辑 `/etc/docker/daemon.json` 并重启 Docker 服务；Windows 环境下指引通过 Docker Desktop GUI 或编辑 `%USERPROFILE%\.docker\daemon.json` 进行配置并重启 Docker Desktop。

#### Scenario: insecure-registries 未配置时终止并提示（Linux）
- **WHEN** Docker daemon 的 `insecure-registries` 未包含 `10.1.26.200:31500` 且在 Linux 环境执行 `bash scripts/deploy.sh`
- **THEN** 脚本输出配置指引（包含需要添加到 `/etc/docker/daemon.json` 的 JSON 内容和 `sudo systemctl restart docker` 命令），并以非零退出码终止

#### Scenario: insecure-registries 未配置时终止并提示（Windows）
- **WHEN** Docker daemon 的 `insecure-registries` 未包含 `10.1.26.200:31500` 且在 Windows 环境执行 `bash scripts/deploy.sh`
- **THEN** 脚本输出 Docker Desktop 配置指引（包含 Docker Desktop GUI 操作步骤和 `%USERPROFILE%\.docker\daemon.json` 备选方式），并以非零退出码终止

#### Scenario: insecure-registries 已配置时正常执行
- **WHEN** Docker daemon 的 `insecure-registries` 已包含 `10.1.26.200:31500` 且执行 `bash scripts/deploy.sh`
- **THEN** 脚本正常执行构建和推送流程
