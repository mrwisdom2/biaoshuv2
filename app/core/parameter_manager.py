"""
运行时参数管理器

提供参数的查询、修改、重置能力，支持线程安全的热更新。
所有可调参数的元数据（类型、范围、默认值）集中定义在 UPDATABLE_PARAMS 中。
"""

from __future__ import annotations

import threading
from typing import Any, Optional


class ParameterValidationError(Exception):
    """参数校验失败异常"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__(f"参数校验失败: {'; '.join(errors)}")


# ── 可调参数白名单 ─────────────────────────────────────────
#
# key: "ClassName.PARAM_NAME"
# value: {
#     "type": int | float | str,
#     "default": 默认值,
#     "min": 最小值 (仅数值类型, 可选),
#     "max": 最大值 (仅数值类型, 可选),
#     "group": 所属分组,
# }

UPDATABLE_PARAMS: dict[str, dict[str, Any]] = {
    # ── RetrievalConfig ──
    "RetrievalConfig.SIMILARITY_GATE_THRESHOLD": {
        "type": float, "default": 0.30, "min": 0.0, "max": 1.0,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.MMR_LAMBDA": {
        "type": float, "default": 0.6, "min": 0.0, "max": 1.0,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.CROSS_ENCODER_THRESHOLD": {
        "type": float, "default": 0.65, "min": 0.0, "max": 1.0,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.RRF_K": {
        "type": int, "default": 60, "min": 1, "max": 1000,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.HYBRID_SEARCH_TOP_K": {
        "type": int, "default": 20, "min": 1, "max": 200,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.FINAL_TOP_K": {
        "type": int, "default": 3, "min": 1, "max": 50,
        "group": "RetrievalConfig",
    },
    "RetrievalConfig.MMR_TOP_K": {
        "type": int, "default": 6, "min": 1, "max": 100,
        "group": "RetrievalConfig",
    },
    # ── PipelineConfig ──
    "PipelineConfig.CHUNK_SIZE": {
        "type": int, "default": 30, "min": 1, "max": 1000,
        "group": "PipelineConfig",
    },
    "PipelineConfig.MAX_ENRICHED_LEN": {
        "type": int, "default": 400, "min": 10, "max": 2000,
        "group": "PipelineConfig",
    },
    # ── DocumentConfig ──
    "DocumentConfig.MAX_CHUNK_LENGTH": {
        "type": int, "default": 300, "min": 10, "max": 2000,
        "group": "DocumentConfig",
    },
    "DocumentConfig.OVERLAP_LENGTH": {
        "type": int, "default": 40, "min": 0, "max": 500,
        "group": "DocumentConfig",
    },
    "DocumentConfig.MAX_TABLE_DEPTH": {
        "type": int, "default": 3, "min": 1, "max": 10,
        "group": "DocumentConfig",
    },
    # ── Settings (非敏感) ──
    "Settings.llm_model": {
        "type": str, "default": "qwen-plus",
        "group": "Settings",
    },
    "Settings.llm_model_flash": {
        "type": str, "default": "qwen-flash",
        "group": "Settings",
    },
    "Settings.llm_concurrency_limit": {
        "type": int, "default": 20, "min": 1, "max": 200,
        "group": "Settings",
    },
    "Settings.llm_request_timeout": {
        "type": int, "default": 60, "min": 5, "max": 600,
        "group": "Settings",
    },
    "Settings.worker_polling_interval": {
        "type": int, "default": 5, "min": 1, "max": 120,
        "group": "Settings",
    },
    "Settings.worker_max_concurrent": {
        "type": int, "default": 1, "min": 1, "max": 50,
        "group": "Settings",
    },
}


class ParameterManager:
    """
    运行时参数管理器（单例）

    - 维护参数 override 字典
    - 线程安全的读写
    - Settings 实例缓存（参数变更时自动失效）
    """

    _instance: Optional[ParameterManager] = None
    _instance_lock = threading.Lock()

    def __init__(self) -> None:
        self._overrides: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._settings_cache: Any = None  # 缓存的 Settings 实例

    @classmethod
    def get_instance(cls) -> ParameterManager:
        """获取全局单例"""
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    # ── 查询 ────────────────────────────────────────────────

    def get(self, name: str) -> Any:
        """获取参数当前值（override > 默认值）"""
        with self._lock:
            if name in self._overrides:
                return self._overrides[name]
        meta = UPDATABLE_PARAMS.get(name)
        if meta is None:
            raise KeyError(f"未知参数: {name}")
        return meta["default"]

    def get_all(self) -> list[dict[str, Any]]:
        """返回所有可调参数的完整信息"""
        with self._lock:
            overrides_snapshot = dict(self._overrides)

        result = []
        for name, meta in UPDATABLE_PARAMS.items():
            current = overrides_snapshot.get(name, meta["default"])
            result.append({
                "name": name,
                "current_value": current,
                "default_value": meta["default"],
                "type": meta["type"].__name__,
                "is_overridden": name in overrides_snapshot,
                "group": meta["group"],
            })
        return result

    # ── 修改 ────────────────────────────────────────────────

    def set(self, name: str, value: Any) -> None:
        """设置单个参数（校验后立即生效）"""
        errors = self._validate_one(name, value)
        if errors:
            raise ParameterValidationError(errors)
        casted = self._cast_value(name, value)
        with self._lock:
            self._overrides[name] = casted
            self._settings_cache = None  # Settings 可能受影响

    def batch_set(self, items: list[tuple[str, Any]]) -> list[dict[str, Any]]:
        """
        批量设置参数（全部校验通过后原子性应用）

        Args:
            items: [(name, value), ...] 列表

        Returns:
            已更新的参数信息列表

        Raises:
            ParameterValidationError: 任一参数校验失败，全部回滚
        """
        # Phase 1: 全部校验
        all_errors: list[str] = []
        casted_items: list[tuple[str, Any]] = []
        for name, value in items:
            errors = self._validate_one(name, value)
            if errors:
                all_errors.extend(errors)
            else:
                casted_items.append((name, self._cast_value(name, value)))

        if all_errors:
            raise ParameterValidationError(all_errors)

        # Phase 2: 原子性应用
        with self._lock:
            for name, casted in casted_items:
                self._overrides[name] = casted
            self._settings_cache = None

        return [
            {
                "name": name,
                "value": self._overrides[name],
                "previous_value": UPDATABLE_PARAMS[name]["default"],
            }
            for name, _ in casted_items
        ]

    # ── 重置 ────────────────────────────────────────────────

    def reset(self) -> int:
        """
        清除所有 override，恢复默认值

        Returns:
            被清除的 override 数量
        """
        with self._lock:
            count = len(self._overrides)
            self._overrides.clear()
            self._settings_cache = None
            return count

    # ── Settings 缓存 ───────────────────────────────────────

    def get_settings(self) -> Any:
        """
        获取带 override 的 Settings 实例（带缓存）

        如果存在 Settings 参数的 override，会在 .env 加载的基础上
        应用 override 值。
        """
        with self._lock:
            if self._settings_cache is not None:
                return self._settings_cache

        from app.core.config import Settings

        # 收集 Settings 组的 override
        settings_overrides: dict[str, Any] = {}
        with self._lock:
            for name, value in self._overrides.items():
                if name.startswith("Settings."):
                    field = name.split(".", 1)[1]
                    settings_overrides[field] = value

        try:
            if settings_overrides:
                instance = Settings(**settings_overrides)
            else:
                instance = Settings()
        except Exception:
            # 如果带 override 创建失败，回退到默认 Settings
            instance = Settings()

        with self._lock:
            self._settings_cache = instance
        return instance

    # ── 内部方法 ────────────────────────────────────────────

    def _validate_one(self, name: str, value: Any) -> list[str]:
        """校验单个参数，返回错误列表（空列表表示通过）"""
        errors: list[str] = []

        meta = UPDATABLE_PARAMS.get(name)
        if meta is None:
            errors.append(f"未知或不可修改的参数: {name}")
            return errors

        expected_type = meta["type"]

        # 类型检查（允许 int → float 隐式转换，拒绝 bool → int）
        if expected_type is int and isinstance(value, bool):
            errors.append(
                f"参数 {name} 类型错误: 期望 {expected_type.__name__}，"
                f"实际 {type(value).__name__}"
            )
            return errors

        if expected_type is float:
            if not isinstance(value, (int, float)):
                errors.append(
                    f"参数 {name} 类型错误: 期望 {expected_type.__name__}，"
                    f"实际 {type(value).__name__}"
                )
                return errors
        elif not isinstance(value, expected_type):
            errors.append(
                f"参数 {name} 类型错误: 期望 {expected_type.__name__}，"
                f"实际 {type(value).__name__}"
            )
            return errors

        # 范围检查
        if "min" in meta and value < meta["min"]:
            errors.append(
                f"参数 {name} 值 {value} 低于最小值 {meta['min']}"
            )
        if "max" in meta and value > meta["max"]:
            errors.append(
                f"参数 {name} 值 {value} 超过最大值 {meta['max']}"
            )

        return errors

    def _cast_value(self, name: str, value: Any) -> Any:
        """将值转为目标类型"""
        meta = UPDATABLE_PARAMS[name]
        expected_type = meta["type"]
        if expected_type is float:
            return float(value)
        return value


# ── 模块级便捷函数 ──────────────────────────────────────────


def get_parameter_manager() -> ParameterManager:
    """获取全局 ParameterManager 单例"""
    return ParameterManager.get_instance()
