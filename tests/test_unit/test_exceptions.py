"""
异常层次结构验证测试

参数化验证 app.core.exceptions 中所有异常类的继承关系和属性。
"""

import pytest

from app.core.exceptions import (
    SystemBaseError,
    InfrastructureError,
    DatabaseError,
    VectorStoreError,
    LLMError,
    LLMTimeoutError,
    StorageError,
    MessagingError,
    IndexError_,
    EngineError,
    DocumentParseError,
    AnnotationError,
    RetrievalError,
    JudgmentError,
    PromptParseError,
    PipelineError,
)


# ── 继承层次验证 ────────────────────────────────────────────


class TestExceptionHierarchy:
    """验证所有异常类的继承关系"""

    # 基础设施层异常 → InfrastructureError → SystemBaseError
    @pytest.mark.parametrize("exc_class", [
        InfrastructureError,
        DatabaseError,
        VectorStoreError,
        LLMError,
        LLMTimeoutError,
        StorageError,
        MessagingError,
        IndexError_,
    ])
    def test_infrastructure_exceptions_inherit_from_system_base(self, exc_class):
        assert issubclass(exc_class, InfrastructureError)
        assert issubclass(exc_class, SystemBaseError)

    # LLMTimeoutError 是 LLMError 的子类
    def test_llm_timeout_inherits_from_llm_error(self):
        assert issubclass(LLMTimeoutError, LLMError)

    # 引擎层异常 → EngineError → SystemBaseError
    @pytest.mark.parametrize("exc_class", [
        EngineError,
        DocumentParseError,
        AnnotationError,
        RetrievalError,
        JudgmentError,
        PromptParseError,
    ])
    def test_engine_exceptions_inherit_from_system_base(self, exc_class):
        assert issubclass(exc_class, EngineError)
        assert issubclass(exc_class, SystemBaseError)

    # PromptParseError 是 JudgmentError 的子类
    def test_prompt_parse_inherits_from_judgment_error(self):
        assert issubclass(PromptParseError, JudgmentError)

    # PipelineError 直接继承 SystemBaseError
    def test_pipeline_error_inherits_from_system_base(self):
        assert issubclass(PipelineError, SystemBaseError)
        assert not issubclass(PipelineError, InfrastructureError)
        assert not issubclass(PipelineError, EngineError)


# ── 属性验证 ────────────────────────────────────────────────


class TestExceptionAttributes:
    """验证异常实例的 message 和 detail 属性"""

    @pytest.mark.parametrize("exc_class", [
        SystemBaseError,
        InfrastructureError,
        DatabaseError,
        VectorStoreError,
        LLMError,
        LLMTimeoutError,
        StorageError,
        MessagingError,
        IndexError_,
        EngineError,
        DocumentParseError,
        AnnotationError,
        RetrievalError,
        JudgmentError,
        PromptParseError,
        PipelineError,
    ])
    def test_message_and_detail(self, exc_class):
        exc = exc_class("test message", detail="test detail")
        assert exc.message == "test message"
        assert exc.detail == "test detail"
        assert str(exc) == "test message"

    @pytest.mark.parametrize("exc_class", [
        SystemBaseError,
        InfrastructureError,
        DatabaseError,
        LLMError,
        EngineError,
        PipelineError,
    ])
    def test_detail_defaults_to_empty(self, exc_class):
        exc = exc_class("msg only")
        assert exc.detail == ""
        assert str(exc) == "msg only"

    def test_can_be_caught_as_base_exception(self):
        """所有自定义异常都可以被 except SystemBaseError 捕获"""
        with pytest.raises(SystemBaseError):
            raise DatabaseError("db error")

        with pytest.raises(SystemBaseError):
            raise PipelineError("pipeline error")

        with pytest.raises(SystemBaseError):
            raise LLMTimeoutError("timeout")
