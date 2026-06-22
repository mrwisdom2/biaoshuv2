# 系统架构

## 目标

智能化标书评审系统 V2.0 是一个基于 LLM 的标书/商务文件自动化评审后端服务。系统核心能力：

- 接收标书 Word 文档
- 自动解析文档结构（段落 + 表格）
- 混合检索（向量 + BM25）匹配历史规则
- LLM 判决条款是否违规
- 在原文档中写入批注（标黄 + 红字意见）
- 输出批注后的 Word 文档

## 系统边界

### 本系统负责

- 标书文档解析与条款提取
- 规则库管理（MySQL + Qdrant + BM25 三写一致性）
- 混合检索与重排序（Vector + BM25 + CrossEncoder）
- LLM Prompt 构建与判决（策略模式：技术评审 / 商务评审）
- Word 文档批注写入（倒序插入防索引漂移）
- 任务调度与状态机管理
- 文件上传与 OSS 存储

### 本系统不负责

- 前端界面与用户交互
- 用户认证与权限管理（由上游网关处理）
- 规则内容的业务审核（由业务系统管理，通过外部数据库同步）
- 评审结果的二次确认（结果直接输出）

## 核心模块

```
biaoshuv2/
├── app/
│   ├── core/              # 核心层：数据契约、配置、异常、日志
│   ├── infrastructure/    # 基础设施层：DB、Qdrant、BM25、LLM、OSS、Kafka
│   ├── engines/           # 引擎层：文档解析、检索、判决、批注
│   ├── orchestration/     # 编排层：Pipeline 六步流水线
│   └── api/               # API 层：FastAPI 路由
├── worker.py              # Worker 进程：任务轮询与执行
├── main.py                # FastAPI 应用入口
├── scripts/               # 辅助脚本：DB 初始化、规则导入、测试工具
└── tests/                 # 测试：单元 / 功能 / E2E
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
3. Worker 轮询抢占 (FOR UPDATE SKIP LOCKED)
   ↓
4. Pipeline.execute() 启动六步流水线：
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
```

### 规则同步流转

```
数据来源:
  Excel/CSV → scripts/upload_rules.py → MySQL
  外部业务系统 DB → POST /rules/sync-from-external → MySQL (Replace: 清空 + 全量导入)

同步到向量库:
  POST /sync/rules → RuleDAO.get_all_rules() → QdrantVectorStore.sync_rules()
                                             → BM25Manager.full_sync()
```

## 外部依赖

| 服务 | 用途 | 配置项 |
|------|------|--------|
| MySQL (本地) | 规则存储、任务调度、文档元信息 | `db_host`, `db_port`, `db_name` |
| MySQL (外部) | 外部业务系统规则源头（只读） | `ext_db_host`, `ext_db_port`, `ext_table_*` |
| Qdrant | 向量检索（bge-large-zh-v1.5, 1024维） | `qdrant_host`, `qdrant_port` |
| 阿里云 OSS | 标书源文件下载、批注结果上传 | `oss_endpoint`, `oss_bucket_name` |
| DashScope API | LLM 判决（qwen-plus） | `llm_api_key`, `llm_model` |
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
- `InfrastructureError`: 基础设施层（DB、Qdrant、LLM、OSS）
- `EngineError`: 引擎层（解析、检索、判决、批注）
- `PipelineError`: 编排层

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

`review_task` 表记录完整状态机：`pending → processing → retrieving → generating → completed / failed`。

### Pipeline 统计

`PipelineStats` 记录：条款总数、LLM 调用数、违规数、耗时等，写入 `stats_json` 字段。
