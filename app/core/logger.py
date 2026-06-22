"""
统一日志配置模块

定义全系统的日志格式、输出流控制与日志轮转策略。
包含敏感信息脱敏过滤器。
"""

import io
import logging
import re
import sys


# ── 脱敏过滤器 ──────────────────────────────────────────────

_SENSITIVE_PATTERNS = [
    re.compile(r'(api[_-]?key\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(password\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(secret\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(token\s*[=:]\s*)\S+', re.IGNORECASE),
    re.compile(r'(sk-[a-zA-Z0-9]{20,})'),
]


class SensitiveFilter(logging.Filter):
    """日志脱敏过滤器 — 屏蔽 API_KEY、密码等敏感信息"""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            for pattern in _SENSITIVE_PATTERNS:
                record.msg = pattern.sub(r'\1***REDACTED***', record.msg)
        return True


# ── 日志格式 ────────────────────────────────────────────────

_LOG_FORMAT = (
    "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
)
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def setup_logger(
    name: str = "bidding_review",
    level: int = logging.INFO,
) -> logging.Logger:
    """
    创建并配置一个 Logger 实例

    Args:
        name: Logger 名称
        level: 日志级别

    Returns:
        配置好的 Logger 实例
    """
    logger = logging.getLogger(name)

    # 防止重复配置
    if logger.handlers:
        return logger

    logger.setLevel(level)
    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)
    sensitive_filter = SensitiveFilter()

    # Windows 控制台默认编码非 UTF-8，需包装以确保中文正确输出
    if sys.platform == "win32":
        try:
            sys.stdout = io.TextIOWrapper(
                sys.stdout.buffer, encoding="utf-8", errors="replace"
            )
        except (AttributeError, OSError):
            pass  # 非标准 stdout (如 IDE 重定向)，跳过

    # 控制台输出
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(sensitive_filter)
    logger.addHandler(console_handler)

    return logger


# 全局默认 Logger
logger = setup_logger()
