## ADDED Requirements

### Requirement: 全局 Settings mock fixture
测试套件 SHALL 提供一个统一的 `mock_settings` fixture，返回预设的 `Settings` 实例，自动 patch `get_settings()` 函数。

#### Scenario: fixture 返回完整 Settings
- **WHEN** 测试函数请求 `mock_settings` fixture
- **THEN** 返回一个 `Settings` 实例，所有字段为测试友好的默认值

#### Scenario: fixture 支持字段覆盖
- **WHEN** 测试需要修改特定字段（如 `llm_model="test-model"`）
- **THEN** 可通过 fixture 工厂参数覆盖，不影响其他字段

### Requirement: DB 连接池 mock fixture
测试套件 SHALL 提供 mock DB 连接池的 fixture，隔离全局单例状态。

#### Scenario: mock_pool 提供可控的 cursor
- **WHEN** 测试函数请求 `mock_pool` fixture
- **THEN** 返回一个 mock 的 `ConnectionPool`，其 `get_connection()` 上下文管理器 yield 一个 mock connection，可通过 `mock_cursor` 控制 `fetchone`/`fetchall`/`execute` 行为

#### Scenario: 全局单例在每个测试间重置
- **WHEN** 两个测试连续使用 `mock_pool`
- **THEN** `_pool_instance` 和 `_ext_pool_instance` 在每个测试开始前被重置为 `None`

### Requirement: API 测试客户端 fixture
测试套件 SHALL 提供基于 httpx 的异步 API 测试客户端 fixture。

#### Scenario: api_client 返回 AsyncClient
- **WHEN** 测试函数请求 `api_client` fixture
- **THEN** 返回 `httpx.AsyncClient`，已配置 `ASGITransport` 指向 FastAPI app

#### Scenario: api_client 自动 mock 外部依赖
- **WHEN** 使用 `api_client` 发起请求
- **THEN** `get_settings()`、`get_pool()` 等外部依赖被自动 mock，无需测试手动 patch

### Requirement: 常用测试数据工厂
测试套件 SHALL 提供生成常用测试数据的工厂函数。

#### Scenario: 生成 mock 规则数据
- **WHEN** 调用 `make_rule(rule_id="R001", lib_type="technical")`
- **THEN** 返回包含所有必要字段的 rule dict

#### Scenario: 生成 mock 任务数据
- **WHEN** 调用 `make_task(task_id="T001", status="completed")`
- **THEN** 返回包含所有必要字段的 task dict

#### Scenario: 生成 mock 文档数据
- **WHEN** 调用 `make_document(document_id="D001")`
- **THEN** 返回包含所有必要字段的 document dict

### Requirement: 异常层次结构验证
测试套件 SHALL 包含对 `app.core.exceptions` 继承层次的参数化验证。

#### Scenario: 所有异常类继承自 SystemBaseError
- **WHEN** 遍历 `app.core.exceptions` 中定义的所有异常类
- **THEN** 每个类都是 `SystemBaseError` 的子类

#### Scenario: 异常 message 和 detail 属性
- **WHEN** 构造 `LLMError("test msg", detail="test detail")`
- **THEN** `str(e) == "test msg"` 且 `e.detail == "test detail"`

### Requirement: 测试可在无外部服务环境运行
整个测试套件 SHALL 在无任何外部服务（MySQL、Redis、Qdrant、Kafka、OSS）的环境中成功运行。

#### Scenario: 运行全量单元测试
- **WHEN** 执行 `pytest tests/test_unit/ -v`
- **THEN** 所有测试通过，无网络请求发出，无文件系统副作用（除临时文件）

#### Scenario: 运行全量功能测试
- **WHEN** 执行 `pytest tests/test_functional/ -v`
- **THEN** 所有测试通过（BM25 和 RRF 为纯计算，无需外部服务）

### Requirement: pre-push hook 覆盖新增测试
现有的 `scripts/quality_check.py` SHALL 自动运行所有新增单元测试。

#### Scenario: quality_check 包含新测试文件
- **WHEN** 执行 `python scripts/quality_check.py`
- **THEN** `pytest tests/test_unit tests/test_functional` 覆盖所有新增测试文件
