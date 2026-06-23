## Context

当前项目 `biaoshuv2` 位于 `D:\biaoshuv2`，是一个 Python 项目（招投标评审系统），已有以下 git remote 配置：
- `origin` → GitHub (`https://github.com/mrwisdom2/biaoshuv2.git`)
- `datacenter` → 内部 GitLab (`http://10.220.100.30/datacenterplatform/datacenter-da.git`)

当前分支 `zifan` 上有 3 个历史提交，以及少量未提交的变更。用户需要将代码推送到个人 GitLab 仓库 `http://10.220.100.30/zhangzf/mywork.git`。

约束条件：
- 运行环境为 Windows（Git Bash）
- 用户 Git 账号：`张子凡` / `zhangzf@windeyenergy.com`
- GitLab 凭据：用户名 `zhangzf`，已有访问密码
- 需要保留现有的 `origin` 和 `datacenter` remote 不受影响

## Goals / Non-Goals

**Goals:**
- 配置 Git 用户信息（项目级别）
- 添加 `mywork` remote 指向个人 GitLab 仓库
- 提交当前所有未暂存的变更
- 推送当前分支完整历史到 `mywork` remote
- 确保推送过程安全，不影响其他 remote

**Non-Goals:**
- 不修改 CI/CD 流水线配置
- 不设置自动推送到 `mywork`（仅手动推送）
- 不迁移或替换现有 remote 配置
- 不处理 Docker 镜像或部署相关配置

## Decisions

### 1. 使用项目级 Git 配置而非全局配置

**选择**: 使用 `git config` (不带 `--global`) 设置 `user.name` 和 `user.email`

**理由**: 项目级配置只影响当前仓库，不会覆盖用户在其他仓库的全局配置。这更安全，也便于多人协作时保持个人配置独立。

**替代方案**: 使用 `--global` 全局配置 — 会影响用户所有仓库，不够灵活。

### 2. 添加新 remote 而非替换现有 remote

**选择**: 新增 `mywork` remote，保留 `origin`（GitHub）和 `datacenter`（内部 GitLab）

**理由**: 多 remote 方案允许同时向多个仓库推送，不影响现有工作流。`origin` 保持为 GitHub 主仓库，`mywork` 作为个人备份仓库。

**替代方案**: 替换 `origin` — 会丢失 GitHub 关联；使用 `git remote rename` — 不必要的复杂度。

### 3. 使用 URL 内嵌凭据的 remote 地址

**选择**: 在 remote URL 中嵌入用户名 `http://zhangzf@10.220.100.30/zhangzf/mywork.git`

**理由**: Windows 环境下 Git Bash 的凭据管理不如 Linux 灵活，URL 内嵌用户名可避免每次推送时的用户名输入。密码在首次推送时通过 Git credential manager 缓存。

**替代方案**: 使用 Git credential store — 配置更复杂；使用 SSH key — 需要额外配置 SSH。

### 4. 推送当前分支而非所有分支

**选择**: 仅推送当前 `zifan` 分支到 `mywork` remote

**理由**: 用户当前工作在 `zifan` 分支，推送当前分支即可满足需求。后续可按需推送其他分支。

**替代方案**: `--all` 推送所有分支 — 可能推送不必要的分支，增加仓库体积。

## Risks / Trade-offs

- **[网络连通性]** 内网 GitLab `10.220.100.30` 需确保网络可达 → 推送前先 `git ls-remote mywork` 测试连通性
- **[凭据过期]** GitLab 密码或 Token 可能过期 → 推送前确认凭据有效，失败时提示用户更新
- **[大文件推送]** 仓库中可能有大文件导致推送缓慢或失败 → `.gitignore` 已排除 `local_storage/`、`__pycache__/` 等，检查是否有意外的大文件
- **[分支冲突]** 如果 `mywork` 仓库已有历史提交，推送可能冲突 → 新仓库应无冲突，如有则使用 `--force`（谨慎使用）
