"""
独立 Worker 进程 — 基于 DB 悲观锁的任务轮询器

通过 FOR UPDATE SKIP LOCKED 抢占 pending 任务，
初始化 ReviewContext，调用 ReviewPipeline 执行端到端评审。

启动方式:
    python worker.py
"""

from __future__ import annotations

import signal
import sys
import time
import traceback
from pathlib import Path

from app.core.config import BASE_DIR, get_settings
from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.engine import RetrievalEngine
from app.engines.retrieval.retriever import HybridRetriever
from app.infrastructure.db.dao import DocumentDAO, ReviewTaskDAO
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.llm.client import LLMClient
from app.infrastructure.messaging.kafka_manager import KafkaManager
from app.infrastructure.storage.oss_manager import OSSManager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore
from app.orchestration.pipeline import ReviewPipeline


class ReviewWorker:
    """评审 Worker — 轮询并处理任务"""

    def __init__(self):
        self._running = True
        self._settings = get_settings()

        # 初始化基础设施
        logger.info("Worker 正在初始化基础设施...")

        # LLM 客户端
        self._llm_client = LLMClient()

        # 向量存储
        self._vector_store = QdrantVectorStore()

        # BM25 索引
        self._bm25_manager = BM25Manager()

        # OSS 管理器
        self._oss_manager = OSSManager()

        # Kafka 管理器
        self._kafka_manager = KafkaManager()

        # 混合召回器
        self._hybrid_retriever = HybridRetriever(
            self._vector_store,
            self._bm25_manager,
        )

        # 初始化引擎
        self._doc_engine = DocumentEngine()
        self._retrieval_engine = RetrievalEngine(self._hybrid_retriever)
        self._judgment_engine = JudgmentEngine(self._llm_client)
        self._annotator_engine = AnnotationEngine()

        # 初始化流水线
        self._pipeline = ReviewPipeline(
            doc_engine=self._doc_engine,
            retrieval_engine=self._retrieval_engine,
            judgment_engine=self._judgment_engine,
            annotator_engine=self._annotator_engine,
        )

        # Context 工厂
        self._context_factory = ReviewContextFactory(
            qdrant_collection_prefix=self._settings.qdrant_collection_prefix,
        )

        logger.info("Worker 初始化完成")

    def run(self) -> None:
        """主循环: 轮询并处理任务"""
        logger.info(
            "Worker 启动 (polling=%ds, max_concurrent=%d)",
            self._settings.worker_polling_interval,
            self._settings.worker_max_concurrent,
        )

        while self._running:
            try:
                task = ReviewTaskDAO.claim_pending_task()

                if task is None:
                    time.sleep(self._settings.worker_polling_interval)
                    continue

                task_id = task["task_id"]
                document_id = task["document_id"]
                lib_type = task["lib_type"]

                logger.info(
                    "Worker 领取任务: task=%s, doc=%s, type=%s",
                    task_id,
                    document_id,
                    lib_type,
                )

                self._process_task(task_id, document_id, lib_type)

            except KeyboardInterrupt:
                logger.info("Worker 收到中断信号，正在退出...")
                self._running = False
            except Exception as e:
                logger.error("Worker 轮询异常: %s", e)
                time.sleep(self._settings.worker_polling_interval)

        self._shutdown()

    def _process_task(
        self,
        task_id: str,
        document_id: str,
        lib_type: str,
    ) -> None:
        """处理单个评审任务"""
        try:
            # 1. 创建 ReviewContext
            context = self._context_factory.create(lib_type)

            # 2. 获取文档信息
            doc_info = DocumentDAO.get_document(document_id)
            if doc_info is None:
                raise ValueError(f"文档不存在: {document_id}")

            oss_key = doc_info["oss_key"]

            # 3. 下载源文件到本地
            settings = get_settings()
            local_dir = BASE_DIR / settings.local_storage_dir / "input"
            local_dir.mkdir(parents=True, exist_ok=True)
            local_path = str(local_dir / f"{document_id}.docx")

            self._oss_manager.download(oss_key, local_path)

            # 4. 定义状态回调
            def status_callback(status: str):
                ReviewTaskDAO.update_status(task_id, status)

            # 5. 执行流水线
            result = self._pipeline.execute(
                task_id=task_id,
                document_id=document_id,
                file_path=local_path,
                context=context,
                status_callback=status_callback,
            )

            # 6. 上传结果文件到 OSS
            output_path = result["output_path"]
            result_oss_key = f"review_results/{task_id}_annotated.docx"

            self._oss_manager.upload(output_path, result_oss_key)

            # 6b. 上传 JSON 结果到 OSS
            json_output_path = result.get("json_output_path")
            result_json_key = ""
            if json_output_path:
                result_json_key = f"review_results/{task_id}_result.json"
                try:
                    self._oss_manager.upload(json_output_path, result_json_key)
                except Exception as e:
                    logger.warning("JSON 结果上传 OSS 失败: %s", e)
                    result_json_key = ""

            # 7. 更新任务状态为 completed
            ReviewTaskDAO.update_status(
                task_id=task_id,
                status="completed",
                stats_json=result["stats"],
                result_oss_key=result_oss_key,
                result_json_key=result_json_key,
            )

            # 8. 发布 Kafka 事件
            self._kafka_manager.publish_event(
                "task_completed",
                {
                    "task_id": task_id,
                    "document_id": document_id,
                    "stats": result["stats"],
                },
            )

            logger.info("任务处理完成: task=%s", task_id)

        except Exception as e:
            error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            logger.error("任务处理失败: task=%s, error=%s", task_id, error_msg)

            # 更新任务状态为 failed
            try:
                ReviewTaskDAO.update_status(
                    task_id=task_id,
                    status="failed",
                    error_message=error_msg[:5000],
                )
            except Exception as update_err:
                logger.error("状态更新失败: %s", update_err)

            # 发布失败事件
            self._kafka_manager.publish_event(
                "task_failed",
                {
                    "task_id": task_id,
                    "document_id": document_id,
                    "error": str(e),
                },
            )

    def _shutdown(self) -> None:
        """优雅关闭"""
        logger.info("Worker 正在关闭...")
        self._llm_client.shutdown()
        self._kafka_manager.close()
        logger.info("Worker 已关闭")

    def stop(self) -> None:
        """外部调用: 停止 Worker"""
        self._running = False


def main():
    """Worker 入口"""
    worker = ReviewWorker()

    # 注册信号处理
    def signal_handler(signum, frame):
        logger.info("收到信号 %s，准备退出...", signum)
        worker.stop()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    worker.run()


if __name__ == "__main__":
    main()
