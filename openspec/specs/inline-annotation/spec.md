## Requirements

### Requirement: 段落 Word Comment 批注
当条款被判定为偏离风险时，系统 SHALL 在原文段落的 XML 中插入 Word Comment 三元素（`commentRangeStart`、`commentRangeEnd`、`commentReference`），并在 `word/comments.xml` 中生成对应的 `<w:comment>` 节点，使审查意见显示在 Word/WPS 侧边栏。

每条 Comment SHALL 拥有全局唯一的 `w:id`，用于关联 `document.xml` 中的三元素和 `comments.xml` 中的批注内容。

原文段落的所有 Run SHALL 保持黄色高亮标记不变。

#### Scenario: 单条段落风险批注
- **WHEN** 一条段落条款被判定为偏离风险
- **THEN** 系统在该段落 XML 中插入 `commentRangeStart`（段落开头）、`commentRangeEnd` + `commentReference`（段落末尾），`comments.xml` 中生成对应 `<w:comment>` 包含审查意见文本

#### Scenario: 多条 Comment 命中同一段落
- **WHEN** 多条风险规则命中同一个段落（不同 clause_id 但 para_idx 相同）
- **THEN** 系统为每条风险分配独立的 `comment_id`，同一段落包含多组 Comment 三元素，`comments.xml` 中有多个对应的 `<w:comment>`

### Requirement: 表格单元格 Word Comment 批注
当表格单元格内的条款被判定为偏离风险时，系统 SHALL 在对应 `<w:tc>/<w:p>` 的 XML 中插入 Word Comment 三元素，与段落批注使用相同的 Comment 格式。

定位目标 `<w:p>` 时，系统 SHALL 使用与 python-docx `doc.tables` 对齐的表格索引遍历方式，并 SHALL 感知 `gridSpan` 合并单元格属性进行逻辑列到物理单元格的映射。

#### Scenario: 表格单元格风险批注
- **WHEN** 表格单元格内的条款被判定为偏离风险
- **THEN** 系统通过 `table_idx/row_idx/col_idx/cell_para_idx` 精确定位目标 `<w:p>`，在其内部插入 Comment 三元素

#### Scenario: 被容器元素包裹的表格中的单元格批注
- **WHEN** 目标表格被 `<w:sdt>` 等容器元素包裹，但 python-docx `doc.tables` 仍能访问
- **THEN** 系统 SHALL 正确定位到该表格的单元格并插入 Comment

#### Scenario: 合并单元格中的风险批注
- **WHEN** 目标行的 `col_idx` 指向一个水平合并单元格（`gridSpan > 1`）的逻辑列
- **THEN** 系统 SHALL 通过 gridSpan 映射定位到正确的物理 `<w:tc>`，并在其内部 `<w:p>` 中插入 Comment

### Requirement: 标黄高亮保持不变
原文条款的所有 Run SHALL 继续设置黄色高亮（`WD_COLOR_INDEX.YELLOW`），不受 Comment 改动影响。

#### Scenario: Comment 批注后标黄仍生效
- **WHEN** 系统对 Comment 批注后的段落执行标黄
- **THEN** 原文所有 Run 均显示黄色高亮

### Requirement: 防重指纹机制不变
防重指纹生成机制 SHALL 保持不变：同一物理位置且意见前 20 字符相同的风险只写入一次 Comment。

#### Scenario: 防重指纹去重
- **WHEN** 两条风险指向同一物理位置且意见前 20 字符相同
- **THEN** 系统仅写入一次 Comment，跳过重复项

### Requirement: Word Comment 部件注册
系统 SHALL 在生成的 .docx 中正确注册 Word Comment 所需的全部部件：

- `word/comments.xml` — 存储所有批注内容
- `word/people.xml` — 存储批注人信息（作者名称）
- `[Content_Types].xml` — 注册 `comments.xml` 和 `people.xml` 的 ContentType
- `word/_rels/document.xml.rels` — 添加指向 `comments.xml` 和 `people.xml` 的 Relationship

#### Scenario: Word 打开生成的文档
- **WHEN** 用户用 Microsoft Word 或 WPS 打开生成的 .docx 文件
- **THEN** 文档正常打开无损坏警告，标黄原文可见，侧边栏显示所有审查意见批注
