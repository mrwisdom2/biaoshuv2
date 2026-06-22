## ADDED Requirements

### Requirement: 部署脚本检测操作系统平台
`scripts/deploy.sh` SHALL 使用 `uname -s` 检测当前运行环境的操作系统类型，区分 Linux 和 Windows（MINGW/MSYS/CYGWIN）平台，为后续配置指引提供平台判断依据。

#### Scenario: Linux 环境下识别为 Linux 平台
- **WHEN** 在 Linux 或 WSL2 环境中执行 `uname -s`
- **THEN** 脚本识别为 Linux 平台，后续输出 Linux 相关的配置指引

#### Scenario: Windows Git Bash 环境下识别为 Windows 平台
- **WHEN** 在 Windows Git Bash (MINGW64/MSYS) 环境中执行 `uname -s`
- **THEN** 脚本识别为 Windows 平台，后续输出 Docker Desktop 相关的配置指引

### Requirement: Windows 平台 insecure-registries 配置指引
当 insecure-registries 未配置且运行在 Windows 平台时，`scripts/deploy.sh` SHALL 输出适用于 Docker Desktop 的配置指引，包含 Docker Desktop GUI 操作方式和 daemon.json 文件编辑方式。

#### Scenario: Windows 下输出 Docker Desktop GUI 配置步骤
- **WHEN** insecure-registries 未配置且脚本运行在 Windows 环境
- **THEN** 脚本输出包含 "Docker Desktop → Settings → Docker Engine" 的操作步骤，以及需要添加的 JSON 配置内容

#### Scenario: Windows 下输出 daemon.json 备选配置方式
- **WHEN** insecure-registries 未配置且脚本运行在 Windows 环境
- **THEN** 脚本同时输出 `%USERPROFILE%\.docker\daemon.json` 的文件路径和需要添加的 JSON 内容，作为 GUI 方式的备选

### Requirement: Linux 平台 insecure-registries 配置指引保持不变
当 insecure-registries 未配置且运行在 Linux 平台时，`scripts/deploy.sh` SHALL 保持原有的配置指引输出，包含 `/etc/docker/daemon.json` 编辑和 `systemctl restart docker` 命令。

#### Scenario: Linux 下输出原有配置步骤
- **WHEN** insecure-registries 未配置且脚本运行在 Linux 环境
- **THEN** 脚本输出包含 `/etc/docker/daemon.json` 的 JSON 配置内容和 `sudo systemctl restart docker` 命令，与原有行为一致
