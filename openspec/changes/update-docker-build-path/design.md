## Context

当前部署脚本 `scripts/deploy.sh` 在 insecure-registries 前置检查中，仅输出 Linux 环境下的配置指引（编辑 `/etc/docker/daemon.json` + `systemctl restart docker`）。开发环境为 Windows Docker Desktop，Docker daemon 的配置文件位于 `%USERPROFILE%\.docker\daemon.json`，也可通过 Docker Desktop GUI（Settings → Docker Engine）进行编辑。

Docker data-root 迁移后，原有的 insecure-registries 配置丢失，`docker info` 显示 Insecure Registries 列表为空，deploy.sh 构建流程在前置检查阶段被阻断。

## Goals / Non-Goals

**Goals:**
- deploy.sh 能正确检测当前操作系统环境，输出对应的 insecure-registries 配置指引
- 支持 Windows Docker Desktop 和 Linux 两种环境的配置引导
- 完成 insecure-registries 配置后，能成功构建和打标签所有镜像

**Non-Goals:**
- 不修改 Dockerfile 或 docker-compose.yml 的结构
- 不变更镜像仓库地址或项目名
- 不涉及 CI/CD 流水线（当前无 CI/CD 配置）

## Decisions

### 决策 1: 使用 `uname` 检测操作系统平台

**选择**: 通过 `uname -s` 判断当前系统是 Linux 还是 Windows (MINGW/MSYS/CYGWIN)，输出对应平台的配置指引。

**理由**: `uname -s` 在 Git Bash (Windows) 下返回 `MINGW64_NT-*` 或 `MSYS_NT-*`，在 Linux 下返回 `Linux`，简单可靠。

**备选方案**: 检查 `docker info` 输出中的 `Operating System` 字段 → 排除，因为该字段反映的是 Docker daemon 运行环境（WSL2 下也是 Linux），无法区分宿主机操作系统。

### 决策 2: Windows 环境指引用户通过 Docker Desktop GUI 或 daemon.json 配置

**选择**: 在 Windows 环境下，输出两种配置方式：
1. Docker Desktop GUI: Settings → Docker Engine → 添加 insecure-registries JSON
2. 直接编辑 `%USERPROFILE%\.docker\daemon.json`

**理由**: Docker Desktop 用户更习惯 GUI 操作，但高级用户可能偏好直接编辑配置文件，提供两种方式覆盖不同使用习惯。

### 决策 3: 保持脚本结构不变，仅更新错误提示部分

**选择**: 仅修改 insecure-registries 检查失败时的提示信息（第 33-49 行区域），不改变脚本的整体流程和其他逻辑。

**理由**: 最小变更原则，降低回归风险。脚本的构建、标签、推送流程无需变更。

## Risks / Trade-offs

- **[风险] Docker Desktop daemon.json 路径可能因版本不同而变化** → 缓解: 同时提供 GUI 方式作为主要引导，daemon.json 路径作为备选
- **[风险] WSL2 环境下 uname 返回 Linux 而非 MINGW** → 缓解: 这是正确行为，WSL2 中 Docker 确实以 Linux 方式运行，应使用 Linux 配置方式
- **[权衡] 仅支持 bash 环境** → 可接受: deploy.sh 本身就是 bash 脚本，Windows 上通过 Git Bash 或 WSL 运行
