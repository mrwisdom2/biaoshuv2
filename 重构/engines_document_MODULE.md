# 时空解析与批注引擎 (Document Parsing & Annotation Engine)

> 目录路径: `app/engines/document/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是系统的"眼睛"与"画笔"。它负责处理最脏最累的 Word 文档底层 DOM 树（XML）操作。

它包含两个完全独立的子系统：

- **解析器 (Parser)**: 以只读模式扫描文档，提取条款文本，并为每个条款绑定一个全局唯一的"三维物理坐标（Anchor）"
- **批注器 (Annotator)**: 接收判决引擎输出的风险项与物理坐标，通过倒序插入算法与底层 XML 覆写，实现 O(1) 复杂度的极速标黄与批注

### 核心架构原则

彻底抛弃文本级的模糊匹配（如 `SequenceMatcher`），一切定位必须基于物理指针（内存地址或 DOM 索引）。

---

## 2. 核心组件与接口 (Core Components & Interfaces)

### 2.1 文档解析器 (`parser.py`)

**类名**: `DocumentEngine`

**核心方法**:

```python
def extract_clauses(self, file_path: str) -> Tuple[Any, List[Clause]]
```

**职责**:

1. 加载 Word 文档并缓存 `Document` 实例（避免下游批注时二次重复解析耗时）
2. 遍历常规段落（Paragraphs）与表格（Tables），清理隐形零宽度字符
3. 组装 `Clause` 对象，强制注入 `DocumentAnchor`（包含 `para_idx`, `table_idx`, `row_idx`, `col_idx` 等物理索引）

**边界处理**:

- 递归解析嵌套表格（最大深度限制为 `DocumentConfig.MAX_TABLE_DEPTH = 3`）
- 安全跳过无法读取的合并单元格

**分块策略**:

| 参数 | 值 | 说明 |
|------|-----|------|
| `MAX_CHUNK_LENGTH` | 300 | 单块最大字符数（低于 Cross-Encoder 512 token 安全线） |
| `OVERLAP_LENGTH` | 40 | 滑动窗口重叠字符数，防止关键语义被切断 |

---

### 2.2 极速批注器 (`annotator.py`)

**类名**: `AnnotationEngine`

**核心方法**:

```python
def apply_annotations(self, doc_obj: Any, risks: List[Dict], output_path: str)
```

**职责**:

1. 接收上游传入的缓存 `doc_obj` 与携带 Anchor 的 `risks` 列表
2. **防重机制**: 生成防重指纹（段落索引/单元格内存地址 + 意见前20字符），防止同一位置被重复写入相同的批注
3. 执行修改，并保存为最终的 Annotated 文档

---

## 3. 核心算法与机制 (Core Algorithms)

> 本模块包含极其脆弱的底层指针操作，以下三大机制是保证文档不损坏、索引不漂移的生命线。

### 3.1 倒序插入机制 (Reverse Insertion)

**问题**: 在 Word 中正序插入新段落时，会导致其下方所有段落的底层索引（Index）瞬间 +1。如果继续按原坐标插入，将发生严重的"索引漂移 (Index Drift)"并插错位置。

**实现**:

1. 必须在遍历修改前，对所有 `risks` 按物理索引（`para_idx` 或 `table_idx, row_idx, col_idx`）进行**降序排列** (`Reverse=True`)
2. 从文档**尾部开始往前**修改，确保尚未处理的原文档绝对坐标永远有效

### 3.2 O(1) 物理指针定位 (O(1) Pointer Locating)

不再全文遍历搜索文本，而是直接通过底层 `OxmlElement` 操作：

- **段落插入**: `doc.paragraphs[para_idx]._p.addnext(new_p)`，直接在原生 XML 节点后紧跟插入，零误杀零漏报
- **表格插入**: 利用原生 API `cell.add_paragraph()` 追加，自动兼容复杂的合并单元格逻辑

### 3.3 精确标黄与 Run 拆分 (Run Splitting & Highlighting)

**视觉规范**:

| 元素 | 样式 | 说明 |
|------|------|------|
| 原文命中部分 | 黄色背景高亮 (`WD_COLOR_INDEX.YELLOW`) | 标记问题所在 |
| 修改意见 | 底部红字 (`RGBColor(255, 0, 0)`) | 提供整改方向 |

**Run 拆分算法**: Word 段落由多个 Run 组成。当标黄区间横跨或部分覆盖某个 Run 时，必须使用 `lxml` 底层方法将原 Run 拆分为 `before + red_part + after`，仅对 `red_part` 修改 `font.highlight_color` 属性，以保证不破坏文档原有的粗体/斜体/字体样式。

---

## 4. 架构约束与扩展开发指南 (AI Coding Guidelines)

> **致 AI 编程助手的严格指令：**

1. **严禁模糊匹配**: 绝对禁止引入 `difflib.SequenceMatcher` 或任何基于纯文本 `.find()` 查找段落位置的逻辑。一切修改必须基于 `anchor` 字典中提供的整型索引

2. **安全的边界捕获**: 所有的批注写入逻辑（尤其是表格相关的指针操作）必须被包裹在 `try...except (IndexError, AttributeError)` 中。如果遇到越界或坏节点，打印警告并 `continue`，绝对不允许因为单个批注失败导致整个 Worker 进程崩溃退出

3. **不可变传入对象**: `doc_obj` 是一个 Mutable 的状态机。`DocumentEngine` 提取的 `Clause.text` 必须是字符串的值拷贝，绝不能在检索和判决阶段持有 `Run` 或 `Paragraph` 对象的引用

4. **新增批注类型**: 如需新增批注样式（如下划线、删除线），必须在 `annotator.py` 中新增独立方法，不得修改现有的 Run 拆分核心逻辑
