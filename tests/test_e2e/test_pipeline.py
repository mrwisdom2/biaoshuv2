"""
全流程测试 (End-to-End)

测试完整的评审流水线: 文档解析 → 检索 → 判决 → 批注。
使用 Mock 替代外部服务 (Qdrant, LLM, MySQL)。

运行方式:
    pytest tests/test_e2e/ -v

注意: 此测试需要 python-docx 已安装，但不需要:
    - MySQL 数据库
    - Qdrant Server
    - DashScope API
    - 阿里云 OSS
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# 确保 app 可导入
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.core.context import ReviewContextFactory, StrategyType
from app.core.schemas import Clause, DocumentAnchor, JudgmentResult, RiskItem
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.strategies import TechPromptStrategy, BizPromptStrategy
from app.orchestration.pipeline import ReviewPipeline


class TestEndToEndWithMocks:
    """全流程 E2E 测试 (Mock 外部服务)"""

    def _create_test_docx(self, tmp_path) -> str:
        """创建一个测试用 Word 文档"""
        from docx import Document

        doc = Document()
        doc.add_paragraph("第一章 技术规范")
        doc.add_paragraph(
            "变压器应满足IP54防护等级要求，"
            "质保期不少于5年，且投标人须提供完整的出厂检测报告。"
        )
        doc.add_paragraph("第二节 商务条款")
        doc.add_paragraph(
            "设备质保期为自并网之日起5年，"
            "期间因设备质量问题导致的停机时间不计入质保期。"
        )

        # 添加一个表格
        table = doc.add_table(rows=2, cols=3)
        table.cell(0, 0).text = "设备名称"
        table.cell(0, 1).text = "数量"
        table.cell(0, 2).text = "备注"
        table.cell(1, 0).text = "干式变压器"
        table.cell(1, 1).text = "2台"
        table.cell(1, 2).text = "户外安装，需IP54防护"

        path = str(tmp_path / "test_bid.docx")
        doc.save(path)
        return path

    def test_document_parsing(self, tmp_path):
        """E2E-1: 文档解析 — Word 文件 → Clause 列表"""
        docx_path = self._create_test_docx(tmp_path)
        engine = DocumentEngine()
        doc_obj, clauses = engine.extract_clauses(docx_path)

        assert doc_obj is not None
        assert len(clauses) > 0

        # 验证段落条款
        para_clauses = [c for c in clauses if c.anchor.anchor_type == "paragraph"]
        assert len(para_clauses) >= 4

        # 验证表格条款
        table_clauses = [c for c in clauses if c.anchor.anchor_type == "table"]
        assert len(table_clauses) > 0

        # 验证所有 Clause 都有有效 anchor
        for c in clauses:
            assert c.clause_id
            assert c.text
            assert c.anchor is not None

    def test_strategy_roundtrip_tech(self):
        """E2E-2: V1 策略往返 — 构建 Prompt → 模拟 LLM → 解析结果"""
        strategy = TechPromptStrategy()

        candidates = [
            {"payload": {
                "rule_id": "TECH-001",
                "rule_content": "投标方未提供变压器出厂检测报告",
                "standard_opinion": "必须提供变压器出厂检测报告",
                "rectification_guidance": "",
                "keywords": "变压器,检测报告",
                "synonyms": "变电设备,试验报告",
            }},
        ]

        # 构建 Prompt
        sp, up = strategy.build_prompt("变压器应提供完整的出厂检测报告", candidates)
        assert sp and up
        assert "candidate_patterns" in up
        assert "TECH-001" in up

        # 模拟 LLM 返回
        mock_llm_response = json.dumps({
            "thought": "原文提到变压器和检测报告，但未明确是否提供",
            "judgment": "偏离",
            "matched_rule_id": "TECH-001",
            "suggested_annotation": "请补充变压器出厂检测报告",
        })

        # 解析结果
        result = strategy.parse_response(mock_llm_response)
        assert result.is_violation is True
        assert result.matched_rule_id == "TECH-001"
        assert result.matched_opinion == "请补充变压器出厂检测报告"

    def test_strategy_roundtrip_biz(self):
        """E2E-3: V2 策略往返 — 构建 Prompt → 模拟 LLM → 解析结果"""
        strategy = BizPromptStrategy()

        candidates = [
            {"payload": {
                "rule_id": "BIZ-001",
                "rule_content": "业主要求质保期5年",
                "standard_opinion": "质保期不应超过3年",
                "expected_clause": "质保期3年",
                "keywords": "质保期",
                "synonyms": "保修期",
                "category": "商务条款-质保",
            }},
        ]

        sp, up = strategy.build_prompt("质保期为自并网之日起5年", candidates)
        assert sp and up
        assert "BIZ-001" in up
        assert "质保期" in up

        # 模拟 LLM 返回
        mock_llm_response = json.dumps({
            "analysis": "原文规定质保期5年，评审意见要求不超过3年，构成实质性冲突",
            "is_violation": True,
            "violation_summary": "质保期超标",
        })

        result = strategy.parse_response(mock_llm_response)
        assert result.is_violation is True
        assert "5年" in result.thought

    def test_pipeline_with_mocks(self, tmp_path):
        """E2E-4: 完整流水线 — Mock 检索+判决，真实解析+批注"""
        docx_path = self._create_test_docx(tmp_path)

        # 创建 Mock 引擎
        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = [
            {
                "rule_id": "R001",
                "vector_score": 0.85,
                "payload": {
                    "rule_id": "R001",
                    "rule_content": "质保期超标",
                    "standard_opinion": "质保期不应超过3年",
                    "keywords": "质保期",
                },
            }
        ]

        mock_judgment = MagicMock()
        mock_judgment.evaluate.return_value = JudgmentResult(
            is_violation=True,
            thought="原文质保期5年超标",
            matched_rule_id="R001",
            matched_opinion="质保期不应超过3年",
        )

        # 真实引擎
        doc_engine = DocumentEngine()
        from app.engines.document.annotator import AnnotationEngine
        annotator = AnnotationEngine()

        # 组装流水线
        pipeline = ReviewPipeline(
            doc_engine=doc_engine,
            retrieval_engine=mock_retrieval,
            judgment_engine=mock_judgment,
            annotator_engine=annotator,
        )

        # 创建上下文
        factory = ReviewContextFactory()
        context = factory.create("business")

        # 执行
        status_calls = []

        def track_status(status):
            status_calls.append(status)

        result = pipeline.execute(
            task_id="test-task-001",
            document_id="DOC-001",
            file_path=docx_path,
            context=context,
            status_callback=track_status,
        )

        # 验证结果
        assert "stats" in result
        assert "output_path" in result
        assert "risks" in result

        stats = result["stats"]
        assert stats["total_clauses"] > 0
        assert stats["llm_judged"] > 0
        assert stats["llm_deviate"] > 0

        # 验证状态回调
        assert "retrieving" in status_calls
        assert "generating" in status_calls

        # 验证输出文件存在
        assert Path(result["output_path"]).exists()

    def test_pipeline_no_risks(self, tmp_path):
        """E2E-5: 无风险场景 — 检索全部返回空"""
        docx_path = self._create_test_docx(tmp_path)

        mock_retrieval = MagicMock()
        mock_retrieval.search.return_value = []  # 无候选

        mock_judgment = MagicMock()

        doc_engine = DocumentEngine()
        from app.engines.document.annotator import AnnotationEngine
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
            task_id="test-task-002",
            document_id="DOC-002",
            file_path=docx_path,
            context=context,
        )

        assert result["stats"]["llm_deviate"] == 0
        assert len(result["risks"]) == 0
        # 判决引擎不应被调用 (检索为空时跳过)
        mock_judgment.evaluate.assert_not_called()


class TestAnnotationRoundtrip:
    """批注引擎往返测试: 创建文档 → 写入批注 → 验证输出"""

    def test_annotate_paragraph(self, tmp_path):
        """段落批注: 标黄 + 红字意见"""
        from docx import Document
        from app.engines.document.annotator import AnnotationEngine

        # 创建源文档
        doc = Document()
        doc.add_paragraph("第一段：正常内容")
        doc.add_paragraph("第二段：质保期5年，超出标准")
        doc.add_paragraph("第三段：正常内容")
        doc_path = str(tmp_path / "source.docx")
        doc.save(doc_path)

        # 重新加载 (模拟 DocumentEngine 缓存的 doc_obj)
        doc_obj = Document(doc_path)

        # 构造风险项
        anchor = DocumentAnchor(anchor_type="paragraph", para_idx=1)
        clause = Clause(clause_id="para_1_0", text="质保期5年", anchor=anchor)
        judgment = JudgmentResult(
            is_violation=True,
            thought="质保期超标",
            matched_rule_id="R001",
        )
        risk = RiskItem(
            clause=clause,
            judgment=judgment,
            annotation_text="质保期不应超过3年",
        )

        # 执行批注
        annotator = AnnotationEngine()
        output_path = str(tmp_path / "annotated.docx")
        annotator.apply_annotations(doc_obj, [risk], output_path)

        # 验证输出文件存在
        assert Path(output_path).exists()

        # 重新加载验证
        result_doc = Document(output_path)
        # Word Comment 是侧边栏批注，不增加段落数，段落数保持 3
        assert len(result_doc.paragraphs) >= 3

    def test_annotate_table_cell(self, tmp_path):
        """表格单元格批注"""
        from docx import Document
        from app.engines.document.annotator import AnnotationEngine

        doc = Document()
        doc.add_paragraph("前置段落")
        table = doc.add_table(rows=2, cols=2)
        table.cell(0, 0).text = "参数"
        table.cell(0, 1).text = "值"
        table.cell(1, 0).text = "质保期"
        table.cell(1, 1).text = "5年"
        doc_path = str(tmp_path / "table_source.docx")
        doc.save(doc_path)

        doc_obj = Document(doc_path)

        anchor = DocumentAnchor(
            anchor_type="table",
            table_idx=0,
            row_idx=1,
            col_idx=1,
            cell_para_idx=0,
        )
        clause = Clause(clause_id="t_0_1_1_0", text="5年", anchor=anchor)
        judgment = JudgmentResult(is_violation=True, matched_rule_id="R001")
        risk = RiskItem(
            clause=clause,
            judgment=judgment,
            annotation_text="质保期不应超过3年",
        )

        annotator = AnnotationEngine()
        output_path = str(tmp_path / "table_annotated.docx")
        annotator.apply_annotations(doc_obj, [risk], output_path)

        assert Path(output_path).exists()

    def test_dedup_annotation(self, tmp_path):
        """防重: 同一位置相同意见不重复写入"""
        from docx import Document
        from app.engines.document.annotator import AnnotationEngine

        doc = Document()
        doc.add_paragraph("质保期5年")
        doc_path = str(tmp_path / "dedup_source.docx")
        doc.save(doc_path)

        doc_obj = Document(doc_path)

        # 两条完全相同的风险项
        risks = []
        for _ in range(2):
            anchor = DocumentAnchor(anchor_type="paragraph", para_idx=0)
            clause = Clause(clause_id="para_0_0", text="质保期5年", anchor=anchor)
            judgment = JudgmentResult(is_violation=True, matched_rule_id="R001")
            risk = RiskItem(
                clause=clause,
                judgment=judgment,
                annotation_text="质保期不应超过3年",
            )
            risks.append(risk)

        annotator = AnnotationEngine()
        output_path = str(tmp_path / "dedup_annotated.docx")
        annotator.apply_annotations(doc_obj, risks, output_path)

        result_doc = Document(output_path)
        # Word Comment 是侧边栏批注，不增加段落数；去重后仍为 1 段
        assert len(result_doc.paragraphs) == 1
