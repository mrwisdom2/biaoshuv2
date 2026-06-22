"""
单元测试: app/core/constants.py

测试全局常量配置类的值正确性。
"""

from app.core.constants import RetrievalConfig, PipelineConfig, DocumentConfig


class TestRetrievalConfig:
    """检索引擎超参数测试"""

    def test_similarity_gate_threshold(self):
        assert RetrievalConfig.SIMILARITY_GATE_THRESHOLD == 0.30

    def test_mmr_lambda(self):
        assert RetrievalConfig.MMR_LAMBDA == 0.6

    def test_cross_encoder_threshold(self):
        assert RetrievalConfig.CROSS_ENCODER_THRESHOLD == 0.65

    def test_rrf_k(self):
        assert RetrievalConfig.RRF_K == 60

    def test_hybrid_search_top_k(self):
        assert RetrievalConfig.HYBRID_SEARCH_TOP_K == 20

    def test_final_top_k(self):
        assert RetrievalConfig.FINAL_TOP_K == 3

    def test_mmr_top_k(self):
        assert RetrievalConfig.MMR_TOP_K == 6

    def test_threshold_ordering(self):
        """门控阈值 < 精排阈值 (逻辑合理)"""
        assert RetrievalConfig.SIMILARITY_GATE_THRESHOLD < RetrievalConfig.CROSS_ENCODER_THRESHOLD


class TestPipelineConfig:
    """编排层超参数测试"""

    def test_chunk_size(self):
        assert PipelineConfig.CHUNK_SIZE == 30

    def test_max_enriched_len(self):
        assert PipelineConfig.MAX_ENRICHED_LEN == 400


class TestDocumentConfig:
    """文档解析超参数测试"""

    def test_max_chunk_length(self):
        assert DocumentConfig.MAX_CHUNK_LENGTH == 300

    def test_overlap_length(self):
        assert DocumentConfig.OVERLAP_LENGTH == 40

    def test_max_table_depth(self):
        assert DocumentConfig.MAX_TABLE_DEPTH == 3

    def test_overlap_less_than_chunk(self):
        assert DocumentConfig.OVERLAP_LENGTH < DocumentConfig.MAX_CHUNK_LENGTH
