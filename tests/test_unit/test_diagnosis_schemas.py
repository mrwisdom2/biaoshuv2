"""
诊断模块数据模型单元测试

覆盖 DiagnosisStage 枚举、MissReason 枚举、StageResult /
DiagnosisTrace / ExpectedFinding / DiagnosisReport 等 Pydantic 模型
的创建、字段验证和序列化。

运行方式:
    pytest tests/test_unit/test_diagnosis_schemas.py -v
"""

import pytest

from app.core.schemas import (
    DiagnosisReport,
    DiagnosisStage,
    DiagnosisTrace,
    ExpectedFinding,
    MissReason,
    StageResult,
)


# ── DiagnosisStage 枚举测试 ──────────────────────────────────


class TestDiagnosisStage:
    """DiagnosisStage 枚举值测试"""

    def test_all_stages_present(self):
        """验证八个阶段均存在"""
        expected = [
            "PARSED",
            "RETRIEVED",
            "GATE_PASSED",
            "MMR_PASSED",
            "CROSS_PASSED",
            "DEDUP_PASSED",
            "LLM_JUDGED",
            "ANNOTATED",
        ]
        actual = [s.value for s in DiagnosisStage]
        assert actual == expected

    def test_stage_count(self):
        """验证恰好 8 个阶段"""
        assert len(DiagnosisStage) == 8

    def test_stage_is_string_enum(self):
        """验证枚举值可用作字符串"""
        assert DiagnosisStage.PARSED == "PARSED"
        assert DiagnosisStage.LLM_JUDGED == "LLM_JUDGED"

    def test_stage_from_value(self):
        """验证可从字符串值创建枚举"""
        assert DiagnosisStage("PARSED") == DiagnosisStage.PARSED
        assert DiagnosisStage("CROSS_PASSED") == DiagnosisStage.CROSS_PASSED


# ── MissReason 枚举测试 ──────────────────────────────────────


class TestMissReason:
    """MissReason 枚举值测试"""

    def test_all_reasons_present(self):
        """验证九种归因分类均存在"""
        expected = [
            "NOT_PARSED",
            "NO_RECALL",
            "GATE_BLOCKED",
            "MMR_REMOVED",
            "CROSS_BLOCKED",
            "DEDUP_REMOVED",
            "LLM_NO_VIOLATION",
            "LLM_ERROR",
            "ANNOTATION_FAILED",
        ]
        actual = [r.value for r in MissReason]
        assert actual == expected

    def test_reason_count(self):
        """验证恰好 9 种归因"""
        assert len(MissReason) == 9

    def test_reason_is_string_enum(self):
        """验证枚举值可用作字符串"""
        assert MissReason.NO_RECALL == "NO_RECALL"
        assert MissReason.LLM_NO_VIOLATION == "LLM_NO_VIOLATION"


# ── StageResult 模型测试 ─────────────────────────────────────


class TestStageResult:
    """StageResult Pydantic 模型测试"""

    def test_create_passed_stage(self):
        """创建通过状态的阶段结果"""
        sr = StageResult(
            stage=DiagnosisStage.PARSED,
            passed=True,
        )
        assert sr.stage == DiagnosisStage.PARSED
        assert sr.passed is True
        assert sr.detail == {}

    def test_create_blocked_stage_with_detail(self):
        """创建被拦截的阶段结果，附带详情"""
        sr = StageResult(
            stage=DiagnosisStage.GATE_PASSED,
            passed=False,
            detail={"top1_score": 0.45, "threshold": 0.50},
        )
        assert sr.passed is False
        assert sr.detail["top1_score"] == 0.45
        assert sr.detail["threshold"] == 0.50

    def test_serialization(self):
        """验证模型可序列化为字典"""
        sr = StageResult(
            stage=DiagnosisStage.CROSS_PASSED,
            passed=False,
            detail={"cross_score": 0.15, "threshold": 0.30},
        )
        d = sr.model_dump()
        assert d["stage"] == "CROSS_PASSED"
        assert d["passed"] is False
        assert d["detail"]["cross_score"] == 0.15


# ── DiagnosisTrace 模型测试 ──────────────────────────────────


class TestDiagnosisTrace:
    """DiagnosisTrace Pydantic 模型测试"""

    def test_create_basic_trace(self):
        """创建基础追踪记录"""
        trace = DiagnosisTrace(
            clause_id="clause_0",
            clause_text="测试条款文本",
        )
        assert trace.clause_id == "clause_0"
        assert trace.clause_text == "测试条款文本"
        assert trace.stage_results == []
        assert trace.miss_reason is None
        assert trace.miss_detail is None

    def test_trace_with_miss_reason(self):
        """创建含归因原因的追踪记录"""
        trace = DiagnosisTrace(
            clause_id="clause_1",
            clause_text="被门控拦截的条款",
            stage_results=[
                StageResult(stage=DiagnosisStage.PARSED, passed=True),
                StageResult(
                    stage=DiagnosisStage.GATE_PASSED,
                    passed=False,
                    detail={"top1_score": 0.3, "threshold": 0.5},
                ),
            ],
            miss_reason=MissReason.GATE_BLOCKED,
            miss_detail="top1_score=0.30 < threshold=0.50",
        )
        assert len(trace.stage_results) == 2
        assert trace.miss_reason == MissReason.GATE_BLOCKED
        assert "top1_score=0.30" in trace.miss_detail

    def test_trace_no_miss_means_detected(self):
        """miss_reason 为 None 表示正常检出"""
        trace = DiagnosisTrace(
            clause_id="clause_2",
            clause_text="正常检出的条款",
            stage_results=[
                StageResult(stage=DiagnosisStage.PARSED, passed=True),
                StageResult(stage=DiagnosisStage.RETRIEVED, passed=True, detail={"count": 5}),
                StageResult(stage=DiagnosisStage.LLM_JUDGED, passed=True),
            ],
        )
        assert trace.miss_reason is None

    def test_serialization(self):
        """验证追踪记录可序列化为字典"""
        trace = DiagnosisTrace(
            clause_id="clause_3",
            clause_text="序列化测试",
            miss_reason=MissReason.NO_RECALL,
        )
        d = trace.model_dump()
        assert d["clause_id"] == "clause_3"
        assert d["miss_reason"] == "NO_RECALL"
        assert isinstance(d["stage_results"], list)


# ── ExpectedFinding 模型测试 ─────────────────────────────────


class TestExpectedFinding:
    """ExpectedFinding Pydantic 模型测试"""

    def test_create_expected_finding(self):
        """创建预期检出项"""
        ef = ExpectedFinding(
            clause_keyword="变压器防护等级",
            expected_rule_id="TECH-001",
            description="此条款应被 TECH-001 检出",
        )
        assert ef.clause_keyword == "变压器防护等级"
        assert ef.expected_rule_id == "TECH-001"
        assert "TECH-001" in ef.description

    def test_default_description(self):
        """description 默认为空字符串"""
        ef = ExpectedFinding(
            clause_keyword="质保期",
            expected_rule_id="BIZ-001",
        )
        assert ef.description == ""

    def test_serialization(self):
        """验证可序列化为字典"""
        ef = ExpectedFinding(
            clause_keyword="测试关键词",
            expected_rule_id="R-001",
            description="测试描述",
        )
        d = ef.model_dump()
        assert d["clause_keyword"] == "测试关键词"
        assert d["expected_rule_id"] == "R-001"


# ── DiagnosisReport 模型测试 ─────────────────────────────────


class TestDiagnosisReport:
    """DiagnosisReport Pydantic 模型测试"""

    def test_create_empty_report(self):
        """创建空报告"""
        report = DiagnosisReport()
        assert report.summary == {}
        assert report.missed_findings == []
        assert report.matched_findings == []
        assert report.unmatched_expectations == []
        assert report.all_traces == []

    def test_create_full_report(self):
        """创建包含完整数据的报告"""
        trace1 = DiagnosisTrace(
            clause_id="clause_0",
            clause_text="条款A",
            miss_reason=MissReason.GATE_BLOCKED,
        )
        trace2 = DiagnosisTrace(
            clause_id="clause_1",
            clause_text="条款B",
        )

        report = DiagnosisReport(
            summary={
                "total_clauses": 2,
                "detected": 1,
                "missed": 1,
                "GATE_BLOCKED": 1,
            },
            missed_findings=[
                {
                    "clause_id": "clause_0",
                    "miss_reason": "GATE_BLOCKED",
                }
            ],
            matched_findings=[
                {
                    "clause_id": "clause_1",
                    "rule_id": "TECH-001",
                }
            ],
            all_traces=[trace1, trace2],
        )

        assert report.summary["total_clauses"] == 2
        assert report.summary["detected"] == 1
        assert len(report.missed_findings) == 1
        assert len(report.matched_findings) == 1
        assert len(report.all_traces) == 2

    def test_report_with_unmatched_expectations(self):
        """报告包含无法匹配的预期项"""
        report = DiagnosisReport(
            unmatched_expectations=[
                {
                    "clause_keyword": "不存在的条款",
                    "expected_rule_id": "R-999",
                    "reason": "NOT_PARSED",
                }
            ],
        )
        assert len(report.unmatched_expectations) == 1
        assert report.unmatched_expectations[0]["reason"] == "NOT_PARSED"

    def test_serialization(self):
        """验证报告可序列化为字典"""
        trace = DiagnosisTrace(
            clause_id="c0", clause_text="文本", miss_reason=MissReason.NO_RECALL
        )
        report = DiagnosisReport(
            summary={"total_clauses": 1, "missed": 1},
            all_traces=[trace],
        )
        d = report.model_dump()
        assert d["summary"]["total_clauses"] == 1
        assert len(d["all_traces"]) == 1
        assert d["all_traces"][0]["miss_reason"] == "NO_RECALL"
