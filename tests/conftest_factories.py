"""
测试数据工厂

提供统一的工厂函数生成常用测试数据，降低编写新测试的门槛。
所有工厂函数支持字段覆盖，未指定的字段使用合理默认值。
"""

from __future__ import annotations

from typing import Any


def make_rule(
    rule_id: str = "R001",
    rule_content: str = "投标方须提供完整的出厂检测报告。",
    standard_opinion: str = "必须提供出厂检测报告。",
    rectification_guidance: str = "",
    keywords: str = "检测报告",
    synonyms: str = "",
    category: str = "",
    is_active: int = 1,
    **overrides: Any,
) -> dict[str, Any]:
    """生成 mock 规则字典"""
    rule = {
        "rule_id": rule_id,
        "rule_content": rule_content,
        "standard_opinion": standard_opinion,
        "rectification_guidance": rectification_guidance,
        "keywords": keywords,
        "synonyms": synonyms,
        "category": category,
        "is_active": is_active,
    }
    rule.update(overrides)
    return rule


def make_task(
    task_id: str = "T001",
    document_id: str = "D001",
    lib_type: str = "technical",
    status: str = "pending",
    result_oss_key: str = "",
    result_json_key: str = "",
    stats_json: str | None = None,
    error_message: str = "",
    **overrides: Any,
) -> dict[str, Any]:
    """生成 mock 任务字典"""
    task = {
        "task_id": task_id,
        "document_id": document_id,
        "lib_type": lib_type,
        "status": status,
        "result_oss_key": result_oss_key,
        "result_json_key": result_json_key,
        "stats_json": stats_json,
        "error_message": error_message,
    }
    task.update(overrides)
    return task


def make_document(
    document_id: str = "D001",
    file_name: str = "test_bid.docx",
    oss_key: str = "uploads/test_bid.docx",
    file_type: str = "docx",
    **overrides: Any,
) -> dict[str, Any]:
    """生成 mock 文档字典"""
    doc = {
        "document_id": document_id,
        "file_name": file_name,
        "oss_key": oss_key,
        "file_type": file_type,
    }
    doc.update(overrides)
    return doc
