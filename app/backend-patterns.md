# 后端模式与约定

## 分层设计

本项目采用 DDD 四层架构，依赖方向严格单向：

```
api/worker → orchestration → engines → infrastructure → core
```

### Core 层 (`app/core/`)

**职责**：数据契约、配置、异常、日志、上下文

**包含**：
- `config.py` — pydantic-settings 环境变量加载
- `constants.py` — 配置常量（RetrievalConfig、PipelineConfig）
- `schemas.py` — Pydantic 数据模型（Clause、JudgmentResult、RiskItem）
- `context.py` — StrategyType 枚举、ReviewContext（frozen）、ReviewContextFactory
- `exceptions.py` — 自定义异常层级（SystemBaseError → InfrastructureError / EngineError）
- `logger.py` — 统一日志配置 + 脱敏过滤器

**禁止**：
- 导入 infrastructure / engines / api 层
- 包含任何 IO 操作（DB、HTTP、文件）
- 包含业务逻辑

### Infrastructure 层 (`app/infrastructure/`)

**职责**：封装所有外部 IO

**子模块**：
- `db/pool.py` — pymysql + DBUtils 连接池
- `db/dao.py` — 数据访问对象（ReviewTaskDAO、DocumentDAO、RuleDAO）
- `vector/qdrant_client.py` — Qdrant 向量库交互 + 本地 embedding
- `index/bm25_manager.py` — BM25 倒排索引 + filelock
- `llm/client.py` — dashscope SDK + tenacity 重试
- `storage/oss_manager.py` — 阿里云 OSS 下载/上传
- `messaging/kafka_manager.py` — Kafka 事件发布

**约定**：
- 所有外部异常必须捕获并转化为 `InfrastructureError`
- DB 操作使用上下文管理器 `with pool.get_connection() as conn`
- 禁止在 infrastructure 层持有长连接（LLM/Qdrant 调用期间释放 DB 连接）

### Engines 层 (`app/engines/`)

**职责**：核心业务引擎

**子模块**：
- `document/parser.py` — DocumentEngine：Word 解析 + Anchor 生成
- `document/annotator.py` — AnnotationEngine：倒序插入 + 标黄 + 红字
- `retrieval/engine.py` — RetrievalEngine：管道编排
- `retrieval/retriever.py` — HybridRetriever + RRFFuser
- `retrieval/filters.py` — 四个过滤器（SimilarityGate / MMR / CrossEncoder / OpinionDedup）
- `judgment/engine.py` — JudgmentEngine：策略路由
- `judgment/strategies.py` — TechPromptStrategy / BizPromptStrategy

**约定**：
- 引擎必须无状态，支持并发
- 引擎通过依赖注入接收 infrastructure 组件
- 引擎禁止直接创建 infrastructure 实例（由编排层注入）

### Orchestration 层 (`app/orchestration/`)

**职责**：Pipeline 编排

**包含**：
- `pipeline.py` — ReviewPipeline：六步流水线 + Stats 打点

**约定**：
- Pipeline 通过构造函数注入四大引擎
- Pipeline 负责状态机推进（retrieving → generating）
- Pipeline 顶层 try...except 兜底，写入 error_message

### API 层 (`app/api/`)

**职责**：HTTP 入口

**包含**：
- `router.py` — FastAPI 路由定义 + 请求/响应模型

**约定**：
- Router 只处理 HTTP 输入输出，不承载业务编排
- 参数校验由 Pydantic BaseModel 完成
- 错误响应统一使用 HTTPException

### Worker 入口 (`worker.py`)

**职责**：任务轮询与执行

**约定**：
- 轮询间隔 5s（可配置）
- 使用 `FOR UPDATE SKIP LOCKED` 抢占任务
- 初始化 ReviewContext → 调用 Pipeline.execute()

## 参数校验

### 在哪一层做

- **API 层**：Pydantic BaseModel 校验请求参数格式
- **Core 层**：ReviewContextFactory 校验 lib_type 合法性
- **Infrastructure 层**：DAO 校验字段类型（由 MySQL 约束）

### 不在哪一层做

- Engines 层不校验输入格式（信任上游已校验）
- Orchestration 层不校验业务规则（由 Engines 内部处理）

## 事务规则

### 事务开启位置

- **DAO 层**：单表 CRUD 使用 `with pool.get_connection()` 自动提交
- **Worker 层**：任务抢占使用 `with pool.get_transaction()` 显式事务

### 禁止场景

- 禁止在 Pipeline.execute() 期间持有 DB 事务
- 禁止在 LLM/Qdrant 调用期间持有 DB 连接

### 三写一致性

规则增删改操作：
1. 先写 MySQL（主）
2. 再写 Qdrant（从，失败不阻断）
3. 最后重建 BM25（从，失败不阻断）
4. 响应中标识 `qdrant_synced` / `bm25_synced` 实际状态

## 错误处理

### 异常层级

```
SystemBaseError
├── InfrastructureError
│   ├── DatabaseError
│   ├── VectorStoreError
│   ├── LLMError
│   │   └── LLMTimeoutError
│   ├── StorageError
│   ├── MessagingError
│   └── IndexError_
├── EngineError
│   ├── DocumentParseError
│   ├── AnnotationError
│   ├── RetrievalError
│   ├── JudgmentError
│   │   └── PromptParseError
└── PipelineError
```

### 异常转换规则

- Infrastructure 层捕获所有第三方异常，转化为 `InfrastructureError`
- Engines 层捕获 infrastructure 异常，转化为 `EngineError`
- API 层捕获所有异常，转化为 HTTP 状态码 + JSON 响应

### 错误响应格式

```json
{
  "detail": "错误描述信息"
}
```

HTTP 状态码：
- `400` — 参数错误（lib_type 非法、字段缺失）
- `404` — 资源不存在（task_id / rule_id 未找到）
- `409` — 冲突（rule_id 重复）
- `500` — 服务器内部错误（DB/Qdrant/LLM 异常）

## 日志与可观测性

### 日志级别

- `INFO` — 关键业务事件（任务创建、规则同步、Pipeline 完成）
- `WARNING` — 降级事件（Qdrant/BM25 同步失败、JSON 解析失败）
- `ERROR` — 异常事件（DB 写入失败、LLM 超时）
- `DEBUG` — 详细追踪（任务状态更新、检索候选数）

### 日志格式

```
%(asctime)s | %(levelname)-8s | %(name)s | %(message)s
```

示例：
```
2026-05-27 14:32:15 | INFO     | bidding_review | 任务已抢占: task_id=abc-123
2026-05-27 14:32:18 | WARNING  | bidding_review | Qdrant 单条写入失败: connection timeout
```

### 敏感信息脱敏

`SensitiveFilter` 自动屏蔽：
- `api_key = sk-xxx` → `api_key = ***REDACTED***`
- `password: 123` → `password: ***REDACTED***`
- `sk-abc123...` → `***REDACTED***`

### Pipeline 统计

`PipelineStats` 写入 `review_task.stats_json`：

```json
{
  "total_clauses": 150,
  "llm_judged": 45,
  "llm_deviate": 12,
  "retrieval_time_ms": 2340,
  "judgment_time_ms": 8920,
  "total_time_ms": 15600
}
```

## 测试策略

### 单元测试 (`tests/test_unit/`)

- 测试 Core 层数据模型（schemas、context、constants）
- 测试 Strategies 的 Prompt 构建与解析
- 测试 Filters 的独立过滤逻辑
- Mock 所有 infrastructure 依赖

### 功能测试 (`tests/test_functional/`)

- 测试 RRFFuser 融合算法
- 测试检索管道链式过滤
- 测试 BM25 分词与检索

### E2E 测试 (`tests/test_e2e/`)

- 测试完整 Pipeline（Mock Qdrant/LLM/MySQL）
- 测试 Word 文档解析与批注往返
- 验证输出文件存在性

### API 测试 (`tests/test_api/`)

- 使用 FastAPI TestClient
- Mock infrastructure 层
- 覆盖正常/异常/降级场景

## 命名规范

### 文件命名

- 模块文件：`snake_case.py`（如 `qdrant_client.py`）
- 测试文件：`test_<module>.py`（如 `test_strategies.py`）
- 脚本文件：`<action>_<target>.py`（如 `upload_rules.py`）

### 类命名

- 数据模型：`PascalCase`（如 `JudgmentResult`）
- 引擎类：`<功能>Engine`（如 `RetrievalEngine`）
- DAO 类：`<表名>DAO`（如 `ReviewTaskDAO`）
- 异常类：`<类型>Error`（如 `VectorStoreError`）

### 函数命名

- 公开方法：`snake_case`（如 `extract_clauses`）
- 私有方法：`_snake_case`（如 `_classify_rules`）
- 常量：`UPPER_SNAKE_CASE`（如 `MAX_CHUNK_LENGTH`）

## 目录结构规则

### app/ 目录

```
app/
├── core/              # 禁止导入其他层
├── infrastructure/    # 只能导入 core
├── engines/           # 只能导入 core + infrastructure（通过注入）
├── orchestration/     # 只能导入 core + engines
└── api/               # 只能导入 core + infrastructure（DAO）
```

### tests/ 目录

```
tests/
├── conftest.py        # 全局 fixtures
├── test_unit/         # 单元测试（无外部依赖）
├── test_functional/   # 功能测试（多组件协作）
├── test_e2e/          # 全流程测试（Mock 外部服务）
└── test_api/          # API 接口测试（TestClient）
```

### scripts/ 目录

```
scripts/
├── init_db.py         # DB 初始化
├── upload_rules.py    # 规则导入
├── sync_rules_cli.py  # CLI 同步工具
├── test_bm25.py       # BM25 测试工具
├── test_embedding.py  # Embedding 测试工具
└── check_qdrant.py    # Qdrant 检查工具
```
