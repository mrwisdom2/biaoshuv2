"""
功能测试: 检索管道过滤器链

测试多个过滤器串联后的行为 (不依赖外部服务)。
"""

import pytest

from app.engines.retrieval.filters import (
    SimilarityGateFilter,
    MMRFilter,
    OpinionDeduplicator,
)


class TestFilterChain:
    """过滤器链集成测试"""

    def setup_method(self):
        from app.core.context import ReviewContextFactory
        self.ctx = ReviewContextFactory().create("technical")

    def _make_candidates(self, n=10, base_score=0.8):
        """生成 N 个模拟候选规则"""
        return [
            {
                "rule_id": f"R{i}",
                "vector_score": base_score - i * 0.02,
                "rrf_score": 0.03 - i * 0.002,
                "payload": {
                    "rule_id": f"R{i}",
                    "rule_content": f"规则内容第{i}条，关于设备参数的要求",
                    "standard_opinion": f"审查意见第{i}条",
                    "keywords": f"关键词{i}",
                },
            }
            for i in range(n)
        ]

    def test_gate_then_mmr(self):
        """门控 → MMR 串联"""
        gate = SimilarityGateFilter()
        mmr = MMRFilter(top_k=3)

        candidates = self._make_candidates(10, base_score=0.85)

        # 门控通过
        after_gate = gate.process(candidates, "测试", self.ctx)
        assert len(after_gate) == 10

        # MMR 截断
        after_mmr = mmr.process(after_gate, "测试", self.ctx)
        assert len(after_mmr) == 3

    def test_gate_blocks_entire_chain(self):
        """门控拦截后，后续过滤器不执行"""
        gate = SimilarityGateFilter()
        mmr = MMRFilter(top_k=3)
        dedup = OpinionDeduplicator()

        candidates = self._make_candidates(5, base_score=0.1)

        after_gate = gate.process(candidates, "测试", self.ctx)
        assert len(after_gate) == 0

        # 后续过滤器收到空集
        after_mmr = mmr.process(after_gate, "测试", self.ctx)
        assert len(after_mmr) == 0

        after_dedup = dedup.process(after_mmr, "测试", self.ctx)
        assert len(after_dedup) == 0

    def test_full_chain_with_dedup(self):
        """完整链路: 门控 → MMR → 去重"""
        gate = SimilarityGateFilter()
        mmr = MMRFilter(top_k=5)
        dedup = OpinionDeduplicator()

        # 构造有重复意见的候选
        candidates = self._make_candidates(10, base_score=0.85)
        # 让 R0 和 R1 的意见相同
        candidates[1]["payload"]["standard_opinion"] = candidates[0]["payload"]["standard_opinion"]

        result = gate.process(candidates, "测试", self.ctx)
        result = mmr.process(result, "测试", self.ctx)
        result = dedup.process(result, "测试", self.ctx)

        # 去重后应比 MMR 输出少
        assert len(result) <= 5
        # 检查没有重复意见
        opinions = [r["payload"]["standard_opinion"] for r in result]
        assert len(opinions) == len(set(opinions))
