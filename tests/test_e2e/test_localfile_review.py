"""
针对 localfile/测试.docx 的 E2E 测试

该文件包含风电行业技术规范（4 段正文，解析后产生 5 个 Clause），
应当被评审系统审查出风险/偏离。

测试内容:
1. DocumentEngine 能正确解析该文件并提取 5 个条款
2. Pipeline 能完整执行并返回结果
3. 输出中包含 stats、errors 等字段
4. 当条款处理出错时，errors 列表中有对应的错误原因

运行方式:
    pytest tests/test_e2e/test_localfile_review.py -v
"""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# 确保 app 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.core.context import ReviewContextFactory
from app.core.schemas import JudgmentResult
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.orchestration.pipeline import ReviewPipeline

# 被测文件路径
LOCALFILE_DIR = Path(__file__).resolve().parent.parent.parent / "localfile"
TEST_DOCX = str(LOCALFILE_DIR / "测试.docx")


class TestLocalfileDocumentParsing:
    """验证 DocumentEngine 能正确解析 localfile/测试.docx"""

    def test_file_exists(self):
        """前置检查: 测试文件存在"""
        assert Path(TEST_DOCX).exists(), f"测试文件不存在: {TEST_DOCX}"

    def test_extract_clauses_count(self):
        """解析 localfile/测试.docx 应得到 5 个条款"""
        engine = DocumentEngine()
        doc_obj, clauses = engine.extract_clauses(TEST_DOCX)

        assert doc_obj is not None, "doc_obj 不应为 None"
        assert len(clauses) == 5, (
            f"预期 5 个条款，实际 {len(clauses)} 个。"
            f"条款内容: {[c.text[:30] for c in clauses]}"
        )

    def test_clause_structure(self):
        """每个 Clause 应有有效的 clause_id、text、anchor"""
        engine = DocumentEngine()
        doc_obj, clauses = engine.extract_clauses(TEST_DOCX)

        for i, clause in enumerate(clauses):
            assert clause.clause_id, f"Clause {i} 缺少 clause_id"
            assert clause.text, f"Clause {i} 缺少 text"
            assert clause.anchor is not None, f"Clause {i} 缺少 anchor"
            assert clause.anchor.anchor_type in ("paragraph", "table"), (
                f"Clause {i} anchor_type 无效: {clause.anchor.anchor_type}"
            )

    def test_clause_content_keywords(self):
        """条款文本应包含风电行业关键词"""
        engine = DocumentEngine()
        doc_obj, clauses = engine.extract_clauses(TEST_DOCX)

        all_text = " ".join(c.text for c in clauses)
        # 文档涉及风电技术规范，应包含以下关键词中的至少一个
        expected_keywords = ["螺栓", "风机", "并网", "容量", "性能", "质保"]
        found = [kw for kw in expected_keywords if kw in all_text]
        assert len(found) > 0, (
            f"条款文本未包含任何预期关键词 {expected_keywords}。"
            f"实际文本: {all_text[:200]}"
        )


class TestLocalfilePipelineWithMocks:
    """使用 Mock 引擎测试 localfile/测试.docx 的完整 Pipeline"""

    def test_pipeline_normal_flow(self):
        """正常流程: Mock 检索返回候选规则，Mock 判决返回偏离"""
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = [
            {
                "rule_id": "TECH-WIND-001",
                "vector_score": 0.88,
                "payload": {
                    "rule_id": "TECH-WIND-001",
                    "rule_content": "风电机组应满足并网技术标准",
                    "standard_opinion": "须提供并网检测报告",
                    "keywords": "并网,风电机组",
                },
            }
        ]

        mock_judgment = MagicMock()
        mock_judgment.evaluate.return_value = JudgmentResult(
            is_violation=True,
            thought="原文未明确提及并网检测报告的提供要求",
            matched_rule_id="TECH-WIND-001",
            matched_opinion="请补充并网检测报告",
        )

        doc_engine = DocumentEngine()
        annotator = AnnotationEngine()

        pipeline = ReviewPipeline(
            doc_engine=doc_engine,
            retrieval_engine=mock_retrieval,
            judgment_engine=mock_judgment,
            annotator_engine=annotator,
        )

        factory = ReviewContextFactory()
        context = factory.create("technical")

        result = pipeline.execute(
            task_id="test-localfile-001",
            document_id="DOC-LOCALFILE-001",
            file_path=TEST_DOCX,
            context=context,
        )

        # 验证结果结构
        assert "stats" in result
        assert "output_path" in result
        assert "risks" in result
        assert "errors" in result

        stats = result["stats"]
        assert stats["total_clauses"] == 5
        assert stats["llm_judged"] > 0
        assert stats["llm_deviate"] > 0

        # 验证无错误
        assert result["errors"] == []
        assert stats["error_count"] == 0

        # 验证输出文件存在
        assert Path(result["output_path"]).exists()

    def test_pipeline_error_tracking(self):
        """错误追踪: 判决引擎抛异常时，errors 列表应包含错误详情"""
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = [
            {
                "rule_id": "TECH-ERR-001",
                "vector_score": 0.80,
                "payload": {
                    "rule_id": "TECH-ERR-001",
                    "rule_content": "测试规则",
                    "standard_opinion": "测试意见",
                    "keywords": "测试",
                },
            }
        ]

        # 判决引擎抛出异常
        mock_judgment = MagicMock()
        mock_judgment.evaluate.side_effect = RuntimeError(
            "模拟 LLM 调用超时"
        )

        doc_engine = DocumentEngine()
        annotator = AnnotationEngine()

        pipeline = ReviewPipeline(
            doc_engine=doc_engine,
            retrieval_engine=mock_retrieval,
            judgment_engine=mock_judgment,
            annotator_engine=annotator,
        )

        factory = ReviewContextFactory()
        context = factory.create("technical")

        result = pipeline.execute(
            task_id="test-localfile-err-001",
            document_id="DOC-LOCALFILE-ERR-001",
            file_path=TEST_DOCX,
            context=context,
        )

        # 验证错误被正确追踪
        assert "errors" in result
        assert len(result["errors"]) > 0, "errors 列表不应为空"

        stats = result["stats"]
        assert stats["error_count"] > 0, "error_count 应大于 0"
        assert stats["error_count"] == len(result["errors"])

        # 验证每条错误包含 clause_id 和 error 字段
        for err in result["errors"]:
            assert "clause_id" in err, f"错误缺少 clause_id: {err}"
            assert "error" in err, f"错误缺少 error: {err}"
            assert "模拟 LLM 调用超时" in err["error"], (
                f"错误信息不包含预期文本: {err['error']}"
            )

    def test_pipeline_no_candidates(self):
        """无候选规则: 检索返回空时，无偏离、无错误"""
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = []

        mock_judgment = MagicMock()

        doc_engine = DocumentEngine()
        annotator = AnnotationEngine()

        pipeline = ReviewPipeline(
            doc_engine=doc_engine,
            retrieval_engine=mock_retrieval,
            judgment_engine=mock_judgment,
            annotator_engine=annotator,
        )

        factory = ReviewContextFactory()
        context = factory.create("technical")

        result = pipeline.execute(
            task_id="test-localfile-nocand-001",
            document_id="DOC-LOCALFILE-NOCAND-001",
            file_path=TEST_DOCX,
            context=context,
        )

        stats = result["stats"]
        assert stats["total_clauses"] == 5
        assert stats["llm_deviate"] == 0
        assert stats["error_count"] == 0
        assert result["errors"] == []
        assert len(result["risks"]) == 0

        # 判决引擎不应被调用
        mock_judgment.evaluate.assert_not_called()

    def test_pipeline_json_output_contains_errors(self):
        """JSON 输出文件中应包含 errors 字段"""
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = [
            {
                "rule_id": "TECH-JSON-001",
                "vector_score": 0.85,
                "payload": {
                    "rule_id": "TECH-JSON-001",
                    "rule_content": "测试规则",
                    "standard_opinion": "测试意见",
                    "keywords": "测试",
                },
            }
        ]

        mock_judgment = MagicMock()
        mock_judgment.evaluate.side_effect = ValueError("JSON 输出测试异常")

        doc_engine = DocumentEngine()
        annotator = AnnotationEngine()

        pipeline = ReviewPipeline(
            doc_engine=doc_engine,
            retrieval_engine=mock_retrieval,
            judgment_engine=mock_judgment,
            annotator_engine=annotator,
        )

        factory = ReviewContextFactory()
        context = factory.create("technical")

        result = pipeline.execute(
            task_id="test-localfile-json-001",
            document_id="DOC-LOCALFILE-JSON-001",
            file_path=TEST_DOCX,
            context=context,
        )

        # 读取 JSON 输出文件
        json_path = result["json_output_path"]
        assert Path(json_path).exists(), f"JSON 文件不存在: {json_path}"

        with open(json_path, "r", encoding="utf-8") as f:
            json_data = json.load(f)

        # 验证 JSON 中包含 stats 和 errors
        assert "stats" in json_data
        assert "error_count" in json_data["stats"]
        assert "errors" in json_data["stats"]
        assert json_data["stats"]["error_count"] > 0
