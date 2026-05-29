## Context

项目是一个基于 FastAPI 的智能化标书评审系统（Python 3.10+），包含 API 服务、后台 Worker、Docker 部署配置等。项目目录结构完整，代码约 5000+ 行，但尚未初始化 Git。

开发环境为 macOS，需要检查 `gh` CLI 是否可用。

## Goals / Non-Goals

**Goals:**

- 初始化 Git 仓库并完成首次提交
- 创建规范的 `.gitignore`，排除敏感信息和构建产物
- 创建清晰的 `README.md`，便于新成员快速上手
- 通过 `gh` CLI 创建 GitHub 仓库并推送代码
- 所有操作可回滚（删除 .git 即可）

**Non-Goals:**

- 不配置 CI/CD（GitHub Actions 等，后续可做）
- 不设置分支保护策略
- 不配置 GitHub 模板（issue/PR template）
- 不创建 license 文件

## Decisions

### 1. 使用 gh CLI 创建仓库

**选择**: 通过 `gh repo create` 命令创建 GitHub 仓库，而非手动在网页上操作。

**理由**: 自动化、可脚本化、与后续推送操作无缝衔接。`gh` 是 GitHub 官方 CLI 工具，支持认证、仓库创建、代码推送全流程。

**备选方案**:
- 手动在 GitHub 网页创建仓库 → 需要用户额外操作步骤，不够流畅
- 使用 GitHub API + curl → 需要手动管理 token，复杂度高

### 2. .gitignore 策略

**选择**: 基于 Python 标准模板，额外添加项目特有的排除项（`local_storage/`、`openspec/changes/archive/`）。

**排除项**:
- Python: `__pycache__/`、`*.pyc`、`.venv/`、`*.egg-info/`
- 环境: `.env`（包含敏感信息）
- 构建: `dist/`、`build/`
- 数据: `local_storage/`（运行时生成的文件）
- IDE: `.idea/`、`.vscode/`
- 归档: `openspec/changes/archive/`

### 3. README 内容

**选择**: 简洁实用，包含项目简介、技术栈、目录结构、快速开始、API 文档链接。

**理由**: 新成员和外部协作者需要快速了解项目概况和运行方式。

### 4. 初始提交策略

**选择**: 单个初始提交（`Initial commit`），包含所有现有代码。

**理由**: 项目是首次纳入版本控制，没有历史提交需要保留。后续开发按功能/修复进行原子提交。

## Risks / Trade-offs

- **[gh CLI 未安装或未认证]** → 在实施前检查 `gh auth status`，如未就绪则提示用户安装和认证
- **[敏感信息泄露]** → `.gitignore` 必须在首次提交前创建，确保 `.env` 等文件不被提交；实施时先用 `git status` 检查待提交文件列表
- **[大文件问题]** → 检查是否有大文件（模型权重、数据集等），如有则添加到 `.gitignore` 或使用 Git LFS
