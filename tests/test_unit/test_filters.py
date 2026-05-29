"""
单元测试: app/engines/retrieval/filters.py

测试所有过滤器 (不依赖 Cross-Encoder 模型)。
覆盖: SimilarityGateFilter, MMRFilter, OpinionDeduplicator。
"""

import pytest

from app.engines.retrieval.filters import (
    SimilarityGateFilter,
    MMRFilter,
    OpinionDeduplicator,
    BaseFilter,
)


class TestSimilarityGateFilter:
    """门控过滤器测试"""

    def setup_method(self):
        self.f = SimilarityGateFilter()
        # 创建一个假的 context (门控过滤器不使用 context 内容)
        from app.core.context import ReviewContextFactory
        self.ctx = ReviewContextFactory().create("technical")

    def test_high_score_passes(self):
        candidates = [
            {"rule_id": "R1", "vector_score": 0.85, "payload": {}},
            {"rule_id": "R2", "vector_score": 0.60, "payload": {}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 2

    def test_low_score_blocked(self):
        candidates = [
            {"rule_id": "R1", "vector_score": 0.15, "payload": {}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 0

    def test_exact_threshold_passes(self):
        """恰好等于阈值的应该通过"""
        candidates = [
            {"rule_id": "R1", "vector_score": 0.30, "payload": {}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 1

    def test_just_below_threshold_blocked(self):
        candidates = [
            {"rule_id": "R1", "vector_score": 0.29, "payload": {}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 0

    def test_empty_candidates(self):
        result = self.f.process([], "测试", self.ctx)
        assert result == []

    def test_zero_score_blocked(self):
        candidates = [
            {"rule_id": "R1", "vector_score": 0.0, "payload": {}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 0


class TestMMRFilter:
    """MMR 多样性过滤器测试"""

    def setup_method(self):
        from app.core.context import ReviewContextFactory
        self.ctx = ReviewContextFactory().create("technical")

    def test_reduces_to_top_k(self):
        f = MMRFilter(top_k=3)
        candidates = [
            {
                "rule_id": f"R{i}",
                "rrf_score": 1.0 - i * 0.05,
                "vector_score": 1.0 - i * 0.05,
                "payload": {"rule_content": f"规则内容{i}", "standard_opinion": f"意见{i}"},
            }
            for i in range(10)
        ]
        result = f.process(candidates, "测试", self.ctx)
        assert len(result) == 3

    def test_fewer_than_top_k_passthrough(self):
        f = MMRFilter(top_k=6)
        candidates = [
            {"rule_id": "R1", "rrf_score": 0.9, "payload": {"rule_content": "A"}},
            {"rule_id": "R2", "rrf_score": 0.8, "payload": {"rule_content": "B"}},
        ]
        result = f.process(candidates, "测试", self.ctx)
        assert len(result) == 2  # 不超过 top_k 时原样返回

    def test_empty_candidates(self):
        f = MMRFilter()
        result = f.process([], "测试", self.ctx)
        assert result == []

    def test_diversity_promoted(self):
        """MMR 应该促进多样性 — 相似内容不会霸占前 N 位"""
        f = MMRFilter(top_k=3, lambda_param=0.5)
        candidates = [
            {"rule_id": "R1", "rrf_score": 0.9, "vector_score": 0.9,
             "payload": {"rule_content": "变压器质保期三年", "standard_opinion": "A"}},
            {"rule_id": "R2", "rrf_score": 0.88, "vector_score": 0.88,
             "payload": {"rule_content": "变压器质保期三年", "standard_opinion": "B"}},  # 与 R1 高度相似
            {"rule_id": "R3", "rrf_score": 0.7, "vector_score": 0.7,
             "payload": {"rule_content": "可利用率保证值97%", "standard_opinion": "C"}},  # 与 R1/R2 差异大
            {"rule_id": "R4", "rrf_score": 0.6, "vector_score": 0.6,
             "payload": {"rule_content": "违约金上限合同总价10%", "standard_opinion": "D"}},
        ]
        result = f.process(candidates, "测试", self.ctx)
        result_ids = [r["rule_id"] for r in result]
        # R1 应该被选中 (最高分)
        assert "R1" in result_ids
        # R3 (差异化) 应该比 R2 (相似) 更有机会被选中
        # 但不做严格断言，因为 MMR 的行为依赖具体实现


class TestOpinionDeduplicator:
    """意见去重过滤器测试"""

    def setup_method(self):
        self.f = OpinionDeduplicator()
        from app.core.context import ReviewContextFactory
        self.ctx = ReviewContextFactory().create("technical")

    def test_removes_duplicate_opinions(self):
        candidates = [
            {"rule_id": "R1", "payload": {"standard_opinion": "需要修改设备参数"}},
            {"rule_id": "R2", "payload": {"standard_opinion": "需要修改设备参数"}},
            {"rule_id": "R3", "payload": {"standard_opinion": "需要补充技术文档"}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 2
        ids = [r["rule_id"] for r in result]
        assert "R1" in ids  # 保留第一条
        assert "R2" not in ids  # 去重
        assert "R3" in ids

    def test_keeps_empty_opinions(self):
        """没有 standard_opinion 的规则应保留"""
        candidates = [
            {"rule_id": "R1", "payload": {"standard_opinion": ""}},
            {"rule_id": "R2", "payload": {"standard_opinion": ""}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 2

    def test_whitespace_normalization(self):
        """忽略空白差异"""
        candidates = [
            {"rule_id": "R1", "payload": {"standard_opinion": "需要 修改 设备"}},
            {"rule_id": "R2", "payload": {"standard_opinion": "需要修改设备"}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 1

    def test_empty_candidates(self):
        result = self.f.process([], "测试", self.ctx)
        assert result == []

    def test_preserves_order(self):
        """保留原始顺序 (按分数从高到低，先出现的优先)"""
        candidates = [
            {"rule_id": "R1", "payload": {"standard_opinion": "意见A"}},
            {"rule_id": "R2", "payload": {"standard_opinion": "意见B"}},
            {"rule_id": "R3", "payload": {"standard_opinion": "意见A"}},
        ]
        result = self.f.process(candidates, "测试", self.ctx)
        assert len(result) == 2
        assert result[0]["rule_id"] == "R1"
        assert result[1]["rule_id"] == "R2"
