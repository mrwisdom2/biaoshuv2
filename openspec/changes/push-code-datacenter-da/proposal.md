## Why

当前项目代码托管在 GitHub (`origin: https://github.com/mrwisdom2/biaoshuv2.git`)，需要同步推送到内部 GitLab 仓库 (`http://10.220.100.30/datacenterplatform/datacenter-da.git`)，以便内网团队协作和部署。当前工作区包含 67 个文件的重大变更（+5538/-4302 行），涵盖异步任务队列、批量规则同步、Redis 通知等多个功能模块，需要确保代码完整提交并推送到目标仓库。

## What Changes

- 添加内部 GitLab 仓库作为新的 git remote（`datacenter-da` 或更新 `origin`）
- 将当前所有已暂存和未暂存的变更提交到本地仓库
- 推送代码到 `http://10.220.100.30/datacenterplatform/datacenter-da.git`
- 确保 `.gitignore` 正确配置，排除不需要的文件（如 `localfile/` 中的测试数据已被删除）

## Capabilities

### New Capabilities
- `git-remote-setup`: 配置内部 GitLab 仓库 remote，支持双 remote 或切换 origin
- `code-commit-push`: 提交当前工作区变更并推送到目标仓库的完整流程

### Modified Capabilities
<!-- 无需修改现有 spec -->

## Impact

- **Git 配置**: 新增或修改 git remote 配置
- **CI/CD**: 内部 GitLab 可能需要配置对应的 CI pipeline
- **团队协作**: 内网团队可直接从 `10.220.100.30` 拉取代码
- **部署**: Docker 镜像构建和部署流程可能需要适配新的仓库地址
