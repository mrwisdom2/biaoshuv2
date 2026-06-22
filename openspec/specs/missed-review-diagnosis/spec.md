## ADDED Requirements

### Requirement: 诊断数据模型定义
系统 SHALL 提供 `DiagnosisStage` 枚举和 `DiagnosisTrace` Pydantic 模型，用于结构化记录每个条款在诊断管线中的逐阶段流转状态。`DiagnosisStage` 枚举 SHALL 包含以下阶段：`PARSED`、`RETRIEVED`、`GATE_PASSED`、`MMR_PASSED`、`CROSS_PASSED`、`DEDUP_PASSED`、`LLM_JUDGED`、`ANNOTATED`。`DiagnosisTrace` 模型 SHALL 包含：`clause_id`、`clause_text`、`stage_results`（每阶段的通过/拦截状态和关键分数）、`miss_reason`（最终归因原因）、`miss_detail`（归因详情描述）。诊断报告的 `summary` SHALL 新增 `merged_risks` 字段，记录相邻 chunk 合并的次数。

#### Scenario: 创建完整的诊断追踪记录
- **WHEN** 一个条款在诊断管线中被处理到 CrossEncoder 阶段被拦截（cross_score=0.15 < threshold=0.30）
- **THEN** 系统 SHALL 生成 `DiagnosisTrace`，其中 `stage_results` 包含 `PARSED(passed)`、`RETRIEVED(passed, count=5)`、`GATE_PASSED(passed, top1_score=0.72)`、`MMR_PASSED(passed, count=3)`、`CROSS_PASSED(blocked, cross_score=0.15, threshold=0.30)`，`miss_reason` 为 `CROSS_BLOCKED`，`miss_detail` 包含具体的 cross_score 和阈值信息

#### Scenario: 条款在检索阶段即无召回
- **WHEN** 一个条款在混合检索阶段返回 0 条候选规则
- **THEN** 系统 SHALL 生成 `DiagnosisTrace`，其中 `stage_results` 仅包含 `PARSED(passed)` 和 `RETRIEVED(blocked, count=0)`，`miss_reason` 为 `NO_RECALL`

### Requirement: 归因原因分类枚举
系统 SHALL 提供 `MissReason` 枚举，包含以下归因分类：`NOT_PARSED`（条款未被解析提取）、`NO_RECALL`（检索未召回候选规则）、`GATE_BLOCKED`（相似度门控拦截）、`MMR_REMOVED`（MMR 多样性过滤淘汰）、`CROSS_BLOCKED`（CrossEncoder 精排拦截）、`DEDUP_REMOVED`（观点去重合并）、`LLM_NO_VIOLATION`（LLM 判定不违规）、`LLM_ERROR`（LLM 调用失败）、`ANNOTATION_FAILED`（标注写入失败）。每个归因 SHALL 附带结构化的详情信息。

#### Scenario: LLM 判定不违规的归因
- **WHEN** 一个条款通过了所有检索过滤阶段，LLM 返回 `is_violation=false`
- **THEN** 系统 SHALL 设置 `miss_reason` 为 `LLM_NO_VIOLATION`，`miss_detail` SHALL 包含 LLM 的 `thought` 推理内容

#### Scenario: LLM 调用失败的归因
- **WHEN** LLM 调用抛出异常（超时或 API 错误）
- **THEN** 系统 SHALL 设置 `miss_reason` 为 `LLM_ERROR`，`miss_detail` SHALL 包含异常类型和错误信息

### Requirement: 诊断管线执行器
系统 SHALL 提供 `DiagnosisPipeline` 类，接受与 `ReviewPipeline` 相同的引擎依赖（`DocumentEngine`、`HybridRetriever`、各 Filter、`JudgmentEngine`、`AnnotationEngine`），以单线程顺序方式执行全流水线，逐阶段记录每个条款的 `DiagnosisTrace`。诊断管线 SHALL 复用现有的引擎实例和过滤器类，不修改其内部实现。

#### Scenario: 执行完整诊断并生成追踪报告
- **WHEN** 调用 `DiagnosisPipeline.execute()` 处理一个包含 10 个条款的文档
- **THEN** 系统 SHALL 对每个条款依次执行：解析提取 → 混合检索 → SimilarityGate → MMR → CrossEncoder → OpinionDedup → LLM 判决，并为每个条款生成独立的 `DiagnosisTrace`，最终返回包含所有追踪结果的诊断报告

#### Scenario: 条款在中间阶段被拦截时停止后续阶段
- **WHEN** 一个条款在 SimilarityGate 阶段被拦截（返回空候选集）
- **THEN** 系统 SHALL 不再执行后续过滤阶段和 LLM 判决，`DiagnosisTrace` 中 `GATE_PASSED` 标记为 `blocked`，`miss_reason` 设为 `GATE_BLOCKED`

### Requirement: 预期结果对比与遗漏归因
系统 SHALL 支持通过 JSON 格式的"预期结果文件"指定预期应检出的条款列表。每项预期结果包含 `clause_keyword`（条款关键文本片段）、`expected_rule_id`（期望匹配的规则 ID）、`description`（描述）。系统 SHALL 将预期结果与实际检出结果进行对比，对每个未检出的预期条款输出归因分析。条款匹配 SHALL 使用模糊匹配（SequenceMatcher ratio ≥ 0.8）。

#### Scenario: 预期条款未被检出时输出完整归因
- **WHEN** 预期结果文件指定某条款应被 `RULE-001` 检出，但实际管线未检出该条款
- **THEN** 系统 SHALL 通过 `clause_keyword` 模糊匹配定位到对应的 `Clause`，查找其 `DiagnosisTrace`，在报告的 `missed_findings` 列表中输出该条款的完整归因链（每个阶段的状态和分数）以及最终 `miss_reason`

#### Scenario: 预期条款被成功检出
- **WHEN** 预期结果文件指定某条款应被检出，实际管线也成功检出
- **THEN** 系统 SHALL 在报告的 `matched_findings` 列表中输出该条款，包含匹配到的 `rule_id` 和 `thought`

#### Scenario: 预期条款无法在解析结果中匹配
- **WHEN** 预期结果中的 `clause_keyword` 无法在解析后的任何 Clause 中找到匹配（最高 SequenceMatcher ratio < 0.8）
- **THEN** 系统 SHALL 在报告的 `unmatched_expectations` 列表中标记该预期为 `NOT_PARSED`，并输出最接近的 Clause 文本供人工确认

### Requirement: 诊断报告输出
系统 SHALL 生成结构化的诊断报告 JSON 文件，包含以下部分：`summary`（总体统计：总条款数、检出数、遗漏数、合并次数、各归因分类计数）、`missed_findings`（未检出条款的详细归因列表）、`matched_findings`（成功检出的条款列表）、`unmatched_expectations`（无法匹配的预期项）、`all_traces`（所有条款的完整追踪记录）。报告文件 SHALL 输出到 `{local_storage_dir}/output/{task_id}_diagnosis.json`。

#### Scenario: 生成包含完整统计的诊断报告
- **WHEN** 诊断管线执行完成，共处理 20 个条款，其中 5 个被检出，15 个未检出，发生 2 次相邻 chunk 合并
- **THEN** 报告 `summary` SHALL 包含 `total_clauses=20`、`detected=5`、`missed=15`、`merged_risks=2`，以及各 `MissReason` 的计数分布（如 `GATE_BLOCKED=3, CROSS_BLOCKED=5, LLM_NO_VIOLATION=7`）

#### Scenario: 诊断报告文件成功写入
- **WHEN** 诊断管线执行完成
- **THEN** 系统 SHALL 将报告写入 JSON 文件，文件编码为 UTF-8，JSON 格式使用 `ensure_ascii=False` 和 `indent=2`

### Requirement: 诊断 API 接口
系统 SHALL 提供 2 个 REST API 接口：`POST /api/v1/diagnosis/submit` 接受诊断任务（参数：`document_id` 或 `file_path`、`lib_type`、可选的 `expected_findings` JSON）、`GET /api/v1/diagnosis/{task_id}/report` 返回诊断报告内容。诊断任务 SHALL 复用现有的 Worker 任务队列机制。

#### Scenario: 提交诊断任务
- **WHEN** 用户调用 `POST /api/v1/diagnosis/submit` 并提供有效的 `file_path` 和 `lib_type`
- **THEN** 系统 SHALL 创建诊断任务，返回 `task_id`，并在后台执行诊断管线

#### Scenario: 查询诊断报告
- **WHEN** 用户调用 `GET /api/v1/diagnosis/{task_id}/report` 且任务已完成
- **THEN** 系统 SHALL 返回完整的诊断报告 JSON 内容

#### Scenario: 查询未完成的诊断任务
- **WHEN** 用户调用 `GET /api/v1/diagnosis/{task_id}/report` 但任务尚未完成
- **THEN** 系统 SHALL 返回当前任务状态（pending/processing）而非报告内容

### Requirement: 诊断场景自动化测试
系统 SHALL 提供覆盖所有 `MissReason` 类型的自动化测试用例。每个测试用例 SHALL 通过 Mock 精确控制对应阶段的输出，模拟特定的遗漏场景，并验证 `DiagnosisTrace` 和 `MissReason` 的正确性。

#### Scenario: 测试检索无召回场景
- **WHEN** Mock `HybridRetriever.retrieve()` 返回空列表
- **THEN** 测试 SHALL 验证 `DiagnosisTrace` 的 `miss_reason` 为 `NO_RECALL`，且 `stage_results` 仅包含 `PARSED` 和 `RETRIEVED` 阶段

#### Scenario: 测试相似度门控拦截场景
- **WHEN** Mock `HybridRetriever.retrieve()` 返回候选规则但 `vector_score` 低于阈值
- **THEN** 测试 SHALL 验证 `DiagnosisTrace` 的 `miss_reason` 为 `GATE_BLOCKED`，且 `miss_detail` 包含 top1_score 和 threshold 值

#### Scenario: 测试 LLM 误判场景
- **WHEN** Mock 所有检索阶段通过，Mock `JudgmentEngine.evaluate()` 返回 `is_violation=false`
- **THEN** 测试 SHALL 验证 `DiagnosisTrace` 的 `miss_reason` 为 `LLM_NO_VIOLATION`，且 `miss_detail` 包含 LLM 的 thought 内容

#### Scenario: 测试全部检出的正向场景
- **WHEN** Mock 所有阶段正常通过且 LLM 返回 `is_violation=true`
- **THEN** 测试 SHALL 验证 `DiagnosisTrace` 的 `miss_reason` 为 `None`（无遗漏），`stage_results` 中所有阶段均为 `passed`
