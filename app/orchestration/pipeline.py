"""
编排层流水线 (Review Pipeline)

系统的"总导演"。将底层各个独立的引擎串联起来，
形成完整的评审流水线。

核心原则:
- 纯粹调度，不包含任何业务逻辑
- 状态机管理，捕获全局异常
- 统计打点透明，PipelineStats 记录漏斗数据
- 8 线程并发处理条款，充分利用多核 CPU
"""

from __future__ import annotations

import gc
import json
import os
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any

from app.core.config import BASE_DIR, get_settings
from app.core.constants import PipelineConfig
from app.core.context import ReviewContext
from app.core.exceptions import PipelineError
from app.core.logger import logger
from app.core.schemas import (
    Clause,
    JudgmentResult,
    PipelineStats,
    RiskItem,
)
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.engine import RetrievalEngine


class ReviewPipeline:
    """
    评审流水线 — 端到端执行单个评审任务

    依赖注入: 所有引擎实例在初始化时注入，
    Pipeline 不硬编码实例化具体的业务模型。
    """

    # 并发线程数 (用于检索+判决)
    WORKER_THREADS = 8

    def __init__(
        self,
        doc_engine: DocumentEngine,
        retrieval_engine: RetrievalEngine,
        judgment_engine: JudgmentEngine,
        annotator_engine: AnnotationEngine,
    ):
        self.doc_engine = doc_engine
        self.retrieval_engine = retrieval_engine
        self.judgment_engine = judgment_engine
        self.annotator_engine = annotator_engine

    def _process_clause(
        self,
        clause: Clause,
        context: ReviewContext,
    ) -> dict[str, Any] | None:
        """
        处理单条条款 (线程安全)

        Returns:
            处理结果字典，或 None (无候选规则时)
        """
        try:
            # 检索
            candidates = self.retrieval_engine.search(clause, context)

            if not candidates:
                return {"type": "skip"}

            # 判决
            result = self.judgment_engine.evaluate(
                clause.text, candidates, context
            )

            return {
                "type": "judged",
                "clause": clause,
                "candidates": candidates,
                "result": result,
            }
        except Exception as e:
            logger.warning(
                "[Pipeline] 条款处理异常 (clause=%s): %s",
                getattr(clause, 'clause_id', '?'), e,
            )
            return {"type": "error"}

    def execute(
        self,
        task_id: str,
        document_id: str,
        file_path: str,
        context: ReviewContext,
        status_callback: Any = None,
    ) -> dict[str, Any]:
        """
        执行单个评审任务的端到端流水线

        Args:
            task_id: 任务 ID
            document_id: 文档 ID
            file_path: 本地 Word 文件路径
            context: 全局不可变上下文
            status_callback: 可选的状态回调函数 (status: str) -> None

        Returns:
            包含以下键的字典:
            - stats: PipelineStats 统计数据
            - output_path: 批注后文档路径
            - risks: 风险项列表摘要

        Raises:
            PipelineError: 流水线执行失败 (被顶层 try...except 捕获)
        """
        stats = PipelineStats()
        start_time = time.time()

        try:
            # ── Step 1: 解析提取 ──────────────────────────────
            logger.info("[Pipeline] Step 1: 文档解析 (task=%s)", task_id)
            doc_obj, clauses = self.doc_engine.extract_clauses(file_path)
            stats.total_clauses = len(clauses)
            logger.info(
                "[Pipeline] 解析完成: %d 条款 (task=%s)",
                len(clauses),
                task_id,
            )

            # ── Step 2: 状态推进 → retrieving ─────────────────
            if status_callback:
                status_callback("retrieving")

            # ── Step 3: 多线程并发 (检索 + 判决) ──────────────
            logger.info(
                "[Pipeline] Step 3: 检索+判决循环 (task=%s, threads=%d)",
                task_id, self.WORKER_THREADS,
            )
            all_risks: list[RiskItem] = []
            stats_lock = threading.Lock()

            # 流式分块处理
            total_chunks = (len(clauses) + PipelineConfig.CHUNK_SIZE - 1) // PipelineConfig.CHUNK_SIZE
            for chunk_start in range(0, len(clauses), PipelineConfig.CHUNK_SIZE):
                chunk_end = min(
                    chunk_start + PipelineConfig.CHUNK_SIZE,
                    len(clauses),
                )
                chunk = clauses[chunk_start:chunk_end]
                chunk_idx = chunk_start // PipelineConfig.CHUNK_SIZE + 1
                chunk_time = time.time()

                # 多线程并发处理 chunk 内的条款
                with ThreadPoolExecutor(max_workers=self.WORKER_THREADS) as executor:
                    future_to_clause = {
                        executor.submit(self._process_clause, clause, context): clause
                        for clause in chunk
                    }

                    for future in as_completed(future_to_clause):
                        result = future.result()
                        if result is None:
                            with stats_lock:
                                stats.gated_skip += 1
                            continue

                        rtype = result["type"]
                        if rtype == "skip":
                            with stats_lock:
                                stats.gated_skip += 1
                        elif rtype == "error":
                            with stats_lock:
                                stats.gated_skip += 1
                        elif rtype == "judged":
                            clause = result["clause"]
                            candidates = result["candidates"]
                            judgment = result["result"]

                            with stats_lock:
                                stats.recall_hit += 1
                                stats.recall_rules += len(candidates)
                                stats.rerank_pass += 1
                                stats.rerank_rules += len(candidates)
                                stats.llm_judged += 1

                            if judgment.is_violation:
                                annotation_text = (
                                    judgment.matched_opinion
                                    or judgment.thought
                                    or "审查意见: 存在偏离"
                                )

                                risk_item = RiskItem(
                                    clause=clause,
                                    judgment=judgment,
                                    annotation_text=annotation_text,
                                )
                                with stats_lock:
                                    stats.llm_deviate += 1
                                    all_risks.append(risk_item)

                # 每个 chunk 处理完毕后释放中间对象
                gc.collect()
                elapsed_chunk = time.time() - chunk_time
                logger.info(
                    "[Pipeline] 进度: chunk %d/%d (条款 %d-%d/%d), "
                    "耗时 %.1fs, 偏离累计=%d, 跳过=%d",
                    chunk_idx, total_chunks,
                    chunk_start + 1, chunk_end, len(clauses),
                    elapsed_chunk,
                    stats.llm_deviate, stats.gated_skip,
                )

            # 计算去重统计
            stats.dedup_removed = stats.rerank_rules - stats.llm_judged

            # ── Step 4: 状态推进 → generating ─────────────────
            if status_callback:
                status_callback("generating")

            # ── Step 5: 时空覆写 (批注) ───────────────────────
            logger.info(
                "[Pipeline] Step 5: 生成批注 (task=%s, risks=%d)",
                task_id,
                len(all_risks),
            )

            settings = get_settings()
            output_dir = BASE_DIR / settings.local_storage_dir / "output"
            output_dir.mkdir(parents=True, exist_ok=True)
            output_path = str(output_dir / f"{task_id}_annotated.docx")

            self.annotator_engine.apply_annotations(
                doc_obj, all_risks, output_path
            )

            # ── Step 5b: 生成 JSON 结果文件 ───────────────────
            json_output_path = str(output_dir / f"{task_id}_result.json")
            json_data = {
                "task_id": task_id,
                "lib_type": context.lib_type,
                "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "total_risks": len(all_risks),
                "stats": stats.model_dump(),
                "risks": [
                    {
                        "clause_text": r.clause.text,
                        "matched_rule_id": r.judgment.matched_rule_id,
                        "matched_opinion": r.judgment.matched_opinion,
                        "thought": r.judgment.thought,
                    }
                    for r in all_risks
                ],
            }
            with open(json_output_path, "w", encoding="utf-8") as f:
                json.dump(json_data, f, ensure_ascii=False, indent=2)
            logger.info(
                "[Pipeline] JSON 结果已生成: %s (%d 条风险)",
                json_output_path, len(all_risks),
            )

            # ── Step 6: 聚合统计 ──────────────────────────────
            elapsed = time.time() - start_time
            logger.info(
                "[Pipeline] 完成: task=%s, 耗时=%.1fs, 偏离=%d/%d",
                task_id,
                elapsed,
                stats.llm_deviate,
                stats.total_clauses,
            )

            return {
                "stats": stats.model_dump(),
                "output_path": output_path,
                "json_output_path": json_output_path,
                "risks": [
                    {
                        "clause_id": r.clause.clause_id,
                        "is_violation": r.judgment.is_violation,
                        "thought": r.judgment.thought[:100],
                        "matched_rule_id": r.judgment.matched_rule_id,
                    }
                    for r in all_risks
                ],
                "elapsed_seconds": round(elapsed, 1),
            }

        except PipelineError:
            raise
        except Exception as e:
            elapsed = time.time() - start_time
            error_msg = f"流水线执行异常 ({elapsed:.1f}s): {type(e).__name__}: {e}"
            logger.error("[Pipeline] %s (task=%s)", error_msg, task_id)
            raise PipelineError(error_msg, detail=str(e)) from e
