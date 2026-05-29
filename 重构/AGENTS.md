# 项目协作规则 (AI Coding Agent Guidelines)

> 本文件是 AI 编程助手的**执行入口与硬约束手册**。在开始编码前，必须先阅读本文件引用的架构文档。

---

## 必读文档 (Required Reading)

在修改任何代码之前，必须先阅读以下文档：

| 优先级 | 文档 | 路径 | 内容 |
|--------|------|------|------|
| 1 | 全局架构蓝图 | `ARCHITECTURE.md` | 系统边界、目录职责、数据流向 |
| 2 | 核心共享层 | `core_MODULE.md` | 数据契约、不可变上下文、全局常量 |
| 3 | 编排层 | `orchestration_MODULE.md` | 流水线调度、状态机 |
| 4 | 文档引擎 | `engines_document_MODULE.md` | Word 解析、物理锚点、倒序批注 |
| 5 | 检索引擎 | `engines_retrieval_MODULE.md` | 管道与过滤器、混合检索 |
| 6 | 判决引擎 | `engines_judgment_MODULE.md` | 策略模式、Prompt 构建 |
| 7 | 基础设施层 | `infrastructure_MODULE.md` | DB、向量库、LLM 客户端 |

---

## 硬性规则 (Hard Rules)

### 架构层级约束

- `core/` 为最底层，**零外部依赖**，禁止 import `engines/`、`infrastructure/`、`orchestration/`
- `infrastructure/` 禁止 import `engines/` 或 `orchestration/`
- `engines/` 通过 `infrastructure/` 访问外部资源，禁止直接操作 DB/Qdrant/LLM API
- `orchestration/` 只负责调度引擎，**不包含任何业务逻辑**
- `api/` 和 `worker.py` 为系统入口，负责请求接收与任务生命周期管理

### 数据安全约束

- **不可变上下文**: `ReviewContext` 为 `@dataclass(frozen=True)`，全管线只读透传，禁止在任何层修改其字段
- **禁止业务穿透**: `orchestration/pipeline.py` 中不允许出现 `context.strategy_type` 或 `context.tenant_id` 的判断逻辑
- **禁止硬编码租户**: 任何模块中禁止出现 `if tenant_id == 'v2'` 这类写法，所有路由逻辑收拢在 `ReviewContextFactory`

### 资源安全约束

- **防死锁铁律**: 严禁在持有 DB 连接的上下文中发起 LLM 请求或 Qdrant 检索
- **日志脱敏**: 禁止将 `API_KEY`、数据库密码打印到日志
- **资源释放**: 所有涉及文件句柄、网络会话、DB 连接的操作必须使用上下文管理器 (`with ...`)

### 参数管理约束

- **禁止魔术数字**: 所有阈值、Top-K、超时等超参数必须定义在 `core/constants.py` 中
- **参数读取**: 引擎和过滤器中必须从 `RetrievalConfig` / `PipelineConfig` / `DocumentConfig` 读取参数

---

## 后端实现规则 (Backend Implementation Rules)

### 分层职责

| 层 | 职责 | 禁止事项 |
|----|------|---------|
| **API Router** | 处理 HTTP 输入输出，写入待处理任务 | 不承载业务编排 |
| **Worker** | 轮询任务，初始化 Context，调用 Pipeline | 不直接操作引擎细节 |
| **Pipeline** | 按顺序调度引擎，管理状态机和统计打点 | 不包含业务判断 |
| **Engine** | 执行具体的检索/判决/批注逻辑 | 不直接调用基础设施 |
| **Infrastructure** | 封装所有外部 IO（DB/向量库/LLM/OSS） | 不包含业务术语 |

### 异常处理

- 底层第三方异常必须在 `infrastructure/` 层被捕获并转化为系统标准异常
- `pipeline.execute()` 必须包裹在顶层 `try...except` 中，异常转化为 `failed` 状态
- 批注引擎中单个批注失败必须 `continue`，不允许导致整个任务崩溃

### 并发模型

- LLM 判决使用 `ThreadPoolExecutor`，并发上限 20
- Worker 通过 `FOR UPDATE SKIP LOCKED` 抢占任务
- BM25 全量同步使用跨进程文件锁保护

---

## 扩展开发指南 (Extension Guide)

### 新增业务线 (如 V3 规则库)

1. 在 `core/context.py` 的 `StrategyType` 枚举中注册新类型
2. 在 `engines/judgment/strategies.py` 中新增对应的 `V3PromptStrategy`
3. 在 `ReviewContextFactory` 的路由映射表中添加新映射
4. 原有管线代码**无需修改**

### 新增检索过滤器

1. 在 `engines/retrieval/filters.py` 中继承 `BaseFilter` 抽象类
2. 实现 `process(self, candidates, clause_text, context)` 方法
3. 将新 Filter 注册到引擎的流水线数组中
4. `engine.py` 的核心循环**无需修改**

### 新增批注类型

1. 在 `engines/document/annotator.py` 中新增独立方法
2. 不得修改现有的 Run 拆分核心逻辑

---

## 完成前检查 (Pre-Completion Checklist)

在提交代码前，必须确认：

- [ ] 没有在任何引擎或编排层中硬编码租户/业务类型判断
- [ ] 所有新增的阈值参数已提取到 `core/constants.py`
- [ ] 新增的共享数据模型已在 `core/schemas.py` 中定义
- [ ] DB 连接在 LLM/Qdrant 调用前已释放
- [ ] 批注写入逻辑已被 `try...except` 保护
- [ ] 日志中没有泄露 API_KEY 或密码
- [ ] 新增的过滤器/策略继承了正确的抽象基类
- [ ] `ReviewContext` 仍然保持 `frozen=True`
