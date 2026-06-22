## Requirements

### Requirement: RiskItem schema 新增 skip_dedup 字段
`RiskItem` Pydantic 模型 SHALL 新增 `skip_dedup: bool = False` 字段。该字段 SHALL 标记合并操作产生的 RiskItem，使其在后续指纹去重步骤中被跳过。默认值为 `False`，不影响现有行为。

#### Scenario: 默认 RiskItem 不跳过指纹去重
- **WHEN** 创建 `RiskItem` 时未指定 `skip_dedup`
- **THEN** `skip_dedup` SHALL 为 `False`，该 RiskItem 正常参与指纹去重流程

#### Scenario: 合并产生的 RiskItem 跳过指纹去重
- **WHEN** 合并预处理器将两个 RiskItem 合并后，设置 `skip_dedup=True`
- **THEN** 后续指纹去重步骤 SHALL 直接保留该 RiskItem，不计算指纹、不参与重复检测

### Requirement: 相邻 chunk 合并预处理器
系统 SHALL 在 `AnnotationEngine.apply_annotations()` 内部、在现有指纹去重步骤之前，执行相邻 chunk 合并预处理。预处理器 SHALL 遍历所有 `RiskItem`，识别满足合并条件的配对。合并 SHALL 仅合并原文文本（`clause.text`），保留各自的 `JudgmentResult`。合并 SHALL 在全局 `all_risks` 列表上执行，而非 per-clause 维度。

#### Scenario: 同段落相邻 chunk 命中不同规则——合并文本，保留两条批注
- **WHEN** 两个 `RiskItem` 的 Clause 满足：(1) `anchor.para_idx` 相同（同属一个段落），(2) 在全局 clauses 列表中索引差为 1 或文本重叠率 > 0，(3) 归一化后的 `judgment.matched_opinion` 不同
- **THEN** 系统 SHALL 将两个 RiskItem 的 `clause.text` 均替换为合并后的文本（去除滑动窗口重叠），保留各自的 `JudgmentResult` 不变，两个 RiskItem 均标记 `skip_dedup=True`

#### Scenario: 同段落相邻 chunk 命中同一规则——合并文本，保留一条
- **WHEN** 两个 `RiskItem` 的 Clause 满足相邻合并条件，且归一化后的 `judgment.matched_opinion` 相同
- **THEN** 系统 SHALL 将第一个 RiskItem 的 `clause.text` 替换为合并后的文本，丢弃第二个 RiskItem（保留一个即可），标记 `skip_dedup=True`

#### Scenario: 同表格单元格相邻 chunk 触发合并
- **WHEN** 两个 `RiskItem` 的 Clause 满足：`anchor.table_idx`、`anchor.row_idx`、`anchor.col_idx` 三者均相同，且文本重叠率 > 0
- **THEN** 系统 SHALL 按照与段落合并相同的策略执行合并（文本合并 + 判决信息保留规则）

#### Scenario: 不同段落的 chunk 不触发合并
- **WHEN** 两个 `RiskItem` 的 Clause 的 `anchor.para_idx` 不同，且不属于同一个表格单元格
- **THEN** 系统 SHALL 不执行合并，两个 `RiskItem` 保持独立

#### Scenario: 同段落但不相邻的 chunk 不触发合并
- **WHEN** 两个 `RiskItem` 的 Clause 的 `anchor.para_idx` 相同，但在 clauses 列表中索引差 > 1 且文本重叠率为 0
- **THEN** 系统 SHALL 不执行合并，两个 `RiskItem` 保持独立

### Requirement: 文本合并去重叠算法
系统 SHALL 使用 `difflib.SequenceMatcher` 对两个相邻 chunk 的文本进行重叠检测。合并算法 SHALL 找到两段文本的最长公共子串（overlap region），将第一段文本的完整内容与第二段文本中不重叠的部分拼接。如果两段文本无公共子串（重叠率为 0），SHALL 直接拼接（第一段 + 第二段）。

#### Scenario: 滑动窗口重叠文本正确去重
- **WHEN** chunk_a.text 为 "风电机组基础设计要求混凝土强度等级不低于C40，且必须通过抗冻融循环试验验证" (后40字符为重叠区)，chunk_b.text 为 "且必须通过抗冻融循环试验验证，同时钢筋保护层厚度应满足设计要求"
- **THEN** 合并后文本 SHALL 为 "风电机组基础设计要求混凝土强度等级不低于C40，且必须通过抗冻融循环试验验证，同时钢筋保护层厚度应满足设计要求"，无重复片段

#### Scenario: 无重叠文本直接拼接
- **WHEN** 两个相邻 chunk 文本无公共子串
- **THEN** 合并后文本 SHALL 为 `chunk_a.text + chunk_b.text`

### Requirement: 合并链式传播
系统 SHALL 支持链式合并：当 chunk A 与 chunk B 合并后，合并结果仍可与相邻的 chunk C 继续合并文本。合并 SHALL 按 clauses 列表中的顺序依次扫描。链式合并中每个原始 chunk 的 `JudgmentResult` SHALL 独立保留。

#### Scenario: 三个连续 chunk 命中同一规则链式合并
- **WHEN** 同一 `para_idx` 下有三个相邻 chunk (index=5,6,7)，三者归一化后的 `matched_opinion` 相同
- **THEN** 系统 SHALL 将三者文本合并为一个，保留一个 RiskItem（相同意见去重），文本覆盖三个 chunk 的完整区间，`skip_dedup=True`

#### Scenario: 三个连续 chunk 命中不同规则链式合并
- **WHEN** 同一 `para_idx` 下有三个相邻 chunk (index=5,6,7)，chunk_5 和 chunk_6 命中 Rule-A（相同 opinion），chunk_7 命中 Rule-B（不同 opinion）
- **THEN** 系统 SHALL 将三者文本合并，chunk_5+chunk_6 合并为一个 RiskItem（保留 Rule-A 的 JudgmentResult），chunk_7 保留为独立 RiskItem（保留 Rule-B 的 JudgmentResult），两者均 `skip_dedup=True`，共享合并后的文本

### Requirement: CrossEncoder 精排 Top-K 提升
系统 SHALL 将 `RetrievalConfig.FINAL_TOP_K` 默认值从 2 修改为 3。CrossEncoder 精排后保留的候选规则数量 SHALL 从最多 2 条提升到最多 3 条。

#### Scenario: CrossEncoder 返回 3 条候选规则
- **WHEN** CrossEncoder 精排后有 5 条候选规则通过阈值（cross_score >= 0.65）
- **THEN** 系统 SHALL 按 cross_score 降序取前 3 条作为最终候选传入 LLM 判决

#### Scenario: 通过阈值的候选不足 3 条
- **WHEN** CrossEncoder 精排后仅 2 条候选规则通过阈值
- **THEN** 系统 SHALL 保留全部 2 条，不强制补齐到 3 条

### Requirement: 关键词过滤层移除
系统 SHALL 移除 `TechPromptStrategy.build_prompt()` 和 `BizPromptStrategy.build_prompt()` 中对 `_filter_by_keywords()` 方法的调用。`build_prompt()` SHALL 直接将 CrossEncoder 精排后的候选规则传入 `_classify_rules()` / `_format_rules()`，不再经过关键词预过滤。`_filter_by_keywords()` 方法 SHALL 保留在类中但不再被调用，并添加 `@deprecated` 注释标记。

#### Scenario: 无关键词的规则不再被过滤
- **WHEN** 一条候选规则的 `keywords` 和 `synonyms` 字段均为空字符串，但 CrossEncoder 评分为 0.78 (高于阈值 0.65)
- **THEN** 该规则 SHALL 被传入 `build_prompt()` 并参与 LLM 判决，不再被关键词过滤跳过

#### Scenario: 关键词不匹配但语义相关的规则不再被误杀
- **WHEN** 一条候选规则的 `keywords` 为 "投标保证金"，但原文使用 "履约保证金" 表述，CrossEncoder 评分为 0.72
- **THEN** 该规则 SHALL 被传入 LLM 判决，不再因子串不匹配被过滤

### Requirement: JudgmentEngine 空 prompt 诊断更新
`JudgmentEngine.evaluate()` SHALL 将 `user_prompt` 为空时的诊断日志从 "关键词过滤后无匹配规则" 更新为 "策略构建 prompt 为空（候选规则未满足策略条件）"。`is_violation=False` 和 `thought` 的返回值 SHALL 保持不变。

#### Scenario: 策略返回空 prompt 时的诊断输出
- **WHEN** `build_prompt()` 返回空 `user_prompt`（例如所有候选规则被 `_classify_rules` 分类后两个子集均为空）
- **THEN** `JudgmentEngine.evaluate()` SHALL 记录诊断日志 "策略构建 prompt 为空"，返回 `is_violation=False`

### Requirement: 去重统计字段拆分
`PipelineStats` SHALL 移除 `dedup_removed` 字段，替换为 `dedup_merged: int = 0` 和 `dedup_discarded: int = 0` 两个字段。`dedup_merged` SHALL 记录相邻 chunk 合并的次数，`dedup_discarded` SHALL 记录非相邻的指纹去重丢弃次数。JSON 输出 SHALL 同时保留一个 deprecated 的 `dedup_removed` 字段（值为 `dedup_merged + dedup_discarded`），以保证向后兼容。

#### Scenario: 统计字段正确记录合并和丢弃
- **WHEN** 管线处理过程中发生 3 次相邻 chunk 合并和 2 次指纹去重丢弃
- **THEN** `PipelineStats` SHALL 包含 `dedup_merged=3`、`dedup_discarded=2`，JSON 输出 SHALL 额外包含 `dedup_removed=5`（deprecated）
