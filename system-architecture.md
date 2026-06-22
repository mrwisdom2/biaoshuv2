# 智能化标书评审系统 V2.0 — 系统架构文档

> **文档版本**: 2.1.0  
> **最后更新**: 2026-06-16  
> **基于项目**: production-deployment-issues, redis-task-notification, docker-image-packaging, push-to-internal-registry, skopeo-image-push, kafka-service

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
│  │   │  文件上传    │  │  任务提交     │  │  结果查询     │  │  规则管理 CRUD     │      │  │
│  │   │  /upload    │  │  /review     │  │  /task/{id}  │  │  /rules/*         │      │  │
│  │   └──────┬──────┘  └──────┬───────┘  └──────┬───────┘  └────────┬──────────┘      │  │
│  │          │                │                  │                   │                  │  │
│  │          ▼                ▼                  ▼                   ▼                  │  │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │  │
│  │   │                      Router / API Layer (app/api/router.py)              │      │  │
│  │   │                      + CORS 中间件 (allow_origins=*)                     │      │  │
│  │   └────────────────────────────────┬────────────────────────────────────────┘      │  │
│  │                                    │                                                │  │
│  │                                    │  任务提交后触发:                                 │  │
│  │                                    │  1. MySQL INSERT (status=pending)               │  │
│  │                                    │  2. Redis PUBLISH (task_notifications)          │  │
│  │                                    │                                                │  │
│  └────────────────────────────────────┼────────────────────────────────────────────────┘  │
│                                       │                                                   │
│              ┌────────────────────────┼────────────────────────────┐                     │
│              │                        │                            │                     │
│              ▼                        ▼                            ▼                     │
│  ┌──────────────────┐  ┌──────────────────────┐  ┌──────────────────────────┐           │
│  │   Redis 7-alpine  │  │      MySQL           │  │   Qdrant v1.9            │           │
│  │   Port: 6379      │  │   Port: 3306         │  │   HTTP Port: 6333        │           │
│  │                    │  │                      │  │   gRPC Port: 6334        │           │
│  │   功能:             │  │   Host(生产):         │  │                          │           │
│  │   · Pub/Sub 任务   │  │   10.220.100.16      │  │   功能:                   │           │
│  │     即时通知        │  │                      │  │   · 向量相似度检索         │           │
│  │   · Channel:       │  │   库:                 │  │   · Collection:           │           │
│  │     task_notif-    │  │   · standard_rule     │  │     rules_tech           │           │
│  │     ications       │  │   · standard_rule_v2  │  │     rules_biz            │           │
│  │                    │  │   · document          │  │   · 1024维向量            │           │
│  │   共享 Volume:     │  │   · review_task       │  │   · Cosine相似度          │           │
│  │   redis_data       │  │                      │  │                          │           │
│  └────────┬───────────┘  │   连接池配置:          │  │   共享 Volume:           │           │
│           │              │   max_conn=40          │  │   qdrant_data            │           │
│           │              │   min_cached=2         │  └────────────┬─────────────┘           │
│           │              │   max_cached=10        │               │                         │
│           │              └──────────┬─────────────┘               │                         │
│           │                         │                             │                         │
│           │    ┌────────────────────┴──────────────────────┐      │                         │
│           │    │                                           │      │                         │
│           │    │  Pub/Sub 通知          MySQL 行锁          │      │                         │
│           │    │  (task_notifications)  (FOR UPDATE        │      │                         │
│           │    │                        SKIP LOCKED)       │      │                         │
│           │    │                                           │      │                         │
│           ▼    ▼                                           ▼      ▼                         │
│  ┌───────────────────────────────────────────────────────────────────────────────────┐    │
│  │                     Worker 服务 (bidding-review-worker)                            │    │
│  │                     python worker.py · 无暴露端口                                    │    │
│  │                     资源限制: 16G RAM / 16 CPUs                                    │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               ReviewPipeline (6步编排引擎)                                │      │    │
│  │   │               app/orchestration/pipeline.py                              │      │    │
│  │   │               并发配置: WORKER_THREADS=16, CHUNK_SIZE=30                  │      │    │
│  │   │                                                                          │      │    │
│  │   │   Step 1: 文档解析  ──► DocumentEngine.extract_clauses()                 │      │    │
│  │   │       │                    (Word条款提取 + 物理锚点定位)                   │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 2: 状态更新  ──► status → "retrieving"                            │      │    │
│  │   │       │                                                                  │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 3: 多线程检索+评审 (16线程池, 每批30条)                              │      │    │
│  │   │       │                                                                  │      │    │
│  │   │       ├──► RetrievalEngine.search()                                      │      │    │
│  │   │       │    ┌─────────────────────────────────────────────────────┐        │      │    │
│  │   │       │    │           混合检索 + 过滤链                           │        │      │    │
│  │   │       │    │                                                     │        │      │    │
│  │   │       │    │  HybridRetriever ──► RRF Fusion                     │        │      │    │
│  │   │       │    │  (Qdrant向量  +  BM25关键词)                         │        │      │    │
│  │   │       │    │       │                                             │        │      │    │
│  │   │       │    │       ▼                                             │        │      │    │
│  │   │       │    │  SimilarityGateFilter (阈值: 0.30)                  │        │      │    │
│  │   │       │    │       │                                             │        │      │    │
│  │   │       │    │       ▼                                             │        │      │    │
│  │   │       │    │  MMRFilter (λ=0.6, top_k=6)                        │        │      │    │
│  │   │       │    │       │                                             │        │      │    │
│  │   │       │    │       ▼                                             │        │      │    │
│  │   │       │    │  CrossEncoderFilter (bge-reranker-base, ≥0.65)     │        │      │    │
│  │   │       │    │       │                                             │        │      │    │
│  │   │       │    │       ▼                                             │        │      │    │
│  │   │       │    │  OpinionDeduplicator (final_top_k=3)               │        │      │    │
│  │   │       │    └─────────────────────────────────────────────────────┘        │      │    │
│  │   │       │                                                                  │      │    │
│  │   │       └──► JudgmentEngine.evaluate()                                     │      │    │
│  │   │            (策略模式: TechPromptStrategy / BizPromptStrategy)              │      │    │
│  │   │       │                                                                  │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 4: 状态更新  ──► status → "generating"                            │      │    │
│  │   │       │                                                                  │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 5: 文档标注  ──► AnnotationEngine.apply_annotations()             │      │    │
│  │   │       │                    (Word高亮 + 批注, 倒序插入防索引漂移)            │      │    │
│  │   │       ▼                                                                  │      │    │
│  │   │   Step 6: 结果聚合  ──► 上传OSS + 清理本地 + 更新MySQL + Kafka事件        │      │    │
│  │   │                                                                          │      │    │
│  │   └─────────────────────────────────────────────────────────────────────────┘      │    │
│  │                                                                                    │    │
│  │   ┌─────────────────────────────────────────────────────────────────────────┐      │    │
│  │   │               心跳机制 (Liveness Probe)                                  │      │    │
│  │   │               · 每轮循环写入 /tmp/worker_heartbeat                       │      │    │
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
│  │   配置:                                                                            │    │
│  │   · KAFKA_ENABLE_KRAFT=yes (无需 Zookeeper)                                        │    │
│  │   · KAFKA_CFG_NUM_PARTITIONS=3                                                     │    │
│  │   · KAFKA_CFG_LOG_RETENTION_HOURS=168 (7天)                                        │    │
│  │   · Topic: topic_review_events                                                     │    │
│  │   · 事件: task_completed, task_failed                                              │    │
│  │                                                                                    │    │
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
    │   模型:             │  │   Endpoint:      │  │   消费 Topic:         │
    │   · qwen-plus      │  │   oss-cn-        │  │   topic_review_events │
    │   · qwen-flash     │  │   hangzhou.      │  │                       │
    │                    │  │   aliyuncs.com   │  │   事件类型:           │
    │   协议: HTTPS REST │  │                  │  │   · task_completed    │
    │   重试: 指数退避    │  │   Bucket:        │  │   · task_failed       │
    │   并发: 40 线程池   │  │   windyirs       │  │                       │
    └────────────────────┘  │                  │  └──────────────────────┘
                            │   协议: HTTP     │
                            │   SDK: oss2      │
                            └─────────────────┘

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
                         POST /api/v1/review/submit
                                            │
                    ┌───────────────────────┼───────────────────────┐
                    │                       │                       │
              MySQL INSERT           Redis PUBLISH           返回 task_id
          (status=pending)      (task_notifications)         给 Client
                    │                       │
                    │                       │  {"task_id": "xxx"}
                    │                       │
                    ▼                       ▼
              ┌───────────┐          ┌───────────┐
              │  MySQL    │          │   Redis   │
              │  任务表    │          │   PubSub  │
              └─────┬─────┘          └─────┬─────┘
                    │                       │
                    │                       │  SUBSCRIBE 阻塞等待
                    │                       │
                    │                       ▼
                    │                 ┌───────────┐
                    │                 │  Worker   │
                    │                 │ (无端口)   │
                    │                 └─────┬─────┘
                    │                       │
                    │                       │  收到通知后
                    │                       │
                    ◄───────────────────────┘
                    │
       SELECT ... FOR UPDATE SKIP LOCKED
       (原子抢占 pending 任务)
                    │
                    ▼
              ┌───────────┐
              │  Worker   │  开始处理任务
              │  Pipeline │
              └─────┬─────┘
                    │
         ┌──────────┼──────────┬──────────────┐
         ▼          ▼          ▼              ▼
    ┌────────┐ ┌────────┐ ┌────────┐  ┌────────────┐
    │ Qdrant │ │  BM25  │ │DashScope│  │ Sentence   │
    │ :6333  │ │(内存)   │ │ LLM   │  │ Transformer│
    └────────┘ └────────┘ └────────┘  │ (本地推理)  │
                                       └────────────┘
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
| API → MySQL | TCP (pymysql) | 双向 | 任务状态存储、规则 CRUD |
| API → Redis | TCP (redis-py) | 单向 | PUBLISH 任务通知 |
| Worker → Redis | TCP (redis-py) | 单向 | SUBSCRIBE 接收通知 |
| Worker → MySQL | TCP (pymysql) | 双向 | 任务抢占 (FOR UPDATE)、状态更新 |
| Worker → Qdrant | HTTP/gRPC | 双向 | 向量检索、规则写入 |
| Worker → DashScope | HTTPS | 单向 | LLM 推理调用 |
| Worker → OSS | HTTPS | 双向 | 文档上传/下载 |
| Worker → Kafka | TCP (kafka-python) | 单向 | 事件发布 (异步) |
| API → Kafka | - | - | (不直接使用) |

---

## 三、中间件详细配置

### 3.1 Redis (任务即时通知)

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
- **Pub/Sub 任务通知**: API 提交任务后通过 `PUBLISH` 即时通知 Worker
- **Channel**: `task_notifications` (可配置)
- **消息格式**: `{"task_id": "xxx"}` (仅传递 ID，Worker 从 MySQL 获取完整数据)

**RedisManager 实现**:
- 位置: `app/infrastructure/messaging/redis_manager.py`
- `publish(channel, message)`: API 端调用
- `subscribe(channel)`: Worker 端阻塞等待

### 3.2 Qdrant (向量数据库)

```yaml
# docker-compose.yml 配置
qdrant:
  image: qdrant/qdrant:v1.9  # 版本锁定，非 latest
  container_name: bidding-review-qdrant
  ports:
    - "6333:6333"  # HTTP API
    - "6334:6334"  # gRPC API
  volumes:
    - qdrant_data:/qdrant/storage
```

**功能定位**:
- 存储规则向量 (1024维, BAAI/bge-large-zh-v1.5)
- Collection 按 lib_type 隔离: `rules_tech`, `rules_biz`
- 支持 HTTP 和 gRPC 双协议访问

### 3.3 Kafka (事件总线, 可选)

```yaml
# docker-compose.yml 配置
kafka:
  image: bitnami/kafka:latest
  container_name: bidding-review-kafka
  ports:
    - "9092:9092"
  environment:
    - KAFKA_ENABLE_KRAFT=yes
    - KAFKA_KRAFT_CLUSTER_ID=bidding-review-cluster-01
    - KAFKA_CFG_PROCESS_ROLES=broker,controller
    - KAFKA_CFG_NUM_PARTITIONS=3
    - KAFKA_CFG_LOG_RETENTION_HOURS=168
```

**功能定位**:
- **异步事件发布**: Worker 任务完成/失败后发布事件
- **Topic**: `topic_review_events`
- **事件类型**: `task_completed`, `task_failed`
- **优雅降级**: Kafka 不可用时 Worker 继续运行，仅跳过事件发布

**KafkaManager 实现**:
- 位置: `app/infrastructure/messaging/kafka_manager.py`
- 初始化失败时设置 `_enabled = False`，不阻塞 Worker
- 异步发送，不阻塞主流程

### 3.4 MySQL (关系数据库)

| 实例 | Host | Port | 用途 | 连接池 |
|------|------|------|------|--------|
| 内部 MySQL | 10.220.100.16 | 3306 | 任务状态、规则存储 | max=40, min_cached=2, max_cached=10 |
| 外部 MySQL | 10.1.26.200 | 31142 | 业务规则源头 (只读) | max=5, min_cached=1, max_cached=3 |

**数据表**:
- `standard_rule` / `standard_rule_v2`: 规则库
- `document`: 文档元数据
- `review_task`: 评审任务状态机

---

## 四、服务端口与资源速查表

| 服务 | 容器名 | 端口 | 技术栈 | 资源限制 | 用途 |
|------|--------|------|--------|---------|------|
| **API** | bidding-review-api | **8000** | FastAPI + Uvicorn | 4G RAM / 4 CPU | REST API 网关 |
| **Worker** | bidding-review-worker | 无 | Python 后台进程 | 16G RAM / 16 CPU | 任务处理 |
| **Redis** | bidding-review-redis | **6379** | Redis 7-alpine | ~64MB | Pub/Sub 任务通知 |
| **Qdrant** | bidding-review-qdrant | **6333** (HTTP) / **6334** (gRPC) | Qdrant v1.9 | ~2GB | 向量数据库 |
| **Kafka** | bidding-review-kafka | **9092** | bitnami/kafka (KRaft) | ~512MB | 事件总线 (可选) |
| **MySQL (内部)** | 外部服务 | **3306** | MySQL (pymysql) | - | 关系型数据库 |
| **MySQL (外部)** | 外部服务 | **31142** | MySQL (pymysql) | - | 外部规则源 |
| **DashScope** | 云服务 | **443** (HTTPS) | 通义千问 API | - | LLM 推理 |
| **Aliyun OSS** | 云服务 | **443** (HTTPS) | OSS (oss2 SDK) | - | 对象存储 |

---

## 五、Docker 镜像架构

### 5.1 多阶段构建

```
┌─────────────────────────────────────────────────────────────────┐
│                    Dockerfile 多阶段构建                          │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  Stage 1: sys-deps                                              │
│  ├── python:3.11-slim                                           │
│  ├── gcc, libxml2-dev, libxslt1-dev, curl, nano                 │
│  └── pip 镜像源: 清华 tuna                                       │
│                                                                 │
│  Stage 2: torch-deps                                            │
│  ├── PyTorch CPU 版本 (避免 CUDA, 减少 ~1.5GB)                   │
│  └── sentence-transformers                                      │
│                                                                 │
│  Stage 3: app-deps                                              │
│  └── FastAPI, pymysql, qdrant-client, redis, kafka-python...    │
│                                                                 │
│  Stage 4: model-cache                                           │
│  ├── BAAI/bge-large-zh-v1.5 (~1.3GB)                            │
│  └── BAAI/bge-reranker-base (~1.1GB)                            │
│  (模型烘焙到镜像层，pull 即用)                                     │
│                                                                 │
│  Stage 5: runtime                                               │
│  └── COPY . . (应用代码)                                         │
│                                                                 │
│  ┌──────────────────────┐    ┌──────────────────────┐          │
│  │      api target      │    │     worker target    │          │
│  │  EXPOSE 8000         │    │  CMD python worker.py│          │
│  │  CMD uvicorn main:app│    │                      │          │
│  └──────────────────────┘    └──────────────────────┘          │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

### 5.2 镜像推送流程 (skopeo)

```
┌────────────────┐     ┌────────────────┐     ┌────────────────────┐
│  开发机         │     │  内网 Registry  │     │  生产服务器         │
│  (WSL2)        │     │  10.1.26.200   │     │                    │
└────────┬───────┘     └────────┬───────┘     └─────────┬──────────┘
         │                      │                       │
    docker build                │                       │
    --target api                │                       │
    --target worker             │                       │
         │                      │                       │
         ▼                      │                       │
    skopeo copy                 │                       │
    docker-daemon:local   ───►  │                       │
    docker://registry           │                       │
    (内存占用 ~50MB)             │                       │
         │                      │                       │
         │                      ▼                       │
         │              docker compose pull             │
         │              docker compose up -d            │
         │                      │                       │
         │                      │                       ▼
         │                      │              ┌─────────────────┐
         │                      │              │  生产环境运行    │
         │                      │              │  API + Worker   │
         │                      │              │  + 中间件        │
         │                      │              └─────────────────┘
```

**推送脚本**: `scripts/deploy.sh`
- 支持版本标签: `bash scripts/deploy.sh v2.0.1`
- 默认标签: `latest`
- 内存优化: skopeo 流式传输，避免 Docker push 的 2-3GB 内存开销

---

## 六、健康检查机制

### 6.1 API 健康检查

```yaml
healthcheck:
  test: ["CMD", "curl", "-f", "http://localhost:8000/health"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 30s
```

**端点**: `GET /health`
**响应**: `{"status": "ok", "service": "bidding-review-api"}`

### 6.2 Worker 心跳探针

```yaml
healthcheck:
  test: ["CMD", "python", "/app/scripts/worker_healthcheck.py"]
  interval: 30s
  timeout: 10s
  retries: 3
  start_period: 120s  # 模型加载时间
```

**心跳文件**: `/tmp/worker_heartbeat`
**内容**: Unix 时间戳 (单行)
**超时阈值**: 300秒 (5分钟)

**探针逻辑** (`scripts/worker_healthcheck.py`):
1. 读取 `/tmp/worker_heartbeat`
2. 计算当前时间与心跳时间的差值
3. 超过 300 秒 → exit 1 (unhealthy)
4. 文件不存在 → exit 1 (unhealthy)

---

## 七、多租户路由架构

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

## 八、数据一致性保障

### 8.1 三写操作

规则 CRUD 操作涉及三个存储：
1. **MySQL**: 主数据源 (事务)
2. **Qdrant**: 向量索引
3. **BM25**: 关键词索引

### 8.2 一致性修复端点

| 端点 | 方法 | 功能 |
|------|------|------|
| `/admin/consistency-check?lib_type=<type>` | GET | 检查 MySQL/Qdrant/BM25 一致性 |
| `/admin/consistency-repair?lib_type=<type>` | POST | 自动修复不一致数据 |

**修复操作**:
- 补充 Qdrant 中缺失的规则向量
- 删除 Qdrant 中的孤儿向量
- 触发 BM25 索引全量重建

### 8.3 全量同步事务保护

`full_sync_rules` 操作使用 MySQL 事务包裹 DELETE+INSERT：
- INSERT 失败时自动回滚 DELETE
- 防止规则数据丢失

---

## 九、资源调优配置

| 配置项 | 默认值 | 说明 |
|--------|--------|------|
| `WORKER_THREADS` | 16 | 并发处理线程数 |
| `WORKER_MAX_CONCURRENT` | 5 | 最大并发任务数 |
| `CHUNK_SIZE` | 30 | 每批处理的条款数 |
| `DB_POOL_MAX_CONNECTIONS` | 40 | 数据库连接池上限 |
| `LLM_CONCURRENCY_LIMIT` | 40 | LLM 调用并发上限 |

**线程模型计算**:
```
5 并发任务 × 16 线程 × (1 + 2 retriever threads) = 240 峰值线程
多数线程在等待 LLM HTTP 响应 (I/O bound)
16 CPU 足以处理 CPU burst
```

---

## 十、技术栈总览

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
| 任务通知 | Redis 7 Pub/Sub | ≥ 5.0.0 |
| 消息队列 | Kafka (KRaft, 可选) | bitnami/kafka:latest |
| 配置管理 | pydantic-settings | ≥ 2.1.0 |
| 容器编排 | Docker Compose | — |
| 镜像推送 | skopeo | ≥ 1.0 |
| 测试 | pytest + httpx | ≥ 7.4.0 |

---

## 十一、部署拓扑

```
┌─────────────────────────────────────────────────────────────────┐
│                  Docker Host (单机)                               │
│                                                                  │
│   ┌──────────┐  ┌──────────┐  ┌──────┐  ┌───────┐  ┌───────┐  │
│   │  API     │  │  Worker  │  │Redis │  │Qdrant │  │ Kafka │  │
│   │  :8000   │  │  (无端口) │  │:6379 │  │:6333  │  │ :9092 │  │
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

## 十二、启动命令

```bash
# 开发环境启动
docker compose up -d

# 查看日志
docker compose logs -f worker
docker compose logs -f api

# 生产环境部署 (从内网仓库拉取)
docker compose -f docker-compose.yml -f docker-compose.prod.yml pull
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d

# 镜像构建推送
bash scripts/deploy.sh           # 推送 latest
bash scripts/deploy.sh v2.0.1    # 推送指定版本
```

---

## 附录: 关键文件索引

| 文件 | 用途 |
|------|------|
| `main.py` | FastAPI 应用入口 |
| `worker.py` | Worker 进程入口 |
| `app/api/router.py` | API 路由定义 |
| `app/orchestration/pipeline.py` | 评审流水线编排 |
| `app/infrastructure/messaging/redis_manager.py` | Redis Pub/Sub 封装 |
| `app/infrastructure/messaging/kafka_manager.py` | Kafka 生产者封装 |
| `app/infrastructure/db/pool.py` | MySQL 连接池 |
| `app/infrastructure/db/dao.py` | 数据访问层 |
| `app/infrastructure/vector/qdrant_client.py` | Qdrant 客户端 |
| `app/infrastructure/index/bm25_manager.py` | BM25 索引管理 |
| `app/infrastructure/storage/oss_manager.py` | OSS 存储封装 |
| `scripts/deploy.sh` | 镜像构建推送脚本 |
| `scripts/worker_healthcheck.py` | Worker 心跳探针 |
| `docker-compose.yml` | 服务编排配置 |
| `Dockerfile` | 多阶段镜像构建 |
| `.env.example` | 环境变量模板 |
