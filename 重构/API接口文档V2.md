# 智能化标书评审系统 V2.0 - API接口文档

生成日期: 2026-05-28

服务地址: http://localhost:8000
API前缀: /api/v1

---

## 一、系统接口

### 1.1 健康检查

**接口地址:** `GET /health`

**功能说明:** 检查服务健康状态

**请求参数:** 无

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | string | 健康状态（ok） |
| service | string | 服务名称 |

**响应示例:**
```json
{
  "status": "ok",
  "service": "bidding-review-api"
}
```

**cURL示例:**
```bash
curl "http://localhost:8000/health"
```

---

## 二、标书评审业务接口

### 2.1 上传标书文件

**接口地址:** `POST /api/v1/upload`

**功能说明:** 上传标书原文文件（.docx/.doc格式），保存到本地存储并上传至OSS，记录到MySQL

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| file | file | 是 | 上传的Word文档文件（multipart/form-data） |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| document_id | string | 文档唯一标识ID（UUID） |
| message | string | 提示信息 |

**响应示例:**
```json
{
  "document_id": "611b0cd1-afc9-4632-8a1a-f70ca53cb358",
  "message": "文件上传成功"
}
```

**错误响应 (400):**
```json
{
  "detail": "不支持的文件类型: .txt，仅支持 .docx / .doc"
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/v1/upload" \
  -F "file=@测试2.docx"
```

---

### 2.2 创建评审任务

**接口地址:** `POST /api/v1/review/submit`

**功能说明:** 对指定文档发起评审任务。任务记录写入数据库后，由**独立 Worker 进程**异步处理（轮询 pending 状态任务）。

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| document_id | string | 是 | 文档唯一标识ID（由上传接口返回） |
| lib_type | string | 是 | 规则库类型标识（见路由表） |

**lib_type 取值说明:**

| 值 | 说明 | 应用场景 | 自动路由 |
|----|------|----------|----------|
| **zhaobiaoqian** | **招标前**（推荐） | **招标前** | tenant=default, 表=standard_rule |
| **zhaobiaohou** | **招标后**（推荐） | **招标后** | tenant=v2, 表=standard_rule_v2 |
| technical | V1 技术评审 | 招标前 | tenant=default, 表=standard_rule |
| v2_technical | V2 技术评审 | 招标前 | tenant=default, 表=standard_rule |
| business | V2 商务评审 | 招标后 | tenant=v2, 表=standard_rule_v2 |
| v2_business | V2 商务评审 | 招标后 | tenant=v2, 表=standard_rule_v2 |
| contract | V2 合同评审 | 招标后 | tenant=v2, 表=standard_rule_v2 |

**请求示例:**
```json
{
  "document_id": "611b0cd1-afc9-4632-8a1a-f70ca53cb358",
  "lib_type": "zhaobiaohou"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| task_id | string | 任务唯一标识ID（UUID） |
| status | string | 任务初始状态（pending） |
| message | string | 提示信息 |

**响应示例:**
```json
{
  "task_id": "51c6884b-8a0a-4de0-a26b-06b687914948",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

**错误响应 (400):**
```json
{
  "detail": "未知的 lib_type: 'unknown'。合法值: ['technical', 'v2_technical', 'zhaobiaoqian', 'business', 'v2_business', 'contract', 'zhaobiaohou']"
}
```

**cURL示例 (招标前 — V1 技术评审):**
```bash
curl -X POST "http://localhost:8000/api/v1/review/submit" \
  -H "Content-Type: application/json" \
  -d '{"document_id": "doc-uuid-xxx", "lib_type": "zhaobiaoqian"}'
```

**cURL示例 (招标后 — V2 商务评审):**
```bash
curl -X POST "http://localhost:8000/api/v1/review/submit" \
  -H "Content-Type: application/json" \
  -d '{"document_id": "doc-uuid-xxx", "lib_type": "zhaobiaohou"}'
```

---

### 2.3 查询评审进度

**接口地址:** `GET /api/v1/review/{task_id}/status`

**功能说明:** 查询评审任务处理进度，用于前端轮询

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| task_id | string | 任务ID |
| document_id | string | 文档ID |
| lib_type | string | 规则库类型 |
| status | string | 任务状态 |
| stats | object/null | Pipeline统计数据（仅completed时有值） |
| error_message | string/null | 错误信息（仅failed时有值） |

**任务状态说明:**

| 状态 | 说明 |
|------|------|
| pending | 等待Worker抢占 |
| processing | Worker已抢占，正在初始化 |
| retrieving | 正在检索+判决（8线程并发） |
| generating | 正在生成批注文档 |
| completed | 已完成 |
| failed | 处理失败 |

**stats 字段说明:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| total_clauses | int | 解析的条款总数 |
| gated_skip | int | 门控跳过的条款数 |
| recall_hit | int | 召回命中的条款数 |
| recall_rules | int | 召回的规则总条次 |
| rerank_pass | int | 精排通过的条款数 |
| rerank_rules | int | 精排后的规则总条次 |
| llm_judged | int | LLM判决次数 |
| llm_deviate | int | 偏离判定次数 |
| dedup_removed | int | 去重移除数 |

**响应示例 (进行中):**
```json
{
  "task_id": "51c6884b-8a0a-4de0-a26b-06b687914948",
  "document_id": "611b0cd1-afc9-4632-8a1a-f70ca53cb358",
  "lib_type": "business",
  "status": "retrieving",
  "stats": null,
  "error_message": null
}
```

**响应示例 (已完成):**
```json
{
  "task_id": "51c6884b-8a0a-4de0-a26b-06b687914948",
  "document_id": "611b0cd1-afc9-4632-8a1a-f70ca53cb358",
  "lib_type": "business",
  "status": "completed",
  "stats": {
    "total_clauses": 5087,
    "gated_skip": 3086,
    "recall_hit": 2001,
    "recall_rules": 3343,
    "rerank_pass": 2001,
    "rerank_rules": 3343,
    "llm_judged": 2001,
    "llm_deviate": 269,
    "dedup_removed": 1342
  },
  "error_message": null
}
```

**错误响应 (404):**
```json
{
  "detail": "任务不存在"
}
```

**cURL示例:**
```bash
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/status"
```

---

### 2.4 下载批注文档

**接口地址:** `GET /api/v1/review/{task_id}/download`

**功能说明:** 下载批注后的Word文档OSS签名URL（任务完成后可用，有效期1小时）

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| download_url | string | OSS签名下载URL（有效期1小时） |

**响应示例:**
```json
{
  "download_url": "https://windyirs.oss-cn-hangzhou.aliyuncs.com/review_results/51c6884b-8a0a-4de0-a26b-06b687914948_annotated.docx?OSSAccessKeyId=...&Expires=...&Signature=..."
}
```

**错误响应 (400):**
```json
{
  "detail": "任务尚未完成 (当前状态: processing)"
}
```

**错误响应 (404):**
```json
{
  "detail": "任务不存在"
}
```

**cURL示例:**
```bash
# 获取下载URL
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download"

# 直接下载文件（组合使用）
DOWNLOAD_URL=$(curl -s "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download" | jq -r '.download_url')
curl -o 批注结果.docx "$DOWNLOAD_URL"
```

---

### 2.5 下载JSON评审结果

**接口地址:** `GET /api/v1/review/{task_id}/download-json`

**功能说明:** 下载JSON格式的评审结果（任务完成后可用，有效期1小时）。JSON包含每条被匹配的标书原文和对应的规则ID。

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| download_url | string | OSS签名下载URL（有效期1小时） |

**响应示例:**
```json
{
  "download_url": "https://windyirs.oss-cn-hangzhou.aliyuncs.com/review_results/51c6884b-8a0a-4de0-a26b-06b687914948_result.json?OSSAccessKeyId=...&Expires=...&Signature=..."
}
```

**JSON文件结构:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| task_id | string | 任务ID |
| lib_type | string | 规则库类型（如 zhaobiaoqian / zhaobiaohou） |
| generated_at | string | 生成时间（YYYY-MM-DD HH:MM:SS） |
| total_risks | int | 风险总数 |
| stats | object | Pipeline统计数据 |
| risks | array | 风险详情列表 |
| ┌─ clause_text | string | 被匹配的标书原文 |
| ├─ matched_rule_id | string | 匹配的规则ID |
| ├─ matched_opinion | string | 匹配到的标准意见 |
| └─ thought | string | LLM推理过程 |

**JSON文件示例:**
```json
{
  "task_id": "51c6884b-8a0a-4de0-a26b-06b687914948",
  "lib_type": "zhaobiaohou",
  "generated_at": "2026-05-28 09:15:30",
  "total_risks": 269,
  "stats": {
    "total_clauses": 5087,
    "llm_deviate": 269
  },
  "risks": [
    {
      "clause_text": "3.1.4 机组应有商业运行业绩...",
      "matched_rule_id": "BIZ-0559",
      "matched_opinion": "注意：此条款为废标项",
      "thought": "该条款要求提供商业运行业绩，属于废标项..."
    }
  ]
}
```

**错误响应 (400):**
```json
{
  "detail": "任务尚未完成 (当前状态: processing)"
}
```

**错误响应 (404):**
```json
{
  "detail": "JSON 结果文件不存在"
}
```

**cURL示例:**
```bash
# 获取JSON下载URL
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download-json"

# 直接下载JSON文件
DOWNLOAD_URL=$(curl -s "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download-json" | jq -r '.download_url')
curl -o 评审结果.json "$DOWNLOAD_URL"
```

---

## 三、标准库管理接口

### 3.1 全量同步规则

**接口地址:** `POST /api/v1/sync/rules`

**功能说明:** 从MySQL全量同步规则到Qdrant向量库和BM25索引（三写一致性）

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| lib_type | string | 是 | 规则库类型标识（technical/business） |

**请求示例:**
```json
{
  "lib_type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | string | 状态（success/empty） |
| message | string | 提示信息 |
| rule_count | int | MySQL规则总数 |
| qdrant_count | int | Qdrant同步条数 |
| bm25_count | int | BM25同步条数 |

**响应示例:**
```json
{
  "status": "success",
  "message": "同步完成: standard_rule",
  "rule_count": 819,
  "qdrant_count": 819,
  "bm25_count": 819
}
```

**cURL示例 (招标前):**
```bash
curl -X POST "http://localhost:8000/api/v1/sync/rules" \
  -H "Content-Type: application/json" \
  -d '{"lib_type": "zhaobiaoqian"}'
```

**cURL示例 (招标后):**
```bash
curl -X POST "http://localhost:8000/api/v1/sync/rules" \
  -H "Content-Type: application/json" \
  -d '{"lib_type": "zhaobiaohou"}'
```

---

### 3.2 批量新增规则

**接口地址:** `POST /api/v1/rules/add`

**功能说明:** 向规则库批量新增规则（MySQL + Qdrant + BM25 三写一致性）。支持一次传入多条规则，BM25 索引在所有规则写入完成后统一重建一次。

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| lib_type | string | 是 | 规则库类型（zhaobiaoqian / zhaobiaohou 等） |
| rules | array | 是 | 规则列表（至少1条） |

**rules 数组元素字段:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| rule_id | string | 是 | 业务规则ID（唯一标识） |
| rule_content | string | 否 | 规则内容/历史错误示例 |
| standard_opinion | string | 否 | V1:标准审查意见 / V2:错误原因分析 |
| rectification_guidance | string | 否 | 整改指导（V1，实际恒为空） |
| expected_clause | string | 否 | 期望条款（V2独有） |
| category | string | 否 | 规则分类 |

**自动提取说明:**
- `keywords`（关键词）和 `synonyms`（同义词）由系统自动调用 LLM（qwen-flash）从 rule_content、standard_opinion、expected_clause 中提取
- 无需手动传入，系统会在写入 MySQL 前自动生成
- 提取失败时降级为空字符串，不阻断主流程

**请求示例:**
```json
{
  "lib_type": "zhaobiaohou",
  "rules": [
    {
      "rule_id": "BIZ-1265",
      "rule_content": "业主有权单方面解除合同且不承担违约责任",
      "standard_opinion": "该条款严重不对等，业主单方面免责",
      "expected_clause": "双方应平等承担违约责任",
      "category": "商务条款"
    },
    {
      "rule_id": "BIZ-1266",
      "rule_content": "质保期为验收合格后60个月",
      "standard_opinion": "质保期过长，标准质保期为24个月",
      "expected_clause": "质保期为验收合格后24个月",
      "category": "质保条款"
    }
  ]
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | string | 整体状态（success / partial / failed） |
| message | string | 提示信息 |
| success_count | int | 成功条数 |
| failed_count | int | 失败/跳过条数 |
| results | array | 每条规则的详细结果 |
| bm25_synced | bool | BM25是否同步成功 |

**results 数组元素字段:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| rule_id | string | 规则ID |
| status | string | 单条状态（success / failed / skipped） |
| message | string | 提示信息 |
| mysql_id | int/null | MySQL自增ID（新增时返回） |

**响应示例 (全部成功):**
```json
{
  "status": "success",
  "message": "批量新增完成: 成功 2, 失败/跳过 0",
  "success_count": 2,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "BIZ-1265",
      "status": "success",
      "message": "规则已新增",
      "mysql_id": 1265
    },
    {
      "rule_id": "BIZ-1266",
      "status": "success",
      "message": "规则已新增",
      "mysql_id": 1266
    }
  ],
  "bm25_synced": true
}
```

**响应示例 (部分失败 — 已有重复):**
```json
{
  "status": "partial",
  "message": "批量新增完成: 成功 1, 失败/跳过 1",
  "success_count": 1,
  "failed_count": 1,
  "results": [
    {
      "rule_id": "BIZ-1265",
      "status": "success",
      "message": "规则已新增",
      "mysql_id": 1265
    },
    {
      "rule_id": "BIZ-1266",
      "status": "skipped",
      "message": "规则已存在: BIZ-1266"
    }
  ],
  "bm25_synced": true
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/v1/rules/add" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "zhaobiaohou",
    "rules": [
      {
        "rule_id": "BIZ-1265",
        "rule_content": "业主有权单方面解除合同且不承担违约责任",
        "standard_opinion": "该条款严重不对等，业主单方面免责",
        "expected_clause": "双方应平等承担违约责任"
      }
    ]
  }'
```

---

### 3.3 批量更新规则

**接口地址:** `POST /api/v1/rules/update`

**功能说明:** 批量更新规则库中已有规则（MySQL + Qdrant覆写 + BM25重建）。仅传入需要更新的字段，值为null的字段不会被更新。

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| lib_type | string | 是 | 规则库类型（zhaobiaoqian / zhaobiaohou 等） |
| rules | array | 是 | 规则列表（至少1条） |

**rules 数组元素字段:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| rule_id | string | 是 | 要更新的规则ID |
| rule_content | string | 否 | 规则内容（传null则不更新） |
| standard_opinion | string | 否 | 标准审查意见 |
| rectification_guidance | string | 否 | 整改指导（V1） |
| expected_clause | string | 否 | 期望条款（V2） |
| category | string | 否 | 规则分类 |

**注意:**
- 仅传入需要更新的字段，值为null的字段不会被更新
- 如果更新了 `rule_content`、`standard_opinion` 或 `expected_clause`，系统会自动重新调用 LLM 提取 `keywords` 和 `synonyms`
- 不存在的 rule_id 会被标记为 `skipped`，不影响其他规则的处理

**请求示例:**
```json
{
  "lib_type": "zhaobiaohou",
  "rules": [
    {
      "rule_id": "BIZ-1265",
      "standard_opinion": "更新后的审查意见"
    },
    {
      "rule_id": "BIZ-1266",
      "expected_clause": "质保期为验收合格后36个月（含延保选项）"
    }
  ]
}
```

**响应参数:** 同 3.2 批量新增

**响应示例:**
```json
{
  "status": "success",
  "message": "批量更新完成: 成功 2, 失败/跳过 0",
  "success_count": 2,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "BIZ-1265",
      "status": "success",
      "message": "规则已更新"
    },
    {
      "rule_id": "BIZ-1266",
      "status": "success",
      "message": "规则已更新"
    }
  ],
  "bm25_synced": true
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/v1/rules/update" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "zhaobiaohou",
    "rules": [
      {
        "rule_id": "BIZ-1265",
        "standard_opinion": "更新后的审查意见"
      }
    ]
  }'
```

---

### 3.4 批量删除规则

**接口地址:** `POST /api/v1/rules/delete`

**功能说明:** 批量删除规则（MySQL软删除 + Qdrant删除 + BM25重建）。不存在的 rule_id 会被标记为 `skipped`。

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| lib_type | string | 是 | 规则库类型（zhaobiaoqian / zhaobiaohou 等） |
| rule_ids | array | 是 | 要删除的规则ID列表（至少1个） |

**请求示例:**
```json
{
  "lib_type": "zhaobiaohou",
  "rule_ids": ["BIZ-1265", "BIZ-1266"]
}
```

**响应参数:** 同 3.2 批量新增

**响应示例 (部分成功 — 有不存在的规则):**
```json
{
  "status": "partial",
  "message": "批量删除完成: 成功 2, 失败/跳过 1",
  "success_count": 2,
  "failed_count": 1,
  "results": [
    {
      "rule_id": "BIZ-1265",
      "status": "success",
      "message": "规则已删除"
    },
    {
      "rule_id": "BIZ-1266",
      "status": "success",
      "message": "规则已删除"
    },
    {
      "rule_id": "BIZ-9999",
      "status": "skipped",
      "message": "规则不存在: BIZ-9999"
    }
  ],
  "bm25_synced": true
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/v1/rules/delete" \
  -H "Content-Type: application/json" \
  -d '{
    "lib_type": "zhaobiaohou",
    "rule_ids": ["BIZ-1265", "BIZ-1266"]
  }'
```

---

## 四、全流程测试示例

### cURL完整流程 (招标后 V2 商务评审)

```bash
# Step 1: 上传文档
curl -X POST "http://localhost:8000/api/v1/upload" \
  -F "file=@测试2.docx"
# 返回: {"document_id": "611b0cd1-...", "message": "文件上传成功"}

# Step 2: 创建评审任务（使用 zhaobiaohou = 招标后）
curl -X POST "http://localhost:8000/api/v1/review/submit" \
  -H "Content-Type: application/json" \
  -d '{"document_id": "611b0cd1-afc9-4632-8a1a-f70ca53cb358", "lib_type": "zhaobiaohou"}'
# 返回: {"task_id": "51c6884b-...", "status": "pending", ...}

# Step 3: 轮询查询进度（每隔10秒执行一次，直到status为completed）
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/status"

# Step 4: 获取批注文档下载URL
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download"
# 返回: {"download_url": "https://windyirs.oss-cn-hangzhou.aliyuncs.com/..."}

# Step 5: 下载批注文档（使用返回的URL）
curl -o 测试2_批注.docx "https://windyirs.oss-cn-hangzhou.aliyuncs.com/..."

# Step 6: 获取JSON结果下载URL
curl "http://localhost:8000/api/v1/review/51c6884b-8a0a-4de0-a26b-06b687914948/download-json"
# 返回: {"download_url": "https://windyirs.oss-cn-hangzhou.aliyuncs.com/..."}

# Step 7: 下载JSON结果（包含被匹配的标书原文和规则ID）
curl -o 评审结果.json "https://windyirs.oss-cn-hangzhou.aliyuncs.com/..."
```

---

## 五、错误码说明

| HTTP状态码 | 说明 | 示例场景 |
|------------|------|----------|
| 200 | 成功 | 所有正常响应 |
| 400 | 请求参数错误 | lib_type非法、任务未完成、字段缺失 |
| 404 | 资源不存在 | task_id/rule_id未找到 |
| 409 | 资源冲突 | rule_id重复 |
| 422 | 请求体验证失败 | Pydantic校验失败 |
| 500 | 服务器内部错误 | DB/Qdrant/LLM/OSS异常 |

**错误响应格式:**
```json
{
  "detail": "错误描述信息"
}
```

---

## 六、附录：数据模型

### standard_rule 表结构 (V1 技术评审)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| id | BIGINT AUTO_INCREMENT | 主键（同时作为Qdrant point ID） |
| rule_id | VARCHAR(100) UNIQUE | 业务规则ID |
| rule_content | TEXT | 历史错误示例/规则内容 |
| standard_opinion | TEXT | 标准审查意见 |
| rectification_guidance | TEXT | 整改指导意见（实际恒为空） |
| keywords | VARCHAR(500) | 关键词，逗号分隔 |
| synonyms | VARCHAR(500) | 同义词，逗号分隔 |
| category | VARCHAR(100) | 规则分类（实际恒为空） |
| is_active | TINYINT | 是否启用: 1=启用, 0=禁用 |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

### standard_rule_v2 表结构 (V2 商务/合同评审)

| 字段名 | 类型 | 说明 |
|--------|------|------|
| id | BIGINT AUTO_INCREMENT | 主键（同时作为Qdrant point ID） |
| rule_id | VARCHAR(100) UNIQUE | 业务规则ID |
| rule_content | TEXT | 历史错误（业主苛刻条款示例） |
| standard_opinion | TEXT | 错误原因分析（解释该条款为何构成风险） |
| expected_clause | TEXT | 期望条款/修改建议 |
| keywords | VARCHAR(500) | 关键词，逗号分隔 |
| synonyms | VARCHAR(500) | 同义词，逗号分隔 |
| category | VARCHAR(100) | 系统分类 |
| is_active | TINYINT | 是否启用: 1=启用, 0=禁用 |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

### document 表结构

| 字段名 | 类型 | 说明 |
|--------|------|------|
| id | BIGINT AUTO_INCREMENT | 主键 |
| document_id | VARCHAR(255) UNIQUE | 业务文档ID（UUID） |
| file_name | VARCHAR(500) | 原始文件名 |
| oss_key | VARCHAR(1000) | OSS文件路径 |
| file_type | VARCHAR(50) | 文件类型（docx/doc） |
| created_at | DATETIME | 创建时间 |

### review_task 表结构

| 字段名 | 类型 | 说明 |
|--------|------|------|
| id | BIGINT AUTO_INCREMENT | 主键 |
| task_id | VARCHAR(36) UNIQUE | UUID任务ID |
| document_id | VARCHAR(255) | 关联文档ID |
| lib_type | VARCHAR(50) | 规则库类型 |
| status | VARCHAR(20) | 任务状态（pending/processing/retrieving/generating/completed/failed） |
| result_oss_key | VARCHAR(1000) | 结果文件OSS路径 |
| result_json_key | VARCHAR(1000) | JSON结果OSS路径 |
| stats_json | JSON | Pipeline统计数据 |
| error_message | TEXT | 错误信息 |
| created_at | DATETIME | 创建时间 |
| updated_at | DATETIME | 更新时间 |

---

## 七、多租户路由说明

系统支持**多租户隔离**，通过 `lib_type` 参数自动路由到对应的数据库表、向量库集合和判决策略：

| lib_type | tenant_id | MySQL表 | Qdrant集合 | BM25索引 | 判决策略 | 停用词表 |
|----------|-----------|---------|------------|----------|----------|----------|
| **zhaobiaoqian** | default | standard_rule | rules_tech | tech | TechPromptStrategy | hit_stopwords.txt |
| **zhaobiaohou** | v2 | standard_rule_v2 | rules_biz | biz | BizPromptStrategy | hit_stopwords_v2.txt |
| technical | default | standard_rule | rules_tech | tech | TechPromptStrategy | hit_stopwords.txt |
| v2_technical | default | standard_rule | rules_tech | tech | TechPromptStrategy | hit_stopwords.txt |
| business | v2 | standard_rule_v2 | rules_biz | biz | BizPromptStrategy | hit_stopwords_v2.txt |
| v2_business | v2 | standard_rule_v2 | rules_biz | biz | BizPromptStrategy | hit_stopwords_v2.txt |
| contract | v2 | standard_rule_v2 | rules_biz | biz | BizPromptStrategy | hit_stopwords_v2.txt |

**路由流程:**
```
lib_type → TYPE_TO_TENANT_MAP → tenant_id
                                    ↓
                    TENANT_RESOURCE_MAP → db_table, qdrant_collection, bm25_index_key, stopwords_path
                                    ↓
                    TENANT_TO_STRATEGY_MAP → strategy_type (TECH/BIZ)
```

---

## 八、部署架构

### 独立 Worker 进程

评审任务由独立 Worker 进程通过轮询数据库处理（不使用 FastAPI BackgroundTasks）：

```bash
# 启动 API 服务
uvicorn main:app --host 0.0.0.0 --port 8000

# 启动 Worker（单实例）
python worker.py

# 后台启动 Worker
python worker.py > /tmp/worker.log 2>&1 &
```

**Worker 特性:**
- 轮询 `review_task` 表获取 `pending` 状态任务
- 使用 `FOR UPDATE` 悲观锁抢占（MySQL 5.7兼容）
- 8线程并发处理条款（检索+判决）
- 支持优雅停止（SIGINT/SIGTERM 信号）
- 状态机: `pending → processing → retrieving → generating → completed/failed`

### 独立 Qdrant Server

生产环境使用 Docker 部署独立 Qdrant Server：

```bash
# 启动 Qdrant Server
docker run -d -p 6333:6333 qdrant/qdrant

# 环境变量配置 (.env)
QDRANT_HOST=localhost
QDRANT_PORT=6333
QDRANT_EMBEDDING_MODEL=BAAI/bge-large-zh-v1.5
QDRANT_EMBEDDING_DIM=1024
```

### 三写一致性

规则增删改操作保证 MySQL + Qdrant + BM25 同步：

**顺序:**
1. 先写 MySQL（主）
2. 再写 Qdrant（从，失败不阻断）
3. 最后重建 BM25（从，失败不阻断）

**降级:** 响应中标识 `qdrant_synced` / `bm25_synced` 实际状态

---

## 九、版本历史

| 版本 | 日期 | 说明 |
|------|------|------|
| 2.1.0 | 2026-05-28 | 新增 zhaobiaoqian/zhaobiaohou 库类型；JSON结果增加lib_type字段；规则增删改改为批量数组接口 |
| 2.0.0 | 2026-05-28 | 全新架构：DDD四层、8线程并发、MySQL 5.7兼容、三写一致性 |
| 1.0.0 | 2026-05-19 | 基础四层管线架构 |

---

**文档结束**
