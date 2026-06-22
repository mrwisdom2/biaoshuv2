## Why

当前规则同步操作（`/api/v1/sync/rules`、`/api/v1/rules/full-sync`、批量增删改）全部在 API 进程中同步执行。当规则库规模较大（如 819 条规则的 Embedding 写入 Qdrant + BM25 全量重建）时，HTTP 请求耗时可达数分钟，极易触发网关或客户端超时。系统已具备 API + Worker 双服务架构和 Redis 基础设施，引入异步任务队列是自然且低风险的架构升级。

## What Changes

- **规则操作异步化**：将所有重计算量的规则操作（sync/rules、full-sync、batch add/update/delete、consistency-repair）从 API 同步执行改为提交到 Redis 任务队列，API 立即返回 `200 OK` + `task_id`
- **通用任务队列基础设施**：基于 Redis List 实现轻量级任务队列（不引入 Celery 等重依赖），支持任务入队、出队、进度更新
- **Worker 扩展**：Worker 服务新增规则任务处理通道，监听 Redis 队列并在后台执行规则同步/增删改操作，实时更新进度
- **任务进度查询 API**：新增 `GET /api/v1/tasks/{task_id}/status` 端点，返回任务状态（pending/processing/completed/failed）和进度信息（已处理/总数）
- **统一任务状态存储**：新增 `async_task` MySQL 表，持久化所有异步任务的状态、进度、结果，替代纯内存状态跟踪

## Capabilities

### New Capabilities
- `async-task-queue`: 基于 Redis List 的轻量级异步任务队列基础设施，包括任务入队/出队、状态管理、进度跟踪
- `async-rule-operations`: 将规则同步、全量同步、批量增删改等操作迁移到异步队列执行，API 返回 task_id
- `task-progress-api`: 通用任务进度查询 API，支持前端轮询获取任务状态和进度百分比

### Modified Capabilities
- `batch-rule-sync`: API 端点从同步执行改为异步提交，响应体从同步结果改为 task_id
- `external-db-sync`: full-sync 端点从同步执行改为异步提交
- `redis-notification`: Redis 使用从纯 Pub/Sub 通知扩展为同时支持 List 队列（任务分发）和 Pub/Sub（任务唤醒）

## Impact

- **API 端 (`app/api/router.py`)**：规则相关端点改为入队逻辑，新增任务查询端点，响应码保持 200 不变，响应体格式变更
- **Worker 端 (`worker.py`)**：新增规则任务处理循环，复用现有 `QdrantVectorStore`、`BM25Manager`、`RuleDAO` 等基础设施
- **数据库**：新增 `async_task` 表存储任务状态
- **Redis**：新增 List 类型 key 用于任务队列，新增 Hash 类型 key 用于进度存储
- **前端/客户端**：响应码不变（200），仅需适配响应体结构（从同步结果改为 task_id + status），实现轮询逻辑查询任务进度
- **依赖**：无新增外部依赖，复用现有 `redis-py` 库
- **Breaking**：规则操作相关 API 的响应体格式变更（从同步结果改为 task_id），客户端需适配轮询
