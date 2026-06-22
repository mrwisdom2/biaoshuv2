"""
诊断管线单元测试

覆盖 DiagnosisPipeline 的各种遗漏场景:
- 解析遗漏 (4.1)
- 检索无召回 (4.2)
- 相似度门控拦截 (4.3)
- MMR 淘汰 (4.4)
- CrossEncoder 拦截 (4.5)
- 观点去重 (4.6)
- LLM 误判 (4.7)
- LLM 调用失败 (4.8)
- 全阶段通过正向 (4.9)
- 预期结果对比 (4.10)

运行方式:
    pytest tests/test_unit/test_diagnosis_pipeline.py -v
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from app.core.context import ReviewContext, StrategyType
from app.core.schemas import (
    Clause,
    DiagnosisReport,
    DiagnosisStage,
    DiagnosisTrace,
    DocumentAnchor,
    ExpectedFinding,
    JudgmentResult,
    MissReason,
    StageResult,
)
from app.engines.diagnosis.pipeline import DiagnosisPipeline
from app.engines.retrieval.filters import BaseFilter


# ── Mock 过滤器 ──────────────────────────────────────────────
# 类名必须与 DiagnosisPipeline._FILTER_STAGE_MAP 中的键一致


class SimilarityGateFilter(BaseFilter):
    """Mock 相似度门控过滤器"""

    def __init__(self, block: bool = False):
        self._block = block

    def process(self, candidates, clause_text, context):
        if self._block:
            return []
        return candidates


class MMRFilter(BaseFilter):
    """Mock MMR 过滤器"""

    def __init__(self, block: bool = False):
        self._block = block

    def process(self, candidates, clause_text, context):
        if self._block:
            return []
        return candidates


class CrossEncoderFilter(BaseFilter):
    """Mock CrossEncoder 过滤器"""

    def __init__(self, block: bool = False):
        self._block = block

    def process(self, candidates, clause_text, context):
        if self._block:
            return []
        return candidates


class OpinionDeduplicator(BaseFilter):
    """Mock 观点去重过滤器"""

    def __init__(self, block: bool = False):
        self._block = block

    def process(self, candidates, clause_text, context):
        if self._block:
            return []
        return candidates


# ── Fixtures ─────────────────────────────────────────────────


def _make_clause(clause_id: str = "clause_0", text: str = "测试条款文本") -> Clause:
    """创建测试条款"""
    return Clause(
        clause_id=clause_id,
        text=text,
        anchor=DocumentAnchor(anchor_type="paragraph", para_idx=0),
    )


def _make_context() -> ReviewContext:
    """创建测试上下文"""
    return ReviewContext(
        tenant_id="default",
        lib_type="technical",
        db_table="standard_rule",
        qdrant_collection="rules_tech",
        bm25_index_key="bm25_tech",
        stopwords_path="hit_stopwords.txt",
        strategy_type=StrategyType.TECH,
    )


def _make_candidates(count: int = 3) -> list[dict[str, Any]]:
    """创建模拟候选规则列表"""
    return [
        {
            "rule_id": f"RULE-{i:03d}",
            "vector_score": 0.85 - i * 0.05,
            "rrf_score": 0.03 - i * 0.005,
            "bm25_score": 0.5,
            "cross_score": 0.8,
            "payload": {
                "rule_id": f"RULE-{i:03d}",
                "rule_content": f"规则内容 {i}",
                "standard_opinion": f"标准意见 {i}",
                "rectification_guidance": f"整改指导 {i}",
            },
        }
        for i in range(count)
    ]


def _make_pipeline(
    clauses: list[Clause] | None = None,
    candidates: list[dict[str, Any]] | None = None,
    judgment_result: JudgmentResult | None = None,
    judgment_error: Exception | None = None,
    filters: list[BaseFilter] | None = None,
) -> DiagnosisPipeline:
    """
    创建配置好的 DiagnosisPipeline

    Args:
        clauses: DocumentEngine.extract_clauses 返回的条款列表
        candidates: HybridRetriever.retrieve 返回的候选规则
        judgment_result: JudgmentEngine.evaluate 返回的判决结果
        judgment_error: JudgmentEngine.evaluate 抛出的异常
        filters: 自定义过滤器列表
    """
    doc_engine = MagicMock()
    doc_obj = MagicMock()
    doc_engine.extract_clauses.return_value = (doc_obj, clauses or [])

    retriever = MagicMock()
    retriever.retrieve.return_value = candidates or []

    judgment_engine = MagicMock()
    if judgment_error:
        judgment_engine.evaluate.side_effect = judgment_error
    else:
        judgment_engine.evaluate.return_value = judgment_result or JudgmentResult()

    annotator_engine = MagicMock()
    # 配置 _merge_adjacent_risks mock: 默认原样返回输入列表 (模拟无合并)
    annotator_engine._merge_adjacent_risks.side_effect = lambda risks: risks

    if filters is None:
        filters = [
            SimilarityGateFilter(),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]

    return DiagnosisPipeline(
        doc_engine=doc_engine,
        hybrid_retriever=retriever,
        judgment_engine=judgment_engine,
        annotator_engine=annotator_engine,
        filters=filters,  # 使用 mock 过滤器避免加载真实 CrossEncoder 模型
    )


def _execute_pipeline(pipeline: DiagnosisPipeline, **kwargs) -> DiagnosisReport:
    """执行管线并返回报告 (跳过文件写入)"""
    # Mock _write_report 避免文件系统操作
    pipeline._write_report = MagicMock(return_value="/fake/path.json")

    defaults = {
        "task_id": "test-task-001",
        "file_path": "/fake/test.docx",
        "context": _make_context(),
    }
    defaults.update(kwargs)

    return pipeline.execute(**defaults)


# ── 4.1 解析遗漏场景 ─────────────────────────────────────────


class TestParseMiss:
    """解析遗漏: DocumentEngine 返回空条款列表"""

    def test_empty_clauses_produces_empty_report(self):
        """DocumentEngine 返回空条款列表时，报告应为空"""
        pipeline = _make_pipeline(clauses=[])
        report = _execute_pipeline(pipeline)

        assert report.summary["total_clauses"] == 0
        assert report.summary["detected"] == 0
        assert report.summary["missed"] == 0
        assert report.summary["merged_risks"] == 0
        assert report.all_traces == []

    def test_empty_clauses_no_miss_reasons(self):
        """无条款时不应有任何归因"""
        pipeline = _make_pipeline(clauses=[])
        report = _execute_pipeline(pipeline)

        assert report.missed_findings == []
        assert report.matched_findings == []
        assert report.unmatched_expectations == []


# ── 4.2 检索无召回场景 ────────────────────────────────────────


class TestNoRecall:
    """检索无召回: HybridRetriever 返回空列表"""

    def test_no_recall_miss_reason(self):
        """检索返回空列表时，miss_reason 应为 NO_RECALL"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=[],  # 检索无召回
        )
        report = _execute_pipeline(pipeline)

        assert len(report.all_traces) == 1
        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.NO_RECALL
        assert trace.clause_id == "clause_0"

    def test_no_recall_stage_results(self):
        """NO_RECALL 场景的 stage_results 应仅包含 PARSED 和 RETRIEVED"""
        clause = _make_clause()
        pipeline = _make_pipeline(clauses=[clause], candidates=[])
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        stage_names = [sr.stage for sr in trace.stage_results]

        assert DiagnosisStage.PARSED in stage_names
        assert DiagnosisStage.RETRIEVED in stage_names
        # 不应有后续阶段
        assert DiagnosisStage.GATE_PASSED not in stage_names
        assert DiagnosisStage.LLM_JUDGED not in stage_names

    def test_no_recall_retrieved_stage_blocked(self):
        """RETRIEVED 阶段应标记为 blocked"""
        clause = _make_clause()
        pipeline = _make_pipeline(clauses=[clause], candidates=[])
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        retrieved_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.RETRIEVED
        )
        assert retrieved_stage.passed is False
        assert retrieved_stage.detail["count"] == 0

    def test_no_recall_summary(self):
        """汇总统计应正确反映遗漏"""
        clause = _make_clause()
        pipeline = _make_pipeline(clauses=[clause], candidates=[])
        report = _execute_pipeline(pipeline)

        assert report.summary["total_clauses"] == 1
        assert report.summary["detected"] == 0
        assert report.summary["missed"] == 1
        assert report.summary["merged_risks"] == 0
        assert report.summary.get("NO_RECALL") == 1


# ── 4.3 相似度门控拦截场景 ────────────────────────────────────


class TestGateBlocked:
    """相似度门控拦截: SimilarityGateFilter 返回空列表"""

    def test_gate_blocked_miss_reason(self):
        """门控拦截时，miss_reason 应为 GATE_BLOCKED"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(block=True),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.GATE_BLOCKED

    def test_gate_blocked_miss_detail_contains_score_info(self):
        """GATE_BLOCKED 的 miss_detail 应包含 top1_score 和 threshold 信息"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(block=True),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_detail is not None
        # miss_detail 应包含门控相关描述
        assert "门控" in trace.miss_detail or "threshold" in trace.miss_detail.lower()

    def test_gate_blocked_stage_results(self):
        """GATE_BLOCKED 应记录 PARSED、RETRIEVED(passed)、GATE_PASSED(blocked)"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(block=True),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        stage_names = [sr.stage for sr in trace.stage_results]

        assert DiagnosisStage.PARSED in stage_names
        assert DiagnosisStage.RETRIEVED in stage_names
        assert DiagnosisStage.GATE_PASSED in stage_names
        # 门控后不应有 MMR 阶段
        assert DiagnosisStage.MMR_PASSED not in stage_names

        gate_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.GATE_PASSED
        )
        assert gate_stage.passed is False


# ── 4.4 MMR 淘汰场景 ─────────────────────────────────────────


class TestMMRRemoved:
    """MMR 淘汰: MMRFilter 返回空列表"""

    def test_mmr_removed_miss_reason(self):
        """MMR 淘汰时，miss_reason 应为 MMR_REMOVED"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(block=True),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.MMR_REMOVED

    def test_mmr_removed_stages_include_gate_passed(self):
        """MMR_REMOVED 场景中，GATE_PASSED 应为 passed"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(block=True),
            CrossEncoderFilter(),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        gate_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.GATE_PASSED
        )
        assert gate_stage.passed is True

        mmr_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.MMR_PASSED
        )
        assert mmr_stage.passed is False


# ── 4.5 CrossEncoder 拦截场景 ────────────────────────────────


class TestCrossBlocked:
    """CrossEncoder 拦截: CrossEncoderFilter 返回空列表"""

    def test_cross_blocked_miss_reason(self):
        """CrossEncoder 拦截时，miss_reason 应为 CROSS_BLOCKED"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(),
            CrossEncoderFilter(block=True),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.CROSS_BLOCKED

    def test_cross_blocked_stages_order(self):
        """CROSS_BLOCKED 场景的阶段顺序应正确"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(),
            CrossEncoderFilter(block=True),
            OpinionDeduplicator(),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        stage_names = [sr.stage for sr in trace.stage_results]

        assert stage_names == [
            DiagnosisStage.PARSED,
            DiagnosisStage.RETRIEVED,
            DiagnosisStage.GATE_PASSED,
            DiagnosisStage.MMR_PASSED,
            DiagnosisStage.CROSS_PASSED,
        ]

        cross_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.CROSS_PASSED
        )
        assert cross_stage.passed is False


# ── 4.6 观点去重场景 ──────────────────────────────────────────


class TestDedupRemoved:
    """观点去重: OpinionDeduplicator 返回空列表"""

    def test_dedup_removed_miss_reason(self):
        """观点去重时，miss_reason 应为 DEDUP_REMOVED"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(block=True),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.DEDUP_REMOVED

    def test_dedup_removed_all_prior_stages_passed(self):
        """DEDUP_REMOVED 场景中，前面所有阶段应通过"""
        clause = _make_clause()
        filters = [
            SimilarityGateFilter(),
            MMRFilter(),
            CrossEncoderFilter(),
            OpinionDeduplicator(block=True),
        ]
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(3),
            filters=filters,
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        for sr in trace.stage_results:
            if sr.stage != DiagnosisStage.DEDUP_PASSED:
                assert sr.passed is True, f"阶段 {sr.stage} 应为 passed"

        dedup_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.DEDUP_PASSED
        )
        assert dedup_stage.passed is False


# ── 4.7 LLM 误判场景 ─────────────────────────────────────────


class TestLLMNoViolation:
    """LLM 误判: JudgmentEngine 返回 is_violation=false"""

    def test_llm_no_violation_miss_reason(self):
        """LLM 判定不违规时，miss_reason 应为 LLM_NO_VIOLATION"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=False,
                thought="该条款内容合理，未发现违规之处。",
            ),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.LLM_NO_VIOLATION

    def test_llm_no_violation_detail_contains_thought(self):
        """LLM_NO_VIOLATION 的 miss_detail 应包含 thought 内容"""
        clause = _make_clause()
        thought_text = "该条款内容合理，未发现违规之处。"
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=False,
                thought=thought_text,
            ),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_detail is not None
        assert "合理" in trace.miss_detail or "未违规" in trace.miss_detail or thought_text[:20] in trace.miss_detail

    def test_llm_no_violation_stage_result(self):
        """LLM_NO_VIOLATION 的 LLM_JUDGED 阶段应标记 blocked"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=False,
                thought="合理",
            ),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        llm_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.LLM_JUDGED
        )
        assert llm_stage.passed is False
        assert llm_stage.detail.get("is_violation") is False


# ── 4.8 LLM 调用失败场景 ─────────────────────────────────────


class TestLLMError:
    """LLM 调用失败: JudgmentEngine 抛出异常"""

    def test_llm_error_miss_reason(self):
        """LLM 抛异常时，miss_reason 应为 LLM_ERROR"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_error=TimeoutError("LLM API 超时"),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason == MissReason.LLM_ERROR

    def test_llm_error_detail_contains_error_info(self):
        """LLM_ERROR 的 miss_detail 应包含异常类型和错误信息"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_error=TimeoutError("LLM API 超时"),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_detail is not None
        assert "TimeoutError" in trace.miss_detail
        assert "超时" in trace.miss_detail

    def test_llm_error_stage_result(self):
        """LLM_ERROR 的 LLM_JUDGED 阶段应标记 blocked 并包含 error"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_error=RuntimeError("API 调用失败"),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        llm_stage = next(
            sr for sr in trace.stage_results if sr.stage == DiagnosisStage.LLM_JUDGED
        )
        assert llm_stage.passed is False
        assert "error" in llm_stage.detail


# ── 4.9 全阶段通过正向场景 ────────────────────────────────────


class TestAllPass:
    """全阶段通过: 所有阶段正常，LLM 返回 is_violation=true"""

    def test_all_pass_no_miss_reason(self):
        """全部通过时，miss_reason 应为 None"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="该条款存在偏离",
                matched_rule_id="RULE-000",
                matched_opinion="需要修改",
            ),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        assert trace.miss_reason is None
        assert trace.miss_detail is None

    def test_all_pass_summary(self):
        """全部通过时，统计应正确"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="偏离",
                matched_rule_id="RULE-000",
            ),
        )
        report = _execute_pipeline(pipeline)

        assert report.summary["total_clauses"] == 1
        assert report.summary["detected"] == 1
        assert report.summary["missed"] == 0
        assert "merged_risks" in report.summary

    def test_all_pass_stages(self):
        """全部通过时，应包含 PARSED、RETRIEVED、各 Filter 阶段和 LLM_JUDGED"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="偏离",
                matched_rule_id="RULE-000",
            ),
        )
        report = _execute_pipeline(pipeline)

        trace = report.all_traces[0]
        stage_names = [sr.stage for sr in trace.stage_results]

        assert DiagnosisStage.PARSED in stage_names
        assert DiagnosisStage.RETRIEVED in stage_names
        assert DiagnosisStage.GATE_PASSED in stage_names
        assert DiagnosisStage.MMR_PASSED in stage_names
        assert DiagnosisStage.CROSS_PASSED in stage_names
        assert DiagnosisStage.DEDUP_PASSED in stage_names
        assert DiagnosisStage.LLM_JUDGED in stage_names

        # 所有阶段应为 passed
        for sr in trace.stage_results:
            assert sr.passed is True, f"阶段 {sr.stage} 应为 passed"

    def test_multiple_clauses_mixed_results(self):
        """多个条款混合场景: 部分通过，部分被拦截"""
        clause1 = _make_clause("clause_0", "条款A")
        clause2 = _make_clause("clause_1", "条款B")

        doc_engine = MagicMock()
        doc_engine.extract_clauses.return_value = (MagicMock(), [clause1, clause2])

        retriever = MagicMock()
        # clause1 有候选, clause2 无候选
        retriever.retrieve.side_effect = [_make_candidates(2), []]

        judgment_engine = MagicMock()
        judgment_engine.evaluate.return_value = JudgmentResult(
            is_violation=True,
            thought="偏离",
            matched_rule_id="RULE-000",
        )

        ann_engine = MagicMock()
        ann_engine._merge_adjacent_risks.side_effect = lambda risks: risks

        pipeline = DiagnosisPipeline(
            doc_engine=doc_engine,
            hybrid_retriever=retriever,
            judgment_engine=judgment_engine,
            annotator_engine=ann_engine,
            filters=[
                SimilarityGateFilter(),
                MMRFilter(),
                CrossEncoderFilter(),
                OpinionDeduplicator(),
            ],
        )
        report = _execute_pipeline(pipeline)

        assert len(report.all_traces) == 2
        assert report.all_traces[0].miss_reason is None
        assert report.all_traces[1].miss_reason == MissReason.NO_RECALL
        assert report.summary["detected"] == 1
        assert report.summary["missed"] == 1


# ── merged_risks 统计 ────────────────────────────────────────────


class TestMergedRisksSummary:
    """merged_risks 字段在 summary 中的统计验证"""

    def test_merged_risks_field_exists(self):
        """summary 应始终包含 merged_risks 字段"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="偏离",
                matched_rule_id="RULE-000",
            ),
        )
        report = _execute_pipeline(pipeline)

        assert "merged_risks" in report.summary
        assert isinstance(report.summary["merged_risks"], int)

    def test_merged_risks_positive_count(self):
        """模拟合并场景: annotator 返回更少的 risks → merged_risks > 0"""
        clause1 = _make_clause("clause_0", "条款A")
        clause2 = _make_clause("clause_1", "条款B")

        doc_engine = MagicMock()
        doc_engine.extract_clauses.return_value = (MagicMock(), [clause1, clause2])

        retriever = MagicMock()
        retriever.retrieve.return_value = _make_candidates(2)

        judgment_engine = MagicMock()
        judgment_engine.evaluate.return_value = JudgmentResult(
            is_violation=True,
            thought="偏离",
            matched_rule_id="RULE-000",
        )

        ann_engine = MagicMock()
        # 模拟合并: 2 条 risk → 合并后只剩 1 条
        ann_engine._merge_adjacent_risks.side_effect = lambda risks: risks[:1] if len(risks) > 1 else risks

        pipeline = DiagnosisPipeline(
            doc_engine=doc_engine,
            hybrid_retriever=retriever,
            judgment_engine=judgment_engine,
            annotator_engine=ann_engine,
            filters=[
                SimilarityGateFilter(),
                MMRFilter(),
                CrossEncoderFilter(),
                OpinionDeduplicator(),
            ],
        )
        report = _execute_pipeline(pipeline)

        # 2 detected, merge 后剩 1 → merged_risks = 2 - 1 = 1
        assert report.summary["merged_risks"] == 1

    def test_merged_risks_zero_when_no_merges(self):
        """无合并时 merged_risks 应为 0"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=[],  # NO_RECALL → 0 detected risks
        )
        report = _execute_pipeline(pipeline)

        assert report.summary["merged_risks"] == 0


# ── 4.10 预期结果对比功能 ─────────────────────────────────────


class TestExpectedFindings:
    """预期结果对比: 提供 expected_findings 验证 missed/matched/unmatched"""

    def test_matched_finding(self):
        """预期条款被检出时，应出现在 matched_findings"""
        clause_text = "变压器应满足IP54防护等级要求"
        clause = _make_clause("clause_0", clause_text)
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="偏离",
                matched_rule_id="TECH-001",
            ),
        )
        report = _execute_pipeline(
            pipeline,
            expected_findings=[
                ExpectedFinding(
                    clause_keyword=clause_text,  # 使用完整条款文本确保 ratio >= 0.8
                    expected_rule_id="TECH-001",
                    description="此条款应被检出",
                ),
            ],
        )

        assert len(report.matched_findings) == 1
        assert report.matched_findings[0]["expected_rule_id"] == "TECH-001"
        assert report.matched_findings[0]["clause_id"] == "clause_0"

    def test_missed_finding(self):
        """预期条款未被检出时，应出现在 missed_findings 并包含归因"""
        clause_text = "变压器应满足IP54防护等级要求"
        clause = _make_clause("clause_0", clause_text)
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=[],  # 无召回 → NO_RECALL
        )
        report = _execute_pipeline(
            pipeline,
            expected_findings=[
                ExpectedFinding(
                    clause_keyword=clause_text,  # 使用完整条款文本确保 ratio >= 0.8
                    expected_rule_id="TECH-001",
                    description="此条款应被 TECH-001 检出",
                ),
            ],
        )

        assert len(report.missed_findings) == 1
        missed = report.missed_findings[0]
        assert missed["expected_rule_id"] == "TECH-001"
        assert missed["miss_reason"] == "NO_RECALL"
        assert "stage_results" in missed

    def test_unmatched_expectation(self):
        """预期条款无法在解析结果中匹配时，应出现在 unmatched_expectations"""
        clause = _make_clause("clause_0", "完全不相关的文本内容")
        pipeline = _make_pipeline(clauses=[clause], candidates=[])
        report = _execute_pipeline(
            pipeline,
            expected_findings=[
                ExpectedFinding(
                    clause_keyword="变压器防护等级IP54",
                    expected_rule_id="TECH-999",
                    description="无法匹配的条款",
                ),
            ],
        )

        assert len(report.unmatched_expectations) == 1
        unmatched = report.unmatched_expectations[0]
        assert unmatched["expected_rule_id"] == "TECH-999"
        assert unmatched["reason"] == MissReason.NOT_PARSED.value

    def test_mixed_expected_findings(self):
        """混合场景: 部分 matched, 部分 missed, 部分 unmatched"""
        clause1 = _make_clause("clause_0", "变压器应满足IP54防护等级要求")
        clause2 = _make_clause("clause_1", "质保期为5年")

        doc_engine = MagicMock()
        doc_engine.extract_clauses.return_value = (MagicMock(), [clause1, clause2])

        retriever = MagicMock()
        retriever.retrieve.side_effect = [
            _make_candidates(2),  # clause1 有候选
            [],  # clause2 无候选
        ]

        judgment_engine = MagicMock()
        judgment_engine.evaluate.return_value = JudgmentResult(
            is_violation=True,
            thought="偏离",
            matched_rule_id="TECH-001",
        )

        ann_engine = MagicMock()
        ann_engine._merge_adjacent_risks.side_effect = lambda risks: risks

        pipeline = DiagnosisPipeline(
            doc_engine=doc_engine,
            hybrid_retriever=retriever,
            judgment_engine=judgment_engine,
            annotator_engine=ann_engine,
            filters=[
                SimilarityGateFilter(),
                MMRFilter(),
                CrossEncoderFilter(),
                OpinionDeduplicator(),
            ],
        )

        report = _execute_pipeline(
            pipeline,
            expected_findings=[
                ExpectedFinding(
                    clause_keyword="变压器应满足IP54防护等级要求",  # 完整条款文本确保 ratio >= 0.8
                    expected_rule_id="TECH-001",
                    description="应被检出",
                ),
                ExpectedFinding(
                    clause_keyword="质保期为5年",  # 完整条款文本确保 ratio >= 0.8
                    expected_rule_id="BIZ-001",
                    description="应被检出但无召回",
                ),
                ExpectedFinding(
                    clause_keyword="完全不存在的条款XYZABC",
                    expected_rule_id="X-999",
                    description="无法匹配",
                ),
            ],
        )

        assert len(report.matched_findings) == 1
        assert report.matched_findings[0]["expected_rule_id"] == "TECH-001"

        assert len(report.missed_findings) == 1
        assert report.missed_findings[0]["expected_rule_id"] == "BIZ-001"
        assert report.missed_findings[0]["miss_reason"] == "NO_RECALL"

        assert len(report.unmatched_expectations) == 1
        assert report.unmatched_expectations[0]["expected_rule_id"] == "X-999"

    def test_no_expected_findings_skips_comparison(self):
        """不提供 expected_findings 时，missed/matched/unmatched 应为空"""
        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(is_violation=True, thought="偏离"),
        )
        report = _execute_pipeline(pipeline)

        assert report.missed_findings == []
        assert report.matched_findings == []
        assert report.unmatched_expectations == []


# ── 额外: JSON 序列化测试 ────────────────────────────────────


class TestReportSerialization:
    """诊断报告 JSON 序列化"""

    def test_report_serializable(self):
        """DiagnosisReport 应可序列化为 JSON"""
        import json

        clause = _make_clause()
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=_make_candidates(2),
            judgment_result=JudgmentResult(
                is_violation=True,
                thought="偏离",
                matched_rule_id="RULE-000",
            ),
        )
        report = _execute_pipeline(pipeline)

        data = report.model_dump()
        json_str = json.dumps(data, ensure_ascii=False, indent=2)

        # 验证 JSON 可反序列化
        parsed = json.loads(json_str)
        assert parsed["summary"]["total_clauses"] == 1
        assert len(parsed["all_traces"]) == 1

    def test_report_chinese_preserved(self):
        """中文内容应在 JSON 中正确保留"""
        import json

        clause = _make_clause(text="变压器应满足IP54防护等级要求")
        pipeline = _make_pipeline(
            clauses=[clause],
            candidates=[],
        )
        report = _execute_pipeline(pipeline)

        data = report.model_dump()
        json_str = json.dumps(data, ensure_ascii=False)

        assert "变压器" in json_str
        assert "防护等级" in json_str
