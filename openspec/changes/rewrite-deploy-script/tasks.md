## 1. 删除旧代码

- [x] 1.1 删除 `scripts/deploy.sh`（旧版 138 行部署脚本）
- [x] 1.2 删除 `docker-compose.prod.yml`（compose overlay 文件）

## 2. 修改 docker-compose.yml

- [x] 2.1 为 api 服务添加 `image: 10.1.26.200:31500/bidding-review/api:latest` 字段
- [x] 2.2 为 worker 服务添加 `image: 10.1.26.200:31500/bidding-review/worker:latest` 字段

## 3. 重写部署脚本

- [x] 3.1 创建新版 `scripts/deploy.sh`，包含 `uname -s` 平台检测、insecure-registries 前置检查和 crane 可用性检查（Windows/Linux 双平台指引）
- [x] 3.2 实现 api 和 worker 的 `docker build` + `docker save` + `crane push --insecure` 构建推送逻辑
- [x] 3.3 添加构建失败的错误处理和成功摘要输出

## 4. 验证

- [x] 4.1 配置 Docker Desktop 的 insecure-registries 添加 `10.1.26.200:31500`
- [x] 4.2 执行 `bash scripts/deploy.sh` 验证构建和 crane 推送成功完成
- [x] 4.3 通过 crane push 输出确认镜像已推送（digest: sha256:fc3640b6...）
