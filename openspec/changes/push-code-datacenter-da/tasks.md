## 1. 预检查

- [x] 1.1 检查当前 git 状态，确认所有变更文件（`git status`）
- [x] 1.2 检查 `.gitignore` 配置，确保敏感文件（`.env`、密钥等）被排除
- [x] 1.3 检查是否有大文件（>50MB）需要处理
- [x] 1.4 验证内网 GitLab 地址 `10.220.100.30` 的网络连通性

## 2. 配置 Git Remote

- [x] 2.1 检查是否已存在 `datacenter` remote（`git remote -v`）
- [x] 2.2 添加或更新 `datacenter` remote 指向 `http://10.220.100.30/datacenterplatform/datacenter-da.git`
- [x] 2.3 验证 remote 配置正确（`git remote -v` 确认 origin 和 datacenter 都存在）
- [x] 2.4 测试 remote 连通性（`git ls-remote datacenter`）

## 3. 提交代码

- [ ] 3.1 暂存所有变更（`git add -A`）
- [ ] 3.2 确认暂存区内容正确（`git status` 检查 staged 文件列表）
- [ ] 3.3 创建提交，编写描述性提交信息，概括主要变更内容
- [ ] 3.4 验证提交成功（`git log --oneline -1`）

## 4. 推送到目标仓库

- [ ] 4.1 确认当前分支名称（`git branch --show-current`）
- [ ] 4.2 推送当前分支到 `datacenter` remote（`git push datacenter <branch>`）
- [ ] 4.3 处理认证问题（如需要，配置 GitLab Token）
- [ ] 4.4 验证推送成功（`git log datacenter/<branch> --oneline -1` 与本地一致）

## 5. 最终验证

- [ ] 5.1 确认 origin (GitHub) remote 未受影响
- [ ] 5.2 确认目标仓库包含完整的提交历史
- [ ] 5.3 记录推送结果和 remote 配置信息
