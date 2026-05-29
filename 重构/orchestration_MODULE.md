# 编排层 (Orchestration Layer)

> 目录路径: `app/orchestration/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是整个智能化标书评审系统的"总导演"与"控制中枢"。它的核心职责是将底层各个相互独立的"黑盒引擎"（解析、检索、判决、批注）串联起来，形成一条完整、顺畅的流水线。

### 核心原则

- **纯粹调度 (Zero Business Logic)**: 编排层绝对不知道什么是"商务标"、什么是"技术标"、什么是"核增"。它只负责按顺序调用引擎，并在引擎之间搬运数据
- **状态机管理 (State Management)**: 负责捕获全局异常，记录执行耗时（Pipeline Stats），并通知外部基础设施更新任务的生命周期状态（`retrieving → generating → completed/failed`）

---

## 2. 核心组件与接口 (Core Components & Interfaces)

### 2.1 核心流水线 (`pipeline.py`)

**类名**: `ReviewPipeline`

**核心方法**:

```python
def execute(
    self,
    task_id: str,
    document_id: str,
    file_path: str,
    context: ReviewContext
) -> Dict
```

**职责**: 负责单个评审任务的端到端执行。

### 2.2 依赖注入 (Dependency Injection)

`ReviewPipeline` 不应该在内部硬编码实例化具体的业务模型（如 BGE 或通义千问），这些重量级依赖应在 Pipeline 初始化时从 Worker 顶层注入，或者依赖内部无状态的 Engine 实例。

```python
class ReviewPipeline:
    def __init__(
        self,
        doc_engine,          # engines/document
        retrieval_engine,    # engines/retrieval
        judgment_engine,     # engines/judgment
        annotator_engine     # engines/document (annotator)
    ):
        self.doc_engine = doc_engine
        self.retrieval_engine = retrieval_engine
        self.judgment_engine = judgment_engine
        self.annotator_engine = annotator_engine
```

---

## 3. 标准数据流与编排动作 (Standard Workflow)

当 `execute` 方法被调用时，必须严格遵循以下六步标准动作：

### Step 1: 解析提取 (Document Parsing)

- 调用 `DocumentEngine.extract_clauses(file_path)`
- **产出**: `List[Clause]`（携带 O(1) 物理锚点）

### Step 2: 状态推进 (Progress Update)

- 发送事件或调用 DAO：任务进入 `retrieving` 阶段

### Step 3: 引擎双循环 (Retrieval & Judgment Loop)

遍历每一个 Clause：

```text
for clause in clauses:
    candidates = RetrievalEngine.search(clause, context)    # 检索
    if not candidates:                                       # 跳过空候选
        continue
    result = JudgmentEngine.evaluate(clause, candidates, context)  # 判决
    if result.is_violation:
        risks.append(RiskItem(clause, result, annotation))   # 收集风险项
```

### Step 4: 状态推进 (Progress Update)

- 发送事件或调用 DAO：任务进入 `generating`（生成批注）阶段

### Step 5: 时空覆写 (Annotation Generation)

- 调用 `AnnotationEngine.apply_annotations(risks, output_path)`
- **产出**: 携带黄底红字批注的目标 Word 文档

### Step 6: 聚合统计 (Stats Aggregation & Return)

- 汇总拦截率、命中规则条次、LLM 偏离项等漏斗数据（Pipeline Stats）
- 封装为 JSON 结构返回给外部 Worker 进行持久化

**Pipeline Stats 数据结构**:

```python
{
    "total_clauses": int,       # 总条款数
    "recall_hit": int,          # 召回命中条款数
    "recall_rules": int,        # 召回规则总条次
    "gated_skip": int,          # 门控拦截条款数
    "rerank_pass": int,         # 精排通过条款数
    "rerank_rules": int,        # 精排通过规则条次
    "dedup_removed": int,       # 去重移除规则条次
    "llm_judged": int,          # LLM 判决条款数
    "llm_deviate": int,         # LLM 判定偏离条款数
}
```

---

## 4. 流式分块优化 (Streaming Chunk Optimization)

为防止大文档导致内存溢出，管线采用流式分块策略：

- **分块大小**: `PipelineConfig.CHUNK_SIZE = 50`（每 50 个条款为一个物理切断点）
- **内存释放**: 每个 chunk 处理完毕后，强制 `gc.collect()` 释放中间对象
- **输入截断**: Cross-Encoder 输入文本截断为 `PipelineConfig.MAX_ENRICHED_LEN = 400` 字符

---

## 5. 架构约束与扩展开发指南 (AI Coding Guidelines)

> **致 AI 编程助手的严格指令：**

1. **严禁业务穿透**: 在 `pipeline.py` 中，不允许出现任何读取 `context.strategy_type` 或检查特定字段的业务逻辑（如 `if rule_type == ...`）。所有条件判断只能基于执行状态（如"候选集是否为空"、"大模型是否抛出超时异常"）

2. **防御性编程**: `execute` 方法必须包裹在顶层的 `try...except` 块中。任何导致流水线中断的严重异常，必须能被捕获并转化为 `failed` 状态，将错误堆栈写入任务日志，防止 Worker 进程崩溃或产生僵尸任务

3. **统计打点透明**: 在循环内部需要进行数据统计（如记录多少个 Clause 被门控拦截）时，使用独立的计数器对象，不要让打点逻辑淹没核心调度流程

4. **引擎无感知**: Pipeline 不关心具体使用的是什么检索算法或判决策略。所有策略选择逻辑已在 `ReviewContext` 中封装完毕，Pipeline 只负责"调用引擎 → 拿到结果 → 传给下一个引擎"
