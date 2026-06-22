## Why

服务器部署时频繁出现问题，许多本可在本地捕获的 bug 被推到生产环境才发现。当前测试覆盖存在明显缺口：Worker 的核心业务组件（LLM 客户端、OSS/Kafka/Redis 管理器、DAO 层、路由层中间件逻辑）缺乏充分的单元测试，API 路由的错误处理、参数校验和边界场景覆盖不足。每次修复都需要重新构建镜像并部署到服务器验证，导致迭代周期长、重复提交次数多。通过补齐单元测试，将尽可能多的问题前移到本地开发阶段，显著减少部署失败和重复提交。

## What Changes

- **简化配置层（可测试性改进）**：移除 `_fix_connection_values` validator 及其 `_HOST_OVERRIDES`/`_KAFKA_OVERRIDE` 映射。本地不跑全套容器，`.env` 直接写平台 DNS（`qdrant.platform`、`redis-7.platform`），无需翻译层。这消除了一个隐性的部署故障源，也大幅减少了 Config 测试的复杂度
- 新增 Worker 核心组件单元测试：覆盖 LLMClient、OSSManager、KafkaManager、RedisManager、DAO、HybridRetriever 等模块
- 新增/补充 API 路由单元测试：覆盖所有端点的请求校验、错误处理、边界场景、鉴权逻辑
- 新增 Worker 入口与生命周期测试：覆盖 worker 初始化、任务分发、异常恢复、优雅退出
- 新增配置与环境变量测试：覆盖 Settings 加载和默认值行为（不再需要测试替换逻辑）
- 新增测试辅助工具：统一 mock 工厂、fixture 工厂，降低编写新测试的门槛
- 更新测试运行脚本和 CI 配置：确保 `pytest tests/test_unit tests/test_functional` 覆盖所有新增测试，pre-push hook 能拦截更多问题

## Capabilities

### New Capabilities
- `worker-component-tests`: Worker 核心组件（LLM/OSS/Kafka/Redis/DAO/检索器）的单元测试套件
- `api-route-tests`: API 路由层的全面单元测试套件，覆盖所有端点的正常和异常路径
- `test-infrastructure`: 测试基础设施（mock 工厂、fixture 工厂、测试辅助工具），降低编写和维护测试的成本

### Modified Capabilities

## Impact

- **代码**：新增/修改 `tests/` 目录下的文件；简化 `app/core/config.py`（移除 `_fix_connection_values`、`_HOST_OVERRIDES`、`_KAFKA_OVERRIDE`）；`.env` 中的 host 值改为直接写平台 DNS
- **API**：无变更，不影响现有接口契约
- **依赖**：可能需要新增 `pytest-mock`、`factory-boy` 等测试辅助依赖（仅 dev 环境）
- **构建**：无变更，Dockerfile 已包含 pytest
- **CI/CD**：pre-push hook 的 `quality_check.py` 将自动覆盖新增测试
