"""
全局流转数据结构 (Data Transfer Objects)

定义系统内部各引擎之间交接棒的标准 Pydantic 模型。
所有跨引擎的数据传递必须使用本模块中定义的模型。
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, computed_field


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

    # 跳过后续指纹去重标记 (合并产生的 RiskItem 设置此标记)
    skip_dedup: bool = False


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

    # 相邻 chunk 合并次数
    dedup_merged: int = 0

    # 非相邻的指纹去重丢弃次数
    dedup_discarded: int = 0

    @computed_field  # type: ignore[prop-decorator]
    @property
    def dedup_removed(self) -> int:
        """向后兼容: dedup_merged + dedup_discarded (deprecated)"""
        return self.dedup_merged + self.dedup_discarded

    # LLM 判决条款数
    llm_judged: int = 0

    # LLM 判定偏离条款数
    llm_deviate: int = 0

    # 处理失败的条款数
    error_count: int = 0

    # 错误详情列表，每条含 clause_id 和 error 信息
    errors: list[dict[str, str]] = []


# ── 诊断模块数据结构 ─────────────────────────────────────────


class DiagnosisStage(str, Enum):
    """
    诊断阶段枚举 — 条款在流水线中经历的每个检查点

    每个阶段记录通过/拦截状态，用于逐阶段归因分析。
    """

    # 文档解析阶段 (条款是否被提取)
    PARSED = "PARSED"

    # 混合检索阶段 (是否有候选规则召回)
    RETRIEVED = "RETRIEVED"

    # 相似度门控 (是否通过)
    GATE_PASSED = "GATE_PASSED"

    # MMR 多样性过滤 (是否保留)
    MMR_PASSED = "MMR_PASSED"

    # CrossEncoder 精排 (是否通过)
    CROSS_PASSED = "CROSS_PASSED"

    # 观点去重 (是否保留)
    DEDUP_PASSED = "DEDUP_PASSED"

    # LLM 判决 (是否判定为偏离)
    LLM_JUDGED = "LLM_JUDGED"

    # 标注阶段 (是否成功标注)
    ANNOTATED = "ANNOTATED"


class MissReason(str, Enum):
    """
    归因原因分类枚举 — 条款未被检出的具体原因

    每个值对应流水线中一个具体的失败/拦截点。
    """

    # 条款未被解析提取
    NOT_PARSED = "NOT_PARSED"

    # 检索未召回任何候选规则
    NO_RECALL = "NO_RECALL"

    # 相似度门控拦截 (vector_score 低于阈值)
    GATE_BLOCKED = "GATE_BLOCKED"

    # MMR 多样性过滤淘汰
    MMR_REMOVED = "MMR_REMOVED"

    # CrossEncoder 精排拦截 (cross_score 低于阈值)
    CROSS_BLOCKED = "CROSS_BLOCKED"

    # 观点去重合并
    DEDUP_REMOVED = "DEDUP_REMOVED"

    # LLM 判定不违规 (false negative)
    LLM_NO_VIOLATION = "LLM_NO_VIOLATION"

    # LLM 调用失败 (超时/API 错误)
    LLM_ERROR = "LLM_ERROR"

    # 标注写入失败
    ANNOTATION_FAILED = "ANNOTATION_FAILED"


class StageResult(BaseModel):
    """
    单阶段结果 — 记录条款在某个诊断阶段的通过/拦截状态
    """

    # 阶段名称
    stage: DiagnosisStage

    # 是否通过 (True=通过, False=拦截)
    passed: bool

    # 阶段详情 (关键分数、阈值、候选数量等)
    detail: dict = Field(default_factory=dict)


class DiagnosisTrace(BaseModel):
    """
    诊断追踪记录 — 单个条款在全流水线中的逐阶段流转状态

    用于定位应审未审条款的具体遗漏原因。
    """

    # 条款 ID
    clause_id: str

    # 条款文本
    clause_text: str

    # 各阶段流转结果 (按执行顺序排列)
    stage_results: list[StageResult] = Field(default_factory=list)

    # 最终归因原因 (None 表示正常检出)
    miss_reason: Optional[MissReason] = None

    # 归因详情描述 (包含具体分数、阈值等)
    miss_detail: Optional[str] = None


class ExpectedFinding(BaseModel):
    """
    预期检出项 — 用户指定的"应被检出"的条款

    用于与实际检出结果对比，定位遗漏。
    """

    # 条款关键文本片段 (用于模糊匹配)
    clause_keyword: str

    # 期望匹配的规则 ID
    expected_rule_id: str

    # 描述 (此条款应被检出的原因说明)
    description: str = ""


class DiagnosisReport(BaseModel):
    """
    诊断报告 — 完整的应审未审分析结果

    包含总体统计、遗漏归因、成功检出、未匹配预期项、全部追踪记录。
    """

    # 总体统计 (total_clauses, detected, missed, 各 MissReason 计数)
    summary: dict = Field(default_factory=dict)

    # 未检出条款的详细归因列表
    missed_findings: list[dict] = Field(default_factory=list)

    # 成功检出的条款列表
    matched_findings: list[dict] = Field(default_factory=list)

    # 无法在解析结果中匹配的预期项
    unmatched_expectations: list[dict] = Field(default_factory=list)

    # 所有条款的完整追踪记录
    all_traces: list[DiagnosisTrace] = Field(default_factory=list)
