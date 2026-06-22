## Context

当前项目是一个基于 LLM 的标书评审系统，由 API（FastAPI）和 Worker（后台流水线）两个 Docker 容器组成。现有 28 个测试文件，但覆盖存在明显缺口：

- **已覆盖**：schemas、parser、context、constants、parameter_manager、filters、strategies、annotator_merge、annotation_blank_probe、diagnosis_schemas/pipeline、pool_retry、worker_healthcheck、local_storage_cleanup、batch_partial_report、bm25、retrieval_pipeline、rrf_fuser、部分 API 端点
- **未覆盖**：LLMClient、OSSManager、KafkaManager、RedisManager、QdrantVectorStore、HybridRetriever（仅 RRF 融合已测）、DAO 全量、大部分 API 路由（upload、review submit/status/download、rules CRUD、sync、consistency-check/repair、diagnosis submit/report）、Worker 生命周期、Settings 加载行为

关键约束：所有外部依赖（DashScope API、Qdrant、Redis、Kafka、OSS、MySQL）必须完全 mock，测试不能依赖任何运行中的服务。`SentenceTransformer` 模型加载耗时 30-60 秒，也必须 mock。

## Goals / Non-Goals

**Goals:**
- 为 Worker 所有基础设施组件（LLM/OSS/Kafka/Redis/Qdrant/DAO/Retriever）建立完整的单元测试
- 为 API 路由层所有端点建立单元测试，覆盖正常路径和错误路径
- 为 Worker 生命周期（初始化、任务分发、异常恢复、优雅退出）建立单元测试
- 简化 `app/core/config.py`：移除不必要的 `_fix_connection_values` 翻译层，`.env` 直接写平台 DNS，减少部署故障源
- 建立统一的 mock 工厂和 fixture 体系，降低后续编写测试的门槛
- 确保 `pytest tests/test_unit tests/test_functional` 在无任何外部服务的环境中全部通过

**Non-Goals:**
- 不编写集成测试或 E2E 测试（已有 `test_api/` 和 `test_e2e/` 覆盖）
- 不修改现有业务逻辑（仅做可测试性改进：简化 config.py 翻译层）
- 不追求 100% 行覆盖率——聚焦于错误路径、边界条件和部署中实际出问题的场景
- 不引入新的测试框架（使用现有的 pytest + pytest-asyncio + httpx）

## Decisions

### 1. Mock 策略：`unittest.mock.patch` 为主，不自建 mock 框架

**选择**：使用 Python 标准库 `unittest.mock.patch` + `MagicMock`，配合少量项目级 fixture 工厂。

**备选**：
- `pytest-mock` 插件：虽然更简洁，但会增加一个依赖，且项目已依赖 `unittest.mock` 的现有测试
- 自建 mock 基类：维护成本高，收益不明显

**理由**：现有测试已经大量使用 `unittest.mock`，保持一致性。对于重复出现的 mock 模式（如 `get_settings()` 返回、DB 连接池），抽取为 `conftest.py` 中的 fixture。

### 2. 测试文件组织：按模块一对一映射

**选择**：每个被测模块对应一个测试文件，放在 `tests/test_unit/` 下。

```
tests/test_unit/
  test_llm_client.py          # LLMClient
  test_oss_manager.py         # OSSManager
  test_kafka_manager.py       # KafkaManager
  test_redis_manager.py       # RedisManager
  test_qdrant_client.py       # QdrantVectorStore
  test_retriever.py           # HybridRetriever (RRFFuser 已在 test_rrf_fuser.py)
  test_dao.py                 # ReviewTaskDAO, DocumentDAO, RuleDAO, ExternalRuleDAO
  test_config.py              # Settings 加载、默认值、.env 解析
  test_router_upload.py       # /upload, /review/submit, /review/*/status, /review/*/download
  test_router_rules.py        # /rules/add, /rules/delete, /rules/update, /rules/query, /sync/rules, /full-sync
  test_router_admin.py        # /config/parameters, /admin/consistency-check, /admin/consistency-repair
  test_router_diagnosis.py    # /diagnosis/submit, /diagnosis/*/report
  test_worker_lifecycle.py    # ReviewWorker 初始化、run 循环、_process_task、_shutdown
```

**理由**：API 路由文件较大（~700 行），按功能域拆分为 4 个测试文件，避免单个文件过大。其他模块与源文件一对一映射，便于定位和维护。

### 3. 全局状态处理：fixture 级隔离

**选择**：
- `pool.py` 的 `_pool_instance` / `_ext_pool_instance`：在每个测试的 fixture 中 `mocker.patch` 重置
- `config.py` 的 `get_settings()`：每个测试 fixture 返回预设的 `Settings` 实例
- `router.py` 的 `_diagnosis_tasks`：fixture 中重置为初始状态
- `ParameterManager` 的全局实例：fixture 中 mock `get_parameter_manager()`

**理由**：全局单例是测试泄漏的主要来源，fixture 级隔离比 `setUp/tearDown` 更符合 pytest 风格。

### 4. API 路由测试：httpx AsyncClient + FastAPI TestClient

**选择**：使用 `httpx.AsyncClient` + `ASGITransport` 进行异步路由测试，通过 `app.dependency_overrides` 或 `mocker.patch` 注入 mock 依赖。

**备选**：
- 同步 `TestClient`：不支持 `async def` 路由的完整异步行为
- 直接调用路由函数：绕过中间件和依赖注入

**理由**：现有 `test_api/` 已使用 httpx，保持一致。异步测试能更准确地覆盖并发和超时场景。

### 5. 异常体系验证：参数化测试

**选择**：使用 `@pytest.mark.parametrize` 对 `app.core.exceptions` 的继承层次进行参数化验证。

**理由**：异常类结构固定但数量多（15+ 个类），参数化比手写循环更清晰。

### 6. 移除 `_fix_connection_values` 翻译层（可测试性改进）

**选择**：删除 `_HOST_OVERRIDES`、`_KAFKA_OVERRIDE` 和 `_fix_connection_values` validator。`.env` 中的 host 值直接写平台 DNS（`qdrant.platform`、`redis-7.platform`、`10.220.100.26:9092`）。

**理由**：
- 本地不跑全套 Docker Compose 容器，不存在"Docker 服务名 ↔ 平台 DNS"的翻译需求
- 这层翻译是隐性复杂度：硬编码 IP、大小写匹配、URL 解析边界都是潜在的部署故障源
- 移除后 Config 变成纯 pydantic-settings 加载，测试只需验证 `.env` 解析和默认值
- `.env` 直接写最终地址，配置意图一目了然，不再有"值会在运行时被偷偷替换"的困惑

**影响**：`.env` 文件中的 `QDRANT_HOST`、`REDIS_HOST`、`KAFKA_BOOTSTRAP_SERVERS` 需要改为直接写平台地址（一次性修改）

## Risks / Trade-offs

- **[Risk] 大量 mock 导致测试脆弱** → 缓解：mock 只覆盖外部依赖（网络/磁盘），不断言 mock 调用次数等脆弱细节，聚焦于输入输出行为
- **[Risk] 路由函数内部 lazy import 导致 patch 路径不直观** → 缓解：在每个测试文件头部注释说明 patch 路径规则，如 `patch("app.api.router.OSSManager")`
- **[Risk] 新增测试可能暴露已有 bug** → 缓解：发现的 bug 在测试中用 `xfail` 标记并创建 issue，不在本次变更中修复
- **[Risk] `.env` 修改后旧配置不兼容** → 缓解：`.env.example` 同步更新为直接写平台 DNS；部署文档注明修改；validator 删除后旧 `.env` 中的 Docker 服务名（`redis`、`qdrant`）会原样传入连接，会立即报连接错误（fail-fast，不会静默出错）
- **[Trade-off] 不追求 100% 覆盖率** → 接受：优先覆盖部署中实际出问题的路径（错误处理、边界条件），不测试日志格式化等低价值路径
