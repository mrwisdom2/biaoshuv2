# 项目协作规则

在开始编码前，**必须先阅读以下文档**：

- `architecture.md` — 系统架构（四层 DDD、数据流、外部依赖）
- `app/backend-patterns.md` — 后端模式（分层设计、异常处理、测试策略）
- `app/api/api-contract.md` — API 契约（接口列表、错误格式、命名规范）
- `core-flows.md` — 核心业务流程（评审全流程、规则同步、检索管道）
- `app/engines/engine-patterns.md` — 引擎层模式（文档解析、检索、判决、批注）

---

## 硬性规则

### 1. 分层依赖方向

**严格单向**，禁止反向依赖：

```
api/worker → orchestration → engines → infrastructure → core
```

- `core` 层禁止导入任何其他层
- `infrastructure` 层只能导入 `core`
- `engines` 层只能导入 `core` + `infrastructure`（通过依赖注入）
- `orchestration` 层只能导入 `core` + `engines`
- `api` 层只能导入 `core` + `infrastructure`（DAO）

### 2. 不可变上下文

`ReviewContext` 是 `@dataclass(frozen=True)`，全管线只读透传。

**禁止**：
- 修改 ReviewContext 的任何字段
- 在引擎层创建新的 ReviewContext（由 Worker/API 创建后透传）
- 在引擎层出现 `if tenant_id == 'v2'`（路由逻辑集中在 ReviewContextFactory）

### 3. 死锁预防

**禁止在 LLM/Qdrant 调用期间持有 DB 连接**。

- Worker 在调用 `Pipeline.execute()` 前必须释放 DB 连接
- Pipeline 执行期间不持有长事务
- DAO 操作使用 `with pool.get_connection()` 自动提交

### 4. 三写一致性

规则增删改操作必须同步 MySQL + Qdrant + BM25。

**顺序**：
1. 先写 MySQL（主）
2. 再写 Qdrant（从，失败不阻断）
3. 最后重建 BM25（从，失败不阻断）

**降级**：响应中标识 `qdrant_synced` / `bm25_synced` 实际状态。

### 5. 批注倒序插入

Word 文档批注按 `para_idx` 降序插入，防止索引漂移。

**禁止**：
- 正序插入（会导致索引偏移）
- 使用 `doc.paragraphs.insert()`（无此方法）

**正确做法**：
```python
risks.sort(key=lambda r: r.clause.anchor.para_idx, reverse=True)
target_para._p.addnext(new_p._p)  # O(1) 物理指针
```

### 6. 检索管道短路保护

任一过滤器输出空集 → 立即返回，不调用下游。

**禁止**：
- 空集继续调用下一个过滤器
- 空集调用 LLM（浪费成本）

### 7. 异常转换

- Infrastructure 层捕获所有第三方异常，转化为 `InfrastructureError`
- Engines 层捕获 infrastructure 异常，转化为 `EngineError`
- API 层捕获所有异常，转化为 HTTP 状态码 + JSON 响应

**禁止**：
- 抛出原始第三方异常（如 `pymysql.err.OperationalError`）
- 在引擎层捕获异常后静默忽略（必须记录日志或抛出）

### 8. 日志脱敏

使用 `app.core.logger.logger`，自动屏蔽敏感信息。

**禁止**：
- 使用 `print()` 输出日志
- 在日志中直接打印 API Key、密码、Token

---

## Core 层实现规则

### 数据模型

- 使用 Pydantic BaseModel 定义（如 `Clause`、`JudgmentResult`）
- 字段必须有类型注解和默认值
- 禁止包含业务逻辑（纯数据载体）

### 配置管理

- 环境变量通过 `pydantic-settings` 加载（`app/core/config.py`）
- 常量定义在 `app/core/constants.py`（如 `RetrievalConfig`、`PipelineConfig`）
- 禁止在代码中硬编码配置值

### 异常定义

- 继承 `SystemBaseError`
- 包含 `message`（用户可读）和 `detail`（调试信息）
- 按层级命名：`InfrastructureError` → `DatabaseError` → 具体异常

---

## Infrastructure 层实现规则

### DB 操作

- 使用上下文管理器：`with pool.get_connection() as conn`
- 单表 CRUD 自动提交，无需显式 `conn.commit()`
- 任务抢占使用 `with pool.get_transaction()` 显式事务

**禁止**：
- 持有连接超过 1 秒
- 在 LLM/Qdrant 调用期间持有连接

### Qdrant 操作

- 向量维度：1024（bge-large-zh-v1.5）
- 强制 `normalize=True`
- 批量写入分批（每批 100 条）

**Payload 结构**：
- 基础字段（始终写入）：`rule_id`, `rule_content`, `standard_opinion`, `keywords`
- 可选字段（非空时写入）：`synonyms`, `category`, `rectification_guidance`

### BM25 操作

- 全量同步使用 filelock 跨进程保护
- 分词：jieba + 停用词过滤
- 缓存到磁盘：`local_storage/bm25_cache/{index_key}.pkl`

### LLM 操作

- 使用 dashscope SDK（qwen-plus）
- tenacity 重试：3 次，2s 间隔
- ThreadPoolExecutor 并发（20 线程）
- 超时：60s

**禁止**：
- 在 LLM 调用期间持有 DB 连接
- 忽略 LLM 超时（必须捕获 `LLMTimeoutError`）

### OSS 操作

- 下载：`oss.get_object_to_file()`
- 上传：`oss.put_object_from_file()`
- 签名 URL：`oss.sign_url("GET", oss_key, expires=3600)`

**降级**：OSS 上传失败时，降级使用本地路径。

### 外部数据库操作

- 使用独立的 `ExternalConnectionPool`（`get_external_pool()`）
- 仅用于读取，不写入外部数据库
- 连接配置通过 `.env` 中的 `EXT_DB_*` 参数
- 外部表名通过 `EXT_TABLE_<LIB_TYPE>` 配置

**禁止**：
- 使用本地连接池访问外部数据库
- 在外部数据库上执行写入操作
- 外部连接失败时影响本地核心功能

---

## Engines 层实现规则

### 通用规则

- 引擎必须无状态，支持并发
- 通过构造函数注入 infrastructure 组件
- 禁止直接创建 infrastructure 实例

### DocumentEngine

- 解析过程只读，不修改 doc_obj
- 返回 `(doc_obj, clauses)` 元组
- 段落分块：MAX_CHUNK_LENGTH=300, OVERLAP=40
- 表格递归深度 ≤ 3

### AnnotationEngine

- 防重指纹：`(para_idx/cell_addr + opinion[:20])`
- 倒序插入：`risks.sort(key=para_idx, reverse=True)`
- O(1) 物理指针：`paragraph._p.addnext(new_p._p)`
- 标黄：`highlight_color = WD_COLOR_INDEX.YELLOW`
- 红字：`RGBColor(255, 0, 0)`，前缀 `【审查意见】`

### RetrievalEngine

- 管道编排：HybridRetriever → SimilarityGate → MMR → CrossEncoder → OpinionDedup
- 短路保护：空集立即退出
- 不直接调用 Qdrant/BM25（通过注入的 HybridRetriever）

### JudgmentEngine

- 策略路由：`STRATEGY_MAP[context.strategy_type]`
- 不直接调用 LLM（通过注入的 LLMClient）
- 容错解析：JSON 解析失败时返回 `is_violation=False`

### Prompt 策略

**TechPromptStrategy（V1）**：
- 双轨制：核增审计 + 错误匹配
- 分类依据：`standard_opinion` 是否包含"核增"/"注意"
- V1 数据中 `rectification_guidance` 恒为空，不参与判断

**BizPromptStrategy（V2）**：
- 单轨制：自动化评审
- `standard_opinion` 实际是"错误原因分析"
- `rectification_guidance` 实际是"期望条款/修改建议"（与 V1 统一字段名）
- 丢弃 `violation_summary`，意见来自 `standard_opinion`

---

## Orchestration 层实现规则

### Pipeline

- 通过构造函数注入四大引擎
- 负责状态机推进：`pending → processing → retrieving → generating → completed / failed`
- 顶层 `try...except` 兜底，写入 `error_message`
- 分块循环：CHUNK_SIZE=50

**禁止**：
- 在 Pipeline 中持有 DB 连接
- 在 Pipeline 中直接调用 infrastructure 组件

---

## API 层实现规则

### Router

- 只处理 HTTP 输入输出，不承载业务编排
- 参数校验由 Pydantic BaseModel 完成
- 错误响应统一使用 HTTPException

**禁止**：
- 在 Router 中编写业务逻辑
- 直接调用 Pipeline（由 Worker 负责）

### 请求/响应模型

- 使用 Pydantic BaseModel
- 字段必须有类型注解和 Field 描述
- 响应直接返回业务数据，不包裹额外层级

---

## Worker 实现规则

### 任务轮询

- 轮询间隔：5s（可配置）
- 抢占方式：`FOR UPDATE SKIP LOCKED`
- 状态机：`pending → processing → completed / failed`

### Pipeline 执行

- 初始化 ReviewContext（通过 ReviewContextFactory）
- 从 OSS 下载文档到 local_storage/
- 调用 Pipeline.execute()
- 上传结果到 OSS
- 更新 task status + result_oss_key

**禁止**：
- 在 Pipeline 执行期间持有 DB 连接
- 忽略 Pipeline 异常（必须捕获并写入 error_message）

---

## 测试规则

### 单元测试

- 放在 `tests/test_unit/`
- Mock 所有 infrastructure 依赖
- 测试 Core 层数据模型、Strategies 的 Prompt 构建与解析、Filters 的独立过滤逻辑

### 功能测试

- 放在 `tests/test_functional/`
- 测试多组件协作（如 RRFFuser、检索管道）

### E2E 测试

- 放在 `tests/test_e2e/`
- Mock Qdrant/LLM/MySQL
- 测试完整 Pipeline
- 验证输出文件存在性

### API 测试

- 放在 `tests/test_api/`
- 使用 FastAPI TestClient
- Mock infrastructure 层
- 覆盖正常/异常/降级场景

---

## 命名规范

### 文件命名

- 模块文件：`snake_case.py`（如 `qdrant_client.py`）
- 测试文件：`test_<module>.py`（如 `test_strategies.py`）
- 脚本文件：`<action>_<target>.py`（如 `upload_rules.py`）

### 类命名

- 数据模型：`PascalCase`（如 `JudgmentResult`）
- 引擎类：`<功能>Engine`（如 `RetrievalEngine`）
- DAO 类：`<表名>DAO`（如 `ReviewTaskDAO`）
- 异常类：`<类型>Error`（如 `VectorStoreError`）

### 函数命名

- 公开方法：`snake_case`（如 `extract_clauses`）
- 私有方法：`_snake_case`（如 `_classify_rules`）
- 常量：`UPPER_SNAKE_CASE`（如 `MAX_CHUNK_LENGTH`）

### 字段命名

- API 请求/响应：`snake_case`（如 `task_id`、`rule_content`）
- 数据库字段：`snake_case`（如 `created_at`、`standard_opinion`）

---

## 完成前检查

在提交代码前，必须确认：

1. **分层依赖**：是否违反单向依赖规则？
2. **不可变上下文**：是否修改了 ReviewContext？
3. **死锁预防**：LLM/Qdrant 调用期间是否持有 DB 连接？
4. **三写一致性**：规则增删改是否同步 MySQL + Qdrant + BM25？
5. **批注倒序**：Word 批注是否按 para_idx 降序插入？
6. **短路保护**：检索管道空集是否立即退出？
7. **异常转换**：是否捕获并转化了第三方异常？
8. **日志脱敏**：是否使用了 `app.core.logger.logger`？
9. **测试覆盖**：是否编写了对应的单元测试？
10. **命名规范**：是否符合 snake_case / PascalCase 规则？

---

## 禁止行为

- ❌ 在 `core` 层导入 `infrastructure` / `engines` / `api`
- ❌ 修改 `ReviewContext` 的字段
- ❌ 在引擎层出现 `if tenant_id == 'v2'`
- ❌ 在 LLM/Qdrant 调用期间持有 DB 连接
- ❌ 正序插入 Word 批注
- ❌ 检索管道空集继续调用下游
- ❌ 抛出原始第三方异常
- ❌ 使用 `print()` 输出日志
- ❌ 在日志中打印 API Key、密码、Token
- ❌ 在 Router 中编写业务逻辑
- ❌ 在 Pipeline 中直接调用 infrastructure 组件
- ❌ 硬编码配置值（应使用 `app/core/config.py`）

---

## 推荐行为

- ✅ 先阅读 `docs/` 下的 5 份设计文档
- ✅ 使用依赖注入传递 infrastructure 组件
- ✅ 使用 `with pool.get_connection()` 管理 DB 连接
- ✅ 使用 `app.core.logger.logger` 记录日志
- ✅ 使用 Pydantic BaseModel 定义数据模型
- ✅ 编写单元测试覆盖核心逻辑
- ✅ 复用已有模式，避免重复造抽象
