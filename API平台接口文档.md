# 智能化标书评审系统 V2.0 - API 平台接口文档

> **版本**: 2.1.0  
> **基础路径**: `/api/v1`  
> **协议**: HTTP/HTTPS  
> **数据格式**: JSON  
> **字符编码**: UTF-8

---

## 目录

1. [概述](#概述)
2. [通用说明](#通用说明)
3. [系统接口](#系统接口)
4. [评审业务接口](#评审业务接口)
5. [规则管理接口](#规则管理接口)
6. [规则同步接口](#规则同步接口)
7. [诊断接口](#诊断接口)
8. [异步任务接口](#异步任务接口)
9. [运行时配置接口](#运行时配置接口)
10. [管理接口](#管理接口)
11. [错误码说明](#错误码说明)
12. [数据模型](#数据模型)

---

## 概述

本系统是基于大语言模型（LLM）的智能标书自动评审后端服务，专为风电行业设计。系统能够自动解析 Word 文档，通过向量检索和关键词匹配获取相关规则，使用 LLM 进行条款合规性判断，并在文档中直接标注风险点。

### 核心能力

- **智能文档解析**：支持 Word 文档（.docx/.doc）的自动解析和条款提取
- **混合检索引擎**：结合向量检索（Qdrant）和关键词检索（BM25），通过 RRF 融合排序
- **多层过滤机制**：相似度门控、MMR 多样性优化、Cross-Encoder 精排、观点去重
- **LLM 智能判断**：基于通义千问（qwen-plus）的条款合规性审查
- **自动批注**：在原文档中直接标注风险点（黄色高亮 + 红色批注）
- **多租户支持**：支持不同规则库类型（技术标/商务标/合同等）
- **诊断管线**：端到端诊断评审流程，定位系统瓶颈
- **运行时调参**：无需重启即可调整检索/管线参数
- **一致性管理**：MySQL 与 Qdrant 数据一致性检查与自动修复

---

## 通用说明

### 请求头

```
Content-Type: application/json
```

### 响应格式

#### 成功响应

直接返回业务数据，不包裹额外层级：

```json
{
  "task_id": "abc-123",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

#### 错误响应

FastAPI 自动生成的标准错误格式：

```json
{
  "detail": "错误描述信息"
}
```

### HTTP 状态码

| 状态码 | 场景 | 说明 |
|--------|------|------|
| `200` | 成功 | 请求成功处理 |
| `400` | 参数错误 | lib_type 非法、字段缺失等 |
| `404` | 资源不存在 | task_id / rule_id 未找到 |
| `422` | 请求体验证失败 | Pydantic 校验失败（含已废弃字段） |
| `429` | Worker 繁忙 | Worker 拒绝新任务（仅内部分发使用） |
| `500` | 服务器内部错误 | DB/Qdrant/LLM 异常 |

### 规则库类型 (lib_type)

系统支持以下规则库类型：

| lib_type | 说明 | 租户 |
|----------|------|------|
| `technical` | V1 技术评审 | default |
| `v2_technical` | V2 技术评审 | default |
| `zhaobiaoqian` | 招标前（V1 技术） | default |
| `business` | 商务评审 | v2 |
| `v2_business` | V2 商务评审 | v2 |
| `contract` | 合同评审 | v2 |
| `zhaobiaohou` | 招标后（V2 商务） | v2 |

### 统一字段说明

V1 和 V2 规则表结构已统一，字段语义：

| 统一字段名 | V1 含义 | V2 含义 |
|---|---|---|
| `rule_content` | 历史错误示例 | 业主苛刻条款示例 |
| `standard_opinion` | 标准审查意见 | 错误原因分析 |
| `rectification_guidance` | 整改指导意见 | 期望条款/修改建议 |

> **注意**：`expected_clause` 字段已废弃。V2 调用方应将原 `expected_clause` 值传给 `rectification_guidance`。

### 异步操作统一响应

规则 CRUD、同步、一致性修复等操作均为**异步执行**。API 立即返回 `task_id`，实际任务由 Worker 在后台处理。客户端通过 `GET /api/v1/tasks/{task_id}/status` 轮询进度。

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule add task submitted"
}
```

---

## 系统接口

### 1. 健康检查

检查 API 服务是否存活。

**端点**: `GET /health`

> **注意**：此接口不在 `/api/v1` 前缀下，直接挂载在根路径。

**成功响应 (200)**:

```json
{
  "status": "ok",
  "service": "bidding-review-api"
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/health"
```

---

## 评审业务接口

### 2. 上传文件

上传标书文件，返回 document_id 供后续评审使用。

**端点**: `POST /upload`

**请求格式**: `multipart/form-data`

**请求参数**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | `file` | ✅ | Word 文档（.docx / .doc） |

**成功响应 (200)**:

```json
{
  "document_id": "550e8400-e29b-41d4-a716-446655440000",
  "message": "文件上传成功"
}
```

**错误响应示例**:

```json
{
  "detail": "不支持的文件类型: .txt，仅支持 .docx / .doc"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/upload" \
  -F "file=@localfile/测试v2.docx"
```

---

### 3. 提交评审任务

提交评审任务，系统后台异步处理。API 通过 HTTP 直连 Worker 分发任务（fire-and-forget）。

**端点**: `POST /review/submit`

**请求体**:

```json
{
  "document_id": "550e8400-e29b-41d4-a716-446655440000",
  "lib_type": "business"
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `document_id` | `string` | ✅ | 文档 ID（由上传接口返回） |
| `lib_type` | `string` | ✅ | 规则库类型（见通用说明） |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

**错误响应示例**:

```json
{
  "detail": "未知的 lib_type: 'unknown'。合法值: ['technical', 'v2_technical', 'zhaobiaoqian', 'business', 'v2_business', 'contract', 'zhaobiaohou']"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/review/submit" \
  -H "Content-Type: application/json" \
  -d '{
    "document_id": "550e8400-e29b-41d4-a716-446655440000",
    "lib_type": "business"
  }'
```

---

### 4. 查询评审任务状态

查询评审任务的当前状态和统计数据。

**端点**: `GET /review/{task_id}/status`

**路径参数**:

| 参数 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 任务 ID |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "document_id": "c39a2c0e-ec29-447d-b0dc-126795f22cea",
  "lib_type": "business",
  "status": "completed",
  "stats": {
    "total_clauses": 5087,
    "gated_skip": 3086,
    "recall_hit": 2001,
    "rerank_pass": 2001,
    "llm_judged": 2001,
    "llm_deviate": 315,
    "dedup_removed": 1340
  },
  "error_message": null
}
```

**字段说明**:

| 字段 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 任务 ID |
| `document_id` | `string` | 文档 ID |
| `lib_type` | `string` | 规则库类型 |
| `status` | `string` | 状态（见下方状态机） |
| `stats` | `object \| null` | Pipeline 统计数据（仅 completed 时有值） |
| `error_message` | `string \| null` | 错误信息（仅 failed 时有值） |

**评审任务状态机**:

```
pending → processing → retrieving → generating → completed
                                              ↘ failed
```

| 状态 | 说明 |
|------|------|
| `pending` | 等待处理 |
| `processing` | Worker 已抢占，正在初始化 |
| `retrieving` | 正在检索和判断 |
| `generating` | 正在生成批注 |
| `completed` | 完成 |
| `failed` | 失败 |

**错误响应示例**:

```json
{
  "detail": "任务不存在"
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/review/550e8400-e29b-41d4-a716-446655440000/status"
```

---

### 5. 下载批注结果文档

下载批注后的 Word 文档（OSS 签名 URL，有效期 1 小时）。

**端点**: `GET /review/{task_id}/download`

**路径参数**:

| 参数 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 任务 ID |

**成功响应 (200)**:

```json
{
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/abc-123_annotated.docx?Expires=1716820381&OSSAccessKeyId=..."
}
```

**错误响应示例**:

```json
{
  "detail": "任务尚未完成 (当前状态: processing)"
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/review/550e8400-e29b-41d4-a716-446655440000/download"
```

---

### 6. 下载 JSON 结果

下载 JSON 格式的评审结果（OSS 签名 URL，有效期 1 小时）。

**端点**: `GET /review/{task_id}/download-json`

**路径参数**:

| 参数 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 任务 ID |

**成功响应 (200)**:

```json
{
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/abc-123_result.json?Expires=1716820381&OSSAccessKeyId=..."
}
```

**JSON 结果结构**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "lib_type": "business",
  "generated_at": "2026-06-05 17:02:01",
  "total_risks": 315,
  "stats": {
    "total_clauses": 5087,
    "recall_hit": 2001,
    "llm_judged": 2001,
    "llm_deviate": 315
  },
  "risks": [
    {
      "clause_text": "条款原文...",
      "matched_rule_id": "BIZ-0884",
      "matched_opinion": "审查意见...",
      "thought": "LLM 分析逻辑..."
    }
  ]
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/review/550e8400-e29b-41d4-a716-446655440000/download-json"
```

---

## 规则管理接口

### 7. 查询规则

按 lib_type 和 rule_id 查询规则信息。

**端点**: `GET /rules/query`

**查询参数**:

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rule_id` | `string` | ❌ | 规则 ID（不提供则返回全部活跃规则） |

**成功响应 (200)**:

```json
{
  "lib_type": "technical",
  "count": 1,
  "rules": [
    {
      "rule_id": "TECH-001",
      "category": "变压器",
      "rule_content": "投标方未提供变压器出厂检测报告",
      "standard_opinion": "必须提供变压器出厂检测报告",
      "rectification_guidance": "补充变压器出厂检测报告"
    }
  ]
}
```

**错误响应示例**:

```json
{
  "detail": "规则不存在: NOTEXIST"
}
```

**cURL 示例**:

```bash
# 查询全部规则
curl -X GET "http://localhost:8000/api/v1/rules/query?lib_type=technical"

# 查询单条规则
curl -X GET "http://localhost:8000/api/v1/rules/query?lib_type=technical&rule_id=TECH-001"
```

---

### 8. 批量添加规则（异步）

批量新增规则。API 立即返回 `task_id`，Worker 在后台执行 MySQL + Qdrant + BM25 三写。LLM 自动生成 keywords 和 synonyms。

**端点**: `POST /rules/add`

**请求体**:

```json
{
  "lib_type": "technical",
  "rules": [
    {
      "rule_id": "TECH-001",
      "rule_content": "投标方未提供变压器出厂检测报告",
      "standard_opinion": "必须提供变压器出厂检测报告",
      "rectification_guidance": "补充变压器出厂检测报告",
      "category": "变压器"
    }
  ]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rules` | `array` | ✅ | 规则列表（至少 1 条） |
| `rules[].rule_id` | `string` | ✅ | 业务规则 ID（唯一标识） |
| `rules[].rule_content` | `string` | ❌ | 规则内容 / 历史错误示例 |
| `rules[].standard_opinion` | `string` | ❌ | 标准审查意见（V1/V2 统一） |
| `rules[].rectification_guidance` | `string` | ❌ | 整改指导 / 期望条款（V1/V2 统一） |
| `rules[].category` | `string` | ❌ | 规则分类 |

> **注意**：
> - `keywords` 和 `synonyms` 由 LLM 自动生成，无需传入
> - `expected_clause` 字段已废弃，传入将返回 422

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule add task submitted"
}
```

> 通过 `GET /api/v1/tasks/{task_id}/status` 轮询执行进度和结果。

**验证失败响应 (422)**:

```json
{
  "detail": [
    {
      "type": "extra_forbidden",
      "loc": ["body", "rules", 0, "expected_clause"],
      "msg": "Extra inputs are not permitted",
      "input": "这是废弃字段"
    }
  ]
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/rules/add" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rules": [
      {
        "rule_id": "TECH-001",
        "rule_content": "投标方未提供变压器出厂检测报告",
        "standard_opinion": "必须提供变压器出厂检测报告",
        "rectification_guidance": "补充变压器出厂检测报告",
        "category": "变压器"
      }
    ]
  }'
```

---

### 9. 批量更新规则（异步）

批量更新规则，支持部分字段更新。API 立即返回 `task_id`，Worker 在后台执行。更新核心文本字段时 LLM 自动重新生成 keywords 和 synonyms。

**端点**: `POST /rules/update`

**请求体**（仅传入需要更新的字段）:

```json
{
  "lib_type": "technical",
  "rules": [
    {
      "rule_id": "TECH-001",
      "standard_opinion": "更新后的审查意见"
    }
  ]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rules` | `array` | ✅ | 规则列表（至少 1 条） |
| `rules[].rule_id` | `string` | ✅ | 要更新的规则 ID |
| `rules[].rule_content` | `string \| null` | ❌ | 规则内容 |
| `rules[].standard_opinion` | `string \| null` | ❌ | 标准审查意见 |
| `rules[].rectification_guidance` | `string \| null` | ❌ | 整改指导 / 期望条款 |
| `rules[].category` | `string \| null` | ❌ | 规则分类 |

> **注意**：更新核心文本字段（`rule_content`/`standard_opinion`/`rectification_guidance`）时，LLM 会自动重新生成 keywords 和 synonyms。

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule update task submitted"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/rules/update" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rules": [
      {
        "rule_id": "TECH-001",
        "standard_opinion": "更新后的审查意见"
      }
    ]
  }'
```

---

### 10. 批量删除规则 — 软删除（异步）

批量软删除规则，设置 `is_active=0`，数据保留在数据库中。API 立即返回 `task_id`，Worker 在后台执行。

**端点**: `POST /rules/delete`

**请求体**:

```json
{
  "lib_type": "technical",
  "rule_ids": ["TECH-001", "TECH-002"]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rule_ids` | `string[]` | ✅ | 要删除的规则 ID 列表（至少 1 个） |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule delete task submitted"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/rules/delete" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rule_ids": ["TECH-001", "TECH-002"]
  }'
```

---

### 11. 批量物理删除规则（异步）

批量物理删除规则，执行 `DELETE FROM`，数据彻底移除，不可恢复。API 立即返回 `task_id`，Worker 在后台执行。

**端点**: `POST /rules/hard-delete`

**请求体**:

```json
{
  "lib_type": "technical",
  "rule_ids": ["TECH-001", "TECH-002"]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rule_ids` | `string[]` | ✅ | 要物理删除的规则 ID 列表（至少 1 个） |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule hard delete task submitted"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/rules/hard-delete" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rule_ids": ["TECH-001", "TECH-002"]
  }'
```

---

## 规则同步接口

### 12. 全量同步规则到向量库和索引 — MySQL → Qdrant + BM25（异步）

将 MySQL 中的全量规则同步到 Qdrant 向量库和 BM25 索引（全量覆盖）。API 立即返回 `task_id`，Worker 在后台执行。

**端点**: `POST /sync/rules`

**请求体**:

```json
{
  "lib_types": ["technical", "business"]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_types` | `string[]` | ✅ | 规则库类型列表（至少 1 个） |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Rule sync task submitted"
}
```

> 通过 `GET /api/v1/tasks/{task_id}/status` 轮询同步进度和结果。

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/sync/rules" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_types": ["technical", "business"]
  }'
```

---

### 13. 全量更新规则 — 从外部数据库（异步）

从外部业务系统数据库全量更新规则，采用 Replace 策略：先清空本地表，再全量导入。API 立即返回 `task_id`，Worker 在后台执行。

**端点**: `POST /rules/full-sync`

**请求体**:

```json
{
  "lib_type": "technical"
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |

> **Replace 策略**：先清空本地表，再从外部数据库全量导入。外部表名由 `.env` 中 `EXT_TABLE_<TYPE>` 配置。

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Full sync task submitted"
}
```

**错误响应示例**:

```json
{
  "detail": "lib_type=technical 对应的外部表名未配置，请在 .env 中设置 EXT_TABLE_<TYPE>"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/rules/full-sync" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical"
  }'
```

---

## 诊断接口

诊断接口用于端到端测试评审管线的各个环节，帮助定位系统瓶颈和问题。诊断任务在 API 进程内的后台线程中执行（非 Worker）。

### 14. 提交诊断任务

提交诊断任务，在后台线程中执行完整的评审管线。

**端点**: `POST /diagnosis/submit`

**请求体**:

```json
{
  "file_path": "/path/to/local/file.docx",
  "lib_type": "technical",
  "expected_findings": [
    {
      "clause_keyword": "违约金不超过合同总价",
      "expected_rule_id": "TECH-001",
      "description": "预期检出违约金上限条款"
    }
  ]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file_path` | `string` | ✅ | 本地 Word 文件路径（.docx） |
| `lib_type` | `string` | ✅ | 规则库类型 |
| `expected_findings` | `array` | ❌ | 可选的预期检出项列表 |
| `expected_findings[].clause_keyword` | `string` | ✅ | 条款关键文本片段（用于模糊匹配） |
| `expected_findings[].expected_rule_id` | `string` | ✅ | 期望匹配的规则 ID |
| `expected_findings[].description` | `string` | ❌ | 描述 |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "processing",
  "message": "诊断任务已提交，正在后台执行"
}
```

**错误响应示例**:

```json
{
  "detail": "文件不存在: /path/to/nonexistent.docx"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/diagnosis/submit" \
  -H "Content-Type: application/json" \
  -d '{
    "file_path": "/data/test.docx",
    "lib_type": "technical"
  }'
```

---

### 15. 获取诊断报告

查询诊断任务的执行状态或获取完整的诊断报告。

**端点**: `GET /diagnosis/{task_id}/report`

**路径参数**:

| 参数 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 诊断任务 ID |

**处理中响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "processing",
  "message": "诊断任务正在执行中"
}
```

**完成响应 (200)** — 返回完整诊断报告 JSON:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "lib_type": "technical",
  "completed_at": "2026-06-22 10:30:00",
  "summary": {
    "total_clauses": 500,
    "retrieved": 200,
    "judged": 200,
    "risks_found": 30
  },
  "findings": [...],
  "pipeline_stats": {...}
}
```

> 实际报告结构取决于诊断管线输出。

**失败响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "failed",
  "error": "RuntimeError: LLM 调用超时"
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/diagnosis/550e8400-e29b-41d4-a716-446655440000/report"
```

---

## 异步任务接口

用于轮询规则 CRUD、规则同步、一致性修复等异步操作的执行进度。

### 16. 查询异步任务状态

查询单个异步任务的执行状态和进度。

**端点**: `GET /tasks/{task_id}/status`

**路径参数**:

| 参数 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 异步任务 ID |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "task_type": "rule_add",
  "status": "running",
  "progress": 3,
  "total": 5,
  "progress_percent": 60.0,
  "result": null,
  "error_message": null
}
```

**字段说明**:

| 字段 | 类型 | 说明 |
|------|------|------|
| `task_id` | `string` | 任务 ID |
| `task_type` | `string` | 任务类型（见下方类型表） |
| `status` | `string` | 任务状态 |
| `progress` | `int` | 已完成步骤数 |
| `total` | `int` | 总步骤数 |
| `progress_percent` | `float` | 完成百分比 (0-100) |
| `result` | `object \| null` | 任务结果（仅 completed 时有值） |
| `error_message` | `string \| null` | 错误信息（仅 failed 时有值） |

**异步任务类型**:

| task_type | 说明 |
|-----------|------|
| `rule_add` | 批量新增规则 |
| `rule_update` | 批量更新规则 |
| `rule_delete` | 批量软删除规则 |
| `rule_hard_delete` | 批量物理删除规则 |
| `rule_sync` | MySQL → Qdrant + BM25 同步 |
| `rule_full_sync` | 从外部数据库全量同步 |
| `consistency_repair` | 一致性修复 |

**异步任务状态**:

| 状态 | 说明 |
|------|------|
| `pending` | 等待执行 |
| `running` | 正在执行 |
| `completed` | 执行完成 |
| `failed` | 执行失败 |

**错误响应示例**:

```json
{
  "detail": "Task not found"
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/tasks/550e8400-e29b-41d4-a716-446655440000/status"
```

---

### 17. 查询异步任务列表

查询异步任务列表，支持按类型和状态过滤。

**端点**: `GET /tasks`

**查询参数**:

| 参数 | 类型 | 必填 | 默认值 | 说明 |
|------|------|------|--------|------|
| `task_type` | `string` | ❌ | — | 按任务类型过滤 |
| `status` | `string` | ❌ | — | 按状态过滤 |
| `limit` | `int` | ❌ | `50` | 每页数量（1-200） |
| `offset` | `int` | ❌ | `0` | 偏移量（≥0） |

**成功响应 (200)**:

```json
{
  "tasks": [
    {
      "task_id": "550e8400-e29b-41d4-a716-446655440000",
      "task_type": "rule_sync",
      "status": "completed",
      "progress": 2,
      "total": 2,
      "progress_percent": 100.0,
      "result": {"success_count": 2},
      "error_message": null
    },
    {
      "task_id": "c39a2c0e-ec29-447d-b0dc-126795f22cea",
      "task_type": "rule_add",
      "status": "running",
      "progress": 1,
      "total": 3,
      "progress_percent": 33.3,
      "result": null,
      "error_message": null
    }
  ],
  "total": 2
}
```

**cURL 示例**:

```bash
# 查询全部任务
curl -X GET "http://localhost:8000/api/v1/tasks"

# 按类型过滤
curl -X GET "http://localhost:8000/api/v1/tasks?task_type=rule_sync&limit=10"

# 按状态过滤
curl -X GET "http://localhost:8000/api/v1/tasks?status=running"
```

---

## 运行时配置接口

### 18. 查询运行时参数

查询所有可调参数的当前值、默认值、类型和覆盖状态。

**端点**: `GET /config/parameters`

**成功响应 (200)**:

```json
{
  "parameters": [
    {
      "name": "RetrievalConfig.SIMILARITY_GATE_THRESHOLD",
      "current_value": 0.3,
      "default_value": 0.3,
      "type": "float",
      "is_overridden": false,
      "group": "RetrievalConfig"
    },
    {
      "name": "RetrievalConfig.MMR_LAMBDA",
      "current_value": 0.7,
      "default_value": 0.6,
      "type": "float",
      "is_overridden": true,
      "group": "RetrievalConfig"
    }
  ]
}
```

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/config/parameters"
```

---

### 19. 更新运行时参数

批量更新运行时参数，无需重启服务，立即生效。采用原子性更新：所有参数校验通过后才统一应用，任一校验失败则全部回滚。

**端点**: `PUT /config/parameters`

**请求体**:

```json
{
  "parameters": [
    {
      "name": "RetrievalConfig.MMR_LAMBDA",
      "value": 0.7
    },
    {
      "name": "RetrievalConfig.CROSS_ENCODER_THRESHOLD",
      "value": 0.65
    }
  ]
}
```

**字段说明**:

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `parameters` | `array` | ✅ | 参数列表（至少 1 个） |
| `parameters[].name` | `string` | ✅ | 参数全路径名 |
| `parameters[].value` | `any` | ✅ | 参数新值 |

**成功响应 (200)**:

```json
{
  "status": "success",
  "message": "成功更新 2 个参数",
  "updated": [
    {
      "name": "RetrievalConfig.MMR_LAMBDA",
      "value": 0.7,
      "previous_value": 0.6
    },
    {
      "name": "RetrievalConfig.CROSS_ENCODER_THRESHOLD",
      "value": 0.65,
      "previous_value": 0.65
    }
  ]
}
```

**cURL 示例**:

```bash
curl -X PUT "http://localhost:8000/api/v1/config/parameters" \
  -H "Content-Type: application/json" \
  -d '{
    "parameters": [
      {
        "name": "RetrievalConfig.MMR_LAMBDA",
        "value": 0.7
      }
    ]
  }'
```

---

### 20. 重置运行时参数

重置所有参数为默认值。幂等操作。

**端点**: `POST /config/parameters/reset`

**成功响应 (200)**:

```json
{
  "status": "success",
  "message": "已清除 2 个参数覆盖，恢复默认值",
  "cleared_count": 2
}
```

**无覆盖时响应 (200)**:

```json
{
  "status": "success",
  "message": "当前无参数覆盖，所有参数已是默认值",
  "cleared_count": 0
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/config/parameters/reset"
```

---

## 管理接口

### 21. 一致性检查

检查 MySQL 与 Qdrant 之间的规则数据一致性。对比两端的 rule_id 集合，返回差集。

**端点**: `GET /admin/consistency-check`

**查询参数**:

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |

**一致时响应 (200)**:

```json
{
  "lib_type": "technical",
  "status": "consistent",
  "mysql_count": 820,
  "qdrant_count": 820,
  "mysql_only": [],
  "qdrant_only": [],
  "message": "MySQL 与 Qdrant 一致: 820 条规则"
}
```

**不一致时响应 (200)**:

```json
{
  "lib_type": "technical",
  "status": "inconsistent",
  "mysql_count": 820,
  "qdrant_count": 815,
  "mysql_only": ["TECH-099", "TECH-100", "TECH-101"],
  "qdrant_only": ["OLD-001"],
  "message": "不一致: MySQL-only 3 条 (需补写 Qdrant), Qdrant-only 1 条 (需删除)"
}
```

**字段说明**:

| 字段 | 类型 | 说明 |
|------|------|------|
| `lib_type` | `string` | 规则库类型 |
| `status` | `string` | `consistent` 或 `inconsistent` |
| `mysql_count` | `int` | MySQL 中活跃规则数 |
| `qdrant_count` | `int` | Qdrant 中向量数 |
| `mysql_only` | `string[]` | MySQL 有但 Qdrant 无的 rule_id 列表 |
| `qdrant_only` | `string[]` | Qdrant 有但 MySQL 无的 rule_id 列表 |
| `message` | `string` | 结果摘要 |

**cURL 示例**:

```bash
curl -X GET "http://localhost:8000/api/v1/admin/consistency-check?lib_type=technical"
```

---

### 22. 一致性修复（异步）

修复 MySQL 与 Qdrant 之间的规则一致性。API 立即返回 `task_id`，Worker 在后台执行补写和清理操作。

**端点**: `POST /admin/consistency-repair`

**查询参数**:

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |

**成功响应 (200)**:

```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "Consistency repair task submitted"
}
```

**cURL 示例**:

```bash
curl -X POST "http://localhost:8000/api/v1/admin/consistency-repair?lib_type=technical"
```

---

## 错误码说明

### 常见错误场景

| HTTP 状态码 | 场景 | 示例 |
|------------|------|------|
| `400` | lib_type 非法 | `"detail": "未知的 lib_type: 'unknown'"` |
| `400` | 任务未完成 | `"detail": "任务尚未完成 (当前状态: processing)"` |
| `400` | 外部表未配置 | `"detail": "lib_type=technical 对应的外部表名未配置"` |
| `400` | 文件不存在 | `"detail": "文件不存在: /path/to/file.docx"` |
| `404` | 评审任务不存在 | `"detail": "任务不存在"` |
| `404` | 规则不存在 | `"detail": "规则不存在: TECH-999"` |
| `404` | 异步任务不存在 | `"detail": "Task not found"` |
| `404` | 诊断任务不存在 | `"detail": "诊断任务不存在"` |
| `422` | 请求体验证失败 | Pydantic 校验失败（含已废弃字段） |
| `500` | 数据库异常 | `"detail": "数据库写入失败: Connection refused"` |
| `500` | LLM 调用失败 | `"detail": "LLM 调用超时"` |
| `500` | OSS 异常 | `"detail": "OSS 上传失败，请检查 OSS_ENDPOINT / AK / 网络连通性"` |

### 错误响应示例

**参数错误 (400)**:

```json
{
  "detail": "未知的 lib_type: 'unknown'。合法值: ['technical', 'v2_technical', 'zhaobiaoqian', 'business', 'v2_business', 'contract', 'zhaobiaohou']"
}
```

**资源不存在 (404)**:

```json
{
  "detail": "任务不存在"
}
```

**验证失败 — 使用了已废弃字段 (422)**:

```json
{
  "detail": [
    {
      "type": "extra_forbidden",
      "loc": ["body", "rules", 0, "expected_clause"],
      "msg": "Extra inputs are not permitted",
      "input": "这是废弃字段"
    }
  ]
}
```

**服务器错误 (500)**:

```json
{
  "detail": "数据库写入失败: Connection refused"
}
```

---

## 数据模型

### 规则库类型 (lib_type)

```
technical       # V1 技术评审
v2_technical    # V2 技术评审
zhaobiaoqian    # 招标前（V1 技术）
business        # 商务评审
v2_business     # V2 商务评审
contract        # 合同评审
zhaobiaohou     # 招标后（V2 商务）
```

### 评审任务状态 (status)

```
pending       # 等待处理
processing    # Worker 已抢占，正在初始化
retrieving    # 正在检索和判断
generating    # 正在生成批注
completed     # 完成
failed        # 失败
```

### 异步任务状态 (status)

```
pending       # 等待执行
running       # 正在执行
completed     # 执行完成
failed        # 执行失败
```

### 异步任务类型 (task_type)

```
rule_add             # 批量新增规则
rule_update          # 批量更新规则
rule_delete          # 批量软删除规则
rule_hard_delete     # 批量物理删除规则
rule_sync            # MySQL → Qdrant + BM25 同步
rule_full_sync       # 从外部数据库全量同步
consistency_repair   # 一致性修复
```

### 统一规则字段

| 字段名 | 类型 | V1 含义 | V2 含义 |
|--------|------|---------|---------|
| `rule_id` | `string` | 规则唯一标识 | 规则唯一标识 |
| `rule_content` | `string` | 历史错误示例 | 业主苛刻条款示例 |
| `standard_opinion` | `string` | 标准审查意见 | 错误原因分析 |
| `rectification_guidance` | `string` | 整改指导意见 | 期望条款/修改建议 |
| `category` | `string` | 规则分类 | 规则分类 |
| `keywords` | `string` | 关键词（逗号分隔） | 关键词（逗号分隔） |
| `synonyms` | `string` | 同义词（逗号分隔） | 同义词（逗号分隔） |
| `is_active` | `int` | 是否启用（1/0） | 是否启用（1/0） |

> **注意**：`expected_clause` 字段已废弃。V2 调用方应将原 `expected_clause` 值传给 `rectification_guidance`。

### Pipeline 统计数据 (stats)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| `total_clauses` | `int` | 条款总数 |
| `gated_skip` | `int` | 被相似度门控跳过的条款数 |
| `recall_hit` | `int` | 召回命中的条款数 |
| `rerank_pass` | `int` | 通过重排的条款数 |
| `llm_judged` | `int` | LLM 判决的条款数 |
| `llm_deviate` | `int` | LLM 判定为风险的条款数 |
| `dedup_removed` | `int` | 去重移除的条款数 |

---

## 完整流程示例

### 标书评审全流程

```bash
# ── Step 1. 上传文件 ──
curl -X POST "http://localhost:8000/api/v1/upload" \
  -F "file=@localfile/测试v2.docx"
# 返回:
# {
#   "document_id": "c39a2c0e-ec29-447d-b0dc-126795f22cea",
#   "message": "文件上传成功"
# }

# ── Step 2. 提交评审任务 ──
curl -X POST "http://localhost:8000/api/v1/review/submit" \
  -H "Content-Type: application/json" \
  -d '{
    "document_id": "c39a2c0e-ec29-447d-b0dc-126795f22cea",
    "lib_type": "business"
  }'
# 返回:
# {
#   "task_id": "12327f91-1f97-4f0f-8863-903e48c27ef8",
#   "status": "pending",
#   "message": "任务已提交，等待 Worker 处理"
# }

# ── Step 3. 轮询评审任务状态（重复调用直到 status=completed）──
curl -X GET "http://localhost:8000/api/v1/review/12327f91-1f97-4f0f-8863-903e48c27ef8/status"
# 返回:
# {
#   "task_id": "12327f91-1f97-4f0f-8863-903e48c27ef8",
#   "document_id": "c39a2c0e-ec29-447d-b0dc-126795f22cea",
#   "lib_type": "business",
#   "status": "completed",
#   "stats": {
#     "total_clauses": 5087,
#     "gated_skip": 3086,
#     "recall_hit": 2001,
#     "rerank_pass": 2001,
#     "llm_judged": 2001,
#     "llm_deviate": 315,
#     "dedup_removed": 1340
#   },
#   "error_message": null
# }

# ── Step 4. 下载批注文档 ──
curl -X GET "http://localhost:8000/api/v1/review/12327f91-1f97-4f0f-8863-903e48c27ef8/download"
# 返回:
# {
#   "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/12327f91_annotated.docx?Expires=..."
# }

# ── Step 5. 下载 JSON 结果 ──
curl -X GET "http://localhost:8000/api/v1/review/12327f91-1f97-4f0f-8863-903e48c27ef8/download-json"
# 返回:
# {
#   "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/12327f91_result.json?Expires=..."
# }
```

### 规则管理全流程（异步）

```bash
# ── Step 1. 批量添加规则（异步提交）──
curl -X POST "http://localhost:8000/api/v1/rules/add" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rules": [{
      "rule_id": "TECH-NEW-001",
      "rule_content": "投标方未提供变压器出厂检测报告",
      "standard_opinion": "必须提供变压器出厂检测报告",
      "rectification_guidance": "补充变压器出厂检测报告"
    }]
  }'
# 返回:
# {
#   "task_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
#   "status": "pending",
#   "message": "Rule add task submitted"
# }

# ── Step 2. 轮询任务进度（重复调用直到 status=completed）──
curl -X GET "http://localhost:8000/api/v1/tasks/a1b2c3d4-e5f6-7890-abcd-ef1234567890/status"
# 返回:
# {
#   "task_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
#   "task_type": "rule_add",
#   "status": "completed",
#   "progress": 1,
#   "total": 1,
#   "progress_percent": 100.0,
#   "result": {"success_count": 1, "failed_count": 0},
#   "error_message": null
# }

# ── Step 3. 查询规则（确认已写入）──
curl -X GET "http://localhost:8000/api/v1/rules/query?lib_type=technical&rule_id=TECH-NEW-001"
# 返回:
# {
#   "lib_type": "technical",
#   "count": 1,
#   "rules": [{
#     "rule_id": "TECH-NEW-001",
#     "category": "",
#     "rule_content": "投标方未提供变压器出厂检测报告",
#     "standard_opinion": "必须提供变压器出厂检测报告",
#     "rectification_guidance": "补充变压器出厂检测报告"
#   }]
# }

# ── Step 4. 批量更新规则（异步提交）──
curl -X POST "http://localhost:8000/api/v1/rules/update" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rules": [{
      "rule_id": "TECH-NEW-001",
      "standard_opinion": "更新后的审查意见"
    }]
  }'
# 返回:
# {
#   "task_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
#   "status": "pending",
#   "message": "Rule update task submitted"
# }

# 轮询更新进度
curl -X GET "http://localhost:8000/api/v1/tasks/b2c3d4e5-f6a7-8901-bcde-f12345678901/status"
# 返回:
# {
#   "task_id": "b2c3d4e5-f6a7-8901-bcde-f12345678901",
#   "task_type": "rule_update",
#   "status": "completed",
#   "progress": 1,
#   "total": 1,
#   "progress_percent": 100.0,
#   "result": {"success_count": 1, "failed_count": 0},
#   "error_message": null
# }

# ── Step 5. 批量软删除规则（异步提交）──
curl -X POST "http://localhost:8000/api/v1/rules/delete" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rule_ids": ["TECH-NEW-001"]
  }'
# 返回:
# {
#   "task_id": "c3d4e5f6-a7b8-9012-cdef-123456789012",
#   "status": "pending",
#   "message": "Rule delete task submitted"
# }

# 轮询删除进度
curl -X GET "http://localhost:8000/api/v1/tasks/c3d4e5f6-a7b8-9012-cdef-123456789012/status"
# 返回:
# {
#   "task_id": "c3d4e5f6-a7b8-9012-cdef-123456789012",
#   "task_type": "rule_delete",
#   "status": "completed",
#   "progress": 1,
#   "total": 1,
#   "progress_percent": 100.0,
#   "result": {"success_count": 1, "failed_count": 0},
#   "error_message": null
# }

# ── Step 6. 批量物理删除规则（异步提交）──
curl -X POST "http://localhost:8000/api/v1/rules/hard-delete" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical",
    "rule_ids": ["TECH-NEW-001"]
  }'
# 返回:
# {
#   "task_id": "d4e5f6a7-b8c9-0123-defa-234567890123",
#   "status": "pending",
#   "message": "Rule hard delete task submitted"
# }

# 轮询删除进度
curl -X GET "http://localhost:8000/api/v1/tasks/d4e5f6a7-b8c9-0123-defa-234567890123/status"
# 返回:
# {
#   "task_id": "d4e5f6a7-b8c9-0123-defa-234567890123",
#   "task_type": "rule_hard_delete",
#   "status": "completed",
#   "progress": 1,
#   "total": 1,
#   "progress_percent": 100.0,
#   "result": {"success_count": 1, "failed_count": 0},
#   "error_message": null
# }
```

### 规则同步全流程（异步）

```bash
# ── Step 1. 从外部数据库全量同步（异步提交）──
curl -X POST "http://localhost:8000/api/v1/rules/full-sync" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "technical"
  }'
# 返回:
# {
#   "task_id": "e5f6a7b8-c9d0-1234-efab-345678901234",
#   "status": "pending",
#   "message": "Full sync task submitted"
# }

# ── Step 2. 轮询外部同步进度（重复调用直到 status=completed）──
curl -X GET "http://localhost:8000/api/v1/tasks/e5f6a7b8-c9d0-1234-efab-345678901234/status"
# 返回:
# {
#   "task_id": "e5f6a7b8-c9d0-1234-efab-345678901234",
#   "task_type": "rule_full_sync",
#   "status": "completed",
#   "progress": 5,
#   "total": 5,
#   "progress_percent": 100.0,
#   "result": {
#     "lib_type": "technical",
#     "external_count": 120,
#     "local_count": 120,
#     "qdrant_count": 118,
#     "bm25_count": 115
#   },
#   "error_message": null
# }

# ── Step 3. 同步到向量库和 BM25 索引（异步提交）──
curl -X POST "http://localhost:8000/api/v1/sync/rules" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_types": ["technical", "business"]
  }'
# 返回:
# {
#   "task_id": "f6a7b8c9-d0e1-2345-fabc-456789012345",
#   "status": "pending",
#   "message": "Rule sync task submitted"
# }

# ── Step 4. 轮询向量库同步进度（重复调用直到 status=completed）──
curl -X GET "http://localhost:8000/api/v1/tasks/f6a7b8c9-d0e1-2345-fabc-456789012345/status"
# 返回:
# {
#   "task_id": "f6a7b8c9-d0e1-2345-fabc-456789012345",
#   "task_type": "rule_sync",
#   "status": "completed",
#   "progress": 2,
#   "total": 2,
#   "progress_percent": 100.0,
#   "result": {
#     "overall_status": "success",
#     "success_count": 2,
#     "failed_count": 0,
#     "results": [
#       {"lib_type": "technical", "status": "success", "rule_count": 820},
#       {"lib_type": "business", "status": "success", "rule_count": 1264}
#     ]
#   },
#   "error_message": null
# }
```

### 一致性检查与修复流程

```bash
# ── Step 1. 检查 MySQL 与 Qdrant 一致性 ──
curl -X GET "http://localhost:8000/api/v1/admin/consistency-check?lib_type=technical"
# 返回:
# {
#   "lib_type": "technical",
#   "status": "inconsistent",
#   "mysql_count": 820,
#   "qdrant_count": 815,
#   "mysql_only": ["TECH-099", "TECH-100", "TECH-101"],
#   "qdrant_only": ["OLD-001"],
#   "message": "不一致: MySQL-only 3 条 (需补写 Qdrant), Qdrant-only 1 条 (需删除)"
# }

# ── Step 2. 提交一致性修复（异步）──
curl -X POST "http://localhost:8000/api/v1/admin/consistency-repair?lib_type=technical"
# 返回:
# {
#   "task_id": "a7b8c9d0-e1f2-3456-abcd-567890123456",
#   "status": "pending",
#   "message": "Consistency repair task submitted"
# }

# ── Step 3. 轮询修复进度（重复调用直到 status=completed）──
curl -X GET "http://localhost:8000/api/v1/tasks/a7b8c9d0-e1f2-3456-abcd-567890123456/status"
# 返回:
# {
#   "task_id": "a7b8c9d0-e1f2-3456-abcd-567890123456",
#   "task_type": "consistency_repair",
#   "status": "completed",
#   "progress": 5,
#   "total": 5,
#   "progress_percent": 100.0,
#   "result": {
#     "qdrant_added": 3,
#     "qdrant_deleted": 1,
#     "bm25_synced": true
#   },
#   "error_message": null
# }

# ── Step 4. 再次检查一致性（确认已修复）──
curl -X GET "http://localhost:8000/api/v1/admin/consistency-check?lib_type=technical"
# 返回:
# {
#   "lib_type": "technical",
#   "status": "consistent",
#   "mysql_count": 820,
#   "qdrant_count": 820,
#   "mysql_only": [],
#   "qdrant_only": [],
#   "message": "MySQL 与 Qdrant 一致: 820 条规则"
# }
```

### 诊断全流程

```bash
# ── Step 1. 提交诊断任务 ──
curl -X POST "http://localhost:8000/api/v1/diagnosis/submit" \
  -H "Content-Type: application/json" \
  -d '{
    "file_path": "/data/test.docx",
    "lib_type": "technical",
    "expected_findings": [
      {
        "clause_keyword": "违约金不超过合同总价",
        "expected_rule_id": "TECH-001",
        "description": "预期检出违约金上限条款"
      }
    ]
  }'
# 返回:
# {
#   "task_id": "b8c9d0e1-f2a3-4567-bcde-678901234567",
#   "status": "processing",
#   "message": "诊断任务已提交，正在后台执行"
# }

# ── Step 2. 轮询诊断状态（重复调用直到获取完整报告）──
curl -X GET "http://localhost:8000/api/v1/diagnosis/b8c9d0e1-f2a3-4567-bcde-678901234567/report"
# 处理中返回:
# {
#   "task_id": "b8c9d0e1-f2a3-4567-bcde-678901234567",
#   "status": "processing",
#   "message": "诊断任务正在执行中"
# }
#
# 完成后返回完整诊断报告 JSON:
# {
#   "task_id": "b8c9d0e1-f2a3-4567-bcde-678901234567",
#   "lib_type": "technical",
#   "completed_at": "2026-06-22 10:30:00",
#   "summary": { ... },
#   "findings": [ ... ],
#   "pipeline_stats": { ... }
# }
```

### 运行时参数管理流程

```bash
# ── Step 1. 查看所有可调参数 ──
curl -X GET "http://localhost:8000/api/v1/config/parameters"
# 返回:
# {
#   "parameters": [
#     {
#       "name": "RetrievalConfig.SIMILARITY_GATE_THRESHOLD",
#       "current_value": 0.3,
#       "default_value": 0.3,
#       "type": "float",
#       "is_overridden": false,
#       "group": "RetrievalConfig"
#     },
#     {
#       "name": "RetrievalConfig.MMR_LAMBDA",
#       "current_value": 0.6,
#       "default_value": 0.6,
#       "type": "float",
#       "is_overridden": false,
#       "group": "RetrievalConfig"
#     }
#   ]
# }

# ── Step 2. 批量更新参数 ──
curl -X PUT "http://localhost:8000/api/v1/config/parameters" \
  -H "Content-Type: application/json" \
  -d '{
    "parameters": [
      {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.7},
      {"name": "RetrievalConfig.CROSS_ENCODER_THRESHOLD", "value": 0.65}
    ]
  }'
# 返回:
# {
#   "status": "success",
#   "message": "成功更新 2 个参数",
#   "updated": [
#     {"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.7, "previous_value": 0.6},
#     {"name": "RetrievalConfig.CROSS_ENCODER_THRESHOLD", "value": 0.65, "previous_value": 0.65}
#   ]
# }

# ── Step 3. 确认参数已生效 ──
curl -X GET "http://localhost:8000/api/v1/config/parameters"
# 返回中 MMR_LAMBDA 的 is_overridden=true, current_value=0.7

# ── Step 4. 重置所有参数为默认值 ──
curl -X POST "http://localhost:8000/api/v1/config/parameters/reset"
# 返回:
# {
#   "status": "success",
#   "message": "已清除 2 个参数覆盖，恢复默认值",
#   "cleared_count": 2
# }
```

---

## 接口总览

| # | 方法 | 完整路径 | 异步 | 说明 |
|---|------|---------|------|------|
| 1 | GET | `/health` | — | 健康检查 |
| 2 | POST | `/api/v1/upload` | — | 上传标书文件 |
| 3 | POST | `/api/v1/review/submit` | — | 提交评审任务 |
| 4 | GET | `/api/v1/review/{task_id}/status` | — | 查询评审任务状态 |
| 5 | GET | `/api/v1/review/{task_id}/download` | — | 下载批注文档 |
| 6 | GET | `/api/v1/review/{task_id}/download-json` | — | 下载 JSON 结果 |
| 7 | GET | `/api/v1/rules/query` | — | 查询规则 |
| 8 | POST | `/api/v1/rules/add` | ✅ | 批量添加规则 |
| 9 | POST | `/api/v1/rules/update` | ✅ | 批量更新规则 |
| 10 | POST | `/api/v1/rules/delete` | ✅ | 批量软删除规则 |
| 11 | POST | `/api/v1/rules/hard-delete` | ✅ | 批量物理删除规则 |
| 12 | POST | `/api/v1/sync/rules` | ✅ | 全量同步到 Qdrant + BM25 |
| 13 | POST | `/api/v1/rules/full-sync` | ✅ | 从外部数据库全量同步 |
| 14 | POST | `/api/v1/diagnosis/submit` | — | 提交诊断任务 |
| 15 | GET | `/api/v1/diagnosis/{task_id}/report` | — | 获取诊断报告 |
| 16 | GET | `/api/v1/tasks/{task_id}/status` | — | 查询异步任务状态 |
| 17 | GET | `/api/v1/tasks` | — | 查询异步任务列表 |
| 18 | GET | `/api/v1/config/parameters` | — | 查询运行时参数 |
| 19 | PUT | `/api/v1/config/parameters` | — | 更新运行时参数 |
| 20 | POST | `/api/v1/config/parameters/reset` | — | 重置运行时参数 |
| 21 | GET | `/api/v1/admin/consistency-check` | — | 一致性检查 |
| 22 | POST | `/api/v1/admin/consistency-repair` | ✅ | 一致性修复 |

---

## 附录

### 版本策略

- **当前版本**: `/api/v1`
- **向后兼容**: 新增字段不破坏兼容性（客户端忽略未知字段）
- **破坏性变更**: 删除字段或修改字段语义需升级版本号（如 `/api/v2`）

### Worker 内部接口

Worker 进程在独立端口（默认 8002）运行，提供以下内部接口（不对外暴露）：

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | Worker 健康检查（K8s 探针） |
| GET | `/healthz` | Worker 健康检查（别名） |
| GET | `/` | Worker 健康检查（根路径别名） |
| POST | `/tasks/dispatch` | 分发评审任务到 Worker（内部调用） |

### 联系方式

内部项目，请联系开发团队。

---

**文档版本**: 2.1.0  
**最后更新**: 2026-06-22  
**维护者**: 智能化标书评审系统开发团队
