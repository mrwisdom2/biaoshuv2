"""
单元测试: app/core/context.py

测试 ReviewContext 不可变性、ReviewContextFactory 路由映射。
"""

import pytest

from app.core.context import (
    StrategyType,
    ReviewContext,
    ReviewContextFactory,
    TYPE_TO_TENANT_MAP,
    TENANT_TO_STRATEGY_MAP,
)


class TestStrategyType:
    """StrategyType 枚举测试"""

    def test_enum_values(self):
        assert StrategyType.TECH.value == "tech"
        assert StrategyType.BIZ.value == "biz"

    def test_enum_is_string(self):
        assert isinstance(StrategyType.TECH, str)


class TestReviewContext:
    """ReviewContext 不可变上下文测试"""

    def test_frozen_dataclass(self):
        """ReviewContext 必须是 frozen=True"""
        ctx = ReviewContext(
            tenant_id="default",
            lib_type="technical",
            db_table="standard_rule",
            qdrant_collection="rules_tech",
            bm25_index_key="tech",
            stopwords_path="/path/to/stopwords.txt",
            strategy_type=StrategyType.TECH,
        )
        with pytest.raises(AttributeError):
            ctx.tenant_id = "hacked"

    def test_frozen_all_fields(self):
        """所有字段都不可修改"""
        ctx = ReviewContext(
            tenant_id="v2",
            lib_type="business",
            db_table="standard_rule_v2",
            qdrant_collection="rules_biz",
            bm25_index_key="biz",
            stopwords_path="/path/to/v2_stopwords.txt",
            strategy_type=StrategyType.BIZ,
        )
        for field in ["tenant_id", "lib_type", "db_table", "qdrant_collection",
                       "bm25_index_key", "stopwords_path", "strategy_type"]:
            with pytest.raises(AttributeError):
                setattr(ctx, field, "new_value")


class TestReviewContextFactory:
    """ReviewContextFactory 路由映射测试"""

    def setup_method(self):
        self.factory = ReviewContextFactory()

    @pytest.mark.parametrize("lib_type,expected_tenant,expected_strategy", [
        ("technical", "default", StrategyType.TECH),
        ("v2_technical", "default", StrategyType.TECH),
        ("business", "v2", StrategyType.BIZ),
        ("v2_business", "v2", StrategyType.BIZ),
        ("contract", "v2", StrategyType.BIZ),
    ])
    def test_all_lib_types(self, lib_type, expected_tenant, expected_strategy):
        ctx = self.factory.create(lib_type)
        assert ctx.tenant_id == expected_tenant
        assert ctx.strategy_type == expected_strategy
        assert ctx.lib_type == lib_type

    def test_tech_resources(self):
        ctx = self.factory.create("technical")
        assert ctx.db_table == "standard_rule"
        assert "tech" in ctx.qdrant_collection
        assert ctx.bm25_index_key == "tech"
        assert "hit_stopwords.txt" in ctx.stopwords_path

    def test_biz_resources(self):
        ctx = self.factory.create("business")
        assert ctx.db_table == "standard_rule_v2"
        assert "biz" in ctx.qdrant_collection
        assert ctx.bm25_index_key == "biz"
        assert "hit_stopwords_v2.txt" in ctx.stopwords_path

    def test_unknown_lib_type(self):
        with pytest.raises(ValueError, match="未知的 lib_type"):
            self.factory.create("nonexistent_type")

    def test_explicit_tenant_id(self):
        ctx = self.factory.create("technical", explicit_tenant_id="v2")
        assert ctx.tenant_id == "v2"
        assert ctx.strategy_type == StrategyType.BIZ

    def test_qdrant_collection_prefix(self):
        factory = ReviewContextFactory(qdrant_collection_prefix="test_")
        ctx = factory.create("technical")
        assert ctx.qdrant_collection.startswith("test_")

    def test_all_mapping_keys_covered(self):
        """确保映射表中的每个 tenant 都有对应的策略和资源"""
        for tenant in set(TYPE_TO_TENANT_MAP.values()):
            assert tenant in TENANT_TO_STRATEGY_MAP, f"tenant '{tenant}' 缺少策略映射"
