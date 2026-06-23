# 智能化标书评审系统 V2.0 — 系统架构文档

> **文档版本**: 3.0.0  
> **最后更新**: 2026-06-23  
> **基于项目**: push-to-mywork-gitlab, async-task-queue, worker-jit-kafka-lifecycle

---

## 一、整体架构图

```
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                                  客户端 (Client)                                         │
│                              Web / App / 第三方系统                                       │
└─────────────────────────────────────┬───────────────────────────────────────────────────┘
                                      │ HTTP (REST API)
                                      │ Port: 8000
                                      ▼
┌─────────────────────────────────────────────────────────────────────────────────────────┐
│                          Docker Compose 集群 (单主机部署)                                 │
│                                                                                         │
│  ┌───────────────────────────────────────────────────────────────────────────────────┐  │
│  │                        API 服务 (bidding-review-api)                               │  │
│  │                   FastAPI + Uvicorn · Port 8000                                    │  │
│  │                   资源限制: 4G RAM / 4 CPUs                                        │  │
│  │                                                                                    │  │
│  │   ┌─────────────┐  ┌──────────────┐  ┌──────────────┐  ┌───────────────────┐      │  │
│  │   │  文件上传    │  │  任务提交     │  │  规则管理     │  │  参数/诊断/管理    │      │  │
│  │   │  /upload    │  │  /review     │  │  /rules/*    │  │  /config/*        │      │  │
│  │   └──────┬──────┘  └──────┬───────┘  └──────┬───────┘  └────────┬──────────┘      │  │
│  │          │                │                  │                   │                  │  │
│  │          ▼                ▼                  ▼                   ▼                  │  │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │  │
│  │   │                      Router / API Layer (app/api/router.py)              │      │  │
│  │   │                      + CORS 中间件 (allow_origins=*)                     │      │  │
│  │   └────────────────────────────────┬────────────────────────────────────────┘      │  │
│  │                                    │                                                │  │
│  │                    ┌───────────────┼──────────────────────┐                         │  │
│  │                    │               │                      │                         │  │
│  │              评审任务           规则操作              诊断任务                       │  │
│  │              (HTTP dispatch)   (异步队列)            (HTTP dispatch)                │  │
│  │                    │               │                      │                         │  │
│  │                    ▼               ▼                      ▼                         │  │
│  │            HTTP POST         TaskQueueService        HTTP POST                     │  │
│  │            /tasks/dispatch   (MySQL + Redis)         /tasks/dispatch               │  │
│  │            → Worker:8002     → Redis List Queue      → Worker:8002                 │  │
│  │                              → Worker BRPOP                                        │  │
│  │                                                                                    │  │
│  └────────────────────────────────────────────────────────────────────────────────────┘  │
│                                                                                          │
│              ┌────────────────────────┬────────────────────────────┐                     │
│              │                        │                            │                     │
│              ▼                        ▼                            ▼                     │
│  ┌──────────────────┐  ┌──────────────────────┐  ┌──────────────────────────┐           │
│  │   Redis 7-alpine  │  │      MySQL           │  │   Qdrant v1.9            │           │
│  │   Port: 6379      │  │   Port: 3306         │  │   HTTP Port: 6333        │           │
│  │                    │  │                      │  │   gRPC Port: 6334        │           │
│  │   功能:             │  │   Host(生产):         │  │                          │           │
│  │   · List 异步任务  │  │   10.220.100.16      │  │   功能:                   │           │
│  │     队列 (BRPOP)   │  │                      │  │   · 向量相似度检索         │           │
│  │   · 进度缓存       │  │   库:                 │  │   · Collection:           │           │
│  │   · Pub/Sub 通知   │  │   · standard_rule     │  │     rules_tech           │           │
│  │                    │  │   · standard_rule_v2  │  │     rules_biz            │           │
│  │   共享 Volume:     │  │   · document          │  │   · 1024维向量            │           │
│  │   redis_data       │  │   · review_task       │  │   · Cosine相似度          │           │
│  └────────┬───────────┘  │   · async_task        │  │                          │           │
│           │              │                      │  │   共享 Volume:           │           │
│           │              │   连接池配置:          │  │   qdrant_data            │           │
│           │              │   max_conn=40          │  └────────────┬─────────────┘           │
│           │              │   min_cached=2         │               │                         │
│           │              │   max_cached=10        │               │                         │
│           │              └──────────┬─────────────┘               │                         │
│           │                         │                             │                         │
│           │    ┌────────────────────┴──────────────────────┐      │                         │
│           │    │                                           │      │                         │
│           │    │  Redis List Queue      MySQL 数据          │      │                         │
│           │    │  (规则任务 BRPOP)      (任务/规则/异步)     │      │                         │
│           │    │                                           │      │                         │
│           ▼    ▼                                           ▼      ▼                         │
│  ┌───────────────────────────────────────────────────────────────────────────────────┐    │
│  │                     Worker 服务 (bidding-review-worker)                            │    │
│  │                     FastAPI + Uvicorn · Port 8002                                   │    │
│  │                     资源限制: 16G RAM / 16 CPUs                                    │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               HTTP Dispatch 端点 (FastAPI)                                │      │    │
│  │   │               POST /tasks/dispatch → 评审/诊断任务                         │      │    │
│  │   │               GET /health → 健康检查 (K8s 探针)                            │      │    │
│  │   │               背压: _BUSY=True → 429 拒绝                                 │      │    │
│  │   └─────────────────────────────────────────────────────────────────────────┘      │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               ReviewPipeline (6步编排引擎)                                │      │    │
│  │   │               app/orchestration/pipeline.py                              │      │    │
│  │   │                                                                          │      │    │
│  │   │   Step 1: 文档解析  ──► DocumentEngine.extract_clauses()                 │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 2: 状态更新  ──► status → "retrieving"                            │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 3: 多线程检索+评审 (ThreadPoolExecutor, 每批50条)                   │      │    │
│  │   │       ├──► RetrievalEngine.search()                                      │      │    │
│  │   │       │    HybridRetriever → RRF → SimilarityGate → MMR → CrossEncoder   │      │    │
│  │   │       │    → OpinionDedup                                                │      │    │
│  │   │       └──► JudgmentEngine.evaluate()                                     │      │    │
│  │   │            (策略模式: TechPromptStrategy / BizPromptStrategy)              │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 4: 状态更新  ──► status → "generating"                            │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 5: 文档标注  ──► AnnotationEngine.apply_annotations()             │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 6: 结果聚合  ──► 上传OSS + 更新MySQL + Kafka事件                   │      │    │
│  │   └─────────────────────────────────────────────────────────────────────────┘      │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               规则任务处理线程 (独立线程)                                  │      │    │
│  │   │               Redis BRPOP → RuleTaskHandler.dispatch()                   │      │    │
│  │   │               7种操作: sync/full_sync/add/update/delete/hard_delete/     │      │    │
│  │   │                        consistency_repair                                 │      │    │
│  │   └─────────────────────────────────────────────────────────────────────────┘      │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               心跳机制 (Liveness Probe)                                  │      │    │
│  │   │               · 每30秒写入 /tmp/worker_heartbeat                         │      │    │
│  │   │               · 探针脚本: scripts/worker_healthcheck.py                  │      │    │
│  │   │               · 超时阈值: 300秒                                          │      │    │
│  │   └─────────────────────────────────────────────────────────────────────────┘      │    │
│  │                                                                                    │    │
│  └────────────────────────────────────────────────────────────────────────────────────┘    │
│                                                                                           │
│  ┌───────────────────────────────────────────────────────────────────────────────────┐    │
│  │                     Kafka 服务 (KRaft 模式, 可选)                                  │    │
│  │                     bitnami/kafka:latest · Port 9092                               │    │
│  │                                                                                    │    │
│  │   Topic: topic_review_events · 事件: task_completed, task_failed                   │    │
│  │   共享 Volume: kafka_data                                                          │    │
│  └───────────────────────────────────────────────────────────────────────────────────┘    │
│                                                                                           │
└───────────────────────────────────────────────────────────────────────────────────────────┘
                                      │
                  ┌───────────────────┼───────────────────┐
                  ▼                   ▼                   ▼
    ┌────────────────────┐  ┌─────────────────┐  ┌──────────────────────┐
    │   DashScope LLM    │  │   Aliyun OSS    │  │  外部系统消费者       │
    │   (通义千问)        │  │   对象存储       │  │  (Kafka 订阅方)       │
    │                    │  │                  │  │                       │
    │   模型:             │  │   Bucket:        │  │   消费 Topic:         │
    │   · qwen-plus      │  │   windyirs       │  │   topic_review_events │
    │   · qwen-flash     │  │                  │  │                       │
    │                    │  │   SDK: oss2      │  │                       │
    │   重试: 指数退避    │  │                  │  │                       │
    │   并发: 20 线程池   │  │                  │  │                       │
    └────────────────────┘  └─────────────────┘  └──────────────────────┘

    ┌──────────────────────────────────────────────────────────────────────┐
    │   External MySQL (外部业务系统, 只读)                                 │
    │   Host: 10.1.26.200 · Port: 31142                                   │
    │   连接池: max_conn=5, min_cached=1, max_cached=3                     │
    │   用途: 外部业务规则同步 (full_sync_rules)                             │
    └──────────────────────────────────────────────────────────────────────┘
```

---

## 二、服务间通信架构

### 2.1 API ↔ Worker 通信流程

```
┌────────────┐      HTTP/REST        ┌────────────┐
│   Client   │ ──────────────────── ► │  API:8000  │
└────────────┘                       └──────┬─────┘
                                            │
              ┌─────────────────────────────┼─────────────────────────────┐
              │                             │                             │
        评审/诊断任务                    规则操作                      参数/查询
              │                             │                             │
              ▼                             ▼                             ▼
    HTTP POST /tasks/dispatch      TaskQueueService                直接处理
    → Worker:8002                  (MySQL + Redis LPUSH)           (同步返回)
              │                             │
              │                             │  {"task_id": "xxx"}
              │                             │
              ▼                             ▼
        ┌───────────┐                ┌───────────┐
        │  Worker   │                │   Redis   │
        │  :8002    │                │   List    │
        │           │                │   Queue   │
        │  HTTP 接收 │                └─────┬─────┘
        │  dispatch  │                      │
        └─────┬─────┘                      │ BRPOP 阻塞等待
              │                             │
              │                             ▼
              │                       ┌───────────┐
              │                       │  Worker   │
              │                       │  规则任务  │
              │                       │  处理线程  │
              │                       └─────┬─────┘
              │                             │
              │                             ▼
              │                       ┌───────────┐
              │                       │  MySQL    │
              │                       │  Qdrant   │
              │                       │  BM25     │
              │                       └───────────┘
              │
              ▼  任务完成后
        ┌───────────┐
        │  Kafka    │  (可选)
        │  事件发布  │
        └───────────┘
```

### 2.2 通信协议总结

| 通信路径 | 协议 | 方向 | 用途 |
|---------|------|------|------|
| Client → API | HTTP/REST | 单向 | 所有外部请求入口 |
| API → Worker | HTTP/REST | 单向 | POST /tasks/dispatch 分发评审/诊断任务 |
| API → MySQL | TCP (pymysql) | 双向 | 任务状态存储、规则 CRUD、异步任务提交 |
| API → Redis | TCP (redis-py) | 双向 | LPUSH 异步任务入队、进度查询 |
| Worker → Redis | TCP (redis-py) | 双向 | BRPOP 异步任务出队、进度更新 |
| Worker → MySQL | TCP (pymysql) | 双向 | 任务状态更新、规则写入 |
| Worker → Qdrant | HTTP/gRPC | 双向 | 向量检索、规则写入 |
| Worker → DashScope | HTTPS | 单向 | LLM 推理调用 |
| Worker → OSS | HTTPS | 双向 | 文档上传/下载 |
| Worker → Kafka | TCP (kafka-python) | 单向 | 事件发布 (异步) |

---

## 三、中间件详细配置

### 3.1 Redis (异步任务队列 + 即时通知)

```yaml
# docker-compose.yml 配置
redis:
  image: redis:7-alpine
  container_name: bidding-review-redis
  ports:
    - "6379:6379"
  volumes:
    - redis_data:/data
  healthcheck:
    test: ["CMD", "redis-cli", "ping"]
    interval: 10s
    timeout: 5s
    retries: 5
```

**功能定位**:
- **List 异步任务队列**: API 通过 `LPUSH` 入队，Worker 通过 `BRPOP` 阻塞消费
- **进度缓存**: `SET/GET` 存储任务进度信息，加速查询
- **Pub/Sub 即时通知**: 评审任务提交后即时通知 Worker（兼容）

**RedisManager 实现**:
- 位置: `app/infrastructure/messaging/redis_manager.py`
- `enqueue(queue_key, task_id)`: LPUSH 入队
- `dequeue(queue_key, timeout)`: BRPOP 阻塞出队
- `set_task_progress(task_id, data)`: 进度缓存写入
- `get_task_progress(task_id)`: 进度缓存读取
- `publish(channel, message)`: Pub/Sub 通知

### 3.2 Qdrant (向量数据库)

```yaml
qdrant:
  image: qdrant/qdrant:v1.9
  container_name: bidding-review-qdrant
  ports:
    - "6333:6333"
    - "6334:6334"
  volumes:
    - qdrant_data:/qdrant/storage
```

- 向量维度: 1024 (BAAI/bge-large-zh-v1.5)
- Collection: `rules_tech`, `rules_biz`
- Cosine 相似度

### 3.3 Kafka (事件总线, 可选)

```yaml
kafka:
  image: bitnami/kafka:latest
  container_name: bidding-review-kafka
  ports:
    - "9092:9092"
  environment:
    - KAFKA_ENABLE_KRAFT=yes
    - KAFKA_CFG_NUM_PARTITIONS=3
    - KAFKA_CFG_LOG_RETENTION_HOURS=168
```

- Topic: `topic_review_events`
- 事件类型: `task_completed`, `task_failed`
- 优雅降级: Kafka 不可用时 Worker 继续运行

### 3.4 MySQL (关系数据库)

| 实例 | Host | Port | 用途 | 连接池 |
|------|------|------|------|--------|
| 内部 MySQL | 10.220.100.16 | 3306 | 任务状态、规则存储、异步任务 | max=40, min_cached=2, max_cached=10 |
| 外部 MySQL | 10.1.26.200 | 31142 | 业务规则源头 (只读) | max=5, min_cached=1, max_cached=3 |

**数据表**:
- `standard_rule` / `standard_rule_v2`: 规则库
- `document`: 文档元数据
- `review_task`: 评审任务状态机
- `async_task`: 异步任务状态（类型、进度、结果）

---

## 四、服务端口与资源速查表

| 服务 | 容器名 | 端口 | 技术栈 | 资源限制 | 用途 |
|------|--------|------|--------|---------|------|
| **API** | bidding-review-api | **8000** | FastAPI + Uvicorn | 4G RAM / 4 CPU | REST API 网关 |
| **Worker** | bidding-review-worker | **8002** | FastAPI + Uvicorn | 16G RAM / 16 CPU | HTTP dispatch + 异步任务消费 |
| **Redis** | bidding-review-redis | **6379** | Redis 7-alpine | ~64MB | 异步任务队列 + 进度缓存 |
| **Qdrant** | bidding-review-qdrant | **6333** / **6334** | Qdrant v1.9 | ~2GB | 向量数据库 |
| **Kafka** | bidding-review-kafka | **9092** | bitnami/kafka (KRaft) | ~512MB | 事件总线 (可选) |
| **MySQL (内部)** | 外部服务 | **3306** | MySQL (pymysql) | - | 关系型数据库 |
| **MySQL (外部)** | 外部服务 | **31142** | MySQL (pymysql) | - | 外部规则源 |
| **DashScope** | 云服务 | **443** | 通义千问 API | - | LLM 推理 |
| **Aliyun OSS** | 云服务 | **443** | OSS (oss2 SDK) | - | 对象存储 |

---

## 五、异步任务队列架构

### 5.1 组件关系

```
┌─────────────────┐        ┌─────────────────┐        ┌─────────────────┐
│   API Layer     │        │   TaskQueue     │        │   Worker        │
│                 │        │   Service       │        │                 │
│  POST /rules/*  │───────►│                 │        │  _rule_task_    │
│  POST /sync/*   │        │  submit_task()  │        │  loop (thread)  │
│  POST /admin/*  │        │  get_status()   │        │                 │
│                 │        │  list_tasks()   │◄───────│  RuleTaskHandler│
│                 │        │  update_        │        │  .dispatch()    │
│                 │        │  progress()     │        │                 │
└─────────────────┘        └────────┬────────┘        └─────────────────┘
                                    │
                     ┌──────────────┼──────────────┐
                     ▼                             ▼
              ┌─────────────┐               ┌─────────────┐
              │   MySQL     │               │   Redis     │
              │  async_task │               │  List Queue │
              │  (持久化)    │               │  (BRPOP)    │
              └─────────────┘               └─────────────┘
```

### 5.2 任务类型

| task_type | API 端点 | 说明 |
|-----------|---------|------|
| `rule_sync` | POST /sync/rules | 批量规则同步 |
| `rule_full_sync` | POST /rules/full-sync | 外部库全量同步 |
| `rule_add` | POST /rules/add | 批量新增规则 |
| `rule_update` | POST /rules/update | 批量更新规则 |
| `rule_delete` | POST /rules/delete | 批量软删除 |
| `rule_hard_delete` | POST /rules/hard-delete | 批量物理删除 |
| `consistency_repair` | POST /admin/consistency-repair | 一致性修复 |

---

## 六、诊断引擎架构

### 6.1 组件

- **DiagnosisPipeline** (`app/engines/diagnosis/pipeline.py`)
- 复用评审引擎实例（DocumentEngine、HybridRetriever、JudgmentEngine、AnnotationEngine）

### 6.2 触发方式

- API: `POST /api/v1/diagnosis/submit` → HTTP dispatch → Worker
- Worker: `_process_diagnosis_task()` 在后台线程中执行

### 6.3 查询

- `GET /api/v1/diagnosis/{task_id}/report` → 获取诊断报告

---

## 七、运行时参数管理

### 7.1 架构

```
┌─────────────────────────────────────────────────────────┐
│                    constants.py                          │
│                                                         │
│  class RetrievalConfig(metaclass=_ParameterMeta):       │
│      SIMILARITY_GATE_THRESHOLD = ...                    │
│      CROSS_ENCODER_THRESHOLD = ...                      │
│                                                         │
│  _ParameterMeta.__getattr__                             │
│      └──► ParameterManager.get(name) ──► 运行时值       │
└─────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────┐
│                    API Layer                             │
│                                                         │
│  PUT /config/parameters                                 │
│      └──► ParameterManager.batch_update()               │
│           ├── 更新内存字典                                │
│           └── 新请求立即使用新值                          │
│                                                         │
│  GET /config/parameters                                 │
│      └──► ParameterManager.get_all()                    │
│                                                         │
│  POST /config/parameters/reset                          │
│      └──► ParameterManager.reset_all()                  │
└─────────────────────────────────────────────────────────┘
```

### 7.2 可调参数

| 类别 | 参数 | 说明 |
|------|------|------|
| **检索** | `SIMILARITY_GATE_THRESHOLD` | 相似度门控阈值 |
| | `CROSS_ENCODER_THRESHOLD` | CrossEncoder 阈值 |
| | `HYBRID_SEARCH_TOP_K` | 混合检索 Top-K |
| | `FINAL_TOP_K` / `MMR_TOP_K` | 最终/MMR Top-K |
| **管线** | `CHUNK_SIZE` | 每批条款数 |
| | `WORKER_MAX_CONCURRENT` | 最大并发任务 |
| **文档** | `MAX_CHUNK_LENGTH` / `OVERLAP` | 分块参数 |
| | `TABLE_RECURSION_DEPTH` | 表格递归深度 |

---

## 八、多租户路由架构

```
                              请求 lib_type
                                  │
                    ┌─────────────┼─────────────┐
                    ▼                           ▼
            ┌──────────────┐           ┌──────────────┐
            │  技术标评审    │           │  商务标评审    │
            │  technical    │           │  business     │
            │  v2_technical │           │  v2_business  │
            │  zhaobiaoqian │           │  contract     │
            └──────┬───────┘           │  zhaobiaohou  │
                   │                   └──────┬───────┘
                   ▼                          ▼
    ┌─────────────────────────┐  ┌─────────────────────────┐
    │ DB: standard_rule       │  │ DB: standard_rule_v2    │
    │ Qdrant: rules_tech      │  │ Qdrant: rules_biz       │
    │ BM25 Key: tech          │  │ BM25 Key: biz           │
    │ Strategy: TECH          │  │ Strategy: BIZ           │
    │ Embedding: bge-large-zh │  │ Embedding: bge-large-zh │
    └─────────────────────────┘  └─────────────────────────┘
```

---

## 九、数据一致性保障

### 9.1 三写操作

规则 CRUD 操作涉及三个存储：
1. **MySQL**: 主数据源 (事务)
2. **Qdrant**: 向量索引
3. **BM25**: 关键词索引

### 9.2 一致性修复端点

| 端点 | 方法 | 功能 |
|------|------|------|
| `/admin/consistency-check?lib_type=<type>` | GET | 检查 MySQL/Qdrant/BM25 一致性 |
| `/admin/consistency-repair?lib_type=<type>` | POST | 自动修复不一致数据（异步） |

### 9.3 全量同步事务保护

`full_sync_rules` 操作使用 MySQL 事务包裹 DELETE+INSERT：
- INSERT 失败时自动回滚 DELETE
- 防止规则数据丢失

---

## 十、健康检查机制

### 10.1 API 健康检查

```yaml
healthcheck:
  test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 30s
```

**端点**: `GET /health` → `{"status": "ok", "service": "bidding-review-api"}`

### 10.2 Worker 健康检查

```yaml
healthcheck:
  test: ["CMD", "python", "/app/scripts/worker_healthcheck.py"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 120s
```

**HTTP 端点**: `GET /health` (端口 8002) → `{"status": "ok", "service": "bidding-review-worker"}`
**心跳文件**: `/tmp/worker_heartbeat` (超时阈值: 300s)
**背压标志**: `_HEALTHY` (初始化完成后设为 True)

---

## 十一、Docker 镜像架构

### 11.1 多阶段构建

```
Stage 1: sys-deps    → python:3.11-slim + gcc, libxml2-dev
Stage 2: torch-deps  → PyTorch CPU + sentence-transformers
Stage 3: app-deps    → FastAPI, pymysql, qdrant-client, redis, kafka-python
Stage 4: model-cache → bge-large-zh-v1.5 (~1.3GB) + bge-reranker-base (~1.1GB)
Stage 5: runtime     → COPY . . (应用代码)

Target: api    → EXPOSE 8000, CMD uvicorn main:app
Target: worker → EXPOSE 8002, CMD python worker.py
```

### 11.2 镜像推送

```bash
bash scripts/deploy.sh           # 推送 latest
bash scripts/deploy.sh v2.0.1    # 推送指定版本
```

使用 skopeo 流式传输，内存占用 ~50MB。

---

## 十二、技术栈总览

| 分类 | 技术 | 版本 |
|------|------|------|
| 语言 | Python | ≥ 3.11 |
| Web 框架 | FastAPI + Uvicorn | ≥ 0.104.0 |
| LLM | DashScope (通义千问 qwen-plus/qwen-flash) | ≥ 1.14.0 |
| 向量嵌入 | sentence-transformers (BAAI/bge-large-zh-v1.5) | ≥ 2.2.0 |
| 重排序 | BAAI/bge-reranker-base | — |
| 向量数据库 | Qdrant | v1.9 |
| 关系数据库 | MySQL (pymysql + DBUtils) | ≥ 1.1.0 |
| 关键词检索 | rank-bm25 + jieba 分词 | ≥ 0.2.2 |
| 文档处理 | python-docx + lxml | ≥ 1.1.0 |
| 对象存储 | Aliyun OSS (oss2) | ≥ 2.18.0 |
| 任务队列 | Redis 7 List (BRPOP) | ≥ 5.0.0 |
| 消息队列 | Kafka (KRaft, 可选) | bitnami/kafka:latest |
| 配置管理 | pydantic-settings | ≥ 2.1.0 |
| 容器编排 | Docker Compose | — |
| 镜像推送 | skopeo | ≥ 1.0 |
| 测试 | pytest + httpx | ≥ 7.4.0 |

---

## 十三、部署拓扑

```
┌─────────────────────────────────────────────────────────────────┐
│                  Docker Host (单机)                               │
│                                                                  │
│   ┌──────────┐  ┌──────────┐  ┌──────┐  ┌───────┐  ┌───────┐  │
│   │  API     │  │  Worker  │  │Redis │  │Qdrant │  │ Kafka │  │
│   │  :8000   │  │  :8002   │  │:6379 │  │:6333  │  │ :9092 │  │
│   │  4G/4CPU │  │  16G/16C │  │      │  │       │  │(可选) │  │
│   └────┬─────┘  └────┬─────┘  └──┬───┘  └──┬────┘  └──┬────┘  │
│        │              │           │          │          │       │
│        └──────────────┴───────────┴──────────┴──────────┘       │
│                         Docker Network                           │
│                                                                  │
│   Volumes:                                                       │
│   · local_storage  → /app/local_storage (共享)                   │
│   · bm25_cache     → /app/bm25_cache (共享)                      │
│   · qdrant_data    → /qdrant/storage                             │
│   · redis_data     → /data                                       │
│   · kafka_data     → /bitnami/kafka                              │
│                                                                  │
│   ulimits: nofile = 65535 (soft/hard)                            │
│   logging: json-file, max-size=50m, max-file=5                   │
└─────────────────────────────────────────────────────────────────┘
           │                    │
           ▼                    ▼
   ┌──────────────┐    ┌──────────────┐
   │  外部 MySQL   │    │  云服务       │
   │  10.220.     │    │  · DashScope │
   │  100.16:3306 │    │  · Aliyun OSS│
   └──────────────┘    └──────────────┘
```

---

## 附录: 关键文件索引

| 文件 | 用途 |
|------|------|
| `main.py` | FastAPI 应用入口 |
| `worker.py` | Worker 进程入口 (FastAPI HTTP dispatch + Redis 队列消费) |
| `app/api/router.py` | API 路由定义 (20+ 端点) |
| `app/orchestration/pipeline.py` | 评审流水线编排 (ReviewPipeline) |
| `app/core/task_queue.py` | 异步任务队列服务 (TaskQueueService) |
| `app/core/parameter_manager.py` | 运行时参数管理 (ParameterManager) |
| `app/core/config.py` | pydantic-settings 配置 |
| `app/core/constants.py` | 运行时可调常量 (元类代理) |
| `app/core/context.py` | ReviewContext + ReviewContextFactory |
| `app/core/exceptions.py` | 分层异常体系 |
| `app/core/logger.py` | 统一日志 + SensitiveFilter |
| `app/engines/document/parser.py` | Word 文档解析 |
| `app/engines/document/annotator.py` | 批注写入 (倒序插入) |
| `app/engines/document/comment_builder.py` | 评语构建 |
| `app/engines/retrieval/engine.py` | 检索管道编排 |
| `app/engines/retrieval/filters.py` | 过滤器链 |
| `app/engines/retrieval/retriever.py` | HybridRetriever (向量 + BM25) |
| `app/engines/judgment/engine.py` | 判决引擎 |
| `app/engines/judgment/strategies.py` | Tech/Biz 策略实现 |
| `app/engines/diagnosis/pipeline.py` | 诊断管线 (DiagnosisPipeline) |
| `app/engines/rule_task_handler.py` | 异步规则操作处理器 (7种类型) |
| `app/infrastructure/db/pool.py` | MySQL 连接池 |
| `app/infrastructure/db/dao.py` | ReviewTask/Document/Rule/ExternalRule DAO |
| `app/infrastructure/db/async_task_dao.py` | 异步任务 DAO (AsyncTaskDAO) |
| `app/infrastructure/vector/qdrant_client.py` | Qdrant 客户端 + 本地嵌入 |
| `app/infrastructure/index/bm25_manager.py` | BM25 索引管理 |
| `app/infrastructure/llm/client.py` | DashScope LLM 客户端 |
| `app/infrastructure/messaging/redis_manager.py` | Redis 操作封装 (队列 + 缓存 + Pub/Sub) |
| `app/infrastructure/messaging/kafka_manager.py` | Kafka 生产者封装 |
| `app/infrastructure/storage/oss_manager.py` | OSS 存储封装 |
| `scripts/deploy.sh` | 镜像构建推送脚本 |
| `scripts/worker_healthcheck.py` | Worker 心跳探针 |
| `docker-compose.yml` | 服务编排配置 |
| `Dockerfile` | 多阶段镜像构建 |
| `.env.example` | 环境变量模板 |
