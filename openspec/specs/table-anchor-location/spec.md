## Requirements

### Requirement: lxml 层表格索引与 python-docx 对齐

`_find_paragraph` 在通过 lxml 定位表格时，SHALL 使用与 python-docx `doc.tables` 一致的遍历方式查找 `<w:tbl>` 元素，确保 `table_idx` 在提取阶段和批注阶段指向同一个表格。

系统 SHALL 排除嵌套在其他 `<w:tbl>` 内部的 `<w:tbl>` 元素（与 python-docx `doc.tables` 行为一致——嵌套表格通过 `cell.tables` 单独访问，不出现在 `doc.tables` 中）。

#### Scenario: 文档包含被 SDT 包裹的表格
- **WHEN** 文档中某个 `<w:tbl>` 被包裹在 `<w:sdt>` 或其他非 `<w:p>`/`<w:tbl>` 元素内
- **THEN** lxml 层遍历 SHALL 将该表格计入 `table_idx`，且索引值与 python-docx `doc.tables` 中该表格的位置一致

#### Scenario: 文档包含多层表格
- **WHEN** 文档 body 下有 40+ 个表格（`table_idx` 达到 39 以上），且部分表格被包裹在容器元素中
- **THEN** 所有表格 SHALL 被正确定位，`_find_paragraph` 返回非 None 结果

#### Scenario: 文档包含嵌套表格
- **WHEN** 表格 A 的某个单元格内嵌表格 B
- **THEN** lxml 层遍历 SHALL 仅将表格 A 计入顶层 `table_idx`，表格 B 不计入（与 python-docx `doc.tables` 行为一致）

### Requirement: 合并单元格 gridSpan 感知定位

当目标行的物理 `<w:tc>` 数量少于 `col_idx` 时，系统 SHALL 通过累加每个 `<w:tc>` 的 `gridSpan` 属性值，将逻辑 `col_idx` 映射到正确的物理 `<w:tc>` 元素。

当 `<w:tc>` 没有 `gridSpan` 属性时，SHALL 视为 `gridSpan=1`。

#### Scenario: 行中存在水平合并单元格
- **WHEN** 目标行有 5 个物理 `<w:tc>`，其中第 2 个单元格 `gridSpan=3`（逻辑上占 3 列），anchor 的 `col_idx=4`
- **THEN** 系统 SHALL 将 `col_idx=4` 映射到第 3 个物理 `<w:tc>`（因为 gridSpan 累加：1, 1+3=4, 4+1=5，col_idx=4 落在第 3 个单元格的逻辑列范围 [4,4]）

#### Scenario: 行中无合并单元格
- **WHEN** 目标行所有 `<w:tc>` 均无 `gridSpan` 属性
- **THEN** 系统 SHALL 按物理顺序直接匹配 `col_idx`，行为与当前实现一致

#### Scenario: col_idx 超出所有 gridSpan 累加范围
- **WHEN** `col_idx` 大于等于行内所有 `gridSpan` 之和
- **THEN** 系统 SHALL 返回 None（定位失败），并记录 WARNING 日志

### Requirement: 预构建表格索引映射

`_inject_comments` 方法 SHALL 在遍历 `comment_data` 前，一次性构建 `{table_idx: lxml_element}` 映射字典。后续每次 `_find_paragraph` 调用 SHALL 通过字典查找目标表格，而非重复遍历 XML 树。

#### Scenario: 大量批注命中同一表格
- **WHEN** 465 条风险中有 100+ 条指向同一个 `table_idx`
- **THEN** 系统 SHALL 仅遍历一次 XML 树构建映射，后续查找时间复杂度为 O(1)

### Requirement: 表格定位单元测试覆盖

系统 SHALL 提供针对 `_find_paragraph` 表格定位路径的单元测试，覆盖以下场景：
- 普通表格（无合并、无嵌套）
- 被 SDT 包裹的表格
- 包含 gridSpan 合并单元格的行
- 多层表格（40+ 个）
- col_idx 越界

#### Scenario: 运行单元测试
- **WHEN** 执行 `pytest tests/test_unit/test_table_anchor_location.py`
- **THEN** 所有测试用例 SHALL 通过，覆盖上述 5 个场景
