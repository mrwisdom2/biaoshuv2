"""
全局流转数据结构 (Data Transfer Objects)

定义系统内部各引擎之间交接棒的标准 Pydantic 模型。
所有跨引擎的数据传递必须使用本模块中定义的模型。
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class DocumentAnchor(BaseModel):
    """
    物理坐标锚点 — 用于 O(1) 极速批注定位

    取代旧版的模糊匹配（SequenceMatcher），一切定位基于整型索引。
    """

    # 锚点类型: 'paragraph' | 'table'
    anchor_type: str

    # 段落索引 (段落模式)
    para_idx: int = -1

    # 表格索引 (表格模式)
    table_idx: int = -1

    # 行索引 (表格模式)
    row_idx: int = -1

    # 列索引 (表格模式)
    col_idx: int = -1

    # 单元格内段落索引
    cell_para_idx: int = 0


class Clause(BaseModel):
    """
    基础处理单元 — 文档中一个独立的文本条款

    每个 Clause 绑定一个 DocumentAnchor，用于后续精准定位。
    """

    # 唯一标识 (格式: clause_{index} 或 table_{t}_{r}_{c}_{p})
    clause_id: str

    # 文本内容 (字符串值拷贝，不持有 Run/Paragraph 引用)
    text: str

    # 绑定的物理坐标对象
    anchor: DocumentAnchor


class JudgmentResult(BaseModel):
    """
    标准判决结果 — 抹平 V1/V2 Prompt 输出格式差异

    V1 的 `judgment="偏离"` 和 V2 的 `is_violation=true`
    在此统一归一化。
    """

    # 是否偏离/违规
    is_violation: bool = False

    # LLM 的推理过程 (统一 V1 的 thought 和 V2 的 analysis)
    thought: str = ""

    # 触发偏离的规则 ID
    matched_rule_id: Optional[str] = None

    # 匹配到的标准意见 (来自规则库的 standard_opinion)
    matched_opinion: Optional[str] = None


class RiskItem(BaseModel):
    """
    风险项 — 流水线中收集的需要批注的条目

    由 Pipeline 在检索+判决循环中产生，交给 AnnotationEngine 处理。
    """

    # 对应的原文条款
    clause: Clause

    # 判决结果
    judgment: JudgmentResult

    # 最终要写入文档的修改意见文本
    annotation_text: str = ""


class PipelineStats(BaseModel):
    """
    管线统计打点 — 记录每阶段的漏斗数据

    用于可观测性和调试。
    """

    # 总条款数
    total_clauses: int = 0

    # 召回命中条款数 (至少有一条候选规则的条款)
    recall_hit: int = 0

    # 召回规则总条次 (所有条款召回的规则总数)
    recall_rules: int = 0

    # 门控拦截条款数 (相似度门控过滤掉的条款)
    gated_skip: int = 0

    # 精排通过条款数
    rerank_pass: int = 0

    # 精排通过规则条次
    rerank_rules: int = 0

    # 去重移除规则条次
    dedup_removed: int = 0

    # LLM 判决条款数
    llm_judged: int = 0

    # LLM 判定偏离条款数
    llm_deviate: int = 0
