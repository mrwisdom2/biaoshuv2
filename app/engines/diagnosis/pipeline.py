"""
诊断流水线 (Diagnosis Pipeline)

应审未审诊断的核心执行器。包装现有的评审引擎组件，
以单线程顺序方式逐阶段追踪每个条款的流转状态，
输出结构化的归因报告。

核心原则:
- 不修改现有引擎代码，在外层重新编排调用顺序
- 单线程顺序执行，确保追踪的确定性和可读性
- 复用现有的引擎实例和过滤器类
"""

from __future__ import annotations

import json
import os
from difflib import SequenceMatcher
from typing import Any

from app.core.config import BASE_DIR, get_settings
from app.core.constants import RetrievalConfig
from app.core.context import ReviewContext
from app.core.logger import logger
from app.core.schemas import (
    Clause,
    DiagnosisReport,
    DiagnosisStage,
    DiagnosisTrace,
    ExpectedFinding,
    JudgmentResult,
    MissReason,
    RiskItem,
    StageResult,
)
from app.engines.document.annotator import AnnotationEngine
from app.engines.document.parser import DocumentEngine
from app.engines.judgment.engine import JudgmentEngine
from app.engines.retrieval.filters import (
    BaseFilter,
    CrossEncoderFilter,
    MMRFilter,
    OpinionDeduplicator,
    SimilarityGateFilter,
)
from app.engines.retrieval.retriever import HybridRetriever


class DiagnosisPipeline:
    """
    诊断流水线 — 逐阶段追踪每个条款的评审状态

    与正式 ReviewPipeline 的关键区别:
    - 单线程顺序执行 (非 8 线程并发)
    - 每个阶段前后记录状态 (StageResult)
    - 支持预期结果对比 (ExpectedFinding)
    - 输出归因报告 (DiagnosisReport)
    """

    # 过滤器与阶段的映射关系
    _FILTER_STAGE_MAP: dict[str, tuple[DiagnosisStage, MissReason]] = {
        "SimilarityGateFilter": (DiagnosisStage.GATE_PASSED, MissReason.GATE_BLOCKED),
        "MMRFilter": (DiagnosisStage.MMR_PASSED, MissReason.MMR_REMOVED),
        "CrossEncoderFilter": (DiagnosisStage.CROSS_PASSED, MissReason.CROSS_BLOCKED),
        "OpinionDeduplicator": (DiagnosisStage.DEDUP_PASSED, MissReason.DEDUP_REMOVED),
    }

    def __init__(
        self,
        doc_engine: DocumentEngine,
        hybrid_retriever: HybridRetriever,
        judgment_engine: JudgmentEngine,
        annotator_engine: AnnotationEngine,
        filters: list[BaseFilter] | None = None,
    ):
        self._doc_engine = doc_engine
        self._retriever = hybrid_retriever
        self._judgment_engine = judgment_engine
        self._annotator_engine = annotator_engine

        # 默认过滤器链 (与 RetrievalEngine 相同)
        if filters is None:
            self._filters: list[BaseFilter] = [
                SimilarityGateFilter(),
                MMRFilter(),
                CrossEncoderFilter(),
                OpinionDeduplicator(),
            ]
        else:
            self._filters = filters

    def _run_retrieval(
        self,
        clause: Clause,
        context: ReviewContext,
    ) -> tuple[list[dict[str, Any]], list[StageResult], MissReason | None, str | None]:
        """
        逐步执行检索阶段: 混合召回 → 各过滤器

        Returns:
            (final_candidates, stage_results, miss_reason, miss_detail)
            - final_candidates: 最终候选规则 (可能为空)
            - stage_results: 每个阶段的记录
            - miss_reason: 如果在此阶段被拦截，返回原因; 否则 None
            - miss_detail: 拦截详情描述
        """
        stages: list[StageResult] = []
        clause_id = clause.clause_id

        # Step 1: 混合检索
        candidates = self._retriever.retrieve(
            query_text=clause.text,
            context=context,
        )

        if not candidates:
            stages.append(StageResult(
                stage=DiagnosisStage.RETRIEVED,
                passed=False,
                detail={"count": 0},
            ))
            return [], stages, MissReason.NO_RECALL, "混合检索返回 0 条候选规则"

        # 记录检索成功
        top1_score = candidates[0].get("vector_score", 0.0)
        top1_rrf = candidates[0].get("rrf_score", 0.0)
        stages.append(StageResult(
            stage=DiagnosisStage.RETRIEVED,
            passed=True,
            detail={
                "count": len(candidates),
                "top1_vector_score": round(top1_score, 4),
                "top1_rrf_score": round(top1_rrf, 4),
                "rule_ids": [c.get("rule_id", "?") for c in candidates],
            },
        ))

        # Step 2: 逐过滤器执行
        for f in self._filters:
            filter_name = type(f).__name__
            stage_info = self._FILTER_STAGE_MAP.get(filter_name)
            if stage_info is None:
                continue

            diag_stage, miss_reason = stage_info
            before_count = len(candidates)

            candidates = f.process(candidates, clause.text, context)

            after_count = len(candidates)

            if after_count == 0:
                # 被此过滤器拦截
                detail = self._build_filter_detail(filter_name, before_count, candidates)
                stages.append(StageResult(
                    stage=diag_stage,
                    passed=False,
                    detail=detail,
                ))
                miss_detail = self._build_miss_detail(filter_name, detail)
                return [], stages, miss_reason, miss_detail
            else:
                # 通过
                detail = self._build_filter_detail(filter_name, before_count, candidates)
                stages.append(StageResult(
                    stage=diag_stage,
                    passed=True,
                    detail=detail,
                ))

        return candidates, stages, None, None

    def _run_judgment(
        self,
        clause: Clause,
        candidates: list[dict[str, Any]],
        context: ReviewContext,
    ) -> tuple[StageResult, JudgmentResult | None, MissReason | None, str | None]:
        """
        执行 LLM 判决阶段

        Returns:
            (stage_result, judgment, miss_reason, miss_detail)
        """
        try:
            judgment = self._judgment_engine.evaluate(
                clause.text, candidates, context
            )
        except Exception as e:
            stage = StageResult(
                stage=DiagnosisStage.LLM_JUDGED,
                passed=False,
                detail={"error": str(e)},
            )
            return stage, None, MissReason.LLM_ERROR, f"LLM 调用异常: {type(e).__name__}: {e}"

        if judgment.is_violation:
            stage = StageResult(
                stage=DiagnosisStage.LLM_JUDGED,
                passed=True,
                detail={
                    "is_violation": True,
                    "matched_rule_id": judgment.matched_rule_id or "",
                    "matched_opinion": judgment.matched_opinion or "",
                },
            )
            return stage, judgment, None, None
        else:
            thought_preview = (
                judgment.thought[:200].replace("\n", " ") if judgment.thought else "(空)"
            )
            stage = StageResult(
                stage=DiagnosisStage.LLM_JUDGED,
                passed=False,
                detail={
                    "is_violation": False,
                    "thought": thought_preview,
                },
            )
            return stage, judgment, MissReason.LLM_NO_VIOLATION, f"LLM 判定不违规: {thought_preview}"

    def _trace_clause(
        self,
        clause: Clause,
        context: ReviewContext,
    ) -> tuple[DiagnosisTrace, RiskItem | None]:
        """
        对单个条款执行全流水线追踪

        Returns:
            (trace, risk_item)
            - trace: 该条款的完整诊断追踪
            - risk_item: 如果检出则为 RiskItem，否则 None
        """
        clause_id = clause.clause_id
        all_stages: list[StageResult] = []

        # 阶段 0: PARSED (条款已被提取，所以标记通过)
        all_stages.append(StageResult(
            stage=DiagnosisStage.PARSED,
            passed=True,
            detail={"text_length": len(clause.text)},
        ))

        # 阶段 1-4: 检索 + 过滤链
        candidates, retrieval_stages, miss_reason, miss_detail = self._run_retrieval(
            clause, context
        )
        all_stages.extend(retrieval_stages)

        # 调试: 保存候选规则详情
        if hasattr(self, "_debug_clause_details"):
            self._debug_clause_details.setdefault(clause_id, {})
            self._debug_clause_details[clause_id]["candidates"] = candidates

        if miss_reason is not None:
            # 在检索/过滤阶段被拦截
            trace = DiagnosisTrace(
                clause_id=clause_id,
                clause_text=clause.text,
                stage_results=all_stages,
                miss_reason=miss_reason,
                miss_detail=miss_detail,
            )
            return trace, None

        # 阶段 5: LLM 判决
        judgment_stage, judgment_result, llm_miss, llm_detail = self._run_judgment(
            clause, candidates, context
        )
        all_stages.append(judgment_stage)

        # 调试: 保存判决详情和匹配规则
        if hasattr(self, "_debug_clause_details") and clause_id in self._debug_clause_details:
            self._debug_clause_details[clause_id]["judgment"] = judgment_result
            # 找到匹配的规则详情
            if judgment_result and judgment_result.matched_rule_id:
                for c in candidates:
                    payload = c.get("payload", c)
                    if payload.get("rule_id") == judgment_result.matched_rule_id:
                        self._debug_clause_details[clause_id]["matched_rule"] = payload
                        break

        if llm_miss is not None:
            trace = DiagnosisTrace(
                clause_id=clause_id,
                clause_text=clause.text,
                stage_results=all_stages,
                miss_reason=llm_miss,
                miss_detail=llm_detail,
            )
            return trace, None

        # 全部通过 → 检出
        trace = DiagnosisTrace(
            clause_id=clause_id,
            clause_text=clause.text,
            stage_results=all_stages,
            miss_reason=None,
            miss_detail=None,
        )

        annotation_text = (
            judgment_result.matched_opinion
            or judgment_result.thought
            or "审查意见: 存在偏离"
        )
        risk_item = RiskItem(
            clause=clause,
            judgment=judgment_result,
            annotation_text=annotation_text,
        )

        return trace, risk_item

    def _match_expectations(
        self,
        expected_findings: list[ExpectedFinding],
        all_traces: list[DiagnosisTrace],
        detected_risks: list[RiskItem],
    ) -> tuple[list[dict], list[dict], list[dict]]:
        """
        将预期结果与实际检出结果对比

        Returns:
            (missed_findings, matched_findings, unmatched_expectations)
        """
        missed: list[dict] = []
        matched: list[dict] = []
        unmatched: list[dict] = []

        for ef in expected_findings:
            # 在解析后的条款中查找匹配
            best_match_trace = None
            best_ratio = 0.0

            for trace in all_traces:
                ratio = SequenceMatcher(
                    None, ef.clause_keyword, trace.clause_text
                ).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_match_trace = trace

            if best_ratio < 0.8 or best_match_trace is None:
                # 无法匹配到任何条款
                closest_text = best_match_trace.clause_text[:100] if best_match_trace else ""
                unmatched.append({
                    "clause_keyword": ef.clause_keyword,
                    "expected_rule_id": ef.expected_rule_id,
                    "description": ef.description,
                    "reason": MissReason.NOT_PARSED.value,
                    "best_match_ratio": round(best_ratio, 4),
                    "closest_clause_text": closest_text,
                })
                continue

            # 找到了匹配的条款，检查是否被检出
            if best_match_trace.miss_reason is None:
                # 成功检出
                matched.append({
                    "clause_keyword": ef.clause_keyword,
                    "expected_rule_id": ef.expected_rule_id,
                    "description": ef.description,
                    "clause_id": best_match_trace.clause_id,
                    "match_ratio": round(best_ratio, 4),
                })
            else:
                # 未检出 — 归因分析
                missed.append({
                    "clause_keyword": ef.clause_keyword,
                    "expected_rule_id": ef.expected_rule_id,
                    "description": ef.description,
                    "clause_id": best_match_trace.clause_id,
                    "match_ratio": round(best_ratio, 4),
                    "miss_reason": best_match_trace.miss_reason.value,
                    "miss_detail": best_match_trace.miss_detail or "",
                    "stage_results": [
                        sr.model_dump() for sr in best_match_trace.stage_results
                    ],
                })

        return missed, matched, unmatched

    def execute(
        self,
        task_id: str,
        file_path: str,
        context: ReviewContext,
        expected_findings: list[ExpectedFinding] | None = None,
    ) -> DiagnosisReport:
        """
        执行诊断流水线

        Args:
            task_id: 诊断任务 ID
            file_path: 本地 Word 文件路径
            context: 全局不可变上下文
            expected_findings: 可选的预期检出项列表

        Returns:
            DiagnosisReport 诊断报告
        """
        logger.info("[诊断] ═══ 开始诊断管线 (task=%s) ═══", task_id)

        # 调试用: 记录每个条款的候选规则和判决详情
        self._debug_clause_details: dict[str, dict] = {}

        # Step 1: 解析文档
        logger.info("[诊断] Step 1: 文档解析")
        doc_obj, clauses = self._doc_engine.extract_clauses(file_path)
        logger.info("[诊断] 解析完成: %d 条款", len(clauses))

        # Step 2: 逐条款追踪 (单线程顺序执行)
        logger.info("[诊断] Step 2: 逐条款追踪 (%d 条)", len(clauses))
        all_traces: list[DiagnosisTrace] = []
        detected_risks: list[RiskItem] = []

        for i, clause in enumerate(clauses):
            logger.info(
                "[诊断] 追踪条款 %d/%d: %s",
                i + 1, len(clauses), clause.clause_id,
            )
            trace, risk = self._trace_clause(clause, context)
            all_traces.append(trace)
            if risk is not None:
                detected_risks.append(risk)

        # Step 3: 统计汇总
        detected_count = len(detected_risks)
        missed_count = len(clauses) - detected_count

        # 统计相邻 chunk 合并次数 (模拟批注阶段的合并预处理)
        merged_risks_count = 0
        if detected_risks:
            risks_before_merge = len(detected_risks)
            merged_risks = self._annotator_engine._merge_adjacent_risks(detected_risks)
            risks_after_merge = len(merged_risks)
            merged_risks_count = risks_before_merge - risks_after_merge

        # 统计各 MissReason 的分布
        reason_counts: dict[str, int] = {}
        for trace in all_traces:
            if trace.miss_reason is not None:
                key = trace.miss_reason.value
                reason_counts[key] = reason_counts.get(key, 0) + 1

        summary = {
            "total_clauses": len(clauses),
            "detected": detected_count,
            "missed": missed_count,
            "merged_risks": merged_risks_count,
            **reason_counts,
        }

        logger.info(
            "[诊断] ═══ 条款漏斗汇总 ═══\n"
            "  总条款数:   %d\n"
            "  检出:       %d\n"
            "  遗漏:       %d\n"
            "  合并风险:   %d\n"
            "  归因分布:   %s\n"
            "═══════════════════════",
            len(clauses), detected_count, missed_count, merged_risks_count, reason_counts,
        )

        # Step 4: 预期结果对比
        missed_findings: list[dict] = []
        matched_findings: list[dict] = []
        unmatched_expectations: list[dict] = []

        if expected_findings:
            logger.info("[诊断] Step 4: 预期结果对比 (%d 项预期)", len(expected_findings))
            missed_findings, matched_findings, unmatched_expectations = (
                self._match_expectations(expected_findings, all_traces, detected_risks)
            )
            logger.info(
                "[诊断] 预期对比结果: matched=%d, missed=%d, unmatched=%d",
                len(matched_findings), len(missed_findings), len(unmatched_expectations),
            )

        # Step 5: 生成报告
        report = DiagnosisReport(
            summary=summary,
            missed_findings=missed_findings,
            matched_findings=matched_findings,
            unmatched_expectations=unmatched_expectations,
            all_traces=all_traces,
        )

        # Step 6: 输出 JSON 文件
        self._write_report(task_id, report)

        logger.info("[诊断] ═══ 诊断完成 (task=%s) ═══", task_id)

        return report

    def _write_report(self, task_id: str, report: DiagnosisReport) -> str:
        """将诊断报告写入 JSON 文件"""
        settings = get_settings()
        output_dir = BASE_DIR / settings.local_storage_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = str(output_dir / f"{task_id}_diagnosis.json")

        data = report.model_dump()

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        logger.info("[诊断] 报告已写入: %s", output_path)
        return output_path

    @staticmethod
    def _build_filter_detail(
        filter_name: str,
        before_count: int,
        after_candidates: list[dict[str, Any]],
    ) -> dict:
        """构建过滤器阶段的详情信息"""
        detail: dict[str, Any] = {
            "filter": filter_name,
            "before_count": before_count,
            "after_count": len(after_candidates),
        }

        # 附加关键分数
        if filter_name == "SimilarityGateFilter" and after_candidates:
            top1 = after_candidates[0]
            detail["top1_vector_score"] = round(top1.get("vector_score", 0.0), 4)
            detail["top1_rrf_score"] = round(top1.get("rrf_score", 0.0), 4)
            detail["threshold"] = RetrievalConfig.SIMILARITY_GATE_THRESHOLD
        elif filter_name == "CrossEncoderFilter":
            detail["threshold"] = RetrievalConfig.CROSS_ENCODER_THRESHOLD
            # 附加所有候选的 cross_score
            scores = []
            for c in after_candidates:
                scores.append({
                    "rule_id": c.get("rule_id", "?"),
                    "cross_score": round(c.get("cross_score", 0.0), 4),
                })
            if scores:
                detail["candidates"] = scores

        return detail

    @staticmethod
    def _build_miss_detail(filter_name: str, detail: dict) -> str:
        """从过滤器详情构建人类可读的拦截描述"""
        if filter_name == "SimilarityGateFilter":
            return (
                f"相似度门控拦截: top1_vector_score={detail.get('top1_vector_score', '?')} "
                f"< threshold={detail.get('threshold', '?')}"
            )
        elif filter_name == "CrossEncoderFilter":
            return (
                f"CrossEncoder 精排拦截: 所有候选 cross_score "
                f"< threshold={detail.get('threshold', '?')}"
            )
        elif filter_name == "MMRFilter":
            return (
                f"MMR 多样性过滤: {detail.get('before_count', '?')} → "
                f"{detail.get('after_count', '?')} 条 (候选集被完全淘汰)"
            )
        elif filter_name == "OpinionDeduplicator":
            return (
                f"观点去重: {detail.get('before_count', '?')} → "
                f"{detail.get('after_count', '?')} 条 (候选集被完全淘汰)"
            )
        return f"{filter_name}: {detail.get('before_count', '?')} → {detail.get('after_count', '?')}"
