# 智能化标书评审系统 V2.0 — 全局架构蓝图 (Architecture)

> **AI 编程助手阅读指南**: 本文档仅描述系统最高层级的边界关系。如需修改具体功能模块的代码，请优先查阅该模块目录下的局部说明文档（如 `app/engines/retrieval/MODULE.md`），那里定义了具体的接口契约、输入输出格式及超参数。

---

## 1. 设计哲学 (Design Philosophy)

本项目采用领域驱动设计（DDD）的思想进行模块化重构，核心遵循以下原则：

| 原则 | 说明 |
|------|------|
| **上下文隔离 (Immutable Context)** | 废弃显式的多租户/规则类型判断，所有请求在入口处被统一翻译为不可变的 `ReviewContext`，全管线透传，下游引擎只读不决 |
| **管道与过滤器 (Pipes and Filters)** | 极度解耦检索与排序逻辑，将门控、多样性（MMR）、精排、去重设计为可自由插拔的独立过滤器 |
| **策略模式 (Strategy Pattern)** | 将不同业务场景的 Prompt 构建与大模型 JSON 结果解析封装为独立策略，对执行引擎透明 |
| **读写分离与算力隔离** | API 网关仅负责极速响应与状态维护，重度文档解析与 LLM 推理交由基于悲观锁轮询的独立 Worker 进程（可横向扩展）执行 |

---

## 2. 核心架构图与目录映射 (Architecture & Directory Map)

整个系统分为四个层次，严格遵循依赖倒置原则：外层依赖内层，核心引擎绝对不直接调用底层组件。

```text
bidding_review_system/
├── app/
│   ├── api/                     # 【接入层】统一入口网关 (FastAPI)
│   │   └── (负责 HTTP 请求处理，向 DB 写入待处理任务)
│   │
│   ├── core/                    # 【核心共享层】系统的心脏
│   │   ├── config/              # 环境变量与静态常量 (阈值等)
│   │   ├── schemas/             # 全局流转的 DTO (Clause, DocumentAnchor, JudgmentResult)
│   │   └── context/             # 全局策略上下文 (ReviewContext & Factory)
│   │
│   ├── orchestration/           # 【编排层】流程的总导演
│   │   └── pipeline.py          # 调度各路引擎，不包含任何具体业务逻辑
│   │
│   ├── engines/                 # 【领域引擎层】纯粹的干活组件 (黑盒)
│   │   ├── document/            # 文档解析(生成物理锚点)与倒序批注引擎
│   │   ├── retrieval/           # 混合检索、门控与重排引擎 (Pipes and Filters)
│   │   └── judgment/            # LLM 判决引擎与双轨 Prompt 策略
│   │
│   └── infrastructure/          # 【基础设施层】资源适配器 (对领域层透明)
│       ├── db/                  # MySQL 交互与连接池
│       ├── vector/              # Qdrant 向量库交互
│       ├── index/               # BM25 倒排索引与跨进程锁机制
│       └── llm/                 # 大模型客户端封装 (含重试/并发管控)
│
├── worker.py                    # 【独立消费端】基于 DB 悲观锁的任务轮询器
└── main.py                      # 【Web启动端】
```

### 依赖方向（严格单向）

```text
api / worker → orchestration → engines → infrastructure → core
                (只读 core)     (只读 core)   (只读 core)
```

- **core** 为最底层，零外部依赖，禁止 import 任何上层模块
- **infrastructure** 只接收基础数据类型或 `core/schemas` 中定义的标准 DTO
- **engines** 通过 infrastructure 访问外部资源，自身保持无状态
- **orchestration** 只负责调度引擎，不包含任何业务逻辑
- **api / worker** 为系统入口，负责请求接收与任务生命周期管理

---

## 3. 全局数据流向 (Global Data Flow)

一份标书或商务文件从进入系统到输出批注，经历以下标准化数据流：

```text
┌─────────────────────────────────────────────────────────────┐
│  1. API 网关接收 (Gateway)                                    │
│     接收 document_id 和业务类型 type                           │
│     在 review_task 表中生成 pending 任务                        │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  2. Worker 抢占 (Worker Orchestration)                        │
│     独立 Worker 通过 FOR UPDATE SKIP LOCKED 拿到任务           │
│     调用 ReviewContextFactory 将 type 转化为                   │
│     全局不可变的 ReviewContext（路由表 + 策略 + 资源配置）        │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  3. 空间解析 (Document Engine)                                │
│     读取 Word，拆解为携带物理坐标 (DocumentAnchor) 的           │
│     Clause 集合                                               │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  4. 过滤漏斗 (Retrieval Engine)                               │
│     Clause 文本输入管道，依次经过：                              │
│     双路召回 → 相似度门控过滤 → MMR 多样性提取                  │
│     → Cross-Encoder 精排截断 → 业务意见去重                    │
│     输出极度精炼的规则候选集                                     │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  5. 策略判决 (Judgment Engine)                                │
│     引擎根据 ReviewContext 挂载指定的 Prompt 策略               │
│     结合候选集向大模型发问                                      │
│     输出统一归一化为 JudgmentResult (is_violation, thought)     │
└──────────────────────────┬──────────────────────────────────┘
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  6. 时空覆写 (Annotation Engine)                              │
│     基于 DocumentAnchor，采用倒序插入算法                       │
│     (Reverse Insertion)，实现 O(1) 精准定点批注与原文标黄       │
└─────────────────────────────────────────────────────────────┘
```

---

## 4. 关键超参数速查表 (Key Hyperparameters)

| 参数 | 值 | 所属域 | 定义位置 |
|------|-----|--------|---------|
| `SIMILARITY_GATE_THRESHOLD` | 0.30 | 检索 | `core/constants.py` |
| `MMR_LAMBDA` | 0.6 | 检索 | `core/constants.py` |
| `RRF_K` | 60 | 检索 | `core/constants.py` |
| `HYBRID_SEARCH_TOP_K` | 20 | 检索 | `core/constants.py` |
| `CROSS_ENCODER_THRESHOLD` | 0.65 | 检索 | `core/constants.py` |
| `FINAL_TOP_K` | 2 | 检索 | `core/constants.py` |
| `LLM_CONCURRENCY_LIMIT` | 20 | 基础设施 | `infrastructure/llm/` |
| `LLM_REQUEST_TIMEOUT` | 60s | 基础设施 | `infrastructure/llm/` |
| `MAX_CHUNK_LENGTH` | 300 | 文档 | `engines/document/` |
| `OVERLAP_LENGTH` | 40 | 文档 | `engines/document/` |
| `CHUNK_SIZE` | 50 | 编排 | `orchestration/pipeline.py` |
| `MAX_ENRICHED_LEN` | 400 | 编排 | `orchestration/pipeline.py` |
| `DB_POOL_MAX_CONNECTIONS` | 20 | 基础设施 | `infrastructure/db/` |

---

## 5. 外部依赖 (External Dependencies)

| 依赖 | 用途 | 连接方式 |
|------|------|---------|
| **MySQL** | 任务状态机、规则库存储、评审结果持久化 | `pymysql + dbutils` 连接池 |
| **Qdrant Server** | 向量检索（Docker 部署, `localhost:6333`） | HTTP REST API |
| **阿里云 OSS** | 标书源文件下载、批注结果文档上传 | `oss2` SDK |
| **通义千问 (qwen-plus)** | LLM 逻辑判决 | DashScope API |
| **BGE 系列模型** | 文本向量化 (`bge-large-zh-v1.5`) + 交叉编码器精排 (`bge-reranker-base`) | `sentence-transformers` / `FlagEmbedding` |
| **Kafka** (可选) | 评审流转状态事件发布 | `kafka-python` |
| **BM25** | 全文倒排索引检索 | 本地内存 + `filelock` 跨进程锁 |

---

## 6. 并发与部署拓扑 (Concurrency & Topology)

- **隔离部署**: `api_gateway` (处理 Web) 与 `worker_node` (处理耗时计算) 作为独立的 Docker 容器运行
- **状态机流转**: 依赖 MySQL 作为轻量级消息队列，状态流转为 `pending → processing → completed/failed`
- **悲观锁抢占**: Worker 通过 `FOR UPDATE SKIP LOCKED` 获取任务，天然支持多 Worker 横向扩展
- **资源管控**: 所有外部 IO 操作（如调用 Qdrant、LLM）均在无状态连接下进行，严禁在网络等待期间持有数据库连接，避免连接池枯竭与死锁

---

## 7. 关键约束 (Key Constraints)

| 约束类型 | 规则 |
|---------|------|
| **安全性** | 日志中禁止打印 API_KEY 或数据库密码 |
| **性能** | LLM 调用与向量检索严禁在持有 DB 连接期间执行 |
| **幂等性** | Worker 重入时通过状态机判断任务是否已完成 |
| **可观测性** | 全管线打点 (Pipeline Stats)，记录每阶段的漏斗数据 |
| **异常隔离** | 底层第三方异常必须在 `infrastructure` 层被捕获并转化为系统标准异常 |
| **数据不可变** | `ReviewContext` 为 `@dataclass(frozen=True)`，全管线只读透传 |

---

## 8. 核心模块文档索引 (Module Documentation Index)

| 模块 | 文档路径 | 职责 |
|------|---------|------|
| 核心共享层 | `app/core/MODULE.md` | 数据契约、不可变上下文、全局配置 |
| 编排层 | `app/orchestration/MODULE.md` | 流水线调度、状态机管理 |
| 文档引擎 | `app/engines/document/MODULE.md` | Word 解析、物理锚点、倒序批注 |
| 检索引擎 | `app/engines/retrieval/MODULE.md` | 混合检索、门控、MMR、精排、去重 |
| 判决引擎 | `app/engines/judgment/MODULE.md` | LLM Prompt 策略、结果解析 |
| 基础设施层 | `app/infrastructure/MODULE.md` | DB、向量库、倒排索引、LLM 客户端 |
