## ADDED Requirements

### Requirement: 文件上传端点测试
`/api/v1/upload` 端点的文件上传、校验和存储逻辑 SHALL 被测试覆盖。

#### Scenario: 正常上传 docx 文件
- **WHEN** POST `/api/v1/upload` 携带有效 `.docx` 文件
- **THEN** 返回 200，包含 `document_id` 和 `file_name`

#### Scenario: 上传不支持的文件类型
- **WHEN** POST `/api/v1/upload` 携带 `.pdf` 文件
- **THEN** 返回 400，提示文件类型不支持

#### Scenario: 文件保存失败
- **WHEN** 磁盘写入失败
- **THEN** 返回 500

#### Scenario: OSS 上传失败降级
- **WHEN** OSS 上传抛出异常
- **THEN** 记录 warning，使用本地路径作为降级方案，上传仍然成功

### Requirement: 审查任务提交端点测试
`/api/v1/review/submit` 端点的任务创建和通知逻辑 SHALL 被测试覆盖。

#### Scenario: 正常提交审查任务
- **WHEN** POST `/api/v1/review/submit` 携带有效 `document_id` 和 `lib_type`
- **THEN** 返回 200，任务状态为 `pending`

#### Scenario: 无效的 lib_type
- **WHEN** `lib_type` 不被 `ReviewContextFactory` 识别
- **THEN** 返回 400

#### Scenario: document_id 不存在
- **WHEN** `DocumentDAO.get_document()` 返回 `None`
- **THEN** 返回 400

#### Scenario: Redis 通知失败不阻塞
- **WHEN** `RedisManager.publish()` 抛出异常
- **THEN** 记录 warning，任务仍然创建成功

### Requirement: 任务状态查询端点测试
`/api/v1/review/{task_id}/status` 端点 SHALL 被测试覆盖。

#### Scenario: 查询存在的任务
- **WHEN** GET `/api/v1/review/{task_id}/status` 且任务存在
- **THEN** 返回任务状态和统计信息

#### Scenario: 查询不存在的任务
- **WHEN** `task_id` 不存在
- **THEN** 返回 404

### Requirement: 任务结果下载端点测试
`/api/v1/review/{task_id}/download` 和 `/download-json` 端点 SHALL 被测试覆盖。

#### Scenario: 下载已完成任务的结果
- **WHEN** GET `/api/v1/review/{task_id}/download` 且任务状态为 `completed`
- **THEN** 返回签名 URL

#### Scenario: 下载未完成任务的结果
- **WHEN** 任务状态不是 `completed`
- **THEN** 返回 400

#### Scenario: 任务不存在
- **WHEN** `task_id` 不存在
- **THEN** 返回 404

#### Scenario: result_oss_key 为空
- **WHEN** 任务已完成但 `result_oss_key` 为空
- **THEN** 返回 404

#### Scenario: 下载 JSON 结果
- **WHEN** GET `/api/v1/review/{task_id}/download-json` 且 `result_json_key` 非空
- **THEN** 返回签名 URL

### Requirement: 规则 CRUD 端点测试
规则的批量添加、更新、删除和查询端点 SHALL 被测试覆盖。

#### Scenario: 批量添加规则全部成功
- **WHEN** POST `/api/v1/rules/add` 携带多条有效规则
- **THEN** 返回 200，所有规则状态为 `success`

#### Scenario: 批量添加含重复 rule_id
- **WHEN** 部分规则的 `rule_id` 已存在
- **THEN** 重复规则状态为 `skipped`，其他正常处理

#### Scenario: 批量添加 Qdrant 同步失败
- **WHEN** MySQL 写入成功但 Qdrant upsert 失败
- **THEN** 该规则状态为 `partial`

#### Scenario: 批量删除规则
- **WHEN** POST `/api/v1/rules/delete` 携带 `rule_ids` 列表
- **THEN** 返回每条规则的删除结果

#### Scenario: 批量更新规则
- **WHEN** POST `/api/v1/rules/update` 携带更新数据
- **THEN** 返回每条规则的更新结果

#### Scenario: 查询规则
- **WHEN** POST `/api/v1/rules/query` 携带 `lib_type`
- **THEN** 返回该类型下的所有规则

#### Scenario: 按 rule_id 查询单条规则
- **WHEN** POST `/api/v1/rules/query` 携带 `lib_type` 和 `rule_id`
- **THEN** 返回匹配的单条规则

### Requirement: 规则同步端点测试
`/api/v1/sync/rules` 和 `/api/v1/rules/full-sync` 端点 SHALL 被测试覆盖。

#### Scenario: 同步单条规则到 Qdrant 和 BM25
- **WHEN** POST `/api/v1/sync/rules` 携带 `rule_id` 和 `lib_type`
- **THEN** 规则被同步到 Qdrant 和 BM25，返回成功

#### Scenario: 全量同步从外部数据库
- **WHEN** POST `/api/v1/rules/full-sync` 携带 `lib_type`
- **THEN** 从外部数据库读取规则，清空本地表并重新插入

#### Scenario: 全量同步外部数据库读取失败
- **WHEN** 外部数据库连接失败
- **THEN** 返回 `status="failed"`

#### Scenario: 全量同步事务失败回滚
- **WHEN** MySQL 事务中 INSERT 失败
- **THEN** 执行 ROLLBACK，返回 `status="failed"`

### Requirement: 配置参数端点测试
`/api/v1/config/parameters` 的 GET、PUT 和 POST reset 端点 SHALL 被测试覆盖。

#### Scenario: 获取所有参数
- **WHEN** GET `/api/v1/config/parameters`
- **THEN** 返回所有运行时参数及其当前值

#### Scenario: 更新参数
- **WHEN** PUT `/api/v1/config/parameters` 携带参数更新
- **THEN** 参数被更新，返回成功

#### Scenario: 重置参数为默认值
- **WHEN** POST `/api/v1/config/parameters/reset`
- **THEN** 所有参数恢复默认值

### Requirement: 一致性检查与修复端点测试
`/api/v1/admin/consistency-check` 和 `/consistency-repair` 端点 SHALL 被测试覆盖。

#### Scenario: 一致性检查发现不一致
- **WHEN** GET `/api/v1/admin/consistency-check` 且 Qdrant 中存在 MySQL 中不存在的 rule_id
- **THEN** 返回不一致的 rule_id 列表

#### Scenario: 一致性修复
- **WHEN** POST `/api/v1/admin/consistency-repair`
- **THEN** 删除 Qdrant 中的孤儿向量，返回修复结果

### Requirement: 诊断任务端点测试
`/api/v1/diagnosis/submit` 和 `/diagnosis/{task_id}/report` 端点 SHALL 被测试覆盖。

#### Scenario: 提交诊断任务
- **WHEN** POST `/api/v1/diagnosis/submit` 携带有效参数
- **THEN** 返回 200 和 `task_id`

#### Scenario: 获取诊断报告
- **WHEN** GET `/api/v1/diagnosis/{task_id}/report` 且任务完成
- **THEN** 返回 JSON 格式的诊断报告

#### Scenario: 获取不存在的诊断报告
- **WHEN** `task_id` 不存在于内存和磁盘
- **THEN** 返回 404

### Requirement: 关键词同义词提取测试
`_extract_keywords_synonyms()` 辅助函数的 LLM 调用和解析逻辑 SHALL 被测试覆盖。

#### Scenario: LLM 调用失败返回空
- **WHEN** LLM 调用抛出异常
- **THEN** 返回 `("", "")`

#### Scenario: LLM 返回无效 JSON
- **WHEN** LLM 返回的文本无法解析为 JSON
- **THEN** 返回 `("", "")`

#### Scenario: 正常提取关键词和同义词
- **WHEN** LLM 返回有效 JSON 包含 keywords 和 synonyms
- **THEN** 返回提取的关键词字符串和同义词字符串
