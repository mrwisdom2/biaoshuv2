# 基础设施层 (Infrastructure Layer)

> 目录路径: `app/infrastructure/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是系统与外部物理世界（数据库、第三方大模型接口、消息队列、文件存储）打交道的**唯一边界**。它是典型的资源适配器 (Resource Adapters)。

### 核心原则

- **依赖倒置 (Dependency Inversion)**: 本层是最底层的实现，绝对禁止反向依赖（import）`engines/` 或 `orchestration/` 目录下的任何业务逻辑代码。它只接收基础数据类型或 `core/schemas.py` 中定义的标准 DTO，执行 IO 操作并返回结果
- **无状态设计 (Stateless)**: 所有的网络客户端（如 LLM Client、Qdrant Client）在初始化后应保持无状态，以支持多线程/多进程并发调用
- **连接与并发隔离 (Resource Isolation)**: 严格管控数据库连接池与线程池，防止 IO 阻塞导致的"假死"与"死锁"

---

## 2. 核心组件与防雷指南 (Core Components & Anti-Deadlock Patterns)

### 2.1 关系型数据库 (`db/`)

#### `pool.py` (连接池)

- 基于 `pymysql + dbutils` 实现
- 最大连接数限制为 `DB_POOL_MAX_CONNECTIONS = 20`

#### `dao.py` (数据访问对象)

- 彻底废弃历史遗留的 `rule_type` 过滤逻辑
- 直接根据 `ReviewContext` 传入的 `db_table`（如 `standard_rule_v2`）执行全表查询或定向更新
- 提供针对 Worker 轮询的 `FOR UPDATE SKIP LOCKED` 悲观锁任务抢占接口

#### 防死锁铁律

> **严禁在持有着数据库连接的上下文中（如 `with db_pool.get_connection():` 内）发起 LLM 请求或 Qdrant 检索。状态机的读取与更新必须"极速借还"。**

---

### 2.2 向量检索与本地化 (`vector/`)

#### `qdrant_client.py`

- 彻底废弃易导致多进程锁竞争的 `:memory:` 模式，统一连接独立的 Docker Qdrant Server (`localhost:6333`)
- 强制确保向量化计算时开启 `normalize_embeddings=True`，保证余弦相似度计算的绝对准确性

**关键配置**:

| 参数 | 值 | 说明 |
|------|-----|------|
| `QDRANT_HOST` | `localhost` | Qdrant Server 地址 |
| `QDRANT_PORT` | `6333` | Qdrant Server 端口 |
| `EMBEDDING_MODEL` | `BAAI/bge-large-zh-v1.5` | 向量化模型 |
| `EMBEDDING_DIM` | `1024` | 向量维度 |
| `COLLECTION_PREFIX` | `rules_` | Collection 名称前缀（防碰撞） |

---

### 2.3 全文倒排索引 (`index/`)

#### `bm25_manager.py`

- 负责词典分词与停用词过滤（根据 Context 加载 `hit_stopwords.txt` 或 `hit_stopwords_v2.txt`）
- **并发安全**: 采用跨进程文件锁 `filelock.FileLock(lock_file, timeout=300)` 实现多 Worker 并发执行 `full_sync` 时的原子级替换，解决 `IndexError` 竞态崩溃问题
- 具备"僵尸锁（遗物锁）"的自动检测与清理能力

**关键接口**:

```python
def full_sync(self, lib_type: str, rules: List[Dict], tenant_id: str = "default"):
    """全量同步 BM25 索引（带跨进程文件锁保护）"""

def search(self, query: str, lib_type: str, top_k: int = 20, tenant_id: str = "default") -> List[Dict]:
    """BM25 关键词检索"""
```

---

### 2.4 大模型客户端 (`llm/`)

#### `client.py`

- 封装通义千问（`qwen-plus`）的 API 调用
- 内部集成 `tenacity` 库，实现网络抖动的 3 次重试及指数退避
- 内部维护独立的 `ThreadPoolExecutor`（20 线程）处理并发判决，并严密控制超时时间，防止吞噬主进程算力

**关键参数**:

| 参数 | 值 | 说明 |
|------|-----|------|
| `LLM_CONCURRENCY_LIMIT` | 20 | 线程池并发上限 |
| `LLM_REQUEST_TIMEOUT` | 60s | 单次 API 调用超时 |
| 重试次数 | 3 | `tenacity` 最大重试 |
| 重试等待 | 2s (fixed) | 重试间隔 |
| `temperature` | 0.01 | 追求确定性输出 |

**重试策略**:

```python
@retry(
    stop=stop_after_attempt(3),
    wait=wait_fixed(2),
    retry=retry_if_exception_type((Timeout, ConnectionError)),
    reraise=True
)
```

---

### 2.5 存储与消息队列 (`storage/` & `messaging/`)

#### `oss_manager.py`

- 负责标书源文件下载与批注后结果文档的上传
- 基于 `oss2` SDK 与阿里云 OSS 交互

#### `kafka_manager.py`

- 封装生产者逻辑，将评审流转状态作为事件（Event）异步发布，供下游或前端服务消费
- 事件类型为 `task_completed` 和 `task_failed`

**关键配置**:

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `KAFKA_BOOTSTRAP_SERVERS` | `localhost:9092` | Kafka Broker 地址 |
| `KAFKA_TOPIC_REVIEW_EVENTS` | `topic_review_events` | 事件 Topic |
| `KAFKA_ENABLE` | `true` | 是否启用 Kafka |

---

## 3. Worker 进程 (`worker.py`)

独立于 FastAPI 的任务消费端，通过 DB 悲观锁轮询获取任务。

**关键配置**:

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `WORKER_POLLING_INTERVAL` | 5s | 轮询间隔 |
| `WORKER_MAX_CONCURRENT` | 1 | 最大并发任务数 |

**任务状态机**:

```text
pending → processing → completed
                    → failed
```

---

## 4. 架构约束与扩展开发指南 (AI Coding Guidelines)

> **致 AI 编程助手的严格指令：**

1. **零业务逻辑**: 基础设施层的方法名与参数列表不得包含业务术语。例如，不要写 `get_v2_business_rules()`，应该写 `get_rules_by_table(table_name: str)`

2. **异常转化**: 底层的第三方异常（如 `pymysql.OperationalError`, `qdrant_client.http.exceptions.UnexpectedResponse`）必须在这一层被捕获，并转化为系统自定义的标准异常（定义于 `core/exceptions.py` 中），防止底层错误栈穿透到业务层

3. **资源释放**: 所有涉及文件句柄、网络会话、数据库连接的操作，必须强制使用上下文管理器 (`with ...`)，确保发生崩溃时资源被无条件回收

4. **日志脱敏**: 在记录外部 API 调用耗时或错误信息时，绝对禁止将 `API_KEY` 或数据库密码打印到日志中

5. **无状态保证**: 所有客户端（LLM、Qdrant、OSS、Kafka）必须在初始化后保持无状态，不在实例变量中缓存请求级别的数据，以支持并发安全
