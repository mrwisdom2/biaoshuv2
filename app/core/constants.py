"""
全局常量模块

收拢所有"魔术数字"，按业务域分类管理。
严禁在引擎或过滤器中硬编码任何阈值、Top-K、超时等超参数。

参数的默认值和元数据统一定义在 parameter_manager.UPDATABLE_PARAMS 中。
通过 _ParameterMeta 元类实现运行时热更新：类属性访问优先返回
ParameterManager 中的 override 值，无 override 时 fallback 到默认值。
"""


class _ParameterMeta(type):
    """
    元类：拦截类属性访问，代理到 ParameterManager。

    当访问 ConfigClass.SOME_PARAM 时：
    1. 正常类属性查找（类 dict、基类链）
    2. 未找到 → 触发 __getattr__ → 查询 ParameterManager
    3. ParameterManager 返回 override 值或 UPDATABLE_PARAMS 默认值
    """

    def __getattr__(cls, name: str):
        # 跳过内部 / dunder 属性，避免干扰 Python 内部机制
        if name.startswith("_"):
            raise AttributeError(name)
        # 延迟导入避免循环依赖（constants.py 被 parameter_manager.py 间接引用）
        from app.core.parameter_manager import get_parameter_manager, UPDATABLE_PARAMS
        full_name = f"{cls.__name__}.{name}"
        if full_name in UPDATABLE_PARAMS:
            return get_parameter_manager().get(full_name)
        raise AttributeError(
            f"type object '{cls.__name__}' has no attribute '{name}'"
        )


class RetrievalConfig(metaclass=_ParameterMeta):
    """检索引擎相关超参数"""
    pass


class PipelineConfig(metaclass=_ParameterMeta):
    """编排层相关超参数"""
    pass


class DocumentConfig(metaclass=_ParameterMeta):
    """文档解析相关超参数"""
    pass
