"""
E2E 全流程测试脚本 - 直接运行流水线（无需 Worker 轮询）

使用 PYTHONUNBUFFERED=1 启动以获取实时输出。
"""
import json
import sys
import time

sys.stdout.reconfigure(line_buffering=True)

from app.core.config import get_settings
from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.engine import RetrievalEngine
from app.engines.retrieval.retriever import HybridRetriever
from app.infrastructure.llm.client import LLMClient
from app.infrastructure.vector.qdrant_client import QdrantVectorStore
from app.infrastructure.index.bm25_manager import BM25Manager
from app.orchestration.pipeline import ReviewPipeline


def main():
    print("=" * 60)
    print("E2E 全流程测试 - 直接运行流水线")
    print("=" * 60)

    settings = get_settings()
    print(f"Qdrant: {settings.qdrant_host}:{settings.qdrant_port}")
    print(f"DB: {settings.db_host}:{settings.db_port}/{settings.db_name}")

    # 初始化组件
    print("\n[1/6] 初始化 LLM 客户端...")
    llm = LLMClient()

    print("[2/6] 初始化向量存储 (加载 Embedding 模型)...")
    vector_store = QdrantVectorStore()

    print("[3/6] 初始化 BM25 索引...")
    bm25 = BM25Manager()

    print("[4/6] 初始化引擎...")
    doc_engine = DocumentEngine()
    retriever = HybridRetriever(vector_store, bm25)
    retrieval_engine = RetrievalEngine(retriever)
    judgment_engine = JudgmentEngine(llm)
    annotator_engine = AnnotationEngine()

    print("[5/6] 初始化流水线...")
    # 减少线程数以降低内存压力
    ReviewPipeline.WORKER_THREADS = 2
    pipeline = ReviewPipeline(
        doc_engine=doc_engine,
        retrieval_engine=retrieval_engine,
        judgment_engine=judgment_engine,
        annotator_engine=annotator_engine,
    )

    print("[6/6] 创建 ReviewContext...")
    context_factory = ReviewContextFactory(
        qdrant_collection_prefix=settings.qdrant_collection_prefix,
    )
    context = context_factory.create("v2_business")

    # 运行流水线
    file_path = "D:/biaoshuv2/local_storage/input/08603673-bd28-4f2e-a9b9-6c0f471c082f.docx"
    task_id = "e2e_test_" + str(int(time.time()))

    print(f"\n{'=' * 60}")
    print(f"开始评审: task={task_id}")
    print(f"文件: {file_path}")
    print(f"规则库: v2_business")
    print(f"{'=' * 60}\n")

    start_time = time.time()

    result = pipeline.execute(
        task_id=task_id,
        document_id="08603673-bd28-4f2e-a9b9-6c0f471c082f",
        file_path=file_path,
        context=context,
        status_callback=lambda s: print(f"  [状态] {s}"),
    )

    elapsed = time.time() - start_time

    # 输出结果
    print(f"\n{'=' * 60}")
    print(f"评审完成! 耗时: {elapsed:.1f}s")
    print(f"{'=' * 60}")
    print(f"\n统计信息:")
    stats = result.get("stats", {})
    print(json.dumps(stats, ensure_ascii=False, indent=2))

    print(f"\n输出文件: {result.get('output_path', 'N/A')}")
    print(f"JSON 输出: {result.get('json_output_path', 'N/A')}")

    return result


if __name__ == "__main__":
    main()
