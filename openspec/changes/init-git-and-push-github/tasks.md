## 1. 前置检查

- [x] 1.1 检查 `gh` CLI 是否已安装（`gh --version`）
- [x] 1.2 检查 `gh` 认证状态（`gh auth status`），未认证时提示用户执行 `gh auth login`

## 2. Git 初始化与 .gitignore

- [ ] 2.1 创建 `.gitignore` 文件，排除 `.env`、`__pycache__/`、`*.pyc`、`local_storage/`、`.venv/`、`node_modules/`、`.idea/`、`.vscode/`、`dist/`、`build/`、`*.egg-info/`、`openspec/changes/archive/`
- [ ] 2.2 执行 `git init` 初始化仓库
- [ ] 2.3 执行 `git add .` 并检查 `git status`，确认敏感文件（`.env` 等）未被暂存

## 3. README 创建

- [ ] 3.1 创建 `README.md`，包含项目标题、简介、技术栈、目录结构、快速开始指南、API 文档说明

## 4. GitHub 仓库创建与推送

- [ ] 4.1 执行 `gh repo create` 创建 GitHub 仓库（公开仓库）
- [ ] 4.2 执行 `git add README.md` 并创建初始提交 `git commit -m "Initial commit"`
- [ ] 4.3 执行 `git push -u origin main` 推送代码到 GitHub
- [ ] 4.4 验证：`git remote -v` 和 `git log --oneline -1` 确认推送成功
