## 1. 预检查

- [x] 1.1 检查当前 git 状态（`git status`），记录所有未提交的变更
- [x] 1.2 检查 `.gitignore` 配置，确认 `.env`、`local_storage/`、`__pycache__/` 等敏感文件已排除
- [x] 1.3 检查工作目录中是否有大文件（>50MB），如有则处理或排除
- [x] 1.4 测试内网 GitLab 网络连通性（`git ls-remote http://10.220.100.30/zhangzf/mywork.git`）

## 2. 配置 Git 用户信息

- [x] 2.1 设置项目级 `user.name` 为 `张子凡`（`git config user.name "张子凡"`）
- [x] 2.2 设置项目级 `user.email` 为 `zhangzf@windeyenergy.com`（`git config user.email "zhangzf@windeyenergy.com"`）
- [x] 2.3 验证配置生效（`git config user.name` 和 `git config user.email`）

## 3. 配置 mywork Remote

- [x] 3.1 检查是否已存在 `mywork` remote（`git remote -v`）
- [x] 3.2 如已存在则先移除（`git remote remove mywork`），然后添加 `git remote add mywork http://10.220.100.30/zhangzf/mywork.git`
- [x] 3.3 验证 remote 配置（`git remote -v` 确认 origin、mywork 都存在）
- [x] 3.4 测试 mywork remote 连通性（`git ls-remote mywork`）

## 4. 提交代码

- [ ] 4.1 暂存所有变更（`git add -A`）
- [ ] 4.2 确认暂存区内容正确（`git status` 检查 staged 文件列表）
- [ ] 4.3 创建提交，编写描述性提交信息（如包含中期评估报告和 openspec 变更更新）
- [ ] 4.4 验证提交成功（`git log --oneline -1`）

## 5. 推送到 mywork 仓库

- [ ] 5.1 确认当前分支名称为 `zifan`（`git branch --show-current`）
- [ ] 5.2 推送当前分支到 mywork remote 并设置上游跟踪（`git push -u mywork zifan`）
- [ ] 5.3 处理认证问题（如弹出凭据输入，输入 GitLab 密码）
- [ ] 5.4 验证推送成功（`git log mywork/zifan --oneline -1` 与本地 `zifan` 一致）

## 6. 最终验证

- [ ] 6.1 确认 origin (GitHub) remote 未受影响（`git log origin/zifan --oneline -1` 不变）
- [ ] 6.2 确认 datacenter remote 未受影响
- [ ] 6.3 确认 mywork remote 包含完整的提交历史（`git log mywork/zifan --oneline` 列出所有提交）
- [ ] 6.4 记录推送结果和 remote 配置信息
