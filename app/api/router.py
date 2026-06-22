"""
API 路由模块 (FastAPI)

系统入口网关，负责:
- 接收 HTTP 请求
- 写入待处理任务到 DB
- 提供状态查询和结果下载
- 触发规则同步

不包含业务编排逻辑。
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import BASE_DIR, get_settings
from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.core.parameter_manager import (
    ParameterValidationError,
    get_parameter_manager,
)
from app.core.schemas import ExpectedFinding
from app.core.task_queue import TaskQueueService
from app.infrastructure.db.dao import DocumentDAO, ReviewTaskDAO, RuleDAO
from app.infrastructure.messaging.redis_manager import RedisManager

router = APIRouter(prefix="/api/v1", tags=["review"])

# 全局 TaskQueueService 单例 (懒初始化)
_task_queue_service: Optional[TaskQueueService] = None


def _get_task_queue() -> TaskQueueService:
    """获取或初始化 TaskQueueService 单例"""
    global _task_queue_service
    if _task_queue_service is None:
        _task_queue_service = TaskQueueService(RedisManager())
    return _task_queue_service


# ── 请求/响应模型 ──────────────────────────────────────────


class SubmitReviewRequest(BaseModel):
    """提交评审任务请求"""
    document_id: str = Field(..., description="文档 ID")
    lib_type: str = Field(
        ...,
        description="规则库类型: technical / business / contract / v2_technical / v2_business",
    )


class SubmitReviewResponse(BaseModel):
    """提交评审任务响应"""
    task_id: str
    status: str
    message: str


class TaskStatusResponse(BaseModel):
    """任务状态响应"""
    task_id: str
    document_id: str
    lib_type: str
    status: str
    stats: Optional[dict] = None
    error_message: Optional[str] = None


class SyncRulesRequest(BaseModel):
    """规则同步请求（批量）"""
    lib_types: list[str] = Field(
        ...,
        min_length=1,
        description="规则库类型列表: technical / business / contract / v2_technical / v2_business",
    )


class FullSyncRequest(BaseModel):
    """从外部数据库全量更新规则请求"""
    lib_type: str = Field(
        ...,
        description="规则库类型: technical / business / contract / v2_technical / v2_business",
    )


class FullSyncResponse(BaseModel):
    """从外部数据库全量更新规则响应"""
    lib_type: str
    status: str  # "success" / "failed"
    message: str
    external_count: int = 0
    local_count: int = 0
    qdrant_count: int = 0
    bm25_count: int = 0


class SyncResultItem(BaseModel):
    """单个规则库的同步结果"""
    lib_type: str
    status: str  # "success" / "failed" / "empty"
    message: str
    rule_count: int = 0
    qdrant_count: int = 0
    bm25_count: int = 0


class SyncRulesResponse(BaseModel):
    """规则同步响应（批量）"""
    overall_status: str  # "success" / "partial" / "failed"
    success_count: int = 0
    failed_count: int = 0
    results: list[SyncResultItem] = []


class RuleQueryItem(BaseModel):
    """规则查询响应 — 单条规则"""
    rule_id: str
    category: str
    rule_content: str
    standard_opinion: str
    rectification_guidance: str


class RuleQueryResponse(BaseModel):
    """规则查询响应"""
    lib_type: str
    count: int
    rules: list[RuleQueryItem] = []


# ── 异步任务响应模型 ──────────────────────────────────────────


class AsyncResponse(BaseModel):
    """异步操作统一响应"""
    task_id: str
    status: str = "pending"
    message: str = ""


class AsyncTaskStatusResponse(BaseModel):
    """异步任务状态查询响应"""
    task_id: str
    task_type: str = ""
    status: str = ""
    progress: int = 0
    total: int = 0
    progress_percent: float = 0.0
    result: Optional[dict] = None
    error_message: Optional[str] = None


class AsyncTaskListResponse(BaseModel):
    """异步任务列表响应"""
    tasks: list[AsyncTaskStatusResponse] = []
    total: int = 0


# ── 路由定义 ────────────────────────────────────────────────


@router.get("/rules/query", response_model=RuleQueryResponse)
async def query_rules(
    lib_type: str = Query(..., description="规则库类型: technical / business / contract / v2_technical / v2_business"),
    rule_id: Optional[str] = Query(None, description="规则 ID (可选, 不提供则返回全部)"),
):
    """
    查询规则信息

    1. 校验 lib_type 合法性
    2. 如果提供 rule_id，返回单条规则
    3. 如果未提供 rule_id，返回该库所有活跃规则
    4. 仅返回统一字段: rule_id, category, rule_content, standard_opinion, rectification_guidance
    """
    # 校验 lib_type
    try:
        factory = ReviewContextFactory()
        context = factory.create(lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if rule_id:
        # 查询单条规则
        rule = RuleDAO.get_rule_by_rule_id(context.db_table, rule_id)
        if rule is None:
            raise HTTPException(status_code=404, detail=f"规则不存在: {rule_id}")
        rules = [rule]
    else:
        # 查询全部活跃规则
        rules = RuleDAO.get_all_rules(context.db_table)

    # 仅提取统一字段
    items = [
        RuleQueryItem(
            rule_id=r.get("rule_id", ""),
            category=r.get("category", ""),
            rule_content=r.get("rule_content", ""),
            standard_opinion=r.get("standard_opinion", ""),
            rectification_guidance=r.get("rectification_guidance", ""),
        )
        for r in rules
    ]

    return RuleQueryResponse(
        lib_type=lib_type,
        count=len(items),
        rules=items,
    )


@router.post("/review/submit", response_model=SubmitReviewResponse)
async def submit_review(request: SubmitReviewRequest):
    """
    提交评审任务

    1. 验证 lib_type 合法性 (通过 ReviewContextFactory)
    2. 生成 UUID task_id
    3. 写入 review_task 表 (status=pending)
    4. 返回 task_id
    """
    # 验证 lib_type
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 生成任务 ID
    task_id = str(uuid.uuid4())

    # 写入数据库
    try:
        ReviewTaskDAO.create_task(
            task_id=task_id,
            document_id=request.document_id,
            lib_type=request.lib_type,
        )
    except Exception as e:
        logger.error("任务创建失败: %s", e)
        raise HTTPException(
            status_code=500,
            detail=f"任务创建失败: {e}",
        )

    # HTTP 直连 Worker 分发任务 (fire-and-forget)
    try:
        import urllib.request
        import urllib.error
        settings = get_settings()
        worker_url = (
            f"http://{settings.worker_host}:{settings.worker_http_port}"
            f"/tasks/dispatch"
        )
        payload = json.dumps({"task_id": task_id}).encode("utf-8")
        req = urllib.request.Request(
            worker_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            logger.info("Worker 任务分发成功: task_id=%s, status=%d", task_id, resp.status)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            logger.warning("Worker 繁忙拒绝: task_id=%s (任务留在 MySQL pending)", task_id)
        else:
            logger.warning("Worker HTTP 错误: task_id=%s, status=%d, error=%s", task_id, e.code, e)
    except Exception as e:
        logger.warning("Worker HTTP 分发失败 (不影响任务提交): task_id=%s, error=%s", task_id, e)

    return SubmitReviewResponse(
        task_id=task_id,
        status="pending",
        message="任务已提交，等待 Worker 处理",
    )


@router.get("/review/{task_id}/status", response_model=TaskStatusResponse)
async def get_task_status(task_id: str):
    """
    查询任务状态

    返回任务的当前状态、统计数据、错误信息。
    如需下载结果，请使用独立的下载接口。
    """
    task = ReviewTaskDAO.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    # 解析 stats_json
    stats = None
    if task.get("stats_json"):
        import json
        try:
            stats = json.loads(task["stats_json"])
        except (json.JSONDecodeError, TypeError):
            stats = None

    return TaskStatusResponse(
        task_id=task["task_id"],
        document_id=task["document_id"],
        lib_type=task["lib_type"],
        status=task["status"],
        stats=stats,
        error_message=task.get("error_message"),
    )


@router.get("/review/{task_id}/download")
async def download_result(task_id: str):
    """
    下载批注结果文档

    返回 OSS 签名 URL (有效期 1 小时)。
    """
    task = ReviewTaskDAO.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    if task["status"] != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"任务尚未完成 (当前状态: {task['status']})",
        )

    result_oss_key = task.get("result_oss_key", "")
    if not result_oss_key:
        raise HTTPException(status_code=404, detail="结果文件不存在")

    try:
        from app.infrastructure.storage.oss_manager import OSSManager
        oss = OSSManager()
        url = oss.generate_signed_url(result_oss_key)
        return {"download_url": url}
    except Exception as e:
        logger.error("下载 URL 生成失败: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/review/{task_id}/download-json")
async def download_json_result(task_id: str):
    """
    下载 JSON 评审结果

    返回 OSS 签名 URL (有效期 1 小时)。
    JSON 包含每条被匹配的标书原文和对应的 rule_id。
    """
    task = ReviewTaskDAO.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    if task["status"] != "completed":
        raise HTTPException(
            status_code=400,
            detail=f"任务尚未完成 (当前状态: {task['status']})",
        )

    result_json_key = task.get("result_json_key", "")
    if not result_json_key:
        raise HTTPException(status_code=404, detail="JSON 结果文件不存在")

    try:
        from app.infrastructure.storage.oss_manager import OSSManager
        oss = OSSManager()
        url = oss.generate_signed_url(result_json_key)
        return {"download_url": url}
    except Exception as e:
        logger.error("JSON 下载 URL 生成失败: %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/sync/rules", response_model=AsyncResponse)
async def sync_rules(request: SyncRulesRequest):
    """
    触发规则同步（批量）: 异步提交

    API 立即返回 task_id，实际同步由 Worker 在后台执行。
    前端通过 GET /api/v1/tasks/{task_id}/status 轮询进度。
    """
    # 预校验 lib_types 合法性
    factory = ReviewContextFactory()
    for lib_type in request.lib_types:
        try:
            factory.create(lib_type)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=f"无效的 lib_type: {lib_type}, {e}")

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_sync",
        params={"lib_types": request.lib_types},
        total=len(request.lib_types),
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Rule sync task submitted",
    )


def _get_ext_table_name(lib_type: str) -> str:
    """根据 lib_type 获取 .env 中配置的外部表名"""
    settings = get_settings()
    # 将 lib_type 映射到配置字段名
    # 例如: technical → ext_table_technical, business → ext_table_business
    mapping = {
        "technical": settings.ext_table_technical,
        "v2_technical": settings.ext_table_technical,
        "zhaobiaoqian": settings.ext_table_technical,
        "business": settings.ext_table_business,
        "v2_business": settings.ext_table_business,
        "contract": settings.ext_table_business,
        "zhaobiaohou": settings.ext_table_business,
    }
    table_name = mapping.get(lib_type, "")
    return table_name


@router.post("/rules/full-sync", response_model=AsyncResponse)
async def full_sync_rules(request: FullSyncRequest):
    """
    从外部业务系统数据库同步规则 (Replace 策略) — 异步提交

    API 立即返回 task_id，实际同步由 Worker 在后台执行。
    前端通过 GET /api/v1/tasks/{task_id}/status 轮询进度。
    """
    # 预校验
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    ext_table = _get_ext_table_name(request.lib_type)
    if not ext_table:
        raise HTTPException(
            status_code=400,
            detail=f"lib_type={request.lib_type} 对应的外部表名未配置，请在 .env 中设置 EXT_TABLE_<TYPE>",
        )

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_full_sync",
        params={"lib_type": request.lib_type},
        total=5,  # 5 步骤: 读取外部 → 清空本地 → 写入 → Qdrant → BM25
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Full sync task submitted",
    )


# ── 文件上传 ────────────────────────────────────────────────


class UploadFileResponse(BaseModel):
    """文件上传响应"""
    document_id: str
    message: str


@router.post("/upload", response_model=UploadFileResponse)
async def upload_file(
    file: UploadFile = File(..., description="Word 文档文件 (.docx/.doc)"),
):
    """
    上传标书文件

    1. 校验文件类型 (.docx / .doc)
    2. 生成 document_id (UUID)
    3. 保存到本地存储
    4. 上传到 OSS (如已配置)
    5. 写入 document 表
    6. 返回 document_id 供后续评审使用
    """
    # 1. 校验文件类型
    file_name = file.filename or "unknown.docx"
    suffix = Path(file_name).suffix.lower()
    if suffix not in (".docx", ".doc"):
        raise HTTPException(
            status_code=400,
            detail=f"不支持的文件类型: {suffix}，仅支持 .docx / .doc",
        )

    # 2. 生成文档 ID
    document_id = str(uuid.uuid4())

    # 3. 保存到本地
    settings = get_settings()
    local_dir = BASE_DIR / settings.local_storage_dir / "uploads"
    local_dir.mkdir(parents=True, exist_ok=True)
    local_path = local_dir / f"{document_id}{suffix}"

    try:
        with open(local_path, "wb") as buf:
            shutil.copyfileobj(file.file, buf)
    except Exception as e:
        logger.error("文件保存失败: %s", e)
        raise HTTPException(status_code=500, detail=f"文件保存失败: {e}")

    # 4. 上传到 OSS（不降级，失败直接报错）
    oss_key = f"uploads/{document_id}{suffix}"
    try:
        from app.infrastructure.storage.oss_manager import OSSManager
        oss = OSSManager()
        oss.upload(str(local_path), oss_key)
        # 上传成功，清理本地临时文件
        try:
            os.remove(str(local_path))
        except OSError as e:
            logger.warning("上传后本地文件清理失败: %s, error=%s", local_path, e)
    except Exception as e:
        import traceback
        error_detail = f"{type(e).__name__}: {e}"
        # StorageError 有 detail 属性，包含原始异常信息
        if hasattr(e, "detail") and e.detail:
            error_detail += f" | 原因: {e.detail}"
        logger.error("OSS 上传失败: %s\n%s", error_detail, traceback.format_exc())
        # 清理本地临时文件
        try:
            os.remove(str(local_path))
        except OSError:
            pass
        raise HTTPException(
            status_code=500,
            detail=f"OSS 上传失败，请检查 OSS_ENDPOINT / AK / 网络连通性。错误: {error_detail}",
        )

    # 5. 写入数据库
    file_type = suffix.lstrip(".")
    try:
        DocumentDAO.create_document(
            document_id=document_id,
            file_name=file_name,
            oss_key=oss_key,
            file_type=file_type,
        )
    except Exception as e:
        logger.error("文档记录创建失败: %s", e)
        raise HTTPException(status_code=500, detail=f"数据库写入失败: {e}")

    return UploadFileResponse(
        document_id=document_id,
        message="文件上传成功",
    )


# ── 规则增量操作 (批量增/删/改) ────────────────────────────────


class AddRuleItem(BaseModel):
    """批量新增 — 单条规则"""
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., description="业务规则 ID (唯一标识)")
    rule_content: str = Field("", description="规则内容 / 历史错误示例")
    standard_opinion: str = Field("", description="标准审查意见")
    rectification_guidance: str = Field("", description="整改指导 / 期望条款 (V1/V2 统一)")
    category: str = Field("", description="规则分类")


class BatchAddRulesRequest(BaseModel):
    """批量新增规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rules: list[AddRuleItem] = Field(..., description="规则列表", min_length=1)


class UpdateRuleItem(BaseModel):
    """批量更新 — 单条规则"""
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., description="要更新的规则 ID")
    rule_content: Optional[str] = Field(None, description="规则内容")
    standard_opinion: Optional[str] = Field(None, description="标准审查意见")
    rectification_guidance: Optional[str] = Field(None, description="整改指导 / 期望条款 (V1/V2 统一)")
    category: Optional[str] = Field(None, description="规则分类")


class BatchUpdateRulesRequest(BaseModel):
    """批量更新规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rules: list[UpdateRuleItem] = Field(..., description="规则列表", min_length=1)


class BatchDeleteRulesRequest(BaseModel):
    """批量删除规则请求 (软删除)"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rule_ids: list[str] = Field(..., description="要删除的规则 ID 列表", min_length=1)


class HardDeleteRulesRequest(BaseModel):
    """批量物理删除规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rule_ids: list[str] = Field(..., description="要物理删除的规则 ID 列表", min_length=1)


class RuleResultItem(BaseModel):
    """批量操作 — 单条结果"""
    rule_id: str
    status: str  # "success" | "failed" | "skipped" | "partial"
    message: str = ""
    mysql_id: Optional[int] = None


class BatchRuleOperationResponse(BaseModel):
    """批量规则操作响应"""
    status: str  # "success" | "partial" | "failed"
    message: str
    success_count: int = 0
    failed_count: int = 0
    results: list[RuleResultItem] = []
    bm25_synced: bool = False


class ConsistencyCheckResponse(BaseModel):
    """一致性检查响应"""
    lib_type: str
    status: str  # "consistent" | "inconsistent"
    mysql_count: int = 0
    qdrant_count: int = 0
    mysql_only: list[str] = []  # MySQL 有但 Qdrant 无
    qdrant_only: list[str] = []  # Qdrant 有但 MySQL 无
    message: str = ""


class ConsistencyRepairResponse(BaseModel):
    """一致性修复响应"""
    lib_type: str
    status: str  # "success" | "partial" | "failed"
    qdrant_added: int = 0
    qdrant_deleted: int = 0
    bm25_synced: bool = False
    message: str = ""


def _rebuild_bm25(context) -> int:
    """辅助: 重建 BM25 索引 (从 MySQL 全量读取)"""
    try:
        from app.infrastructure.index.bm25_manager import BM25Manager
        bm25_mgr = BM25Manager()
        rules = RuleDAO.get_all_rules(context.db_table)
        return bm25_mgr.full_sync(
            context.bm25_index_key,
            rules,
            context.stopwords_path,
        )
    except Exception as e:
        logger.error("BM25 增量重建失败: %s", e)
        return 0


def _extract_keywords_synonyms(
    rule_content: str,
    standard_opinion: str,
    rectification_guidance: str,
) -> tuple[str, str]:
    """
    调用 LLM 自动提取关键词和同义词

    Args:
        rule_content: 规则内容 / 历史错误示例
        standard_opinion: 标准审查意见
        rectification_guidance: 整改指导 / 期望条款

    Returns:
        (keywords, synonyms) 逗号分隔的字符串，失败时返回空字符串
    """
    import json
    import re

    prompt = f"""你是一个极度严谨的风电行业法务与商务风控专家。你的任务是为"实体级门控拦截系统"准备元数据。
请综合分析以下合同原文、修改原因和期望条款，提取出最核心的【业务实体名词】以及严格等价的【同义词】。

【合同条款原文/反面教材】：
{rule_content}

【评审意见/修改原因】：
{standard_opinion}

【期望合同条款/修改后文章】：
{rectification_guidance}

🔴【极度严格的提取纪律 - 违反将导致系统崩溃】：
1. 纯名词/实体提取：只能提取具体的设备、系统、零部件、商务专有名词（如"违约金"、"质保期"、"不可抗力"、"预付款"）。
2. 🚫 绝对禁止提取动词/形容词/状态语：严禁输出类似"未提供"、"缺失"、"不符合"、"必须"、"严格"、"要求"等词汇。
3. 🚫 绝对禁止提取泛化词/上位词：同义词必须是完全等价的替换词。
4. 宁缺毋滥：如果没有具体的实体名词，请返回空列表。
5. 🛡️ 格式安全(致命重要)：提取出来的任何词汇内部，绝对不允许包含双引号(")、单引号(')或换行符！如果原文有引号，请直接在提取结果中删掉它！

请严格以 JSON 格式输出，不要包含任何前言后语、不要加 Markdown 代码块标记(如 ```json)，纯粹输出一个 JSON 对象：
{{
    "keywords": ["实体1", "商务名词2"],
    "synonyms": ["实体1同义词", "商务名词2同义词"]
}}"""

    try:
        from app.infrastructure.llm.client import LLMClient
        llm = LLMClient()

        content = llm.call(
            system_prompt="你是专业的关键词提取专家，只输出 JSON，不输出任何其他内容。",
            user_prompt=prompt,
            model="qwen-flash",
        )

        # 正则暴力提取，忽略大模型乱加的废话
        json_match = re.search(r'\{.*\}', content, re.DOTALL)

        if not json_match:
            logger.warning("LLM 提取关键词失败: 未找到 JSON 结构")
            return "", ""

        clean_json_str = json_match.group(0)

        try:
            res_json = json.loads(clean_json_str)
            keywords_str = ','.join(res_json.get('keywords', []))
            synonyms_str = ','.join(res_json.get('synonyms', []))
            logger.info("LLM 提取关键词成功: keywords=%s, synonyms=%s",
                       keywords_str, synonyms_str)
            return keywords_str, synonyms_str
        except json.JSONDecodeError as e:
            logger.warning("LLM 提取关键词 JSON 解析失败: %s", e)
            return "", ""

    except Exception as e:
        logger.error("LLM 提取关键词异常: %s", e)
        return "", ""


@router.post("/rules/add", response_model=AsyncResponse)
async def batch_add_rules(request: BatchAddRulesRequest):
    """
    批量新增规则 — 异步提交

    API 立即返回 task_id，实际新增由 Worker 在后台执行。
    """
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_add",
        params={"lib_type": request.lib_type, "rules": [item.model_dump() for item in request.rules]},
        total=len(request.rules),
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Rule add task submitted",
    )


@router.post("/rules/delete", response_model=AsyncResponse)
async def batch_delete_rules(request: BatchDeleteRulesRequest):
    """
    批量删除规则 — 异步提交

    API 立即返回 task_id，实际删除由 Worker 在后台执行。
    """
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_delete",
        params={"lib_type": request.lib_type, "rule_ids": request.rule_ids},
        total=len(request.rule_ids),
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Rule delete task submitted",
    )


@router.post("/rules/hard-delete", response_model=AsyncResponse)
async def batch_hard_delete_rules(request: HardDeleteRulesRequest):
    """
    批量物理删除规则 — 异步提交

    API 立即返回 task_id，实际删除由 Worker 在后台执行。
    """
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_hard_delete",
        params={"lib_type": request.lib_type, "rule_ids": request.rule_ids},
        total=len(request.rule_ids),
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Rule hard delete task submitted",
    )


@router.post("/rules/update", response_model=AsyncResponse)
async def batch_update_rules(request: BatchUpdateRulesRequest):
    """
    批量更新规则 — 异步提交

    API 立即返回 task_id，实际更新由 Worker 在后台执行。
    """
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="rule_update",
        params={"lib_type": request.lib_type, "rules": [item.model_dump() for item in request.rules]},
        total=len(request.rules),
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Rule update task submitted",
    )


# ── 诊断 API ──────────────────────────────────────────────────


class ExpectedFindingInput(BaseModel):
    """诊断 API — 预期检出项输入"""
    clause_keyword: str = Field(..., description="条款关键文本片段 (用于模糊匹配)")
    expected_rule_id: str = Field(..., description="期望匹配的规则 ID")
    description: str = Field("", description="描述")


class SubmitDiagnosisRequest(BaseModel):
    """提交诊断任务请求"""
    file_path: str = Field(..., description="本地 Word 文件路径 (.docx)")
    lib_type: str = Field(
        ...,
        description="规则库类型: technical / business / contract / v2_technical / v2_business",
    )
    expected_findings: Optional[list[ExpectedFindingInput]] = Field(
        None,
        description="可选的预期检出项列表",
    )


class SubmitDiagnosisResponse(BaseModel):
    """提交诊断任务响应"""
    task_id: str
    status: str
    message: str


class DiagnosisTaskState:
    """诊断任务的内存状态跟踪 (进程内)"""

    def __init__(self):
        self._lock = threading.Lock()
        self._tasks: dict[str, dict] = {}

    def create(self, task_id: str) -> None:
        with self._lock:
            self._tasks[task_id] = {"status": "processing"}

    def complete(self, task_id: str, report_path: str) -> None:
        with self._lock:
            self._tasks[task_id] = {
                "status": "completed",
                "report_path": report_path,
            }

    def fail(self, task_id: str, error: str) -> None:
        with self._lock:
            self._tasks[task_id] = {
                "status": "failed",
                "error": error,
            }

    def get(self, task_id: str) -> Optional[dict]:
        with self._lock:
            return self._tasks.get(task_id)


# 全局诊断任务状态跟踪
_diagnosis_tasks = DiagnosisTaskState()


def _run_diagnosis_task(
    task_id: str,
    file_path: str,
    lib_type: str,
    expected_findings: list[ExpectedFinding] | None,
) -> None:
    """后台执行诊断管线 (线程内运行)"""
    try:
        from app.engines.diagnosis.pipeline import DiagnosisPipeline
        from app.engines.document.annotator import AnnotationEngine
        from app.engines.document.parser import DocumentEngine
        from app.engines.judgment.engine import JudgmentEngine
        from app.engines.retrieval.retriever import HybridRetriever
        from app.infrastructure.index.bm25_manager import BM25Manager
        from app.infrastructure.llm.client import LLMClient
        from app.infrastructure.vector.qdrant_client import QdrantVectorStore

        # 初始化基础设施
        llm_client = LLMClient()
        vector_store = QdrantVectorStore()
        bm25_manager = BM25Manager()
        hybrid_retriever = HybridRetriever(vector_store, bm25_manager)

        doc_engine = DocumentEngine()
        judgment_engine = JudgmentEngine(llm_client)
        annotator_engine = AnnotationEngine()

        # 创建诊断管线
        pipeline = DiagnosisPipeline(
            doc_engine=doc_engine,
            hybrid_retriever=hybrid_retriever,
            judgment_engine=judgment_engine,
            annotator_engine=annotator_engine,
        )

        # 创建上下文
        factory = ReviewContextFactory()
        context = factory.create(lib_type)

        # 执行诊断
        report = pipeline.execute(
            task_id=task_id,
            file_path=file_path,
            context=context,
            expected_findings=expected_findings,
        )

        # 计算报告文件路径
        settings = get_settings()
        output_dir = BASE_DIR / settings.local_storage_dir / "output"
        report_path = str(output_dir / f"{task_id}_diagnosis.json")

        _diagnosis_tasks.complete(task_id, report_path)
        logger.info("[诊断 API] 诊断任务完成: task=%s", task_id)

    except Exception as e:
        logger.error("[诊断 API] 诊断任务失败: task=%s, error=%s", task_id, e)
        _diagnosis_tasks.fail(task_id, f"{type(e).__name__}: {e}")


@router.post("/diagnosis/submit", response_model=SubmitDiagnosisResponse)
async def submit_diagnosis(request: SubmitDiagnosisRequest):
    """
    提交诊断任务

    1. 验证 lib_type 合法性
    2. 验证 file_path 文件存在
    3. 生成 UUID task_id
    4. 在后台线程中执行诊断管线
    5. 返回 task_id
    """
    # 1. 验证 lib_type
    try:
        factory = ReviewContextFactory()
        factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 2. 验证文件存在
    if not Path(request.file_path).exists():
        raise HTTPException(
            status_code=400,
            detail=f"文件不存在: {request.file_path}",
        )

    # 3. 生成任务 ID
    task_id = str(uuid.uuid4())

    # 4. 转换 expected_findings
    expected_findings = None
    if request.expected_findings:
        expected_findings = [
            ExpectedFinding(
                clause_keyword=ef.clause_keyword,
                expected_rule_id=ef.expected_rule_id,
                description=ef.description,
            )
            for ef in request.expected_findings
        ]

    # 5. 注册任务状态并在后台线程中执行
    _diagnosis_tasks.create(task_id)

    bg_thread = threading.Thread(
        target=_run_diagnosis_task,
        args=(task_id, request.file_path, request.lib_type, expected_findings),
        daemon=True,
    )
    bg_thread.start()

    return SubmitDiagnosisResponse(
        task_id=task_id,
        status="processing",
        message="诊断任务已提交，正在后台执行",
    )


@router.get("/diagnosis/{task_id}/report")
async def get_diagnosis_report(task_id: str):
    """
    查询诊断报告

    - 任务已完成: 返回完整诊断报告 JSON
    - 任务处理中: 返回当前状态
    - 任务失败: 返回错误信息
    - 任务不存在: 返回 404
    """
    # 1. 检查内存中的任务状态
    state = _diagnosis_tasks.get(task_id)

    if state is None:
        # 尝试从文件系统查找报告 (可能是之前的任务)
        settings = get_settings()
        output_dir = BASE_DIR / settings.local_storage_dir / "output"
        report_path = output_dir / f"{task_id}_diagnosis.json"

        if report_path.exists():
            try:
                with open(report_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                raise HTTPException(
                    status_code=500,
                    detail=f"读取报告文件失败: {e}",
                )

        raise HTTPException(status_code=404, detail="诊断任务不存在")

    # 2. 根据状态返回
    status = state.get("status", "unknown")

    if status == "processing":
        return {"task_id": task_id, "status": "processing", "message": "诊断任务正在执行中"}

    if status == "failed":
        return {
            "task_id": task_id,
            "status": "failed",
            "error": state.get("error", "未知错误"),
        }

    if status == "completed":
        report_path = state.get("report_path", "")
        if not report_path or not Path(report_path).exists():
            raise HTTPException(status_code=404, detail="报告文件不存在")

        try:
            with open(report_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            raise HTTPException(
                status_code=500,
                detail=f"读取报告文件失败: {e}",
            )

    return {"task_id": task_id, "status": status}


# ── 运行时参数管理 ──────────────────────────────────────────────


class ParameterItem(BaseModel):
    """参数更新项"""
    name: str = Field(..., description="参数全路径名，如 RetrievalConfig.MMR_LAMBDA")
    value: object = Field(..., description="参数新值")


class UpdateParametersRequest(BaseModel):
    """批量更新参数请求"""
    parameters: list[ParameterItem] = Field(..., description="参数更新列表", min_length=1)


class ParameterUpdateResult(BaseModel):
    """单个参数更新结果"""
    name: str
    value: object
    previous_value: object


class UpdateParametersResponse(BaseModel):
    """批量更新参数响应"""
    status: str  # "success" | "failed"
    message: str
    updated: list[ParameterUpdateResult] = []


class ParameterInfo(BaseModel):
    """单个参数信息"""
    name: str
    current_value: object
    default_value: object
    type: str
    is_overridden: bool
    group: str


class GetParametersResponse(BaseModel):
    """查询参数响应"""
    parameters: list[ParameterInfo]


class ResetParametersResponse(BaseModel):
    """重置参数响应"""
    status: str
    message: str
    cleared_count: int = 0


# ── 异步任务进度查询 ──────────────────────────────────────────


@router.get("/tasks/{task_id}/status", response_model=AsyncTaskStatusResponse)
async def get_task_status(task_id: str):
    """
    查询异步任务状态和进度

    返回 task_id, task_type, status, progress, total, progress_percent,
    以及 result (完成时) 或 error_message (失败时)。
    """
    tq = _get_task_queue()
    task = tq.get_task_status(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return AsyncTaskStatusResponse(**task)


@router.get("/tasks", response_model=AsyncTaskListResponse)
async def list_tasks(
    task_type: Optional[str] = Query(None, description="按任务类型过滤"),
    status: Optional[str] = Query(None, description="按状态过滤"),
    limit: int = Query(50, ge=1, le=200, description="每页数量"),
    offset: int = Query(0, ge=0, description="偏移量"),
):
    """
    查询异步任务列表

    支持按 task_type 和 status 过滤，按 created_at 降序排列。
    """
    tq = _get_task_queue()
    tasks = tq.list_tasks(
        task_type=task_type,
        status=status,
        limit=limit,
        offset=offset,
    )
    return AsyncTaskListResponse(
        tasks=[AsyncTaskStatusResponse(**t) for t in tasks],
        total=len(tasks),
    )


@router.get("/config/parameters", response_model=GetParametersResponse)
async def get_parameters():
    """
    查询所有可调参数的当前值

    返回每个参数的:
    - name: 参数全路径名
    - current_value: 当前生效值
    - default_value: 默认值
    - type: 参数类型 (int/float/str)
    - is_overridden: 是否已被覆盖
    - group: 所属分组
    """
    pm = get_parameter_manager()
    params = pm.get_all()
    return GetParametersResponse(
        parameters=[ParameterInfo(**p) for p in params],
    )


@router.put("/config/parameters", response_model=UpdateParametersResponse)
async def update_parameters(request: UpdateParametersRequest):
    """
    批量更新运行时参数

    1. 校验所有参数的名称、类型、范围
    2. 全部通过后原子性应用
    3. 参数变更立即对后续请求生效，无需重启

    校验失败时返回 400，且不会应用任何变更。
    """
    pm = get_parameter_manager()
    items = [(item.name, item.value) for item in request.parameters]

    try:
        results = pm.batch_set(items)
    except ParameterValidationError as e:
        raise HTTPException(status_code=400, detail=e.errors)

    return UpdateParametersResponse(
        status="success",
        message=f"成功更新 {len(results)} 个参数",
        updated=[ParameterUpdateResult(**r) for r in results],
    )


@router.post("/config/parameters/reset", response_model=ResetParametersResponse)
async def reset_parameters():
    """
    重置所有参数为默认值

    清除所有运行时 override，恢复每个参数的默认值。
    幂等操作：无 override 时也返回成功。
    """
    pm = get_parameter_manager()
    cleared = pm.reset()

    if cleared > 0:
        message = f"已清除 {cleared} 个参数覆盖，恢复默认值"
    else:
        message = "当前无参数覆盖，所有参数已是默认值"

    return ResetParametersResponse(
        status="success",
        message=message,
        cleared_count=cleared,
    )


# ── 数据一致性检查与修复 ─────────────────────────────────────────────────────


@router.get("/admin/consistency-check", response_model=ConsistencyCheckResponse)
async def consistency_check(lib_type: str):
    """
    检查 MySQL 与 Qdrant 之间的规则一致性

    对比 MySQL 全量 rule_id 集合与 Qdrant 全量 point_id 集合，
    返回差集：MySQL-only（缺失向量）和 Qdrant-only（孤儿向量）。
    """
    try:
        factory = ReviewContextFactory()
        context = factory.create(lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from app.infrastructure.vector.qdrant_client import QdrantVectorStore

    # MySQL: 获取所有 active 规则的 rule_id
    mysql_rules = RuleDAO.get_all_rules(context.db_table)
    mysql_rule_ids = {str(r["rule_id"]) for r in mysql_rules}

    # Qdrant: 获取所有 point 的 rule_id
    vector_store = QdrantVectorStore()
    qdrant_rule_ids = vector_store.get_all_rule_ids(context.qdrant_collection)

    # 计算差集
    mysql_only = sorted(mysql_rule_ids - qdrant_rule_ids)
    qdrant_only = sorted(qdrant_rule_ids - mysql_rule_ids)

    if not mysql_only and not qdrant_only:
        status = "consistent"
        message = f"MySQL 与 Qdrant 一致: {len(mysql_rule_ids)} 条规则"
    else:
        status = "inconsistent"
        message = (
            f"不一致: MySQL-only {len(mysql_only)} 条 (需补写 Qdrant), "
            f"Qdrant-only {len(qdrant_only)} 条 (需删除)"
        )

    return ConsistencyCheckResponse(
        lib_type=lib_type,
        status=status,
        mysql_count=len(mysql_rule_ids),
        qdrant_count=len(qdrant_rule_ids),
        mysql_only=mysql_only,
        qdrant_only=qdrant_only,
        message=message,
    )


@router.post("/admin/consistency-repair", response_model=AsyncResponse)
async def consistency_repair(lib_type: str):
    """
    修复 MySQL 与 Qdrant 之间的规则一致性 — 异步提交

    API 立即返回 task_id，实际修复由 Worker 在后台执行。
    """
    try:
        factory = ReviewContextFactory()
        factory.create(lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tq = _get_task_queue()
    task_id = tq.submit_task(
        task_type="consistency_repair",
        params={"lib_type": lib_type},
        total=5,  # 5 步骤
    )
    return AsyncResponse(
        task_id=task_id,
        status="pending",
        message="Consistency repair task submitted",
    )
