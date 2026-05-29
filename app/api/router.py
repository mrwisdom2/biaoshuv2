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

import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from app.core.config import BASE_DIR, get_settings
from app.core.context import ReviewContextFactory
from app.core.logger import logger
from app.core.parameter_manager import (
    ParameterValidationError,
    get_parameter_manager,
)
from app.infrastructure.db.dao import DocumentDAO, ReviewTaskDAO, RuleDAO

router = APIRouter(prefix="/api/v1", tags=["review"])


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


# ── 路由定义 ────────────────────────────────────────────────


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


@router.post("/sync/rules", response_model=SyncRulesResponse)
async def sync_rules(request: SyncRulesRequest):
    """
    触发规则同步（批量）: MySQL → Qdrant + BM25

    1. 循环处理每个 lib_type
    2. 对每个库：从 MySQL 读取 → 同步到 Qdrant → 同步到 BM25
    3. 单个库失败不影响其他库，最终汇总结果
    """
    from app.infrastructure.vector.qdrant_client import QdrantVectorStore
    from app.infrastructure.index.bm25_manager import BM25Manager

    factory = ReviewContextFactory()
    vector_store = QdrantVectorStore()
    bm25_mgr = BM25Manager()

    results: list[SyncResultItem] = []
    success_count = 0
    failed_count = 0

    for lib_type in request.lib_types:
        # 验证 lib_type 合法性
        try:
            context = factory.create(lib_type)
        except ValueError as e:
            logger.error("规则同步失败: 无效的 lib_type=%s, %s", lib_type, e)
            results.append(SyncResultItem(
                lib_type=lib_type,
                status="failed",
                message=f"无效的规则库类型: {e}",
            ))
            failed_count += 1
            continue

        # 1. 从 MySQL 读取规则
        rules = RuleDAO.get_all_rules(context.db_table)
        rule_count = len(rules)
        logger.info("规则同步: 从 %s 读取 %d 条规则", context.db_table, rule_count)

        if not rules:
            results.append(SyncResultItem(
                lib_type=lib_type,
                status="empty",
                message=f"规则表 {context.db_table} 为空",
                rule_count=0,
            ))
            failed_count += 1
            continue

        qdrant_count = 0
        bm25_count = 0

        # 2. 同步到 Qdrant
        try:
            qdrant_count = vector_store.sync_rules(
                context.qdrant_collection, rules
            )
        except Exception as e:
            logger.error("Qdrant 同步失败 (lib_type=%s): %s", lib_type, e)

        # 3. 同步到 BM25
        try:
            bm25_count = bm25_mgr.full_sync(
                context.bm25_index_key,
                rules,
                context.stopwords_path,
            )
        except Exception as e:
            logger.error("BM25 同步失败 (lib_type=%s): %s", lib_type, e)

        results.append(SyncResultItem(
            lib_type=lib_type,
            status="success",
            message=f"同步完成: {context.db_table}",
            rule_count=rule_count,
            qdrant_count=qdrant_count,
            bm25_count=bm25_count,
        ))
        success_count += 1

    # 汇总 overall_status
    if success_count == 0:
        overall_status = "failed"
    elif failed_count == 0:
        overall_status = "success"
    else:
        overall_status = "partial"

    return SyncRulesResponse(
        overall_status=overall_status,
        success_count=success_count,
        failed_count=failed_count,
        results=results,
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

    # 4. 上传到 OSS
    oss_key = f"uploads/{document_id}{suffix}"
    try:
        from app.infrastructure.storage.oss_manager import OSSManager
        oss = OSSManager()
        oss.upload(str(local_path), oss_key)
    except Exception as e:
        logger.warning("OSS 上传失败 (文件已保存到本地): %s", e)
        # 降级: 仅使用本地路径
        oss_key = str(local_path)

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
    rule_id: str = Field(..., description="业务规则 ID (唯一标识)")
    rule_content: str = Field("", description="规则内容 / 历史错误示例")
    standard_opinion: str = Field("", description="标准审查意见")
    rectification_guidance: str = Field("", description="整改指导 (V1)")
    expected_clause: str = Field("", description="期望条款 (V2)")
    category: str = Field("", description="规则分类")


class BatchAddRulesRequest(BaseModel):
    """批量新增规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rules: list[AddRuleItem] = Field(..., description="规则列表", min_length=1)


class UpdateRuleItem(BaseModel):
    """批量更新 — 单条规则"""
    rule_id: str = Field(..., description="要更新的规则 ID")
    rule_content: Optional[str] = Field(None, description="规则内容")
    standard_opinion: Optional[str] = Field(None, description="标准审查意见")
    rectification_guidance: Optional[str] = Field(None, description="整改指导 (V1)")
    expected_clause: Optional[str] = Field(None, description="期望条款 (V2)")
    category: Optional[str] = Field(None, description="规则分类")


class BatchUpdateRulesRequest(BaseModel):
    """批量更新规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rules: list[UpdateRuleItem] = Field(..., description="规则列表", min_length=1)


class BatchDeleteRulesRequest(BaseModel):
    """批量删除规则请求"""
    lib_type: str = Field(..., description="规则库类型: zhaobiaoqian / zhaobiaohou / technical / business 等")
    rule_ids: list[str] = Field(..., description="要删除的规则 ID 列表", min_length=1)


class RuleResultItem(BaseModel):
    """批量操作 — 单条结果"""
    rule_id: str
    status: str  # "success" | "failed" | "skipped"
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
    expected_clause: str,
) -> tuple[str, str]:
    """
    调用 LLM 自动提取关键词和同义词

    Args:
        rule_content: 规则内容 / 历史错误示例
        standard_opinion: 标准审查意见
        expected_clause: 期望条款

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
{expected_clause}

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


@router.post("/rules/add", response_model=BatchRuleOperationResponse)
async def batch_add_rules(request: BatchAddRulesRequest):
    """
    批量新增规则 (MySQL + Qdrant + BM25 三写)

    1. 校验 lib_type
    2. 逐条: LLM 提取关键词 → 写入 MySQL → 写入 Qdrant
    3. 全部完成后统一重建 BM25 索引
    """
    # 1. 校验 lib_type
    try:
        factory = ReviewContextFactory()
        context = factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from app.infrastructure.vector.qdrant_client import QdrantVectorStore
    vector_store = QdrantVectorStore()

    results: list[RuleResultItem] = []
    success_count = 0
    failed_count = 0

    for item in request.rules:
        try:
            # 检查 rule_id 是否已存在
            existing = RuleDAO.get_rule_by_rule_id(context.db_table, item.rule_id)
            if existing:
                results.append(RuleResultItem(
                    rule_id=item.rule_id,
                    status="skipped",
                    message=f"规则已存在: {item.rule_id}",
                ))
                failed_count += 1
                continue

            # LLM 提取关键词和同义词
            keywords, synonyms = _extract_keywords_synonyms(
                item.rule_content,
                item.standard_opinion,
                item.expected_clause,
            )

            # 写入 MySQL
            rule_dict = item.model_dump()
            rule_dict["keywords"] = keywords
            rule_dict["synonyms"] = synonyms
            mysql_id = RuleDAO.insert_rule(context.db_table, rule_dict)

            # 写入 Qdrant
            try:
                vector_store.upsert_single(
                    collection_name=context.qdrant_collection,
                    point_id=mysql_id,
                    rule=rule_dict,
                )
            except Exception as e:
                logger.error("Qdrant 单条写入失败: rule_id=%s, %s", item.rule_id, e)

            results.append(RuleResultItem(
                rule_id=item.rule_id,
                status="success",
                message="规则已新增",
                mysql_id=mysql_id,
            ))
            success_count += 1

        except Exception as e:
            logger.error("规则新增失败: rule_id=%s, %s", item.rule_id, e)
            results.append(RuleResultItem(
                rule_id=item.rule_id,
                status="failed",
                message=str(e)[:200],
            ))
            failed_count += 1

    # 统一重建 BM25 (一次即可)
    bm25_count = _rebuild_bm25(context) if success_count > 0 else 0

    overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
    return BatchRuleOperationResponse(
        status=overall,
        message=f"批量新增完成: 成功 {success_count}, 失败/跳过 {failed_count}",
        success_count=success_count,
        failed_count=failed_count,
        results=results,
        bm25_synced=bm25_count > 0,
    )


@router.post("/rules/delete", response_model=BatchRuleOperationResponse)
async def batch_delete_rules(request: BatchDeleteRulesRequest):
    """
    批量删除规则 (MySQL 软删除 + Qdrant 删除 + BM25 重建)

    1. 逐条: MySQL is_active=0 + Qdrant 删除
    2. 全部完成后统一重建 BM25
    """
    # 1. 校验 lib_type
    try:
        factory = ReviewContextFactory()
        context = factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from app.infrastructure.vector.qdrant_client import QdrantVectorStore
    vector_store = QdrantVectorStore()

    results: list[RuleResultItem] = []
    success_count = 0
    failed_count = 0

    for rule_id in request.rule_ids:
        try:
            # 检查规则是否存在
            existing = RuleDAO.get_rule_by_rule_id(context.db_table, rule_id)
            if not existing:
                results.append(RuleResultItem(
                    rule_id=rule_id,
                    status="skipped",
                    message=f"规则不存在: {rule_id}",
                ))
                failed_count += 1
                continue

            # MySQL 软删除
            RuleDAO.delete_rule(context.db_table, rule_id)

            # Qdrant 删除
            try:
                vector_store.delete_by_rule_id(
                    collection_name=context.qdrant_collection,
                    rule_id=rule_id,
                )
            except Exception as e:
                logger.error("Qdrant 删除失败: rule_id=%s, %s", rule_id, e)

            results.append(RuleResultItem(
                rule_id=rule_id,
                status="success",
                message="规则已删除",
            ))
            success_count += 1

        except Exception as e:
            logger.error("规则删除失败: rule_id=%s, %s", rule_id, e)
            results.append(RuleResultItem(
                rule_id=rule_id,
                status="failed",
                message=str(e)[:200],
            ))
            failed_count += 1

    # 统一重建 BM25
    bm25_count = _rebuild_bm25(context) if success_count > 0 else 0

    overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
    return BatchRuleOperationResponse(
        status=overall,
        message=f"批量删除完成: 成功 {success_count}, 失败/跳过 {failed_count}",
        success_count=success_count,
        failed_count=failed_count,
        results=results,
        bm25_synced=bm25_count > 0,
    )


@router.post("/rules/update", response_model=BatchRuleOperationResponse)
async def batch_update_rules(request: BatchUpdateRulesRequest):
    """
    批量更新规则 (MySQL + Qdrant 覆写 + BM25 重建)

    1. 逐条: 提取更新字段 → LLM 重提取关键词(如需要) → MySQL 更新 → Qdrant 覆写
    2. 全部完成后统一重建 BM25
    """
    # 1. 校验 lib_type
    try:
        factory = ReviewContextFactory()
        context = factory.create(request.lib_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    from app.infrastructure.vector.qdrant_client import QdrantVectorStore
    vector_store = QdrantVectorStore()

    results: list[RuleResultItem] = []
    success_count = 0
    failed_count = 0

    for item in request.rules:
        try:
            # 检查规则是否存在
            existing = RuleDAO.get_rule_by_rule_id(context.db_table, item.rule_id)
            if not existing:
                results.append(RuleResultItem(
                    rule_id=item.rule_id,
                    status="skipped",
                    message=f"规则不存在: {item.rule_id}",
                ))
                failed_count += 1
                continue

            # 提取非空更新字段
            update_fields = {
                k: v for k, v in item.model_dump().items()
                if v is not None and k != "rule_id"
            }
            if not update_fields:
                results.append(RuleResultItem(
                    rule_id=item.rule_id,
                    status="skipped",
                    message="没有提供需要更新的字段",
                ))
                failed_count += 1
                continue

            # 如果更新了核心文本字段，重新提取关键词
            need_reextract = any(
                k in update_fields
                for k in ("rule_content", "standard_opinion", "expected_clause")
            )
            if need_reextract:
                merged_content = update_fields.get("rule_content", existing.get("rule_content", ""))
                merged_opinion = update_fields.get("standard_opinion", existing.get("standard_opinion", ""))
                merged_expected = update_fields.get("expected_clause", existing.get("expected_clause", ""))

                keywords, synonyms = _extract_keywords_synonyms(
                    merged_content, merged_opinion, merged_expected,
                )
                if keywords:
                    update_fields["keywords"] = keywords
                if synonyms:
                    update_fields["synonyms"] = synonyms

            # MySQL 更新
            RuleDAO.update_rule(context.db_table, item.rule_id, update_fields)

            # Qdrant 覆写
            try:
                point_id = vector_store.get_point_id_by_rule_id(
                    collection_name=context.qdrant_collection,
                    rule_id=item.rule_id,
                )
                full_rule = RuleDAO.get_rule_by_rule_id(context.db_table, item.rule_id)
                if full_rule and point_id is not None:
                    vector_store.upsert_single(
                        collection_name=context.qdrant_collection,
                        point_id=point_id,
                        rule=full_rule,
                    )
                elif point_id is None:
                    logger.warning(
                        "Qdrant 中未找到 rule_id=%s 的点，跳过向量更新",
                        item.rule_id,
                    )
            except Exception as e:
                logger.error("Qdrant 更新失败: rule_id=%s, %s", item.rule_id, e)

            results.append(RuleResultItem(
                rule_id=item.rule_id,
                status="success",
                message="规则已更新",
            ))
            success_count += 1

        except Exception as e:
            logger.error("规则更新失败: rule_id=%s, %s", item.rule_id, e)
            results.append(RuleResultItem(
                rule_id=item.rule_id,
                status="failed",
                message=str(e)[:200],
            ))
            failed_count += 1

    # 统一重建 BM25
    bm25_count = _rebuild_bm25(context) if success_count > 0 else 0

    overall = "success" if failed_count == 0 else ("partial" if success_count > 0 else "failed")
    return BatchRuleOperationResponse(
        status=overall,
        message=f"批量更新完成: 成功 {success_count}, 失败/跳过 {failed_count}",
        success_count=success_count,
        failed_count=failed_count,
        results=results,
        bm25_synced=bm25_count > 0,
    )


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
