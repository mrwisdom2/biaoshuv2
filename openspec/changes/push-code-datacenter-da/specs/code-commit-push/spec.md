## ADDED Requirements

### Requirement: Stage all working directory changes
系统 SHALL 将所有未暂存的变更添加到 git 暂存区，包括新增、修改和删除的文件。

#### Scenario: Mixed changes staged
- **WHEN** 工作区存在已修改、新增和删除的文件
- **THEN** 执行 `git add -A` 后所有变更进入暂存区，`git status` 显示全部为 staged 状态

#### Scenario: Gitignore respected
- **WHEN** 工作区存在被 `.gitignore` 排除的文件
- **THEN** 这些文件不会被暂存，不出现在提交中

### Requirement: Commit with descriptive message
暂存完成后 SHALL 创建一次包含所有变更的提交，提交信息 SHALL 概括主要变更内容。

#### Scenario: Successful commit creation
- **WHEN** 暂存区包含变更
- **THEN** 创建提交，提交信息包含主要功能变更摘要（如异步任务队列、批量规则同步、Redis 通知等）

#### Scenario: No changes to commit
- **WHEN** 暂存区为空（无变更）
- **THEN** 跳过提交步骤，提示用户当前无需要提交的变更

### Requirement: Push to datacenter remote
提交完成后 SHALL 将代码推送到 `datacenter` remote 的对应分支。

#### Scenario: Successful push
- **WHEN** 本地有新的提交且 `datacenter` remote 已配置
- **THEN** 执行 `git push datacenter <current-branch>` 成功，目标仓库包含最新代码

#### Scenario: Push rejected due to divergence
- **WHEN** 目标 remote 分支与本地分支存在分歧
- **THEN** 提示用户选择 `--force` 推送或先 pull 合并

#### Scenario: Authentication required
- **WHEN** 推送需要认证
- **THEN** 提示用户输入 GitLab 用户名和 Personal Access Token

### Requirement: Verify push success
推送完成后 SHALL 验证目标仓库已包含最新提交。

#### Scenario: Remote contains latest commit
- **WHEN** 推送成功完成
- **THEN** 执行 `git log datacenter/<branch>` 显示最新的提交记录与本地一致
