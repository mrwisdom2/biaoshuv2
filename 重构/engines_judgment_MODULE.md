# 智能判决引擎 (Intelligent Judgment Engine)

> 目录路径: `app/engines/judgment/`

---

## 1. 模块职责 (Module Responsibilities)

本模块是系统的"中央大脑"。它的唯一使命是：接收检索引擎（Retrieval Engine）送来的高优候选规则集与原文条款，动态组装提示词（Prompt），调用大模型进行逻辑推理，并输出绝对标准化的判决结果。

### 核心架构模式：策略模式 (Strategy Pattern)

为解决 V1 与 V2 模型输出格式割裂（`judgment` vs `is_violation`）以及业务判断逻辑外溢的问题，本模块强制将"如何构建提示词"与"如何解析大模型输出"封装在同一个策略类中。主引擎只负责调度，对具体业务逻辑完全脱敏。

---

## 2. 核心接口与数据流 (Core Interfaces & Data Flow)

### 2.1 引擎主入口 (`engine.py`)

**类名**: `JudgmentEngine`

**核心方法**:

```python
def evaluate(
    self,
    clause_text: str,
    candidates: List[Dict],
    context: ReviewContext
) -> JudgmentResult
```

**职责**:

1. 从 `context` 中读取 `strategy_type`，实例化对应的 Prompt 策略
2. 调用策略生成 Prompt 字符串
3. 调用基础设施层（Infrastructure）的 `LLMClient` 获取原生回复（封装了重试与并发管理）
4. 将原生回复交还给策略进行标准化解析

### 2.2 数据契约约束

- **输入**: `clause_text`（原文）, `candidates`（精排去重后的规则列表）, `ReviewContext`（全局上下文）
- **输出**: 统一标准的 `JudgmentResult`（定义于 `core/schemas.py`），抹平所有业务线差异

```python
class JudgmentResult(BaseModel):
    is_violation: bool      # 是否偏离/违规
    thought: str            # LLM 的推理过程 (统一 analysis/thought)
    matched_rule_id: str    # 触发偏离的规则ID
```

---

## 3. 核心策略组件 (`strategies.py`)

所有策略必须继承 `BasePromptStrategy` 抽象类，实现 `build_prompt()` 和 `parse_response()` 两个接口。

### 策略基类

```python
from abc import ABC, abstractmethod

class BasePromptStrategy(ABC):
    @abstractmethod
    def build_prompt(
        self,
        clause_text: str,
        candidates: List[Dict]
    ) -> tuple[str, str]:
        """构建 (system_prompt, user_prompt) 元组"""
        pass

    @abstractmethod
    def parse_response(self, raw_response: str) -> JudgmentResult:
        """将 LLM 原始回复解析为标准 JudgmentResult"""
        pass
```

---

### 3.1 技术评审双轨策略 (`TechPromptStrategy`)

**对应业务**: V1 技术规范评审 (`StrategyType.TECH`)

**业务逻辑封装**:

- 内部实现"核增审计提醒"与"错误匹配"双轨制
- 通过检查规则 `standard_opinion` 是否包含"核增"字眼，动态决定路由到哪种子提示词模板

**解析兼容**:

- 捕获大模型输出的 JSON
- 将 `judgment="偏离"` / `"需批注"` 映射为 `is_violation=True`，其余映射为 `False`

---

### 3.2 自动化评审引擎策略 (`BizPromptStrategy`)

**对应业务**: V2 商务与合同评审 (`StrategyType.BIZ`)

**核心防呆原则**:

- 强调语义穿透（如 PBA=可利用率）与克制发散
- 明确"以评审意见为唯一准绳"

**解析兼容**:

- 直接提取 JSON 中的 `is_violation`（布尔值）和 `analysis`（推理过程）
- 主动丢弃大模型生成的 `violation_summary`，确保最终修改意见仅来自标准库的 `standard_opinion`，防止大模型幻觉

---

## 4. 策略路由机制

```text
ReviewContext.strategy_type
        │
        ├── StrategyType.TECH ──→ TechPromptStrategy
        │                           (双轨制: 核增审计 + 错误匹配)
        │
        └── StrategyType.BIZ  ──→ BizPromptStrategy
                                    (自动化评审: 语义穿透 + 意见唯一准绳)
```

引擎通过 `context.strategy_type` 动态选择策略实例，**不引入任何 if-else 硬编码分支**。

---

## 5. 架构约束与扩展开发指南 (AI Coding Guidelines)

> **致 AI 编程助手的严格指令：**

1. **引擎不可知论**: `JudgmentEngine` 的代码中绝对禁止出现任何类似 `if context.tenant_id == 'v2'` 或处理特定 JSON 键名（如 `analysis`）的逻辑。所有脏活累活必须在 `strategies.py` 中消化

2. **JSON 解析防崩溃**: `parse_response` 方法必须具备极强的容错能力。在解析大模型返回的非标准 JSON 或 Markdown 代码块（如 ````json ... ````）时，必须能通过正则提取有效 JSON 片段。解析失败时，返回 `is_violation=False` 的默认安全结果，并记录原始文本到日志以供排查

3. **新增业务线**: 若未来引入 V3 规则库，只需在 `strategies.py` 中新增 `V3PromptStrategy`，并在 `core/context.py` 的枚举中注册即可，原有管线无需修改一行代码

4. **Prompt 构建规范**:
   - System Prompt 中必须包含明确的角色定义和输出格式约束
   - User Prompt 中只包含原文条款和候选规则信息，不夹带任何业务判断逻辑
   - 必须要求 LLM 以 JSON 格式输出，并在 Prompt 中给出示例格式

5. **并发安全**: `JudgmentEngine` 本身必须是无状态的，策略实例不得持有跨请求的可变状态，以支持 `ThreadPoolExecutor` 并发调用
