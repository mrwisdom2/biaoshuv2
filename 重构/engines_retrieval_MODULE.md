# 检索与排序引擎 (Retrieval & Ranking Engine)

> 目录路径: `app/engines/retrieval/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是系统的"规则召回与精炼车间"。它的唯一使命是：接收文档解析层传来的一个独立条款（Clause），在数千条标准规则中，通过层层漏斗，提取出与之最相关、最核心的 1~2 条候选规则。

### 核心架构模式：管道与过滤器 (Pipes and Filters)

本模块放弃了面条式的硬编码控制流，所有的过滤、截断、排序逻辑都被拆解为独立的 Filter 组件。引擎通过编排这些过滤器形成流水线，支持灵活的插拔与动态降级。

---

## 2. 核心接口与数据流 (Core Interfaces & Data Flow)

### 2.1 引擎主入口 (`engine.py`)

**类名**: `RetrievalEngine`

**核心方法**:

```python
def search(self, clause: Clause, context: ReviewContext) -> List[Dict]
```

**职责**:

- 初始化流水线，依次驱动各个过滤器
- 具备**短路保护 (Short-circuit)** 机制——如果候选集在某个过滤器中被清空，流水线将立即终止，跳过后续昂贵的计算环节

### 2.2 数据契约约束

- **输入**: `Clause`（包含待检索文本和物理锚点）+ `ReviewContext`（全局不可变的策略与资源上下文）
- **输出**: 极度精炼后的候选规则字典列表 `List[Dict]`
- **依赖**: 绝对禁止内部定义魔法阈值（如 0.30, 0.65），所有参数必须从 `app/core/constants.py` 的 `RetrievalConfig` 中读取

---

## 3. 流水线阶段详解 (Pipeline Stages)

本引擎的标准执行链路包含 1 个数据源头与 4 个过滤器：

```text
[Source] 双路混合召回
    ↓  Top-20
[Filter 1] 向量相似度门控
    ↓  (被拦截 → 空集 → 短路退出)
[Filter 2] MMR 多样性优化
    ↓  Top-6
[Filter 3] 交叉编码器精排
    ↓  Top-2 (阈值 ≥ 0.65)
[Filter 4] 业务意见去重
    ↓  最终候选集 (1~2 条)
```

### [Source] 基础混合召回 (`retriever.py`)

**组件**: `HybridRetriever`

**动作**: 根据 `context.bm25_index_key` 和 `context.qdrant_collection`，并发调用基础设施层的向量库与倒排索引。

**融合机制**: 内部集成 `RRFFuser`，利用倒数秩融合算法合并双路结果：

\[
\text{RRF\_score}(d) = \sum_{r \in R} \frac{1}{k + \text{rank}_r(d)}
\]

其中 $k = 60$（`RetrievalConfig.RRF_K`），输出初步的候选池（Top-20）。

---

### [Filter 1] 向量相似度门控 (`filters.py → SimilarityGateFilter`)

**目的**: 性能保护，拦截毫无语义关联的条款（如纯标点、无意义数字）。

**逻辑**:

- 检查 RRF 列表 Top 1 的 `vector_score`
- 若小于 `RetrievalConfig.SIMILARITY_GATE_THRESHOLD` (0.30)，直接返回空集，触发整条管线的短路

---

### [Filter 2] MMR 多样性优化 (`filters.py → MMRFilter`)

**目的**: 打破同义词霸屏，提升候选池的知识广度。

**逻辑**:

- 读取 `RetrievalConfig.MMR_LAMBDA` (0.6)
- 在不重新 Embedding 的前提下，计算候选规则间的余弦距离
- 将 Top-20 压缩并多样化为 Top-6

**MMR 公式**:

\[
\text{MMR}(d) = \lambda \cdot \text{sim}(d, q) - (1-\lambda) \cdot \max_{d' \in S} \text{sim}(d, d')
\]

---

### [Filter 3] 交叉编码器精排 (`filters.py → CrossEncoderFilter`)

**目的**: 最昂贵但最精准的深度语义判定。

**逻辑**:

1. 拼接 Pair 对: `(clause_text, rule_content + [keywords, synonyms])`
2. 输入截断: 规则侧文本截断为 `PipelineConfig.MAX_ENRICHED_LEN = 400` 字符
3. 调用底层大模型获取 `cross_score`（Sigmoid 概率）
4. 阈值截断：丢弃得分 < `RetrievalConfig.CROSS_ENCODER_THRESHOLD` (0.65) 的规则
5. 数量截断：仅保留 Top `RetrievalConfig.FINAL_TOP_K` (2)

---

### [Filter 4] 业务意见去重 (`filters.py → OpinionDeduplicator`)

**目的**: 降低 LLM 的 Token 消耗，防止选择困难症。

**逻辑**:

- 按序遍历通过精排的规则
- 基于 `standard_opinion`（标准审查意见）字段的纯文本进行 Set 去重
- 保留得分最高且意见独立的最终规则集

---

## 4. 架构约束与扩展开发指南 (AI Coding Guidelines)

> **致 AI 编程助手的严格指令：**

1. **新增过滤器**: 如果业务需要新增排序或清洗逻辑，禁止修改 `engine.py` 的核心循环。必须在 `filters.py` 中继承 `BaseFilter` 抽象类，实现 `process(self, candidates, clause_text, context)` 方法，然后将新 Filter 注册到引擎的流水线数组中

2. **上下文隔离**: 过滤器所需的所有租户环境信息（如需要针对 v2 租户做特殊词汇过滤），必须仅通过方法入参的 `context: ReviewContext` 获取。严禁在模块内使用 `if tenant_id == 'v2'` 这种破坏封装的写法

3. **防抖与容错**: 每个过滤器在处理前，必须检查 `if not candidates:` 并安全退出

4. **参数集中管理**: 所有阈值、Top-K 等超参数必须从 `core/constants.py` 的 `RetrievalConfig` 中读取，禁止在过滤器内部硬编码任何魔术数字

5. **过滤器基类接口**:

```python
from abc import ABC, abstractmethod

class BaseFilter(ABC):
    @abstractmethod
    def process(
        self,
        candidates: List[Dict],
        clause_text: str,
        context: ReviewContext
    ) -> List[Dict]:
        """处理候选集，返回过滤/重排后的结果"""
        pass
```
