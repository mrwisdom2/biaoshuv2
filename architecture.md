# 系统架构

## 目标

智能化标书评审系统 V2.0 是一个基于 LLM 的标书/商务文件自动化评审后端服务。系统核心能力：

- 接收标书 Word 文档
- 自动解析文档结构（段落 + 表格）
- 混合检索（向量 + BM25）匹配历史规则
- LLM 判决条款是否违规
- 在原文档中写入批注（标黄 + 红字意见）
- 输出批注后的 Word 文档
- 异步规则管理（增删改、全量同步、一致性修复）
- 运行时参数动态管理
- 文档诊断分析

## 系统边界

### 本系统负责

- 标书文档解析与条款提取
- 规则库管理（MySQL + Qdrant + BM25 三写一致性）
- 混合检索与重排序（Vector + BM25 + CrossEncoder）
- LLM Prompt 构建与判决（策略模式：技术评审 / 商务评审）
- Word 文档批注写入（倒序插入防索引漂移）
- 评审任务调度（HTTP dispatch → Worker）
- 异步任务队列（规则 CRUD、全量同步、一致性修复）
- 文件上传与 OSS 存储
- 运行时参数动态管理
- 文档诊断分析
- 事件发布（Kafka）

### 本系统不负责

- 前端界面与用户交互
- 用户认证与权限管理（由上游网关处理）
- 规则内容的业务审核（由业务系统管理，通过外部数据库同步）
- 评审结果的二次确认（结果直接输出）

## 核心模块

```
biaoshuv2/
├── app/
│   ├── core/              # 核心层：数据契约、配置、异常、日志、参数管理、任务队列
│   │   ├── config.py            # pydantic-settings 配置
│   │   ├── constants.py         # 运行时可调常量（元类代理）
│   │   ├── context.py           # ReviewContext（不可变数据类）
│   │   ├── exceptions.py        # 分层异常体系
│   │   ├── logger.py            # 统一日志 + SensitiveFilter
│   │   ├── parameter_manager.py # 运行时参数管理
│   │   ├── schemas.py           # Pydantic 数据模型
│   │   └── task_queue.py        # 异步任务队列服务
│   ├── infrastructure/    # 基础设施层：DB、Qdrant、BM25、LLM、OSS、Kafka、Redis
│   │   ├── db/                  # MySQL（pool、dao、async_task_dao）
│   │   ├── vector/              # Qdrant 向量存储
│   │   ├── index/               # BM25 索引管理
│   │   ├── llm/                 # DashScope LLM 客户端
│   │   ├── messaging/           # Kafka + Redis 消息队列
│   │   └── storage/             # 阿里云 OSS
│   ├── engines/           # 引擎层：文档解析、检索、判决、批注、诊断、规则处理
│   │   ├── document/            # 文档引擎（parser、annotator、comment_builder）
│   │   ├── retrieval/           # 检索引擎（engine、filters、retriever）
│   │   ├── judgment/            # 判决引擎（engine、strategies）
│   │   ├── diagnosis/           # 诊断引擎（pipeline）
│   │   └── rule_task_handler.py # 异步规则操作处理器
│   ├── orchestration/     # 编排层：Pipeline 六步流水线
│   └── api/               # API 层：FastAPI 路由
├── worker.py              # Worker 进程：HTTP dispatch + Redis 异步任务消费
├── main.py                # FastAPI 应用入口
├── scripts/               # 辅助脚本：DB 初始化、规则导入、部署、健康检查
└── tests/                 # 测试：单元 / 功能 / E2E / API
```

### 模块依赖方向（严格单向）

```
api/worker → orchestration → engines → infrastructure → core
```

**禁止反向依赖**：`core` 不能导入 `infrastructure`，`engines` 不能导入 `api`。

## 数据流

### 评审请求流转

```
1. API 接收 POST /review/submit
   ↓
2. 写入 review_task 表 (status=pending)
   ↓
3. API 通过 HTTP POST 分发到 Worker:
   POST http://{WORKER_HOST}:{WORKER_HTTP_PORT}/tasks/dispatch
   ├── Worker 背压检查: _BUSY → 429 拒绝
   ├── 接受: BackgroundTasks 后台线程执行
   └── 返回: {"status": "accepted", "task_id": "xxx"}
   ↓
4. Worker 后台线程执行 Pipeline.execute()：
   ├── Step 1: DocumentEngine.extract_clauses() → List[Clause]
   ├── Step 2: status → retrieving
   ├── Step 3: 分块循环 (CHUNK_SIZE=50)
   │   ├── RetrievalEngine.search() → List[候选规则]
   │   ├── JudgmentEngine.evaluate() → JudgmentResult
   │   └── 收集 RiskItem
   ├── Step 4: status → generating
   ├── Step 5: AnnotationEngine.apply_annotations() → 批注文档
   └── Step 6: 聚合 PipelineStats
   ↓
5. 上传结果到 OSS，更新 task status=completed
6. (可选) Kafka 发布 task_completed 事件
```

### 异步任务流转（规则操作）

```
1. API 接收规则操作请求 (POST /rules/add, /rules/delete, /sync/rules 等)
   ↓
2. TaskQueueService.submit_task():
   ├── 生成 UUID task_id
   ├── 写入 async_task 表 (status=pending)
   ├── Redis LPUSH 推入队列
   └── Redis 写入进度缓存
   ↓
3. 立即返回 task_id 给客户端
   ↓
4. Worker _rule_task_loop 线程消费:
   ├── Redis BRPOP 阻塞等待
   ├── 从 MySQL 读取任务详情
   ├── RuleTaskHandler.dispatch() 分发处理
   │   ├── rule_sync / rule_full_sync: 规则同步
   │   ├── rule_add / rule_update: 三写一致性
   │   ├── rule_delete / rule_hard_delete: 删除 + 重建
   │   └── consistency_repair: 一致性修复
   └── 更新 async_task 状态 (completed/failed)
```

### 规则同步流转

```
数据来源:
  外部业务系统 DB → POST /rules/full-sync (异步) → Worker → RuleTaskHandler
  API 批量同步 → POST /sync/rules (异步) → Worker → RuleTaskHandler

同步到向量库 (由 RuleTaskHandler 执行):
  RuleDAO.get_all_rules() → QdrantVectorStore.sync_rules()
                          → BM25Manager.full_sync()
```

## 外部依赖

| 服务 | 用途 | 配置项 |
|------|------|--------|
| MySQL (本地) | 规则存储、任务调度、文档元信息、异步任务状态 | `db_host`, `db_port`, `db_name` |
| MySQL (外部) | 外部业务系统规则源头（只读） | `ext_db_host`, `ext_db_port`, `ext_table_*` |
| Qdrant | 向量检索（bge-large-zh-v1.5, 1024维） | `qdrant_host`, `qdrant_port` |
| 阿里云 OSS | 标书源文件下载、批注结果上传 | `oss_endpoint`, `oss_bucket_name` |
| DashScope API | LLM 判决（qwen-plus / qwen-flash） | `llm_api_key`, `llm_model` |
| Redis | Pub/Sub 即时通知 + List 异步任务队列 + 进度缓存 | `redis_host`, `redis_port`, `redis_queue_key` |
| Kafka | 事件发布（可选） | `kafka_bootstrap_servers` |

## 关键约束

### 1. 不可变上下文 (Immutable Context)

`ReviewContext` 是 `@dataclass(frozen=True)`，全管线只读透传。任何引擎禁止修改其字段。

```python
@dataclass(frozen=True)
class ReviewContext:
    tenant_id: str
    lib_type: str
    db_table: str
    qdrant_collection: str
    bm25_index_key: str
    stopwords_path: str
    strategy_type: StrategyType
```

### 2. 多租户路由 (Multi-tenant Routing)

所有租户路由逻辑集中在 `ReviewContextFactory`，禁止在引擎层出现 `if tenant_id == 'v2'`。

```python
TYPE_TO_TENANT_MAP = {
    "technical": "default",      # V1 技术评审
    "v2_technical": "default",   # V2 技术评审
    "zhaobiaoqian": "default",   # 招标前
    "business": "v2",            # 商务评审
    "v2_business": "v2",         # V2 商务评审
    "contract": "v2",            # 合同评审
    "zhaobiaohou": "v2",         # 招标后
}
```

### 3. 死锁预防 (Deadlock Prevention)

LLM 调用和 Qdrant 检索期间，**禁止持有 DB 连接**。Worker 在调用 `Pipeline.execute()` 前释放连接。

### 4. 三写一致性 (Triple-write Consistency)

规则增删改操作必须同步 MySQL + Qdrant + BM25。降级容错：Qdrant/BM25 失败不阻断 MySQL 写入，响应中标识实际状态。

### 5. 批注倒序插入 (Reverse Insertion)

Word 文档批注按 `para_idx` 降序插入，防止索引漂移。使用 O(1) 物理指针 `paragraph._p.addnext()`。

### 6. 防重指纹 (Deduplication Fingerprint)

同一位置相同意见不重复写入。指纹格式：`(para_idx/cell_addr + opinion[:20])`。

### 7. 检索管道短路保护 (Short-circuit Protection)

检索管道中任一过滤器输出空集，立即退出，不继续调用下游。

### 8. 错误码规范

- `SystemBaseError`: 系统异常基类
- `InfrastructureError`: 基础设施层（DB、Qdrant、LLM、OSS、Messaging）
- `EngineError`: 引擎层（解析、检索、判决、批注）
- `PipelineError`: 编排层

### 9. Worker 背压机制 (Backpressure)

Worker 通过 `_BUSY` 标志实现背压：当前有评审任务执行时，HTTP dispatch 端点返回 429 拒绝新请求。

### 10. 运行时参数管理 (Runtime Parameters)

通过 `ParameterManager` + `_ParameterMeta` 元类实现运行时动态调参。`constants.py` 中的 `RetrievalConfig`、`PipelineConfig`、`DocumentConfig` 的属性访问被元类委托给 `ParameterManager`，修改后新请求立即生效，无需重启。

## 安全与可观测性

### 日志脱敏

`SensitiveFilter` 自动屏蔽 API Key、密码、Token 等敏感信息。

```python
_SENSITIVE_PATTERNS = [
    re.compile(r'(api[_-]?key\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(password\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(sk-[a-zA-Z0-9]{20,})'),
]
```

### 任务状态追踪

- **评审任务**: `review_task` 表记录状态机：`pending → processing → retrieving → generating → completed / failed`
- **异步任务**: `async_task` 表记录状态机：`pending → processing → completed / failed`，支持进度追踪 (progress/total)

### Pipeline 统计

`PipelineStats` 记录：条款总数、LLM 调用数、违规数、耗时等，写入 `stats_json` 字段。
