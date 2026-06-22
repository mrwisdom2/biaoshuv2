"""
端到端诊断管线测试脚本 (真实服务版)

直接使用 localfile/测试.docx 原始文件，不修改内容。
"""

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.context import ReviewContextFactory
from app.engines.diagnosis.pipeline import DiagnosisPipeline
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.retriever import HybridRetriever
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.llm.client import LLMClient
from app.infrastructure.vector.qdrant_client import QdrantVectorStore

TEST_DOCX = str(Path(__file__).resolve().parent.parent / "localfile" / "测试.docx")


def build_real_pipeline() -> DiagnosisPipeline:
    print("  初始化 LLMClient...")
    llm_client = LLMClient()
    print("  初始化 QdrantVectorStore...")
    vector_store = QdrantVectorStore()
    print("  初始化 BM25Manager...")
    bm25_manager = BM25Manager()
    print("  初始化 HybridRetriever...")
    hybrid_retriever = HybridRetriever(vector_store, bm25_manager)
    print("  初始化 DocumentEngine...")
    doc_engine = DocumentEngine()
    print("  初始化 JudgmentEngine (将加载 CrossEncoder)...")
    judgment_engine = JudgmentEngine(llm_client)
    print("  初始化 AnnotationEngine...")
    annotator_engine = AnnotationEngine()
    print("  创建 DiagnosisPipeline...")
    return DiagnosisPipeline(
        doc_engine=doc_engine,
        hybrid_retriever=hybrid_retriever,
        judgment_engine=judgment_engine,
        annotator_engine=annotator_engine,
    )


def main():
    tmp_dir = tempfile.mkdtemp(prefix="diagnosis_test_")

    # Step 1: 解析原始文档
    print("=" * 60)
    print("Step 1: 解析 localfile/测试.docx")
    print("=" * 60)
    engine = DocumentEngine()
    doc_obj, clauses = engine.extract_clauses(TEST_DOCX)
    print(f"解析得到 {len(clauses)} 个条款:")
    for c in clauses:
        preview = c.text[:60].replace("\n", " ")
        print(f"  [{c.clause_id}] ({len(c.text)}字) {preview}...")

    # Step 2: 构建真实管线
    print("\n" + "=" * 60)
    print("Step 2: 构建诊断管线 (真实服务)")
    print("=" * 60)
    pipeline = build_real_pipeline()
    factory = ReviewContextFactory()
    context = factory.create("technical")

    # Step 3: 运行诊断管线
    print("\n" + "=" * 60)
    print("Step 3: 运行诊断管线")
    print("=" * 60)

    from unittest.mock import MagicMock, patch as mock_patch
    mock_settings = MagicMock()
    mock_settings.local_storage_dir = tmp_dir

    with mock_patch("app.engines.diagnosis.pipeline.get_settings", return_value=mock_settings), \
         mock_patch("app.engines.diagnosis.pipeline.BASE_DIR", Path(tmp_dir)):
        report = pipeline.execute(
            task_id="e2e-diagnosis-test",
            file_path=TEST_DOCX,
            context=context,
        )

    # Step 4: 输出报告
    print("\n" + "=" * 60)
    print("Step 4: 诊断报告")
    print("=" * 60)

    print(f"\n📊 汇总统计:")
    for k, v in report.summary.items():
        print(f"  {k}: {v}")

    debug_details = getattr(pipeline, "_debug_clause_details", {})

    print(f"\n📋 条款追踪 ({len(report.all_traces)} 条):")
    print("=" * 60)

    for i, trace in enumerate(report.all_traces, 1):
        print(f"\n{'─' * 60}")
        print(f"【条款 {i}】{trace.clause_id}")
        print(f"{'─' * 60}")

        print(f"\n📝 原文:")
        print(f"  {trace.clause_text}")

        stages = " → ".join(
            f"{sr.stage.value}({'✓' if sr.passed else '✗'})"
            for sr in trace.stage_results
        )
        print(f"\n🔍 漏斗: {stages}")

        if trace.miss_reason:
            print(f"\n❌ 归因: {trace.miss_reason.value}")
            if trace.miss_detail:
                print(f"   详情: {trace.miss_detail}")
        else:
            print(f"\n✅ 检出")

        clause_debug = debug_details.get(trace.clause_id, {})
        candidates = clause_debug.get("candidates", [])
        judgment = clause_debug.get("judgment")
        matched_rule = clause_debug.get("matched_rule")

        if candidates:
            print(f"\n📚 候选规则 ({len(candidates)} 条):")
            for j, c in enumerate(candidates[:3], 1):
                payload = c.get("payload", c)
                rule_id = payload.get("rule_id", "?")
                vector_score = c.get("vector_score", 0)
                cross_score = c.get("cross_score", 0)
                print(f"  [{j}] {rule_id} (vector={vector_score:.4f}, cross={cross_score:.4f})")

        if matched_rule:
            print(f"\n🎯 匹配规则: {matched_rule.get('rule_id', '?')}")
            print(f"   历史错误原文:")
            for line in (matched_rule.get("rule_content", "") or "").split("\n"):
                if line.strip():
                    print(f"     {line.strip()}")
            print(f"   评审意见:")
            for line in (matched_rule.get("standard_opinion", "") or "").split("\n"):
                if line.strip():
                    print(f"     {line.strip()}")

        if judgment:
            print("\n💭 LLM 思考过程:")
            thought = judgment.thought or "(无)"
            for line in thought.split("\n"):
                if line.strip():
                    print(f"   {line.strip()}")

        print()

    # 保存报告
    report_file = os.path.join(tmp_dir, "output", "e2e-diagnosis-test_diagnosis.json")
    output_dest = str(Path(__file__).resolve().parent.parent / "localfile" / "output")
    os.makedirs(output_dest, exist_ok=True)
    if os.path.exists(report_file):
        shutil.copy2(report_file, output_dest)
        print(f"\n📄 报告已保存: {output_dest}/e2e-diagnosis-test_diagnosis.json")

    # 验证
    print("\n" + "=" * 60)
    print("Step 5: 验证")
    print("=" * 60)
    ok = report.summary["total_clauses"] == 5
    print(f"  {'✓' if ok else '✗'} 条款数: {report.summary['total_clauses']} (预期 5)")
    print(f"  {'✓' if report.summary['detected'] > 0 else '⚠'} 检出: {report.summary['detected']}")
    if os.path.exists(report_file):
        with open(report_file, "r", encoding="utf-8") as f:
            content = f.read()
        print(f"  ✓ JSON 报告文件 ({os.path.getsize(report_file)} bytes)")
        if "螺栓" in content:
            print(f"  ✓ 中文内容正确保留")
    print("\n🎉 端到端诊断测试完成!")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
