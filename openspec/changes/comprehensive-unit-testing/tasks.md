## 1. 测试基础设施搭建

- [x] 1.1 创建 `tests/conftest_factories.py`：实现 `make_rule()`、`make_task()`、`make_document()` 数据工厂函数
- [x] 1.2 在 `tests/conftest.py` 中添加 `mock_settings` fixture：返回预设 `Settings` 实例，自动 patch `get_settings()`，支持字段覆盖
- [x] 1.3 在 `tests/conftest.py` 中添加 `mock_pool` fixture：mock `ConnectionPool` 和 `get_connection()` 上下文管理器，提供可控的 mock cursor，每个测试重置 `_pool_instance`/`_ext_pool_instance`
- [x] 1.4 在 `tests/conftest.py` 中添加 `api_client` fixture：基于 `httpx.AsyncClient` + `ASGITransport`，自动 mock 外部依赖
- [x] 1.5 创建 `tests/test_unit/test_exceptions.py`：参数化验证 `app.core.exceptions` 的继承层次、`message`/`detail` 属性

## 2. Worker 基础设施组件测试

- [x] 2.1 创建 `tests/test_unit/test_llm_client.py`：覆盖 LLMClient 正常调用、API 错误、超时重试（3 次）、连接失败重试、model 参数回退、call_async Future、shutdown
- [x] 2.2 创建 `tests/test_unit/test_oss_manager.py`：覆盖 OSSManager 正常下载/上传、目录自动创建、NoSuchKey 异常、本地文件不存在检查、签名 URL 生成
- [x] 2.3 创建 `tests/test_unit/test_kafka_manager.py`：覆盖 KafkaManager 禁用跳过、初始化失败降级、正常发布、send 失败不崩溃、close 关闭
- [x] 2.4 创建 `tests/test_unit/test_redis_manager.py`：覆盖 RedisManager 正常发布/订阅、client 为 None 跳过、非 message 事件忽略、JSON 解析降级、ConnectionError 恢复、close 关闭
- [x] 2.5 创建 `tests/test_unit/test_qdrant_client.py`：覆盖 QdrantVectorStore encode、ensure_collection（新建/跳过）、search top_k、sync_rules 批量同步、delete_by_rule_id、get_all_rule_ids 分页（mock SentenceTransformer 和 QdrantClient）
- [x] 2.6 创建 `tests/test_unit/test_retriever.py`：覆盖 HybridRetriever 双通道成功、向量失败降级、BM25 失败降级、双通道失败返回空
- [x] 2.7 创建 `tests/test_unit/test_dao.py`：覆盖 ReviewTaskDAO（create_task、claim_pending_task 正常/无任务/竞争失败、update_status、get_task）、DocumentDAO（get_document、create_document）、RuleDAO（CRUD 全量、synonyms 条件字段、无有效字段跳过、软硬删除）、ExternalRuleDAO

## 3. Worker 生命周期测试

- [x] 3.1 创建 `tests/test_unit/test_worker_lifecycle.py`：覆盖 ReviewWorker 初始化（所有依赖 mock）、run 循环任务分发、无任务等待、任务处理失败标记 failed、KeyboardInterrupt 优雅退出、shutdown 关闭所有资源

## 4. Config 简化与测试

- [x] 4.1 简化 `app/core/config.py`：移除 `_HOST_OVERRIDES`、`_KAFKA_OVERRIDE`、`_fix_connection_values` validator
- [x] 4.2 更新 `.env` 和 `.env.example`：`QDRANT_HOST` 改为 `qdrant.platform`，`REDIS_HOST` 改为 `redis-7.platform`，`KAFKA_BOOTSTRAP_SERVERS` 改为 `10.220.100.26:9092`
- [x] 4.3 创建 `tests/test_unit/test_config.py`：覆盖 Settings 全默认值构造、`.env` 值直接加载（无替换）、`get_settings()` 委托 ParameterManager

## 5. API 路由测试

- [x] 5.1 创建 `tests/test_unit/test_router_upload.py`：覆盖 /upload（正常上传、不支持文件类型、保存失败、OSS 失败降级）、/review/submit（正常提交、无效 lib_type、document 不存在、Redis 通知失败不阻塞）、/review/{id}/status（存在/不存在）、/review/{id}/download（已完成/未完成/不存在/key 为空）、/review/{id}/download-json
- [x] 5.2 创建 `tests/test_unit/test_router_rules.py`：覆盖 /rules/add（全部成功/含重复 rule_id/Qdrant 失败 partial）、/rules/delete、/rules/update、/rules/query（全量/单条）、/sync/rules（正常/Qdrant 失败/BM25 失败）、/rules/full-sync（正常/外部 DB 失败/事务回滚）
- [x] 5.3 创建 `tests/test_unit/test_router_admin.py`：覆盖 /config/parameters GET/PUT、/config/parameters/reset、/admin/consistency-check（有不一致/无不一致）、/admin/consistency-repair
- [x] 5.4 创建 `tests/test_unit/test_router_diagnosis.py`：覆盖 /diagnosis/submit（正常）、/diagnosis/{id}/report（存在/不存在）、_extract_keywords_synonyms（LLM 失败/无效 JSON/正常提取）

## 6. 验证与收尾

- [x] 6.1 运行 `pytest tests/test_unit/ -v` 确认所有新增测试通过
- [x] 6.2 运行 `pytest tests/test_functional/ -v` 确认现有功能测试不受影响（17 passed）
- [x] 6.3 运行 `python scripts/quality_check.py` 确认 pre-push hook 覆盖所有新增测试（415 passed, 3 skipped）
- [x] 6.4 检查无外部服务环境下测试全部通过（无网络请求、无文件系统副作用）
