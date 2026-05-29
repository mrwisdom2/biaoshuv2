# 引擎层模式与约定

## 设计原则

引擎层是本系统的核心业务逻辑载体，负责文档解析、检索、判决、批注四大核心能力。

### 核心约束

1. **无状态**：引擎不持有请求级状态，支持并发调用
2. **依赖注入**：引擎通过构造函数接收 infrastructure 组件，不自行创建
3. **不直接 IO**：引擎不直接操作 DB/Qdrant/LLM，通过注入的 client 调用
4. **异常转换**：捕获 infrastructure 异常，转化为 `EngineError`

### 引擎清单

| 引擎 | 文件 | 职责 |
|------|------|------|
| DocumentEngine | `engines/document/parser.py` | Word 解析 + Anchor 生成 |
| AnnotationEngine | `engines/document/annotator.py` | 倒序插入 + 标黄 + 红字 |
| RetrievalEngine | `engines/retrieval/engine.py` | 管道编排 + 短路保护 |
| JudgmentEngine | `engines/judgment/engine.py` | 策略路由 + LLM 调用 |

---

## DocumentEngine — 文档解析引擎

### 职责

将 Word 文档解析为结构化的 Clause 列表，每个 Clause 绑定物理坐标（DocumentAnchor）。

### 核心方法

```python
def extract_clauses(file_path: str) -> tuple[Document, List[Clause]]:
    """
    解析 Word 文档，提取条款列表

    Returns:
        (doc_obj, clauses)
        doc_obj: python-docx Document 对象（供 AnnotationEngine 使用）
        clauses: 条款列表，每个 Clause 绑定 DocumentAnchor
    """
```

### 解析规则

1. **段落遍历**：
   - 跳过空段落（len < 5 字符）
   - 零宽字符清理（`​`, `﻿` 等）
   - 滑动窗口分块：MAX_CHUNK_LENGTH=300, OVERLAP=40
   - 每个段落生成一个 Clause，anchor_type='paragraph'

2. **表格遍历**：
   - 支持嵌套表格递归（深度 ≤ 3）
   - 每个单元格生成一个 Clause，anchor_type='table'
   - anchor 包含 table_idx, row_idx, col_idx, cell_para_idx

3. **Anchor 生成**：
   ```python
   DocumentAnchor(
       anchor_type='paragraph' | 'table',
       para_idx=5,              # 段落索引（paragraph 类型）
       table_idx=0,             # 表格索引（table 类型）
       row_idx=2,               # 行索引
       col_idx=1,               # 列索引
       cell_para_idx=0          # 单元格内段落索引
   )
   ```

### 约定

- **不修改原文档**：解析过程只读，不修改 doc_obj
- **不过滤内容**：所有段落/单元格都生成 Clause，过滤由下游检索引擎决定
- **返回 doc_obj**：供 AnnotationEngine 直接复用，避免二次加载

---

## AnnotationEngine — 批注引擎

### 职责

在 Word 原文档中写入批注（标黄 + 红字意见），使用倒序插入防止索引漂移。

### 核心方法

```python
def apply_annotations(
    doc_obj: Document,
    risks: List[RiskItem],
    output_path: str
) -> None:
    """
    在文档中写入批注

    Args:
        doc_obj: python-docx Document 对象（来自 DocumentEngine）
        risks: 风险项列表
        output_path: 输出文件路径
    """
```

### 批注规则

1. **防重指纹**：
   - 指纹格式：`(para_idx/cell_addr + opinion[:20])`
   - 同一位置相同意见不重复写入

2. **倒序插入**：
   - 按 `para_idx` 降序排序
   - 从后往前插入，防止索引漂移
   - 使用 O(1) 物理指针：`paragraph._p.addnext(new_p._p)`

3. **段落批注**：
   - 标黄：Run 拆分 + `highlight_color = WD_COLOR_INDEX.YELLOW`
   - 红字：`RGBColor(255, 0, 0)`，前缀 `【审查意见】`

4. **表格批注**：
   - 定位单元格：`doc.tables[i].rows[j].cells[k]`
   - 标黄单元格内 Run
   - 追加批注段落：`cell.add_paragraph(opinion)`

### 约定

- **不创建新 Document**：复用 DocumentEngine 返回的 doc_obj
- **不修改 Clause**：只读取 anchor 和 opinion，不修改原始数据
- **不处理空 risks**：risks 为空时直接 save，不写入任何批注

---

## RetrievalEngine — 检索引擎

### 职责

混合检索（Vector + BM25）+ 多级过滤（相似度门控 → MMR → CrossEncoder → 意见去重）。

### 核心方法

```python
def search(
    clause: Clause,
    context: ReviewContext
) -> List[Dict[str, Any]]:
    """
    检索匹配规则

    Args:
        clause: 待审条款
        context: 全局上下文（qdrant_collection, bm25_index_key 等）

    Returns:
        候选规则列表（1~2 条）
    """
```

### 管道编排

```
HybridRetriever → SimilarityGate → MMR → CrossEncoder → OpinionDedup
```

1. **HybridRetriever**：
   - 并发调用 Qdrant + BM25
   - RRFFuser 倒数秩融合（k=60）
   - 输出 Top-20

2. **SimilarityGateFilter**：
   - top-1 vector_score ≥ 0.30
   - 否则短路退出（返回空集）

3. **MMRFilter**：
   - λ=0.6（相关性 vs 多样性）
   - Top-20 → Top-6

4. **CrossEncoderFilter**：
   - bge-reranker-base
   - 阈值 ≥ 0.65
   - Top-2

5. **OpinionDeduplicator**：
   - standard_opinion Set 去重
   - 保留首个

### 短路保护

- 任一过滤器输出空集 → 立即返回，不调用下游
- 避免无效 LLM 调用（节省成本）

### 约定

- **不直接调用 Qdrant/BM25**：通过注入的 HybridRetriever 调用
- **不修改 candidates**：过滤器只读输入，输出新列表
- **空集短路**：候选集为空立即退出，不继续过滤

---

## JudgmentEngine — 判决引擎

### 职责

策略路由 + LLM 调用 + 响应解析。

### 核心方法

```python
def evaluate(
    clause_text: str,
    candidates: List[Dict[str, Any]],
    context: ReviewContext
) -> JudgmentResult:
    """
    判决条款是否违规

    Args:
        clause_text: 条款文本
        candidates: 候选规则列表（来自 RetrievalEngine）
        context: 全局上下文（strategy_type）

    Returns:
        JudgmentResult { is_violation, thought, matched_rule_id, matched_opinion }
    """
```

### 策略路由

```python
STRATEGY_MAP = {
    StrategyType.TECH: TechPromptStrategy,
    StrategyType.BIZ: BizPromptStrategy,
}

strategy_cls = STRATEGY_MAP[context.strategy_type]
strategy = strategy_cls()
```

### TechPromptStrategy（V1 技术评审）

**双轨制**：核增审计 + 错误匹配

1. **分类**：`_classify_rules()` → audit_rules / error_rules
   - 检查 `standard_opinion` 是否包含"核增"/"注意"
   - V1 数据中 `rectification_guidance` 恒为空，不参与分类

2. **过滤**：`_filter_by_keywords()` → 关键词前置过滤
   - 匹配 `keywords` + `synonyms`
   - 无关键词的规则保留

3. **Prompt 构建**：
   - audit_rules → `_build_audit_prompt()`（核增提醒）
   - error_rules → `_build_error_prompt()`（错误匹配）
   - XML 格式：`<candidate_patterns>` + `<pattern>`

4. **LLM 调用**：`LLMClient.call(system_prompt, user_prompt)`

5. **解析**：`parse_response()` → `JudgmentResult`
   - `judgment="偏离"` / `"需批注"` → `is_violation=True`
   - `matched_rule_id` + `suggested_annotation` → 提取

### BizPromptStrategy（V2 商务评审）

**单轨制**：自动化评审

1. **过滤**：`_filter_by_keywords()` → 关键词+同义词过滤

2. **Prompt 构建**：
   - `_format_rules()` → 规则列表式
   - 标签：`历史错误` / `错误原因分析` / `期望条款`
   - V2 `standard_opinion` 实际是"错误原因分析"

3. **LLM 调用**：`LLMClient.call(system_prompt, user_prompt)`

4. **解析**：`parse_response()` → `JudgmentResult`
   - `is_violation` bool → 直接映射
   - `analysis` → `thought`
   - 丢弃 `violation_summary`，意见来自 `standard_opinion`

### 约定

- **不直接调用 LLM**：通过注入的 LLMClient 调用
- **不修改 candidates**：策略只读输入
- **容错解析**：JSON 解析失败时返回 `is_violation=False` + `thought="JSON解析失败"`
- **空候选处理**：candidates 为空时返回 `is_violation=False`

---

## 引擎协作模式

### Pipeline 编排

```python
class ReviewPipeline:
    def __init__(
        self,
        doc_engine: DocumentEngine,
        retrieval_engine: RetrievalEngine,
        judgment_engine: JudgmentEngine,
        annotator_engine: AnnotationEngine,
    ):
        self._doc_engine = doc_engine
        self._retrieval_engine = retrieval_engine
        self._judgment_engine = judgment_engine
        self._annotator_engine = annotator_engine
```

### 数据流

```
DocumentEngine.extract_clauses()
    ↓
List[Clause]
    ↓
FOR each clause:
    RetrievalEngine.search(clause, context)
        ↓
    List[候选规则]
        ↓
    JudgmentEngine.evaluate(clause_text, candidates, context)
        ↓
    JudgmentResult
        ↓
    IF is_violation:
        RiskItem { clause, judgment, annotation_text }
    ↓
List[RiskItem]
    ↓
AnnotationEngine.apply_annotations(doc_obj, risks, output_path)
```

### 错误处理

- **DocumentEngine 失败**：抛出 `DocumentParseError`，Pipeline 顶层捕获
- **RetrievalEngine 失败**：跳过该条款，继续处理下一个
- **JudgmentEngine 失败**：跳过该条款，继续处理下一个
- **AnnotationEngine 失败**：抛出 `AnnotationError`，Pipeline 顶层捕获

---

## 引擎测试策略

### 单元测试

- **DocumentEngine**：测试段落/表格解析、Anchor 生成、滑动窗口分块
- **AnnotationEngine**：测试倒序插入、防重指纹、标黄+红字
- **RetrievalEngine**：测试管道编排、短路保护
- **JudgmentEngine**：测试策略路由、Prompt 构建、响应解析

### Mock 策略

- **Mock infrastructure**：QdrantVectorStore、BM25Manager、LLMClient
- **Mock doc_obj**：使用 python-docx 创建测试文档
- **Mock candidates**：构造固定候选规则列表

### E2E 测试

- 创建测试 Word 文档
- Mock Qdrant/LLM/MySQL
- 执行完整 Pipeline
- 验证输出文件存在性 + 批注正确性
