# 核心共享层 (Core Shared Layer)

> 目录路径: `app/core/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是整个系统的"心脏"与"血脉"。它**不包含任何具体的业务处理逻辑**（如大模型请求、数据库操作），而是专门负责定义全系统共享的**数据契约 (Data Contracts)**、**不可变上下文 (Immutable Context)** 以及**全局配置 (Global Configurations)**。

### 核心原则

- **零外部依赖**: 本模块为系统的最底层，绝对禁止引入 `app/engines/` 或 `app/infrastructure/` 下的任何代码
- **数据不可变**: 流转的核心上下文对象必须是只读的（Frozen），防止管线各层篡改状态

---

## 2. 核心组件与数据契约 (Core Components & Contracts)

### 2.1 全局策略上下文 (`context.py`)

定义系统的单向数据流载体。API 或 Worker 接收到请求后，必须通过工厂生成此对象，向下游透传。

#### `StrategyType` (Enum)

| 枚举值 | 说明 |
|--------|------|
| `TECH` | V1 技术评审（核增/非核增双轨制） |
| `BIZ` | V2 商务/合同评审（自动化评审引擎） |

#### `ReviewContext` (Frozen Dataclass)

```python
@dataclass(frozen=True)
class ReviewContext:
    # 身份元数据
    tenant_id: str           # 租户ID
    lib_type: str            # 原始库类型

    # 资源配置
    db_table: str            # 目标MySQL表名 (如 standard_rule_v2)
    qdrant_collection: str   # 向量集合名
    bm25_index_key: str      # BM25锁/索引键
    stopwords_path: str      # 停用词表路径

    # 策略配置
    strategy_type: StrategyType  # 对应的判定策略类型
```

#### `ReviewContextFactory`

- **接口**: `def create(lib_type: str, explicit_tenant_id: Optional[str] = None) -> ReviewContext`
- **职责**: 收拢所有租户映射、前缀防碰撞、默认值推导等脏逻辑

**路由映射表** (从现有代码 `tenant_config.py` 迁移):

```python
TYPE_TO_TENANT_MAP = {
    "technical":    "default",   # 技术评审 → 默认租户
    "v2_technical": "default",   # V2技术评审 → 默认租户
    "business":     "v2",        # 商务评审 → V2 租户
    "v2_business":  "v2",        # V2商务评审 → V2 租户
    "contract":     "v2",        # 合同评审 → V2 租户
}
```

---

### 2.2 内部流转数据结构 (`schemas.py`)

定义系统内部各引擎之间交接棒的标准 Pydantic 模型。

#### `DocumentAnchor` (物理坐标锚点)

```python
class DocumentAnchor(BaseModel):
    anchor_type: str    # 'paragraph' | 'table'
    para_idx: int       # 段落索引 (段落模式)
    table_idx: int      # 表格索引 (表格模式)
    row_idx: int        # 行索引
    col_idx: int        # 列索引
    cell_para_idx: int  # 单元格内段落索引
```

**职责**: 用于 O(1) 极速批注定位，取代旧版的模糊匹配。

#### `Clause` (基础处理单元)

```python
class Clause(BaseModel):
    clause_id: str              # 唯一标识
    text: str                   # 文本内容
    anchor: DocumentAnchor      # 绑定的物理坐标对象
```

#### `JudgmentResult` (标准判决结果)

```python
class JudgmentResult(BaseModel):
    is_violation: bool      # 是否偏离/违规
    thought: str            # LLM 的推理过程 (统一 analysis/thought)
    matched_rule_id: str    # 触发偏离的规则ID
```

**职责**: 抹平底层各种 LLM Prompt 格式（如 V1 的 `judgment` 与 V2 的 `is_violation`）的差异。

---

### 2.3 全局静态常量 (`constants.py`)

收拢所有的"魔术数字 (Magic Numbers)"，按业务域分类管理。

#### `RetrievalConfig` (检索相关)

```python
class RetrievalConfig:
    SIMILARITY_GATE_THRESHOLD: float = 0.30   # 向量相似度门控拦截线
    MMR_LAMBDA: float = 0.6                    # 多样性与相关性权重
    CROSS_ENCODER_THRESHOLD: float = 0.65     # 精排及格线
    RRF_K: int = 60                            # RRF 平滑常数
    HYBRID_SEARCH_TOP_K: int = 20             # 混合召回候选池大小
    FINAL_TOP_K: int = 2                       # 单条款最大保留规则数
```

#### `PipelineConfig` (编排相关)

```python
class PipelineConfig:
    CHUNK_SIZE: int = 50              # 流式分块大小
    MAX_ENRICHED_LEN: int = 400       # Cross-Encoder 输入截断长度
```

#### `DocumentConfig` (文档解析相关)

```python
class DocumentConfig:
    MAX_CHUNK_LENGTH: int = 300       # 单块最大字符数
    OVERLAP_LENGTH: int = 40          # 滑动窗口重叠字符数
    MAX_TABLE_DEPTH: int = 3          # 嵌套表格最大递归深度
```

---

### 2.4 环境与基础设施配置 (`config.py` & `logger.py`)

#### `config.py`

基于 `pydantic-settings` 加载 `.env` 文件。管理系统运行模式、数据库连接串、大模型并发数等。

**关键环境变量**:

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `RUN_MODE` | `local` | 运行模式: `integration` / `local` |
| `DB_HOST` | `10.220.100.16` | MySQL 主机 |
| `DB_NAME` | `windey_mis` | 数据库名 |
| `QDRANT_HOST` | `localhost` | Qdrant Server 地址 |
| `QDRANT_PORT` | `6333` | Qdrant Server 端口 |
| `QDRANT_EMBEDDING_MODEL` | `BAAI/bge-large-zh-v1.5` | 向量化模型 |
| `QDRANT_EMBEDDING_DIM` | `1024` | 向量维度 |
| `LLM_MODEL` | `qwen-plus` | 判决用大模型 |
| `LLM_CONCURRENCY_LIMIT` | `20` | LLM 并发线程数 |
| `KAFKA_ENABLE` | `true` | 是否启用 Kafka 事件通知 |

#### `logger.py`

统一定义全系统的日志格式、输出流控制与日志轮转策略。

---

## 3. 架构约束 (Architectural Constraints)

> **致 AI 编程助手的严格指令：**

1. **强类型注解**: 在修改或新增本目录下的类时，务必使用强类型注解 (Type Hints)
2. **不可变上下文**: `ReviewContext` 必须保持 `@dataclass(frozen=True)` 状态
3. **禁止硬编码**: 如果业务需要新增一种阈值参数，严禁硬编码在具体的 engine 逻辑中，必须统一提取到 `constants.py` 中
4. **模型注册**: 新增的共享数据模型（如涉及到外部 API 响应或内部新引擎的输出），必须在 `schemas.py` 中定义明确的 Pydantic 模型
5. **零业务逻辑**: 本层禁止出现任何 `if tenant_id == 'v2'` 这类业务分支判断，所有路由逻辑收拢在 `ReviewContextFactory` 中
