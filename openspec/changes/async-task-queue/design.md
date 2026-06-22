## Context

当前系统采用 API + Worker 双服务架构，通过 Redis Pub/Sub 实现评审任务的通知分发。评审任务（申标评审、诊断）已具备异步处理能力：API 写入 MySQL `review_task` 表 → Redis Pub/Sub 通知 → Worker 认领并处理。

但规则管理类操作（同步、全量同步、批量增删改、一致性修复）全部在 API 进程中同步执行。这些操作涉及 Qdrant 向量写入和 BM25 索引全量重建，当规则数量达到数百条时耗时可达数分钟，存在超时风险。

Redis 当前仅用于 Pub/Sub 通知，未使用 List/Stream/Sorted Set 等数据结构。系统无 Celery/RQ 等任务队列依赖。

## Goals / Non-Goals

**Goals:**
- 规则管理操作异步化，API 立即返回 task_id，杜绝超时
- 基于 Redis List 实现轻量级任务队列，复用现有基础设施，零新增外部依赖
- Worker 扩展规则任务处理能力，复用现有 Qdrant/BM25/RuleDAO 组件
- 通用任务进度查询 API，支持前端轮询和进度条展示
- 任务状态持久化到 MySQL，服务重启后状态不丢失

**Non-Goals:**
- 不引入 Celery、RQ、Dramatiq 等重型任务队列框架
- 不改变评审任务（review/diagnosis）的现有处理流程
- 不实现任务优先级调度或多 Worker 并发消费
- 不实现 WebSocket 实时推送（使用轮询替代）
- 不实现任务重试和死信队列

## Decisions

### Decision 1: 基于 Redis List（LPUSH/BRPOP）实现任务队列

**选择**：使用 Redis List 的 `LPUSH`/`BRPOP` 作为任务队列机制。

**理由**：
- 系统已依赖 `redis-py`，无需新增依赖
- Redis List 的 `BRPOP` 提供阻塞式消费，与现有 Worker 的 Pub/Sub 监听模式兼容
- 满足当前单 Worker 顺序消费的场景，实现简单可靠
- `LPUSH` + `BRPOP` 天然实现 FIFO 队列语义

**替代方案**：
- **Redis Stream**：功能更丰富（消费者组、ACK、消息回溯），但当前单 Worker 场景不需要这些特性，增加了实现复杂度
- **Celery**：功能强大但引入过多依赖（kombu、billiard 等），与项目轻量级定位不符，且 Worker 进程已自行管理生命周期
- **RQ/Dramatiq**：仍需引入新依赖，且 Worker 模型与现有架构不匹配

### Decision 2: 新增 `async_task` MySQL 表持久化任务状态

**选择**：新建 `async_task` 表存储所有异步任务的状态、进度、结果。

**理由**：
- 服务重启后任务状态不丢失（对比纯 Redis Hash 方案）
- 与现有 `review_task` 表设计风格一致，运维团队熟悉
- 支持历史任务查询和审计
- 任务结果可长期保留，便于问题排查

**表结构设计**：
```sql
CREATE TABLE async_task (
    id              BIGINT AUTO_INCREMENT PRIMARY KEY,
    task_id         VARCHAR(64) NOT NULL UNIQUE,
    task_type       VARCHAR(32) NOT NULL,      -- 'rule_sync', 'rule_full_sync', 'rule_add', 'rule_update', 'rule_delete', 'rule_hard_delete', 'consistency_repair'
    status          VARCHAR(16) NOT NULL DEFAULT 'pending',  -- pending, processing, completed, failed
    progress        INT DEFAULT 0,             -- 已处理数量
    total           INT DEFAULT 0,             -- 总数量
    params          JSON,                      -- 任务参数（原始请求体）
    result          JSON,                      -- 任务结果
    error_message   TEXT,                      -- 失败原因
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_status (status),
    INDEX idx_task_type (task_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

**替代方案**：
- **纯 Redis Hash**：速度快但不持久化，Redis 重启后丢失所有任务状态
- **复用 review_task 表**：字段不匹配，强行复用导致表结构臃肿

### Decision 3: Worker 使用独立的规则任务监听线程

**选择**：在现有 Worker 进程中新增一个独立线程，专门监听规则任务队列（Redis List BRPOP），与评审任务的 Pub/Sub 监听并行运行。

**理由**：
- 规则操作（Qdrant + BM25）和评审操作（LLM + 文档解析）使用不同的基础设施，不会互相阻塞
- 规则任务通常耗时较短（秒级到分钟级），适合独立线程处理
- 复用 Worker 进程已初始化的 Qdrant/BM25/RuleDAO 组件，无需重复加载模型
- 避免引入多进程复杂度

**替代方案**：
- **独立 Worker 进程**：完全隔离但需要重复初始化基础设施，浪费资源
- **统一事件循环**：将所有任务类型合并到单一事件循环，但改动范围过大，影响现有评审流程稳定性

### Decision 4: 任务 ID 使用 UUID v4

**选择**：使用 `uuid.uuid4()` 生成 task_id。

**理由**：
- 全局唯一，无需数据库序列
- 可在 API 端生成后立即返回给客户端，无需等待数据库插入
- 与现有 `review_task.task_id` 的生成方式一致

### Decision 5: API 响应码保持 200，响应体统一为 AsyncResponse

**选择**：所有异步化的端点保持 `200 OK`，响应体统一为 `{"task_id": "...", "status": "pending", "message": "..."}` 格式。

**理由**：
- 与现有 `/review/submit` 端点的异步模式一致（该端点同样返回 200 + task_id）
- 请求被成功接受并入队是健康状态，200 语义准确
- 避免客户端/网关对 202 的兼容性问题
- 客户端只需适配响应体结构变化，无需修改 HTTP 层状态码处理逻辑
- 减少 Breaking Change 范围

**替代方案**：
- **202 Accepted**：HTTP 规范语义更精确，但与现有端点风格不一致，且引入不必要的客户端适配成本

## Risks / Trade-offs

### [Risk] Worker 单点故障导致任务堆积
→ **Mitigation**：任务持久化在 MySQL 中，Worker 重启后自动认领 pending 状态的任务继续处理。Redis 队列中的任务仅在 Worker BRPOP 后才出队，未出队的任务不会丢失。

### [Risk] Worker 处理规则任务时阻塞评审任务
→ **Mitigation**：使用独立线程处理规则任务，评审任务的 Pub/Sub 监听和处理不受影响。两个任务类型在不同的线程中并行运行。

### [Trade-off] 无任务优先级调度
→ 当前所有规则任务按 FIFO 顺序处理，不支持优先级插队。对于当前单 Worker 场景这是合理的简化，未来如需优先级可引入 Redis Sorted Set 替代 List。

### [Trade-off] 客户端需要轮询
→ 相比 WebSocket 推送，轮询有延迟且增加 API 请求量。但实现简单，3-5 秒的轮询间隔对规则操作（通常分钟级）足够，且与现有的评审任务状态查询（`GET /review/{task_id}/status`）模式一致。

### [Risk] API Breaking Change — 响应格式变更
→ **Mitigation**：所有规则操作端点响应体格式变更，提供明确的 API 升级说明。前端需同步适配轮询逻辑。

### [Risk] 任务进度更新的原子性
→ **Mitigation**：进度更新通过 MySQL `UPDATE async_task SET progress=? WHERE task_id=?` 实现，天然原子。Redis 中额外缓存进度信息用于快速查询，MySQL 作为最终一致性来源。
