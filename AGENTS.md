# 项目协作规则

在开始编码前，**必须先阅读以下文档**：

- `architecture.md` — 系统架构（四层 DDD、数据流、外部依赖）
- `app/backend-patterns.md` — 后端模式（分层设计、异常处理、测试策略）
- `app/api/api-contract.md` — API 契约（接口列表、错误格式、命名规范）
- `core-flows.md` — 核心业务流程（评审全流程、规则同步、检索管道）
- `app/engines/engine-patterns.md` — 引擎层模式（文档解析、检索、判决、批注）

---

## 硬性规则

### 1. 分层依赖方向

**严格单向**，禁止反向依赖：

```
api/worker → orchestration → engines → infrastructure → core
```

- `core` 层禁止导入任何其他层
- `infrastructure` 层只能导入 `core`
- `engines` 层只能导入 `core` + `infrastructure`（通过依赖注入）
- `orchestration` 层只能导入 `core` + `engines`
- `api` 层只能导入 `core` + `infrastructure`（DAO）+ `core.task_queue`

### 2. 不可变上下文

`ReviewContext` 是 `@dataclass(frozen=True)`，全管线只读透传。

**禁止**：
- 修改 ReviewContext 的任何字段
- 在引擎层创建新的 ReviewContext（由 Worker/API 创建后透传）
- 在引擎层出现 `if tenant_id == 'v2'`（路由逻辑集中在 ReviewContextFactory）

### 3. 死锁预防

**禁止在 LLM/Qdrant 调用期间持有 DB 连接**。

- Worker 在调用 `Pipeline.execute()` 前必须释放 DB 连接
- Pipeline 执行期间不持有长事务
- DAO 操作使用 `with pool.get_connection()` 自动提交

### 4. 三写一致性

规则增删改操作必须同步 MySQL + Qdrant + BM25。

**顺序**：
1. 先写 MySQL（主）
2. 再写 Qdrant（从，失败不阻断）
3. 最后重建 BM25（从，失败不阻断）

**降级**：响应中标识 `qdrant_synced` / `bm25_synced` 实际状态。

### 5. 批注倒序插入

Word 文档批注按 `para_idx` 降序插入，防止索引漂移。

**禁止**：
- 正序插入（会导致索引偏移）
- 使用 `doc.paragraphs.insert()`（无此方法）

**正确做法**：
```python
risks.sort(key=lambda r: r.clause.anchor.para_idx, reverse=True)
target_para._p.addnext(new_p._p)  # O(1) 物理指针
```

### 6. 检索管道短路保护

任一过滤器输出空集 → 立即返回，不调用下游。

**禁止**：
- 空集继续调用下一个过滤器
- 空集调用 LLM（浪费成本）

### 7. 异常转换

- Infrastructure 层捕获所有第三方异常，转化为 `InfrastructureError`
- Engines 层捕获 infrastructure 异常，转化为 `EngineError`
- API 层捕获所有异常，转化为 HTTP 状态码 + JSON 响应

**禁止**：
- 抛出原始第三方异常（如 `pymysql.err.OperationalError`）
- 在引擎层捕获异常后静默忽略（必须记录日志或抛出）

### 8. 日志脱敏

使用 `app.core.logger.logger`，内置 `SensitiveFilter` 自动屏蔽 API Key、密码、Token 等敏感信息。

**禁止**：
- 使用 `print()` 输出日志
- 在日志中直接打印 API Key、密码、Token

### 9. 异步任务队列

规则增删改和一致性修复等耗时操作通过 `TaskQueueService`（`app/core/task_queue.py`）提交异步任务，由 Worker 消费执行。

- API 层提交任务后立即返回 `task_id`，不阻塞请求
- Worker 通过 Redis 监听任务队列，消费后更新 `async_task` 表状态
- 任务类型：`rule_sync`、`rule_full_sync`、`rule_add`、`rule_update`、`rule_delete`、`rule_hard_delete`、`consistency_repair`

**禁止**：
- 在 API 请求线程中同步执行耗时的规则操作
- 绕过 TaskQueueService 直接调用 RuleTaskHandler

---

## Core 层实现规则

### 数据模型

- 使用 Pydantic BaseModel 定义（如 `Clause`、`JudgmentResult`）
- 字段必须有类型注解和默认值
- 禁止包含业务逻辑（纯数据载体）

### 配置管理

- 环境变量通过 `pydantic-settings` 加载（`app/core/config.py`）
- 常量定义在 `app/core/constants.py`（如 `RetrievalConfig`、`PipelineConfig`、`DocumentConfig`）
- 禁止在代码中硬编码配置值

### 运行时参数管理

- 通过 `app/core/parameter_manager.py` 实现运行时动态调参
- `constants.py` 使用自定义元类 `_ParameterMeta`，将属性访问委托给 `ParameterManager`
- 可修改参数列表：`UPDATABLE_PARAMS`（检索阈值、Top-K、LLM 配置等）
- API 接口：`GET/PUT /api/v1/config/parameters`，`POST /api/v1/config/parameters/reset`
- 修改后新请求立即生效，无需重启

### 异常定义

- 继承 `SystemBaseError`
- 包含 `message`（用户可读）和 `detail`（调试信息）
- 按层级命名：`InfrastructureError` → `DatabaseError`、`VectorStoreError`、`LLMError`、`LLMTimeoutError`、`StorageError`、`MessagingError`、`IndexError_`
- 引擎层：`EngineError` → `DocumentParseError`、`AnnotationError`、`RetrievalError`、`JudgmentError`、`PromptParseError`
- 编排层：`PipelineError`

### 异步任务队列

- `TaskQueueService`（`app/core/task_queue.py`）封装任务提交逻辑
- 通过 Redis 队列连接 API 和 Worker
- 任务状态持久化到 MySQL `async_task` 表（`AsyncTaskDAO`）

---

## Infrastructure 层实现规则

### DB 操作

- 连接池：`app/infrastructure/db/pool.py`（pymysql + DBUtils）
- 使用上下文管理器：`with pool.get_connection() as conn`
- 单表 CRUD 自动提交，无需显式 `conn.commit()`
- 任务抢占使用 `with pool.get_transaction()` 显式事务

**DAO 模块**：
- `dao.py`：`ReviewTaskDAO`、`DocumentDAO`、`RuleDAO`、`ExternalRuleDAO`
- `async_task_dao.py`：`AsyncTaskDAO`（异步任务状态持久化）

**禁止**：
- 持有连接超过 1 秒
- 在 LLM/Qdrant 调用期间持有连接

### Qdrant 操作

- 客户端：`app/infrastructure/vector/qdrant_client.py`
- 向量维度：1024（bge-large-zh-v1.5），本地嵌入推理
- 强制 `normalize=True`
- 批量写入分批（每批 100 条）

**Payload 结构**：
- 基础字段（始终写入）：`rule_id`, `rule_content`, `standard_opinion`, `keywords`
- 可选字段（非空时写入）：`synonyms`, `category`, `rectification_guidance`

### BM25 操作

- 管理器：`app/infrastructure/index/bm25_manager.py`
- 全量同步使用 filelock 跨进程保护
- 分词：jieba + 停用词过滤
- 缓存到磁盘：`local_storage/bm25_cache/{index_key}.pkl`

### LLM 操作

- 客户端：`app/infrastructure/llm/client.py`
- 使用 dashscope SDK（`qwen-plus` / `qwen-flash`）
- tenacity 重试：3 次，2s 间隔
- ThreadPoolExecutor 并发（20 线程）
- 超时：60s

**禁止**：
- 在 LLM 调用期间持有 DB 连接
- 忽略 LLM 超时（必须捕获 `LLMTimeoutError`）

### OSS 操作

- 管理器：`app/infrastructure/storage/oss_manager.py`
- 下载：`oss.get_object_to_file()`
- 上传：`oss.put_object_from_file()`
- 签名 URL：`oss.sign_url("GET", oss_key, expires=3600)`

**降级**：OSS 上传失败时，降级使用本地路径。

### 消息队列

- Kafka：`app/infrastructure/messaging/kafka_manager.py`（实时事件通知，topic: `topic_review_events`）
- Redis：`app/infrastructure/messaging/redis_manager.py`（任务即时通知 + 异步任务队列）

### 外部数据库操作

- 使用独立的 `ExternalConnectionPool`（`get_external_pool()`）
- 仅用于读取，不写入外部数据库
- 连接配置通过 `.env` 中的 `EXT_DB_*` 参数
- 外部表名通过 `EXT_TABLE_<LIB_TYPE>` 配置

**禁止**：
- 使用本地连接池访问外部数据库
- 在外部数据库上执行写入操作
- 外部连接失败时影响本地核心功能

---

## Engines 层实现规则

### 通用规则

- 引擎必须无状态，支持并发
- 通过构造函数注入 infrastructure 组件
- 禁止直接创建 infrastructure 实例

### DocumentEngine

- 解析：`app/engines/document/parser.py`（Word 解析 + 锚点生成）
- 解析过程只读，不修改 doc_obj
- 返回 `(doc_obj, clauses)` 元组
- 段落分块：MAX_CHUNK_LENGTH=300, OVERLAP=40
- 表格递归深度 ≤ 3

### AnnotationEngine

- 批注：`app/engines/document/annotator.py`
- 评语构建：`app/engines/document/comment_builder.py`
- 防重指纹：`(para_idx/cell_addr + opinion[:20])`
- 倒序插入：`risks.sort(key=para_idx, reverse=True)`
- O(1) 物理指针：`paragraph._p.addnext(new_p._p)`
- 标黄：`highlight_color = WD_COLOR_INDEX.YELLOW`
- 红字：`RGBColor(255, 0, 0)`，前缀 `【审查意见】`

### RetrievalEngine

- 引擎：`app/engines/retrieval/engine.py`（管道编排 + 短路保护）
- 过滤器：`app/engines/retrieval/filters.py`
- 混合检索：`app/engines/retrieval/retriever.py`（HybridRetriever：向量 + BM25）
- 管道编排：HybridRetriever → SimilarityGate → MMR → CrossEncoder → OpinionDedup
- 短路保护：空集立即退出
- 不直接调用 Qdrant/BM25（通过注入的 HybridRetriever）

### JudgmentEngine

- 引擎：`app/engines/judgment/engine.py`（策略路由 + LLM 调用）
- 策略：`app/engines/judgment/strategies.py`
- 策略路由：`STRATEGY_MAP[context.strategy_type]`
- 不直接调用 LLM（通过注入的 LLMClient）
- 容错解析：JSON 解析失败时返回 `is_violation=False`

### DiagnosisEngine

- 管线：`app/engines/diagnosis/pipeline.py`
- 独立的诊断执行管线，用于验证和测试
- 通过 `/api/v1/diagnosis/*` 端点访问
- API 在后台线程中执行诊断任务

### RuleTaskHandler

- 处理器：`app/engines/rule_task_handler.py`
- 处理 7 种异步规则操作类型：
  - `rule_sync`：从外部数据库增量同步规则
  - `rule_full_sync`：全量同步（Replace 策略：清空本地 → 全量导入）
  - `rule_add`：批量新增规则（三写一致性）
  - `rule_update`：批量更新规则
  - `rule_delete`：批量软删除规则
  - `rule_hard_delete`：批量物理删除规则
  - `consistency_repair`：MySQL vs Qdrant 一致性修复
- 由 Worker 消费 Redis 队列任务后调用

### Prompt 策略

**TechPromptStrategy（V1）**：
- 双轨制：核增审计 + 错误匹配
- 分类依据：`standard_opinion` 是否包含"核增"/"注意"
- V1 数据中 `rectification_guidance` 恒为空，不参与判断

**BizPromptStrategy（V2）**：
- 单轨制：自动化评审
- `standard_opinion` 实际是"错误原因分析"
- `rectification_guidance` 实际是"期望条款/修改建议"（与 V1 统一字段名）
- 丢弃 `violation_summary`，意见来自 `standard_opinion`

---

## Orchestration 层实现规则

### Pipeline

- 管线：`app/orchestration/pipeline.py`（`ReviewPipeline` 类）
- 通过构造函数注入四大引擎（Document、Retrieval、Judgment、Annotation）
- 六步流水线编排
- 使用 `ThreadPoolExecutor` 进行并发条款处理
- 通过 `PipelineStats` 收集统计信息
- 顶层 `try...except` 兜底，写入 `error_message`
- 分块循环：CHUNK_SIZE=50

**禁止**：
- 在 Pipeline 中持有 DB 连接
- 在 Pipeline 中直接调用 infrastructure 组件

---

## API 层实现规则

### Router

- 路由：`app/api/router.py`
- 只处理 HTTP 输入输出，不承载业务编排
- 参数校验由 Pydantic BaseModel 完成
- 错误响应统一使用 HTTPException
- 耗时操作（规则增删改、一致性修复）通过 `TaskQueueService` 提交异步任务

**API 端点概览**：

| 分类 | 端点 | 说明 |
|------|------|------|
| 评审 | `POST /review/submit` | 提交评审任务 |
| | `GET /review/{task_id}/status` | 查询任务状态 |
| | `GET /review/{task_id}/download` | 下载批注 docx |
| | `GET /review/{task_id}/download-json` | 下载 JSON 结果 |
| 上传 | `POST /upload` | 上传文件 |
| 规则 | `GET /rules/query` | 查询规则 |
| | `POST /rules/add` | 批量新增（异步） |
| | `POST /rules/delete` | 批量软删除（异步） |
| | `POST /rules/hard-delete` | 批量物理删除（异步） |
| | `POST /rules/update` | 批量更新（异步） |
| | `POST /rules/full-sync` | 外部库全量同步（异步） |
| | `POST /sync/rules` | 批量规则同步（异步） |
| 诊断 | `POST /diagnosis/submit` | 提交诊断任务 |
| | `GET /diagnosis/{task_id}/report` | 获取诊断报告 |
| 参数 | `GET /config/parameters` | 获取所有参数 |
| | `PUT /config/parameters` | 批量更新参数 |
| | `POST /config/parameters/reset` | 重置参数 |
| 任务 | `GET /tasks/{task_id}/status` | 异步任务进度 |
| | `GET /tasks` | 异步任务列表 |
| 管理 | `GET /admin/consistency-check` | MySQL vs Qdrant 一致性检查 |
| | `POST /admin/consistency-repair` | 修复一致性（异步） |

**禁止**：
- 在 Router 中编写业务逻辑
- 直接调用 Pipeline（由 Worker 负责）
- 在 API 线程中同步执行耗时的规则操作

### 请求/响应模型

- 使用 Pydantic BaseModel
- 字段必须有类型注解和 Field 描述
- 响应直接返回业务数据，不包裹额外层级

---

## Worker 实现规则

### 架构

- Worker 是**独立的 HTTP 服务进程**（`worker.py`），运行在独立端口
- 通过 HTTP POST `/tasks/dispatch` 从 API 接收评审任务分发
- 同时监听 Redis 异步任务队列，消费规则操作任务

### 评审任务处理

- 初始化 ReviewContext（通过 ReviewContextFactory）
- 从 OSS 下载文档到 local_storage/
- 调用 `ReviewPipeline.execute()`
- 上传结果到 OSS
- 更新 task status + result_oss_key
- 通过 Kafka 发布评审事件

### 异步任务处理

- 监听 Redis 队列（`app/core/task_queue.py`）
- 反序列化任务后调用 `RuleTaskHandler` 执行对应操作
- 更新 `async_task` 表状态（pending → processing → completed/failed）
- 任务抢占使用 `SELECT ... FOR UPDATE SKIP LOCKED`

**禁止**：
- 在 Pipeline 执行期间持有 DB 连接
- 忽略 Pipeline 异常（必须捕获并写入 error_message）
- 忽略异步任务异常（必须更新任务状态为 failed + error_message）

---

## 测试规则

### 单元测试

- 放在 `tests/test_unit/`（当前 27 个测试文件）
- Mock 所有 infrastructure 依赖
- 测试 Core 层数据模型、Strategies 的 Prompt 构建和解析、Filters 的独立过滤逻辑
- 覆盖：config、constants、context、DAO、filters、Kafka、LLM、OSS、Qdrant、Redis、参数管理、strategies、Router（管理/诊断/规则/上传）、Worker 生命周期

### 功能测试

- 放在 `tests/test_functional/`
- 测试多组件协作（如 RRFFuser、BM25、检索管道）

### E2E 测试

- 放在 `tests/test_e2e/`
- Mock Qdrant/LLM/MySQL
- 测试完整 Pipeline（包括诊断管线、本地文件评审）
- 验证输出文件存在性

### API 测试

- 放在 `tests/test_api/`
- 使用 FastAPI TestClient
- Mock infrastructure 层
- 覆盖：批量同步、配置 API、诊断 API、规则 CRUD

### 测试辅助

- `conftest.py`：全局 fixture
- `conftest_factories.py`：测试工厂函数

---

## 命名规范

### 文件命名

- 模块文件：`snake_case.py`（如 `qdrant_client.py`）
- 测试文件：`test_<module>.py`（如 `test_strategies.py`）
- 脚本文件：`<action>_<target>.py`（如 `upload_rules.py`）

### 类命名

- 数据模型：`PascalCase`（如 `JudgmentResult`）
- 引擎类：`<功能>Engine`（如 `RetrievalEngine`）
- DAO 类：`<表名>DAO`（如 `ReviewTaskDAO`、`AsyncTaskDAO`）
- 管理器类：`<功能>Manager`（如 `KafkaManager`、`RedisManager`）
- 服务类：`<功能>Service`（如 `TaskQueueService`）
- 处理器类：`<功能>Handler`（如 `RuleTaskHandler`）
- 异常类：`<类型>Error`（如 `VectorStoreError`）

### 函数命名

- 公开方法：`snake_case`（如 `extract_clauses`）
- 私有方法：`_snake_case`（如 `_classify_rules`）
- 常量：`UPPER_SNAKE_CASE`（如 `MAX_CHUNK_LENGTH`）

### 字段命名

- API 请求/响应：`snake_case`（如 `task_id`、`rule_content`）
- 数据库字段：`snake_case`（如 `created_at`、`standard_opinion`）

---

## 项目结构

```
app/
├── api/                          # HTTP 路由层
│   ├── router.py                 #   FastAPI 路由（所有端点）
│   └── api-contract.md           #   API 契约文档
├── core/                         # 核心层（零外部依赖）
│   ├── config.py                 #   pydantic-settings 配置
│   ├── constants.py              #   运行时可调常量（元类代理）
│   ├── context.py                #   ReviewContext（不可变数据类）
│   ├── exceptions.py             #   分层异常体系
│   ├── logger.py                 #   统一日志 + SensitiveFilter
│   ├── parameter_manager.py      #   运行时参数管理
│   ├── schemas.py                #   Pydantic 数据模型
│   └── task_queue.py             #   异步任务队列服务
├── engines/                      # 引擎层（无状态、依赖注入）
│   ├── document/                 #   文档引擎（解析 + 批注）
│   │   ├── parser.py             #     Word 解析 + 锚点生成
│   │   ├── annotator.py          #     倒序批注插入
│   │   └── comment_builder.py    #     评语构建
│   ├── retrieval/                #   检索引擎
│   │   ├── engine.py             #     管道编排 + 短路保护
│   │   ├── filters.py            #     过滤阶段
│   │   └── retriever.py          #     HybridRetriever（向量 + BM25）
│   ├── judgment/                 #   判决引擎
│   │   ├── engine.py             #     策略路由 + LLM 调用
│   │   └── strategies.py         #     Tech/Biz 策略实现
│   ├── diagnosis/                #   诊断引擎
│   │   └── pipeline.py           #     诊断管线
│   ├── rule_task_handler.py      #   异步规则操作处理器
│   └── engine-patterns.md        #   引擎模式文档
├── infrastructure/               # 基础设施层（第三方封装）
│   ├── db/                       #   MySQL
│   │   ├── pool.py               #     连接池（pymysql + DBUtils）
│   │   ├── dao.py                #     ReviewTask/Document/Rule/ExternalRule DAO
│   │   └── async_task_dao.py     #     异步任务 DAO
│   ├── vector/                   #   Qdrant 向量存储
│   │   └── qdrant_client.py      #     向量操作 + 本地嵌入
│   ├── index/                    #   BM25 索引
│   │   └── bm25_manager.py       #     倒排索引管理
│   ├── llm/                      #   LLM 调用
│   │   └── client.py             #     DashScope 封装 + 重试
│   ├── messaging/                #   消息队列
│   │   ├── kafka_manager.py      #     Kafka 事件发布
│   │   └── redis_manager.py      #     Redis 操作 + 即时通知
│   └── storage/                  #   对象存储
│       └── oss_manager.py        #     阿里云 OSS 操作
└── orchestration/                # 编排层
    └── pipeline.py               #   ReviewPipeline（六步流水线）

tests/
├── test_unit/                    # 27 个单元测试文件
├── test_functional/              # 功能测试（BM25、RRF、检索管道）
├── test_e2e/                     # 端到端测试（Pipeline、诊断、本地评审）
├── test_api/                     # API 测试（批量同步、配置、诊断、规则 CRUD）
├── conftest.py                   # 全局 fixture
└── conftest_factories.py         # 测试工厂

scripts/                          # 14 个辅助脚本
main.py                           # FastAPI 入口
worker.py                         # Worker 进程（HTTP + Redis 队列）
docker-compose.yml                # Docker Compose 编排
Dockerfile                        # 容器镜像构建
```

---

## 完成前检查

在提交代码前，必须确认：

1. **分层依赖**：是否违反单向依赖规则？
2. **不可变上下文**：是否修改了 ReviewContext？
3. **死锁预防**：LLM/Qdrant 调用期间是否持有 DB 连接？
4. **三写一致性**：规则增删改是否同步 MySQL + Qdrant + BM25？
5. **批注倒序**：Word 批注是否按 para_idx 降序插入？
6. **短路保护**：检索管道空集是否立即退出？
7. **异常转换**：是否捕获并转化了第三方异常？
8. **日志脱敏**：是否使用了 `app.core.logger.logger`？
9. **异步任务**：耗时操作是否通过 TaskQueueService 提交？
10. **测试覆盖**：是否编写了对应的单元测试？
11. **命名规范**：是否符合 snake_case / PascalCase 规则？

---

## 禁止行为

- ❌ 在 `core` 层导入 `infrastructure` / `engines` / `api`
- ❌ 修改 `ReviewContext` 的字段
- ❌ 在引擎层出现 `if tenant_id == 'v2'`
- ❌ 在 LLM/Qdrant 调用期间持有 DB 连接
- ❌ 正序插入 Word 批注
- ❌ 检索管道空集继续调用下游
- ❌ 抛出原始第三方异常
- ❌ 使用 `print()` 输出日志
- ❌ 在日志中打印 API Key、密码、Token
- ❌ 在 Router 中编写业务逻辑
- ❌ 在 Pipeline 中直接调用 infrastructure 组件
- ❌ 硬编码配置值（应使用 `app/core/config.py`）
- ❌ 在 API 线程中同步执行耗时的规则操作
- ❌ 绕过 TaskQueueService 直接调用 RuleTaskHandler

---

## 推荐行为

- ✅ 先阅读文档列表中的 8 份设计文档
- ✅ 使用依赖注入传递 infrastructure 组件
- ✅ 使用 `with pool.get_connection()` 管理 DB 连接
- ✅ 使用 `app.core.logger.logger` 记录日志
- ✅ 使用 Pydantic BaseModel 定义数据模型
- ✅ 编写单元测试覆盖核心逻辑
- ✅ 复用已有模式，避免重复造抽象
- ✅ 耗时操作通过 TaskQueueService 提交异步任务
- ✅ 参考 `openspec/specs/` 中的规格文档了解已有功能设计
