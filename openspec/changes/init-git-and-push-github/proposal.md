## Why

项目目前尚未初始化 Git 版本控制，代码无法进行版本追踪、协作开发和备份。需要将代码托管到 GitHub，建立规范的版本管理流程，便于团队协作和后续开发迭代。

## What Changes

- 初始化 Git 仓库（`git init`）
- 创建 Python 标准 `.gitignore`，排除 `__pycache__`、`.env`、`local_storage/`、`node_modules`、`*.pyc` 等非必要文件
- 创建 `README.md`，包含项目简介、技术栈、快速开始指南
- 通过 `gh` CLI 在 GitHub 上创建新仓库
- 提交初始代码并推送到 GitHub

## Capabilities

### New Capabilities

- `github-repository-setup`: Git 仓库初始化、.gitignore 配置、README 创建、GitHub 仓库创建及代码推送

### Modified Capabilities

（无现有 spec 需要修改）

## Impact

- **新增文件**: `.gitignore`、`README.md`
- **工具依赖**: 需要 `gh` CLI（GitHub CLI）已安装并完成认证
- **无代码变更**: 不影响现有业务逻辑和 API
- **版本控制**: 所有项目文件（除 .gitignore 排除项）纳入 Git 管理
