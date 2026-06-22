## Context

当前部署体系包含 3 个文件：

- `scripts/deploy.sh` (138 行) — compose build → 镜像名解析 → tag → push
- `docker-compose.prod.yml` (20 行) — compose overlay，将 build 替换为 image 引用
- `docker-compose.yml` — 仅含 build 指令，无 image 字段

开发环境为 Windows Docker Desktop，内网仓库 `10.1.26.200:31500` 使用 HTTP 协议，需要在 Docker daemon 中配置 insecure-registries。

## Goals / Non-Goals

**Goals:**
- 将部署脚本从 138 行简化到约 30 行
- 消除 compose overlay 层，部署只需一个 compose 文件
- 使用 `docker build` + `crane push` 流式推送替代 `docker push`，解决内存溢出问题
- 支持跨平台（Windows Docker Desktop / Linux）的 insecure-registries 前置检查

**Non-Goals:**
- 不支持自定义版本标签（仅 `latest`）
- 不修改 Dockerfile 或镜像内容
- 不涉及 CI/CD 流水线

## Decisions

### 决策 1: `docker build` + `docker save` + `crane push` 替代 compose build + tag + push

**选择**: 分三步完成：
1. `docker build --target <service> -t <image> .` — 本地构建镜像
2. `docker save <image> -o <tarball>` — 导出为 tar 文件
3. `crane push <tarball> <image> --insecure` — crane 流式推送到内网仓库

**理由**:
- `docker push` 会将整个镜像加载到内存，在 WSL2 环境下容易导致内存溢出 (OOM)
- `crane push` 使用流式上传，逐层推送 blob，内存占用极低
- 脚本内置 crane 前置检查，未安装时给出安装指引
- 推送完成后自动清理临时 tar 文件

**备选方案**:
- `docker build --push` → 排除，`docker push` 内存溢出问题
- `docker compose build --push` → 排除，compose 生成的镜像名取决于项目目录名，不可控，且同样存在内存问题

### 决策 2: docker-compose.yml 内嵌 build + image 双字段

**选择**: 在 docker-compose.yml 的 api 和 worker 服务中同时声明 `build:` 和 `image:`。

```yaml
api:
  build:
    context: .
    target: api
  image: 10.1.26.200:31500/bidding-review/api:latest
```

**理由**: compose 行为为 — 有 `build:` 时本地构建，有 `image:` 时 `docker compose pull` 可从仓库拉取。`docker compose up` 优先使用本地已有镜像（无论来源），无需 overlay 文件。

**备选方案**: 保留 compose overlay → 排除，增加认知负担，每次部署需要 `-f` 两个文件。

### 决策 3: 使用 `uname -s` 检测平台输出跨平台指引

**选择**: 与之前探索结论一致，`uname -s` 区分 Linux / Windows (MINGW/MSYS/CYGWIN)，insecure-registries 未配置时输出对应平台的指引。

**理由**: Git Bash 下 `uname -s` 返回 `MINGW64_NT-*`，可靠区分。

## Risks / Trade-offs

- **[风险] 生产服务器 compose 文件未同步更新** → 缓解: deploy.sh 成功推送后输出部署命令提示，提醒同步
- **[权衡] 仅支持 latest 标签** → 可接受: 当前项目阶段不需要版本回滚能力，后续可通过 git tag 扩展
- **[风险] `--push` 在 insecure-registries 未配置时静默失败** → 缓解: 前置检查已覆盖，且 `--push` 失败时有明确错误输出
