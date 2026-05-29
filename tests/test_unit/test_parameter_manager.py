"""
单元测试: app/core/parameter_manager.py

测试 ParameterManager 的查询、修改、重置、校验和线程安全。
"""

import threading

import pytest

from app.core.parameter_manager import (
    ParameterManager,
    ParameterValidationError,
    UPDATABLE_PARAMS,
    get_parameter_manager,
)


@pytest.fixture(autouse=True)
def _reset_pm():
    """每个测试前后重置 ParameterManager，保证隔离"""
    pm = get_parameter_manager()
    pm.reset()
    yield
    pm.reset()


class TestGetParameter:
    """参数查询测试"""

    def test_get_default_value(self):
        pm = get_parameter_manager()
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.6

    def test_get_all_returns_18_params(self):
        pm = get_parameter_manager()
        all_params = pm.get_all()
        assert len(all_params) == 18

    def test_get_all_no_overrides(self):
        pm = get_parameter_manager()
        all_params = pm.get_all()
        for p in all_params:
            assert p["current_value"] == p["default_value"]
            assert p["is_overridden"] is False

    def test_get_unknown_param_raises(self):
        pm = get_parameter_manager()
        with pytest.raises(KeyError, match="未知参数"):
            pm.get("RetrievalConfig.NON_EXISTENT")


class TestSetParameter:
    """参数设置测试"""

    def test_set_float_param(self):
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.8)
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.8

    def test_set_int_param(self):
        pm = get_parameter_manager()
        pm.set("PipelineConfig.CHUNK_SIZE", 100)
        assert pm.get("PipelineConfig.CHUNK_SIZE") == 100

    def test_set_int_as_float_accepted(self):
        """int 值可赋给 float 类型参数"""
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 1)
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 1.0

    def test_set_string_param(self):
        pm = get_parameter_manager()
        pm.set("Settings.llm_model", "qwen-max")
        assert pm.get("Settings.llm_model") == "qwen-max"

    def test_set_override_shows_in_get_all(self):
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.FINAL_TOP_K", 5)
        all_params = pm.get_all()
        target = next(p for p in all_params if p["name"] == "RetrievalConfig.FINAL_TOP_K")
        assert target["current_value"] == 5
        assert target["is_overridden"] is True

    def test_set_overwrites_previous_override(self):
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.7)
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.9)
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.9


class TestBatchSet:
    """批量设置测试"""

    def test_batch_set_multiple(self):
        pm = get_parameter_manager()
        results = pm.batch_set([
            ("RetrievalConfig.MMR_LAMBDA", 0.8),
            ("PipelineConfig.CHUNK_SIZE", 100),
        ])
        assert len(results) == 2
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.8
        assert pm.get("PipelineConfig.CHUNK_SIZE") == 100

    def test_batch_set_atomic_on_failure(self):
        """批量设置中任一参数校验失败，全部不应用"""
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError):
            pm.batch_set([
                ("RetrievalConfig.MMR_LAMBDA", 0.8),  # 合法
                ("RetrievalConfig.NON_EXISTENT", 1),    # 非法
            ])
        # 合法的也不应该被应用
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.6


class TestValidation:
    """参数校验测试"""

    def test_unknown_param_rejected(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="未知或不可修改"):
            pm.set("RetrievalConfig.NON_EXISTENT", 1)

    def test_protected_param_rejected(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="未知或不可修改"):
            pm.set("Settings.db_password", "hacked")

    def test_wrong_type_rejected(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="类型错误"):
            pm.set("RetrievalConfig.MMR_LAMBDA", "not_a_number")

    def test_bool_rejected_for_int(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="类型错误"):
            pm.set("PipelineConfig.CHUNK_SIZE", True)

    def test_below_min_rejected(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="低于最小值"):
            pm.set("RetrievalConfig.SIMILARITY_GATE_THRESHOLD", -0.1)

    def test_above_max_rejected(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError, match="超过最大值"):
            pm.set("RetrievalConfig.SIMILARITY_GATE_THRESHOLD", 5.0)

    def test_batch_collects_all_errors(self):
        pm = get_parameter_manager()
        with pytest.raises(ParameterValidationError) as exc_info:
            pm.batch_set([
                ("RetrievalConfig.MMR_LAMBDA", "bad"),
                ("PipelineConfig.CHUNK_SIZE", -1),
            ])
        assert len(exc_info.value.errors) == 2


class TestReset:
    """参数重置测试"""

    def test_reset_clears_overrides(self):
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.8)
        pm.set("PipelineConfig.CHUNK_SIZE", 100)
        count = pm.reset()
        assert count == 2
        assert pm.get("RetrievalConfig.MMR_LAMBDA") == 0.6
        assert pm.get("PipelineConfig.CHUNK_SIZE") == 50

    def test_reset_idempotent(self):
        pm = get_parameter_manager()
        count = pm.reset()
        assert count == 0

    def test_get_all_after_reset(self):
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.8)
        pm.reset()
        all_params = pm.get_all()
        for p in all_params:
            assert p["is_overridden"] is False


class TestConstantsIntegration:
    """与 constants.py 的集成测试"""

    def test_constants_reflect_override(self):
        from app.core.constants import RetrievalConfig
        pm = get_parameter_manager()
        pm.set("RetrievalConfig.MMR_LAMBDA", 0.9)
        assert RetrievalConfig.MMR_LAMBDA == 0.9

    def test_constants_reflect_default(self):
        from app.core.constants import RetrievalConfig
        assert RetrievalConfig.MMR_LAMBDA == 0.6

    def test_constants_reflect_reset(self):
        from app.core.constants import PipelineConfig
        pm = get_parameter_manager()
        pm.set("PipelineConfig.CHUNK_SIZE", 100)
        assert PipelineConfig.CHUNK_SIZE == 100
        pm.reset()
        assert PipelineConfig.CHUNK_SIZE == 50

    def test_document_config_override(self):
        from app.core.constants import DocumentConfig
        pm = get_parameter_manager()
        pm.set("DocumentConfig.MAX_CHUNK_LENGTH", 500)
        assert DocumentConfig.MAX_CHUNK_LENGTH == 500


class TestSettingsIntegration:
    """与 config.py Settings 的集成测试"""

    def test_settings_reflect_override(self):
        from app.core.config import get_settings
        pm = get_parameter_manager()
        pm.set("Settings.llm_concurrency_limit", 50)
        s = get_settings()
        assert s.llm_concurrency_limit == 50

    def test_settings_reflect_reset(self):
        from app.core.config import get_settings
        pm = get_parameter_manager()
        pm.set("Settings.llm_concurrency_limit", 50)
        pm.reset()
        s = get_settings()
        assert s.llm_concurrency_limit == 20


class TestThreadSafety:
    """线程安全测试"""

    def test_concurrent_reads_during_write(self):
        """多线程并发读写不崩溃"""
        pm = get_parameter_manager()
        errors: list[Exception] = []
        stop_event = threading.Event()

        def writer():
            try:
                for i in range(100):
                    pm.set("RetrievalConfig.MMR_LAMBDA", 0.1 + (i % 9) * 0.1)
            except Exception as e:
                errors.append(e)
            finally:
                stop_event.set()

        def reader():
            try:
                while not stop_event.is_set():
                    val = pm.get("RetrievalConfig.MMR_LAMBDA")
                    assert isinstance(val, float)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=writer),
            *(threading.Thread(target=reader) for _ in range(4)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert not errors, f"线程安全错误: {errors}"

    def test_concurrent_batch_set(self):
        """多线程并发批量设置"""
        pm = get_parameter_manager()
        errors: list[Exception] = []

        def worker(param_name: str, values: list):
            try:
                for v in values:
                    pm.set(param_name, v)
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(
                target=worker,
                args=("RetrievalConfig.MMR_LAMBDA", [0.1, 0.2, 0.3, 0.4, 0.5]),
            ),
            threading.Thread(
                target=worker,
                args=("PipelineConfig.CHUNK_SIZE", [10, 20, 30, 40, 50]),
            ),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        assert not errors, f"线程安全错误: {errors}"
        # 最终值应该是某个线程的最后一次写入
        assert isinstance(pm.get("RetrievalConfig.MMR_LAMBDA"), float)
        assert isinstance(pm.get("PipelineConfig.CHUNK_SIZE"), int)
