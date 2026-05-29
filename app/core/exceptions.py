"""
系统标准异常模块

所有底层第三方异常必须在 infrastructure 层被捕获并转化为本模块中定义的标准异常，
防止底层错误栈穿透到业务层。
"""


class SystemBaseError(Exception):
    """系统异常基类"""

    def __init__(self, message: str, detail: str = ""):
        self.message = message
        self.detail = detail
        super().__init__(message)


# ── 基础设施层异常 ──────────────────────────────────────────

class InfrastructureError(SystemBaseError):
    """基础设施层通用异常"""
    pass


class DatabaseError(InfrastructureError):
    """数据库操作异常"""
    pass


class VectorStoreError(InfrastructureError):
    """向量库操作异常"""
    pass


class LLMError(InfrastructureError):
    """大模型调用异常"""
    pass


class LLMTimeoutError(LLMError):
    """大模型调用超时"""
    pass


class StorageError(InfrastructureError):
    """文件存储 (OSS) 操作异常"""
    pass


class MessagingError(InfrastructureError):
    """消息队列 (Kafka) 操作异常"""
    pass


class IndexError_(InfrastructureError):
    """BM25 索引操作异常"""
    pass


# ── 引擎层异常 ──────────────────────────────────────────────

class EngineError(SystemBaseError):
    """引擎层通用异常"""
    pass


class DocumentParseError(EngineError):
    """文档解析失败"""
    pass


class AnnotationError(EngineError):
    """批注写入失败"""
    pass


class RetrievalError(EngineError):
    """检索引擎异常"""
    pass


class JudgmentError(EngineError):
    """判决引擎异常"""
    pass


class PromptParseError(JudgmentError):
    """LLM 输出 JSON 解析失败"""
    pass


# ── 编排层异常 ──────────────────────────────────────────────

class PipelineError(SystemBaseError):
    """流水线执行异常"""
    pass
