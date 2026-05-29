"""
功能测试: app/engines/retrieval/retriever.py

测试 RRF 融合器的融合逻辑。
(不依赖 Qdrant/BM25 外部服务)
"""

import pytest

from app.engines.retrieval.retriever import RRFFuser


class TestRRFFuser:
    """RRF 融合器功能测试"""

    def setup_method(self):
        self.fuser = RRFFuser(k=60)

    def test_single_source_passthrough(self):
        """只有向量结果时，按排名输出"""
        vector_results = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {"rule_id": "R1"}},
            {"rule_id": "R2", "vector_score": 0.7, "payload": {"rule_id": "R2"}},
        ]
        fused = self.fuser.fuse(vector_results, [])
        assert len(fused) == 2
        assert fused[0]["rule_id"] == "R1"
        assert fused[0]["rrf_score"] > fused[1]["rrf_score"]

    def test_dual_source_boost(self):
        """双路都命中的规则 RRF 分数应高于单路命中"""
        vector_results = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {"rule_id": "R1"}},
            {"rule_id": "R2", "vector_score": 0.7, "payload": {"rule_id": "R2"}},
        ]
        bm25_results = [
            {"rule_id": "R2", "bm25_score": 15.0, "payload": {"rule_id": "R2"}},
            {"rule_id": "R3", "bm25_score": 10.0, "payload": {"rule_id": "R3"}},
        ]
        fused = self.fuser.fuse(vector_results, bm25_results)

        scores = {r["rule_id"]: r["rrf_score"] for r in fused}
        # R2 在两个列表中都出现了，分数应最高
        assert scores["R2"] > scores["R1"]
        assert scores["R2"] > scores["R3"]

    def test_empty_both(self):
        """双路都为空时返回空"""
        fused = self.fuser.fuse([], [])
        assert fused == []

    def test_preserves_payload(self):
        """融合后 payload 应被保留"""
        vector_results = [
            {
                "rule_id": "R1",
                "vector_score": 0.9,
                "payload": {"rule_id": "R1", "rule_content": "内容", "standard_opinion": "意见"},
            },
        ]
        fused = self.fuser.fuse(vector_results, [])
        assert fused[0]["payload"]["rule_content"] == "内容"

    def test_dedup_by_rule_id(self):
        """同一个 rule_id 只出现一次"""
        vector_results = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {"rule_id": "R1"}},
        ]
        bm25_results = [
            {"rule_id": "R1", "bm25_score": 10.0, "payload": {"rule_id": "R1"}},
        ]
        fused = self.fuser.fuse(vector_results, bm25_results)
        assert len(fused) == 1
        assert fused[0]["rule_id"] == "R1"

    def test_score_calculation(self):
        """验证 RRF 分数计算公式"""
        vector_results = [
            {"rule_id": "R1", "vector_score": 0.9, "payload": {}},  # rank 1
        ]
        bm25_results = [
            {"rule_id": "R1", "bm25_score": 10.0, "payload": {}},  # rank 1
        ]
        fused = self.fuser.fuse(vector_results, bm25_results)
        expected = 1.0 / (60 + 1) + 1.0 / (60 + 1)  # 2/61
        assert abs(fused[0]["rrf_score"] - expected) < 1e-6

    def test_preserves_scores(self):
        """融合结果应包含原始分数"""
        vector_results = [
            {"rule_id": "R1", "vector_score": 0.85, "payload": {}},
        ]
        bm25_results = [
            {"rule_id": "R1", "bm25_score": 12.5, "payload": {}},
        ]
        fused = self.fuser.fuse(vector_results, bm25_results)
        assert fused[0]["vector_score"] == 0.85
        assert fused[0]["bm25_score"] == 12.5
