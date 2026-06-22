"""
独立 Worker 进程 — 基于 HTTP 直连 + DB 悲观锁的任务处理器

API 通过 HTTP POST /tasks/dispatch 直接分发任务到 Worker，
Worker 调用 ReviewPipeline 执行端到端评审，直连 MySQL 更新状态。

启动方式:
    python worker.py
"""

from __future__ import annotations

import os
import signal
import sys
import time
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, BackgroundTasks, HTTPException
from pydantic import BaseModel
import uvicorn

from app.core.config import BASE_DIR, get_settings
from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.engine import RetrievalEngine
from app.engines.retrieval.retriever import HybridRetriever
from app.infrastructure.db.dao import DocumentDAO, ReviewTaskDAO
from app.infrastructure.db.async_task_dao import AsyncTaskDAO
from app.infrastructure.db.pool import get_pool
from app.infrastructure.index.bm25_manager import BM25Manager
from app.infrastructure.llm.client import LLMClient
from app.infrastructure.messaging.kafka_manager import KafkaManager
from app.infrastructure.messaging.redis_manager import RedisManager
from app.infrastructure.storage.oss_manager import OSSManager
from app.infrastructure.vector.qdrant_client import QdrantVectorStore
from app.engines.diagnosis.pipeline import DiagnosisPipeline
from app.engines.rule_task_handler import RuleTaskHandler
from app.orchestration.pipeline import ReviewPipeline


# ── FastAPI HTTP 任务分发服务 ────────────────────────────────────

_HEALTHY = False  # 由主循环更新，标记 Worker 是否正常运行
_BUSY = False     # 背压标志：当前是否有任务在执行

dispatch_app = FastAPI(title="Worker Dispatch", docs_url=None, redoc_url=None)


class DispatchRequest(BaseModel):
    task_id: str


class DispatchResponse(BaseModel):
    status: str
    task_id: str


class HealthResponse(BaseModel):
    status: str
    service: str = "bidding-review-worker"


# 全局 Worker 实例引用 (由 main() 设置)
_worker_instance: ReviewWorker | None = None


@dispatch_app.get("/health", response_model=HealthResponse)
@dispatch_app.get("/healthz", response_model=HealthResponse)
@dispatch_app.get("/", response_model=HealthResponse)
def health_check():
    """健康检查端点 — K8s liveness/readiness 探针"""
    if _HEALTHY:
        return HealthResponse(status="ok")
    raise HTTPException(status_code=503, detail="worker not ready")


@dispatch_app.post("/tasks/dispatch", response_model=DispatchResponse)
def dispatch_task(req: DispatchRequest, background_tasks: BackgroundTasks):
    """
    任务分发端点 — API 调用此接口分发评审任务

    背压策略：如果 Worker 正在处理任务，返回 429 拒绝新请求。
    任务在后台线程中执行（普通 def，非 async def），不阻塞事件循环。
    """
    global _BUSY
    if _BUSY:
        raise HTTPException(status_code=429, detail="Worker is currently busy")

    _BUSY = True
    background_tasks.add_task(_run_pipeline_in_thread, req.task_id)
    return DispatchResponse(status="accepted", task_id=req.task_id)


def _run_pipeline_in_thread(task_id: str) -> None:
    """
    后台线程执行 Pipeline（必须是普通 def，禁止 async def）

    FastAPI BackgroundTasks 对普通 def 函数自动放入线程池执行，
    不会阻塞 uvicorn 事件循环。
    """
    global _BUSY
    try:
        if _worker_instance is None:
            logger.error("Worker 实例未初始化，无法处理任务: %s", task_id)
            return

        # 从 MySQL 查询任务详情
        task = ReviewTaskDAO.get_task(task_id)
        if task is None:
            # 尝试 claim（兼容旧逻辑）
            task = ReviewTaskDAO.claim_pending_task()
            if task is None:
                logger.warning("任务不存在或已被抢占: %s", task_id)
                return

        tid = task["task_id"]
        document_id = task["document_id"]
        lib_type = task["lib_type"]
        task_type = task.get("task_type", "review")

        logger.info(
            "Worker 领取任务: task=%s, doc=%s, type=%s, task_type=%s",
            tid, document_id, lib_type, task_type,
        )

        if task_type == "diagnosis":
            _worker_instance._process_diagnosis_task(tid, document_id, lib_type, task)
        else:
            _worker_instance._process_task(tid, document_id, lib_type)

    except Exception as e:
        logger.error("Pipeline 执行异常: task=%s, error=%s", task_id, e)
    finally:
        _BUSY = False
        logger.info("任务执行完毕，Worker 已释放: task=%s", task_id)


def _start_dispatch_server(host: str = "0.0.0.0", port: int = 8002) -> None:
    """在守护线程中启动 FastAPI/uvicorn HTTP 服务"""
    t = threading.Thread(
        target=lambda: uvicorn.run(
            dispatch_app,
            host=host,
            port=port,
            log_level="warning",
        ),
        name="dispatch-server",
        daemon=True,
    )
    t.start()
    logger.info("Worker HTTP 分发服务已启动: http://%s:%d", host, port)


class ReviewWorker:
    """评审 Worker — 通过 HTTP 接收任务并处理"""

    def __init__(self):
        self._running = True
        self._settings = get_settings()

        # 后台执行 Pipeline 的线程池 (max_workers=1 保证串行)
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="pipeline",
        )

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

        # Redis 管理器 (规则任务队列 + 进度缓存)
        self._redis_manager = RedisManager()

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

        # 诊断管线 (复用相同引擎实例)
        self._diagnosis_pipeline = DiagnosisPipeline(
            doc_engine=self._doc_engine,
            hybrid_retriever=self._hybrid_retriever,
            judgment_engine=self._judgment_engine,
            annotator_engine=self._annotator_engine,
        )

        # Context 工厂
        self._context_factory = ReviewContextFactory(
            qdrant_collection_prefix=self._settings.qdrant_collection_prefix,
        )

        # 规则任务处理器 (复用已初始化的 Qdrant/BM25/ContextFactory)
        self._rule_task_handler = RuleTaskHandler(
            vector_store=self._vector_store,
            bm25_manager=self._bm25_manager,
            context_factory=self._context_factory,
        )

        # 主动初始化数据库连接池 (启动时验证 MySQL 连通性)
        get_pool()

        logger.info("Worker 初始化完成")

    @staticmethod
    def _write_heartbeat() -> None:
        """写入心跳时间戳到 /tmp/worker_heartbeat"""
        try:
            with open("/tmp/worker_heartbeat", "w") as f:
                f.write(str(int(time.time())))
        except OSError:
            pass  # 心跳写入失败不影响主流程

    def run(self) -> None:
        """主循环: 保活 + 心跳，任务由 HTTP dispatch 端点驱动"""
        global _HEALTHY

        logger.info("Worker 启动 (HTTP dispatch mode)")

        # 首次心跳
        self._write_heartbeat()

        # 标记 Worker 就绪，健康检查开始返回 200
        _HEALTHY = True

        # 启动规则任务处理线程 (Redis List BRPOP)
        rule_thread = threading.Thread(
            target=self._rule_task_loop,
            name="rule-task-worker",
            daemon=True,
        )
        rule_thread.start()
        logger.info("规则任务处理线程已启动")

        # 主线程保活循环 (HTTP 服务在守护线程中运行)
        stop_event = threading.Event()
        while self._running:
            try:
                self._write_heartbeat()
                # 阻塞等待，直到 stop() 被调用
                if stop_event.wait(timeout=30):
                    break
            except KeyboardInterrupt:
                logger.info("Worker 收到中断信号，正在退出...")
                self._running = False

        self._shutdown()

    def _rule_task_loop(self) -> None:
        """规则任务处理循环 — 独立线程，通过 Redis List BRPOP 消费"""
        queue_key = self._settings.redis_queue_key
        logger.info("规则任务循环启动 (queue_key=%s)", queue_key)

        while self._running:
            try:
                task_id = self._redis_manager.dequeue(queue_key, timeout=3)
                if task_id is None:
                    continue  # 超时，继续等待

                logger.info("规则任务出队: task_id=%s", task_id)

                # 从 MySQL 读取任务详情
                task = AsyncTaskDAO.get_by_task_id(task_id)
                if task is None:
                    logger.warning("规则任务记录不存在: task_id=%s", task_id)
                    continue

                # 分发处理
                self._rule_task_handler.dispatch(task_id, task)

            except Exception as e:
                logger.error("规则任务循环异常: %s", e)
                time.sleep(2)

        logger.info("规则任务循环已退出")

    def _process_task(
        self,
        task_id: str,
        document_id: str,
        lib_type: str,
    ) -> None:
        """
        处理单个评审任务 — 三阶段解耦生命周期

        阶段 1（计算）：Pipeline 执行，无任何 Kafka 连接
        阶段 2（真理落库）：将最终状态写入 MySQL（唯一权威来源）
        阶段 3（事件广播）：临时 Kafka 发布，异常完全隔离
        """
        status = "failed"
        event_payload: dict = {"task_id": task_id, "document_id": document_id}

        try:
            # ── 阶段 1：计算 ──────────────────────────────────────────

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
            def status_callback(cb_status: str):
                ReviewTaskDAO.update_status(task_id, cb_status)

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

            # 6c. 清理本地临时文件
            for fpath in [local_path, output_path, json_output_path]:
                if fpath:
                    try:
                        os.remove(fpath)
                    except OSError as e:
                        logger.warning("本地文件删除失败: %s, error=%s", fpath, e)

            # ── 阶段 2：真理落库（成功路径）───────────────────────────
            ReviewTaskDAO.update_status(
                task_id=task_id,
                status="completed",
                stats_json=result["stats"],
                result_oss_key=result_oss_key,
                result_json_key=result_json_key,
            )
            # 落库成功后才更新 status 和 payload
            status = "completed"
            event_payload["stats"] = result["stats"]

            logger.info("任务处理完成: task=%s", task_id)

        except Exception as e:
            error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            logger.error("任务处理失败: task=%s, error=%s", task_id, error_msg)
            event_payload["error"] = str(e)

            # ── 阶段 2：真理落库（失败路径）───────────────────────────
            try:
                ReviewTaskDAO.update_status(
                    task_id=task_id,
                    status="failed",
                    error_message=error_msg[:5000],
                )
            except Exception as update_err:
                logger.error("状态更新失败: %s", update_err)

        finally:
            # ── 阶段 3：事件广播（隔离）────────────────────────────────
            # 独立 try/except，Kafka 的任何异常绝不影响 _BUSY 释放
            try:
                self._kafka_manager.publish_event(
                    f"task_{status}", event_payload,
                )
            except Exception:
                logger.exception("Kafka 事件广播失败（已吞没）: task=%s", task_id)

    def _process_diagnosis_task(
        self,
        task_id: str,
        document_id: str,
        lib_type: str,
        task: dict,
    ) -> None:
        """
        处理诊断任务 — 三阶段解耦生命周期

        阶段 1（计算）：DiagnosisPipeline 执行，无任何 Kafka 连接
        阶段 2（真理落库）：将最终状态写入 MySQL（唯一权威来源）
        阶段 3（事件广播）：临时 Kafka 发布，异常完全隔离
        """
        status = "failed"
        event_payload: dict = {"task_id": task_id, "document_id": document_id}

        try:
            # ── 阶段 1：计算 ──────────────────────────────────────────

            # 1. 创建 ReviewContext
            context = self._context_factory.create(lib_type)

            # 2. 获取文档信息并下载
            doc_info = DocumentDAO.get_document(document_id)
            if doc_info is None:
                raise ValueError(f"文档不存在: {document_id}")

            oss_key = doc_info["oss_key"]
            settings = get_settings()
            local_dir = BASE_DIR / settings.local_storage_dir / "input"
            local_dir.mkdir(parents=True, exist_ok=True)
            local_path = str(local_dir / f"{document_id}.docx")
            self._oss_manager.download(oss_key, local_path)

            # 3. 解析 expected_findings (如果有)
            expected_findings = None
            import json as _json
            raw_meta = task.get("metadata") or task.get("extra_info") or ""
            if raw_meta:
                try:
                    meta = _json.loads(raw_meta) if isinstance(raw_meta, str) else raw_meta
                    ef_list = meta.get("expected_findings")
                    if ef_list:
                        from app.core.schemas import ExpectedFinding
                        expected_findings = [ExpectedFinding(**ef) for ef in ef_list]
                except Exception as e:
                    logger.warning("诊断任务 expected_findings 解析失败: %s", e)

            # 4. 更新状态为 processing
            ReviewTaskDAO.update_status(task_id, "processing")

            # 5. 执行诊断管线
            report = self._diagnosis_pipeline.execute(
                task_id=task_id,
                file_path=local_path,
                context=context,
                expected_findings=expected_findings,
            )

            # 5b. 上传诊断报告到 OSS 并清理本地文件
            diagnosis_path = report.report_path if hasattr(report, "report_path") else None
            if not diagnosis_path:
                settings_obj = get_settings()
                diagnosis_path = str(
                    BASE_DIR / settings_obj.local_storage_dir / "output" / f"{task_id}_diagnosis.json"
                )
            try:
                diagnosis_oss_key = f"review_results/{task_id}_diagnosis.json"
                self._oss_manager.upload(diagnosis_path, diagnosis_oss_key)
            except Exception as e:
                logger.warning("诊断报告上传 OSS 失败: %s", e)
            for fpath in [local_path, diagnosis_path]:
                if fpath:
                    try:
                        os.remove(fpath)
                    except OSError as e:
                        logger.warning("本地文件删除失败: %s, error=%s", fpath, e)

            # ── 阶段 2：真理落库（成功路径）───────────────────────────
            stats_summary = report.summary
            ReviewTaskDAO.update_status(
                task_id=task_id,
                status="completed",
                stats_json=stats_summary,
            )
            # 落库成功后才更新 status 和 payload
            status = "completed"
            event_payload["stats"] = stats_summary

            logger.info("诊断任务处理完成: task=%s", task_id)

        except Exception as e:
            error_msg = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
            logger.error("诊断任务处理失败: task=%s, error=%s", task_id, error_msg)
            event_payload["error"] = str(e)

            # ── 阶段 2：真理落库（失败路径）───────────────────────────
            try:
                ReviewTaskDAO.update_status(
                    task_id=task_id,
                    status="failed",
                    error_message=error_msg[:5000],
                )
            except Exception as update_err:
                logger.error("诊断任务状态更新失败: %s", update_err)

        finally:
            # ── 阶段 3：事件广播（隔离）────────────────────────────────
            try:
                self._kafka_manager.publish_event(
                    f"task_{status}", event_payload,
                )
            except Exception:
                logger.exception(
                    "Kafka 事件广播失败（已吞没）: diagnosis task=%s", task_id,
                )

    def _shutdown(self) -> None:
        """优雅关闭"""
        logger.info("Worker 正在关闭...")
        self._executor.shutdown(wait=False)
        self._llm_client.shutdown()
        self._kafka_manager.close()
        self._redis_manager.close()
        logger.info("Worker 已关闭")

    def stop(self) -> None:
        """外部调用: 停止 Worker"""
        self._running = False


def main():
    """Worker 入口"""
    global _worker_instance

    settings = get_settings()

    # 启动 HTTP 分发服务 (FastAPI/uvicorn, 端口 8002)
    _start_dispatch_server(
        host="0.0.0.0",
        port=settings.worker_http_port,
    )

    worker = ReviewWorker()
    _worker_instance = worker

    # 注册信号处理
    def signal_handler(signum, frame):
        logger.info("收到信号 %s，准备退出...", signum)
        worker.stop()

    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, signal_handler)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal_handler)

    worker.run()


if __name__ == "__main__":
    main()
