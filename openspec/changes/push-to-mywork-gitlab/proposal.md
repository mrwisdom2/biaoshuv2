## Why

当前项目代码已托管在 GitHub (`origin`) 和内部 GitLab 的 `datacenterplatform/datacenter-da.git` 仓库 (`datacenter` remote)。现需要将代码推送到个人 GitLab 仓库 `http://10.220.100.30/zhangzf/mywork.git`，作为个人工作备份和独立开发空间。当前分支 `zifan` 上有 3 个提交和少量未提交的变更，需要完成配置、提交和推送的完整流程。

## What Changes

- 配置 Git 用户信息（`user.name: 张子凡`，`user.email: zhangzf@windeyenergy.com`）
- 添加新的 git remote `mywork` 指向 `http://10.220.100.30/zhangzf/mywork.git`
- 提交当前工作区中未暂存的变更（`openspec/changes/push-code-datacenter-da/tasks.md` 修改、`mid-term-evaluation-report.md` 新文件）
- 将当前分支 `zifan` 及所有历史提交推送到 `mywork` remote
- 推送所有 tags（如有）到 `mywork` remote

## Capabilities

### New Capabilities
- `mywork-remote-setup`: 配置个人 GitLab 仓库 remote，包含用户信息设置和 remote 添加
- `code-commit-and-push`: 提交未暂存变更并推送完整分支历史到目标仓库

### Modified Capabilities
<!-- 无需修改现有 spec -->

## Impact

- **Git 配置**: 新增 `mywork` remote，不影响现有 `origin`（GitHub）和 `datacenter` remote
- **认证**: 需要在推送时提供 GitLab 凭据（用户名 `zhangzf`）
- **代码完整性**: 确保 `.gitignore` 已排除 `.env`、`local_storage/`、`__pycache__/` 等敏感和临时文件
- **团队协作**: 个人仓库，不影响其他 remote 的协作流程
