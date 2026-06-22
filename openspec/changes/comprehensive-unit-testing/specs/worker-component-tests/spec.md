## ADDED Requirements

### Requirement: LLMClient 单元测试
LLMClient 的所有公共方法和错误路径 SHALL 被单元测试覆盖，包括正常调用、超时重试、连接失败重试、API 错误和并发调用。

#### Scenario: 正常 API 调用返回结果
- **WHEN** `call()` 被调用且 `dashscope.Generation.call()` 返回 `status_code=200` 和有效 `output`
- **THEN** 返回 `output.choices[0].message.content` 的文本内容

#### Scenario: API 返回非 200 状态码
- **WHEN** `call()` 被调用且 `Generation.call()` 返回 `status_code=500`
- **THEN** 抛出 `LLMError`，包含错误码和错误信息

#### Scenario: 超时重试机制
- **WHEN** `Generation.call()` 连续抛出 `TimeoutError`
- **THEN** 重试 3 次（每次间隔 2 秒），最终抛出 `LLMTimeoutError`

#### Scenario: 连接失败重试机制
- **WHEN** `Generation.call()` 连续抛出 `ConnectionError`
- **THEN** 重试 3 次，最终抛出 `LLMError`

#### Scenario: model 参数为 None 时使用默认模型
- **WHEN** `call()` 的 `model` 参数为 `None`
- **THEN** 使用构造函数中配置的 `self._model`

#### Scenario: 异步调用返回 Future
- **WHEN** `call_async()` 被调用
- **THEN** 返回一个 `Future` 对象，`.result()` 可获取结果

#### Scenario: shutdown 关闭线程池
- **WHEN** `shutdown(wait=True)` 被调用
- **THEN** 线程池被正确关闭，不再接受新任务

### Requirement: OSSManager 单元测试
OSSManager 的上传、下载和签名 URL 功能 SHALL 被测试覆盖，包括文件系统交互和 OSS SDK 错误。

#### Scenario: 正常下载文件
- **WHEN** `download(oss_key, local_path)` 被调用且 OSS 返回成功
- **THEN** 文件写入 `local_path`，返回 `local_path` 字符串

#### Scenario: 下载时自动创建父目录
- **WHEN** `download()` 的 `local_path` 父目录不存在
- **THEN** 自动调用 `mkdir(parents=True, exist_ok=True)` 创建目录

#### Scenario: 下载不存在的 OSS Key
- **WHEN** `download()` 遇到 `oss2.exceptions.NoSuchKey`
- **THEN** 抛出 `StorageError`

#### Scenario: 上传不存在的本地文件
- **WHEN** `upload()` 的 `local_path` 文件不存在
- **THEN** 抛出 `StorageError("本地文件不存在")`

#### Scenario: 正常上传文件
- **WHEN** `upload(local_path, oss_key)` 被调用且文件存在、OSS 返回成功
- **THEN** 返回 `oss_key` 字符串

#### Scenario: 生成签名 URL
- **WHEN** `generate_signed_url(oss_key, expires=7200)` 被调用
- **THEN** 返回包含签名参数的 URL 字符串

### Requirement: KafkaManager 单元测试
KafkaManager 的事件发布、优雅降级和关闭功能 SHALL 被测试覆盖。

#### Scenario: Kafka 禁用时跳过发布
- **WHEN** `kafka_enable=False` 且 `publish_event()` 被调用
- **THEN** 方法立即返回，不调用 `KafkaProducer`

#### Scenario: Kafka 初始化失败时优雅降级
- **WHEN** `KafkaProducer` 构造函数抛出异常
- **THEN** `_enabled` 设为 `False`，后续 `publish_event()` 静默跳过

#### Scenario: 正常发布事件
- **WHEN** `publish_event(event_type, payload)` 被调用且 Kafka 可用
- **THEN** 调用 `producer.send()` 传递包含 `event_type` 和 `payload` 的消息

#### Scenario: send 失败不崩溃
- **WHEN** `producer.send()` 抛出异常
- **THEN** 记录 warning 日志，不抛出异常

#### Scenario: close 关闭 producer
- **WHEN** `close()` 被调用
- **THEN** 调用 `producer.flush()` 和 `producer.close()`

### Requirement: RedisManager 单元测试
RedisManager 的发布、订阅、连接管理和错误恢复 SHALL 被测试覆盖。

#### Scenario: 正常发布消息
- **WHEN** `publish(channel, message_dict)` 被调用
- **THEN** 调用 `client.publish()` 传递 JSON 序列化的消息

#### Scenario: client 为 None 时发布跳过
- **WHEN** `self._client` 为 `None` 且 `publish()` 被调用
- **THEN** 记录 warning，不抛出异常

#### Scenario: 正常订阅接收消息
- **WHEN** `subscribe(channel)` 被调用且 Redis pubsub 返回 `"message"` 类型事件
- **THEN** 返回解析后的 `dict`

#### Scenario: 订阅忽略非 message 事件
- **WHEN** pubsub 先返回 `"subscribe"` 确认事件，再返回 `"message"` 事件
- **THEN** 跳过确认事件，返回 `"message"` 事件的数据

#### Scenario: 订阅时 JSON 解析失败降级
- **WHEN** 消息数据不是合法 JSON
- **THEN** 返回 `{"raw": data}`

#### Scenario: 订阅时连接断开恢复
- **WHEN** `subscribe()` 遇到 `redis.ConnectionError`
- **THEN** `_pubsub` 重置为 `None`，返回 `None`，下次调用重建连接

#### Scenario: close 关闭所有连接
- **WHEN** `close()` 被调用
- **THEN** 依次关闭 pubsub 和 client

### Requirement: QdrantVectorStore 单元测试
QdrantVectorStore 的向量操作、集合管理和同步功能 SHALL 被测试覆盖，`SentenceTransformer` 和 `QdrantClient` 必须完全 mock。

#### Scenario: encode 文本向量化
- **WHEN** `encode(texts)` 被调用
- **THEN** 调用 `SentenceTransformer.encode()` 并返回归一化向量

#### Scenario: ensure_collection 创建新集合
- **WHEN** `ensure_collection(name)` 被调用且集合不存在
- **THEN** 调用 `create_collection()` 创建集合

#### Scenario: ensure_collection 跳过已存在集合
- **WHEN** `ensure_collection(name)` 被调用且集合已存在
- **THEN** 不调用 `create_collection()`

#### Scenario: search 返回 top_k 结果
- **WHEN** `search(collection, query, top_k=5)` 被调用
- **THEN** 返回最多 5 条结果，每条包含 `rule_id`、`vector_score`、`payload`

#### Scenario: sync_rules 批量同步规则
- **WHEN** `sync_rules(collection, rules)` 被调用
- **THEN** 对每条规则编码向量并 upsert，返回同步数量

#### Scenario: delete_by_rule_id 删除向量
- **WHEN** `delete_by_rule_id(collection, rule_id)` 被调用
- **THEN** 先 scroll 查找 point_id，再删除，返回删除数量

#### Scenario: get_all_rule_ids 分页遍历
- **WHEN** `get_all_rule_ids(collection)` 被调用
- **THEN** 使用游标分页遍历所有 point，返回 `rule_id` 集合

### Requirement: HybridRetriever 单元测试
HybridRetriever 的并行检索和容错机制 SHALL 被测试覆盖。

#### Scenario: 双通道检索成功
- **WHEN** `retrieve()` 被调用且向量检索和 BM25 检索均成功
- **THEN** 两个结果集经 RRFFuser 融合后返回

#### Scenario: 向量检索失败降级
- **WHEN** 向量检索抛出异常
- **THEN** 仅使用 BM25 结果，记录 warning

#### Scenario: BM25 检索失败降级
- **WHEN** BM25 检索抛出异常
- **THEN** 仅使用向量结果，记录 warning

#### Scenario: 双通道均失败返回空
- **WHEN** 向量和 BM25 检索均抛出异常
- **THEN** 返回空列表

### Requirement: DAO 层单元测试
所有 DAO 类（ReviewTaskDAO、DocumentDAO、RuleDAO、ExternalRuleDAO）的 CRUD 操作 SHALL 被测试覆盖。

#### Scenario: create_task 创建任务记录
- **WHEN** `ReviewTaskDAO.create_task(task_id, document_id, lib_type)` 被调用
- **THEN** 执行 INSERT SQL，记录被创建

#### Scenario: claim_pending_task 无待处理任务
- **WHEN** `claim_pending_task()` 被调用且无 pending 任务
- **THEN** 返回 `None`

#### Scenario: claim_pending_task 竞争失败
- **WHEN** `claim_pending_task()` 的 UPDATE `rowcount == 0`（被其他 worker 抢占）
- **THEN** 返回 `None`

#### Scenario: update_status 更新任务状态
- **WHEN** `update_status(task_id, "completed", stats_json={...})` 被调用
- **THEN** 构建并执行 UPDATE SQL，包含条件字段

#### Scenario: get_rule_by_rule_id 查找规则
- **WHEN** `get_rule_by_rule_id(table, rule_id)` 被调用
- **THEN** 返回匹配的 rule dict 或 `None`

#### Scenario: insert_rule 处理 synonyms 字段
- **WHEN** `insert_rule()` 的 rule 包含 `synonyms` 字段
- **THEN** SQL 包含 synonyms 列和值

#### Scenario: insert_rule 无 synonyms 字段
- **WHEN** `insert_rule()` 的 rule 不包含 `synonyms` 字段
- **THEN** SQL 不包含 synonyms 列

#### Scenario: update_rule 无有效字段
- **WHEN** `update_rule()` 的 rule dict 不包含任何允许更新的字段
- **THEN** 返回 `False`，不执行 SQL

#### Scenario: delete_rule 软删除
- **WHEN** `delete_rule(table, rule_id)` 被调用
- **THEN** 执行 UPDATE 设置 `is_deleted=1`

#### Scenario: hard_delete_rule 物理删除
- **WHEN** `hard_delete_rule(table, rule_id)` 被调用
- **THEN** 执行 DELETE SQL

### Requirement: Worker 生命周期单元测试
ReviewWorker 的初始化、任务分发、异常恢复和优雅退出 SHALL 被测试覆盖。

#### Scenario: 初始化创建所有依赖
- **WHEN** `ReviewWorker()` 被构造（所有依赖 mock）
- **THEN** 所有基础设施组件和引擎被正确初始化

#### Scenario: run 循环订阅并处理任务
- **WHEN** `run()` 运行且 Redis 返回任务通知
- **THEN** 调用 `claim_pending_task()` 并分发到 `_process_task()`

#### Scenario: run 循环无任务时等待
- **WHEN** `subscribe()` 返回 `None`
- **THEN** sleep 2 秒后重试

#### Scenario: 任务处理失败标记为 failed
- **WHEN** `_process_task()` 中流水线执行抛出异常
- **THEN** 调用 `update_status(task_id, "failed", error_message=...)`

#### Scenario: KeyboardInterrupt 触发优雅退出
- **WHEN** 收到 `KeyboardInterrupt` 信号
- **THEN** 设置 `_running=False`，调用 `_shutdown()`

#### Scenario: shutdown 关闭所有资源
- **WHEN** `_shutdown()` 被调用
- **THEN** 依次关闭 LLMClient 线程池、KafkaManager、RedisManager

### Requirement: Config 简化与单元测试
`app/core/config.py` 中的 `_fix_connection_values` validator、`_HOST_OVERRIDES` 和 `_KAFKA_OVERRIDE` SHALL 被移除。`.env` 直接写平台 DNS 地址。Settings 的加载行为和默认值 SHALL 被测试覆盖。

#### Scenario: 移除翻译层
- **WHEN** `config.py` 被加载
- **THEN** 不存在 `_HOST_OVERRIDES`、`_KAFKA_OVERRIDE` 常量和 `_fix_connection_values` validator

#### Scenario: .env 直接写平台 DNS
- **WHEN** `.env` 中 `QDRANT_HOST=qdrant.platform`、`REDIS_HOST=redis-7.platform`
- **THEN** `Settings` 直接使用这些值，不做任何替换

#### Scenario: 所有字段使用默认值
- **WHEN** 无任何环境变量设置
- **THEN** `Settings()` 成功构造，所有字段使用默认值

#### Scenario: get_settings 委托 ParameterManager
- **WHEN** `get_settings()` 被调用
- **THEN** 返回 `ParameterManager.get_settings()` 的结果
