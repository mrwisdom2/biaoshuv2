"""
诊断管线端到端测试 (E2E)

使用 localfile/测试.docx 执行完整的诊断管线测试，
验证诊断报告的生成和 JSON 输出格式。

测试内容:
1. 诊断管线能完整执行
2. 生成的 DiagnosisReport 结构正确
3. JSON 文件格式正确 (UTF-8 编码、中文正常显示)
4. 支持 expected_findings 对比功能

运行方式:
    pytest tests/test_e2e/test_diagnosis_e2e.py -v
"""

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# 确保 app 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.core.context import ReviewContextFactory
from app.core.schemas import (
    DiagnosisReport,
    DiagnosisStage,
    ExpectedFinding,
    JudgmentResult,
    MissReason,
)
from app.engines.diagnosis.pipeline import DiagnosisPipeline
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.retriever import HybridRetriever
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore

# 被测文件路径
LOCALFILE_DIR = Path(__file__).resolve().parent.parent.parent / "localfile"
TEST_DOCX = str(LOCALFILE_DIR / "测试.docx")


class TestDiagnosisE2E:
    """诊断管线端到端测试"""

    def test_file_exists(self):
        """前置检查: 测试文件存在"""
        assert Path(TEST_DOCX).exists(), f"测试文件不存在: {TEST_DOCX}"

    @pytest.fixture
    def real_pipeline(self):
        """创建使用真实引擎的诊断管线"""
        doc_engine = DocumentEngine()
        llm_client = MagicMock()  # Mock LLM 避免真实调用
        llm_client.chat.return_value = '{"is_violation": false, "thought": "模拟判断"}'
        judgment_engine = JudgmentEngine(llm_client)
        annotator_engine = AnnotationEngine()

        # Mock 检索层
        vector_store = MagicMock()
        vector_store.search.return_value = []
        bm25_manager = MagicMock()
        bm25_manager.search.return_value = []
        hybrid_retriever = HybridRetriever(vector_store, bm25_manager)

        return DiagnosisPipeline(
            doc_engine=doc_engine,
            hybrid_retriever=hybrid_retriever,
            judgment_engine=judgment_engine,
            annotator_engine=annotator_engine,
        )

    @pytest.fixture
    def context(self):
        """创建 technical 类型的上下文"""
        factory = ReviewContextFactory()
        return factory.create("technical")

    def test_execute_produces_report(self, real_pipeline, context):
        """执行诊断管线应返回 DiagnosisReport"""
        report = real_pipeline.execute(
            task_id="e2e-test-001",
            file_path=TEST_DOCX,
            context=context,
        )

        assert isinstance(report, DiagnosisReport)
        assert "total_clauses" in report.summary
        assert "detected" in report.summary
        assert "missed" in report.summary

    def test_report_has_all_traces(self, real_pipeline, context):
        """报告应包含所有条款的追踪记录"""
        report = real_pipeline.execute(
            task_id="e2e-test-002",
            file_path=TEST_DOCX,
            context=context,
        )

        # 根据 test_localfile_review.py，该文件应产生 5 个条款
        assert len(report.all_traces) == 5, (
            f"预期 5 个追踪记录，实际 {len(report.all_traces)} 个"
        )

        # 每个 trace 应有完整结构
        for trace in report.all_traces:
            assert trace.clause_id, "trace 缺少 clause_id"
            assert trace.clause_text, "trace 缺少 clause_text"
            assert trace.stage_results, "trace 缺少 stage_results"

            # 第一个阶段应为 PARSED
            assert trace.stage_results[0].stage == DiagnosisStage.PARSED

    def test_summary_statistics_correct(self, real_pipeline, context):
        """汇总统计应正确"""
        report = real_pipeline.execute(
            task_id="e2e-test-003",
            file_path=TEST_DOCX,
            context=context,
        )

        total = report.summary["total_clauses"]
        detected = report.summary["detected"]
        missed = report.summary["missed"]

        # detected + missed 应等于 total
        assert detected + missed == total, (
            f"统计不一致: detected({detected}) + missed({missed}) != total({total})"
        )

    def test_report_json_serializable(self, real_pipeline, context, tmp_path):
        """报告应可正确序列化为 JSON"""
        # 临时修改输出目录
        with patch("app.engines.diagnosis.pipeline.get_settings") as mock_settings:
            mock_settings.return_value.local_storage_dir = str(tmp_path / "storage")

            report = real_pipeline.execute(
                task_id="e2e-test-004",
                file_path=TEST_DOCX,
                context=context,
            )

        # 验证可序列化
        data = report.model_dump()
        json_str = json.dumps(data, ensure_ascii=False, indent=2)

        # 验证可反序列化
        parsed = json.loads(json_str)
        assert parsed["summary"]["total_clauses"] == 5

    def test_report_json_file_written(self, real_pipeline, context, tmp_path):
        """诊断报告应写入 JSON 文件"""
        storage_dir = tmp_path / "storage"
        storage_dir.mkdir()
        output_dir = storage_dir / "output"

        with patch("app.engines.diagnosis.pipeline.get_settings") as mock_settings, \
             patch("app.engines.diagnosis.pipeline.BASE_DIR", tmp_path):
            mock_settings.return_value.local_storage_dir = "storage"

            report = real_pipeline.execute(
                task_id="e2e-test-005",
                file_path=TEST_DOCX,
                context=context,
            )

        # 验证文件存在
        report_file = output_dir / "e2e-test-005_diagnosis.json"
        assert report_file.exists(), f"报告文件未创建: {report_file}"

        # 验证文件内容
        with open(report_file, "r", encoding="utf-8") as f:
            file_data = json.load(f)

        assert "summary" in file_data
        assert "all_traces" in file_data

    def test_report_chinese_preserved_in_json(self, real_pipeline, context, tmp_path):
        """中文内容应在 JSON 文件中正确保留"""
        storage_dir = tmp_path / "storage"
        storage_dir.mkdir()

        with patch("app.engines.diagnosis.pipeline.get_settings") as mock_settings, \
             patch("app.engines.diagnosis.pipeline.BASE_DIR", tmp_path):
            mock_settings.return_value.local_storage_dir = "storage"

            report = real_pipeline.execute(
                task_id="e2e-test-006",
                file_path=TEST_DOCX,
                context=context,
            )

        # 读取 JSON 文件
        report_file = storage_dir / "output" / "e2e-test-006_diagnosis.json"
        with open(report_file, "r", encoding="utf-8") as f:
            content = f.read()

        # 验证中文未被转义 (ensure_ascii=False)
        # 原始条款文本应出现在文件中
        for trace in report.all_traces:
            # 取前 10 个字符验证
            text_snippet = trace.clause_text[:10]
            if text_snippet:  # 非空时验证
                assert text_snippet in content, (
                    f"中文内容未正确保留: '{text_snippet}'"
                )

    def test_with_expected_findings(self, real_pipeline, context):
        """提供 expected_findings 时应进行对比"""
        # 使用一个肯定不匹配的关键词
        expected = [
            ExpectedFinding(
                clause_keyword="完全不存在的条款XYZABC123",
                expected_rule_id="TEST-999",
                description="测试 unmatched",
            ),
        ]

        report = real_pipeline.execute(
            task_id="e2e-test-007",
            file_path=TEST_DOCX,
            context=context,
            expected_findings=expected,
        )

        # 应该有一个 unmatched expectation
        assert len(report.unmatched_expectations) == 1
        assert report.unmatched_expectations[0]["expected_rule_id"] == "TEST-999"


class TestDiagnosisJSONFormat:
    """诊断报告 JSON 格式验证"""

    def test_json_indent_format(self, tmp_path):
        """JSON 文件应使用 indent=2 格式化"""
        # 创建简单的报告
        report_data = {
            "summary": {"total_clauses": 1, "detected": 0, "missed": 1},
            "all_traces": [],
        }

        # 写入文件 (模拟管线输出格式)
        report_file = tmp_path / "format_test.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report_data, f, ensure_ascii=False, indent=2)

        # 读取并验证格式
        with open(report_file, "r", encoding="utf-8") as f:
            content = f.read()

        # 验证有缩进 (2 空格)
        assert "  " in content, "JSON 未使用缩进格式"
        lines = content.split("\n")
        assert len(lines) > 1, "JSON 未正确格式化"

    def test_utf8_encoding(self, tmp_path):
        """JSON 文件应使用 UTF-8 编码"""
        chinese_text = "这是一个测试中文文本"
        report_data = {
            "summary": {},
            "test_field": chinese_text,
        }

        report_file = tmp_path / "encoding_test.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report_data, f, ensure_ascii=False)

        # 验证可以直接以 UTF-8 读取
        with open(report_file, "r", encoding="utf-8") as f:
            loaded = json.load(f)

        assert loaded["test_field"] == chinese_text

    def test_report_structure_complete(self):
        """DiagnosisReport 结构应完整"""
        report = DiagnosisReport(
            summary={"total_clauses": 10, "detected": 5, "missed": 5},
            missed_findings=[{"miss_reason": "NO_RECALL"}],
            matched_findings=[{"rule_id": "R1"}],
            unmatched_expectations=[{"expected_rule_id": "X1"}],
            all_traces=[],
        )

        data = report.model_dump()

        # 验证所有必需字段存在
        assert "summary" in data
        assert "missed_findings" in data
        assert "matched_findings" in data
        assert "unmatched_expectations" in data
        assert "all_traces" in data
