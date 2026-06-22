## Context

当前项目使用 GitHub 作为主仓库 (`origin: https://github.com/mrwisdom2/biaoshuv2.git`)，工作区包含 67 个文件的重大变更，涵盖异步任务队列、批量规则同步、Redis 通知、Docker 优化等功能模块。内部团队需要从内网 GitLab (`http://10.220.100.30/datacenterplatform/datacenter-da.git`) 访问代码。

**约束条件:**
- 当前环境为 Windows (Git Bash)
- 内网 GitLab 地址 `10.220.100.30` 需确保网络可达
- 需要处理认证问题（HTTP 协议需要用户名/密码或 token）

## Goals / Non-Goals

**Goals:**
- 将当前所有代码变更完整提交到本地 git 仓库
- 配置内网 GitLab 作为新的 remote
- 推送所有分支和标签到内网 GitLab
- 确保推送后代码完整性可验证

**Non-Goals:**
- 不修改现有 GitHub `origin` remote 配置（保留双 remote）
- 不设置自动同步机制（手动推送即可）
- 不修改 CI/CD pipeline 配置
- 不处理 Git LFS 迁移（当前项目未使用 LFS）

## Decisions

### 1. Remote 命名策略：使用 `datacenter` 作为新 remote 名称

**选择**: 添加新的 remote `datacenter` 指向内网 GitLab，保留原有 `origin` (GitHub)

**替代方案**:
- 替换 `origin` 为内网 GitLab → 会影响现有工作流
- 使用 `gitlab` 作为名称 → 不够具体，可能有多个 GitLab

**理由**: `datacenter` 名称明确指向数据中心仓库，语义清晰，不影响现有 GitHub 工作流。

### 2. 提交策略：单次提交所有变更

**选择**: 将所有未暂存和已暂存的变更合并为一次提交

**替代方案**:
- 按模块分多次提交 → 工作量大且当前变更已相互关联
- 使用现有暂存状态 → 部分文件未暂存

**理由**: 当前变更是一个完整的功能集合，单次提交保持历史简洁，提交信息应概括主要变更内容。

### 3. 认证方式：使用 HTTP + Token

**选择**: 通过 HTTP 协议配合 GitLab Personal Access Token 进行认证

**替代方案**:
- SSH 密钥 → 需要在内网 GitLab 配置 SSH key，设置更复杂
- 明文密码 → 安全性差

**理由**: HTTP + Token 方式简单直接，适合一次性推送场景。Token 可配置到 git credential 中避免重复输入。

## Risks / Trade-offs

- **[网络不可达]** → 推送前验证 `10.220.100.30` 连通性（ping 或 curl 测试）
- **[认证失败]** → 提前确认 GitLab 账户权限和 Token 有效性
- **[大文件推送慢]** → 检查是否有大文件（已删除 localfile/ 中的测试数据），必要时配置 `.gitignore`
- **[分支冲突]** → 如果目标仓库已有同名分支，需确认是否覆盖或使用不同分支名
- **[敏感信息泄露]** → 推送前检查 `.env` 等文件是否包含敏感信息，确保 `.gitignore` 正确配置
