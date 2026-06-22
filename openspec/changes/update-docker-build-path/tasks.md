## 1. 平台检测逻辑

- [x] 1.1 在 `scripts/deploy.sh` 中添加 `uname -s` 平台检测，区分 Linux 和 Windows (MINGW/MSYS/CYGWIN) 环境，将结果存入 `PLATFORM` 变量
- [x] 1.2 添加 `is_windows()` 辅助函数，通过匹配 `MINGW|MSYS|CYGWIN` 判断是否为 Windows 平台

## 2. 跨平台配置指引

- [x] 2.1 重构 insecure-registries 错误提示区域（第 33-49 行），根据 `PLATFORM` 变量分支输出不同配置指引
- [x] 2.2 添加 Windows 平台配置指引：Docker Desktop GUI 方式（Settings → Docker Engine → 添加 insecure-registries JSON → Apply & Restart）
- [x] 2.3 添加 Windows 平台备选配置指引：编辑 `%USERPROFILE%\.docker\daemon.json` 并重启 Docker Desktop
- [x] 2.4 保持 Linux 平台原有配置指引不变（`/etc/docker/daemon.json` + `sudo systemctl restart docker`）

## 3. 验证与测试

- [ ] 3.1 在 Windows 环境下执行 `bash scripts/deploy.sh`，验证 insecure-registries 未配置时输出 Windows 平台的配置指引
- [ ] 3.2 配置 insecure-registries 后重新执行 `bash scripts/deploy.sh`，验证构建、标签、推送流程正常完成
- [ ] 3.3 验证 `docker images` 中能看到正确打标签的 api 和 worker 镜像
