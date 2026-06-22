# API 契约

## 响应包结构

本项目 API 响应分为两类：**成功响应** 和 **错误响应**。

### 成功响应

直接返回业务数据，不包裹额外层级。

```json
{
  "task_id": "abc-123",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

### 错误响应

FastAPI 自动生成的错误格式：

```json
{
  "detail": "错误描述信息"
}
```

## 错误格式

### HTTP 状态码

| 状态码 | 场景 | 示例 |
|--------|------|------|
| `400` | 参数错误 | lib_type 非法、字段缺失 |
| `404` | 资源不存在 | task_id / rule_id 未找到 |
| `422` | 请求体验证失败 | Pydantic 校验失败（含已废弃字段） |
| `500` | 服务器内部错误 | DB/Qdrant/LLM 异常 |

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

## 评审接口

### 1. 上传文件

**POST** `/api/v1/upload`

**请求**: `multipart/form-data`
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | `file` | ✅ | Word 文档（.docx / .doc） |

**响应 (200)**:
```json
{
  "document_id": "550e8400-e29b-41d4-a716-446655440000",
  "message": "文件上传成功"
}
```

**错误响应 (400)**:
```json
{
  "detail": "不支持的文件类型: .txt，仅支持 .docx / .doc"
}
```

---

### 2. 提交评审任务

**POST** `/api/v1/review/submit`

**请求体**:
```json
{
  "document_id": "doc-001",
  "lib_type": "technical"
}
```

**字段说明**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `document_id` | `string` | ✅ | 文档 ID（由上传接口返回） |
| `lib_type` | `string` | ✅ | 规则库类型：`technical` / `business` / `contract` / `v2_technical` / `v2_business` / `zhaobiaoqian` / `zhaobiaohou` |

**响应 (200)**:
```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

---

### 3. 查询任务状态

**GET** `/api/v1/review/{task_id}/status`

**响应 (200)**:
```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "document_id": "doc-001",
  "lib_type": "technical",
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
| `status` | `string` | 状态：`pending` / `processing` / `retrieving` / `generating` / `completed` / `failed` |
| `stats` | `object \| null` | Pipeline 统计数据（仅 completed 时有值） |
| `error_message` | `string \| null` | 错误信息（仅 failed 时有值） |

---

### 4. 下载批注结果

**GET** `/api/v1/review/{task_id}/download`

**响应 (200)**:
```json
{
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/abc-123_annotated.docx?Expires=..."
}
```

**错误响应 (400)**:
```json
{
  "detail": "任务尚未完成 (当前状态: processing)"
}
```

---

### 5. 下载 JSON 结果

**GET** `/api/v1/review/{task_id}/download-json`

**响应 (200)**:
```json
{
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/abc-123_result.json?Expires=..."
}
```

---

## 规则管理接口

### 6. 查询规则

**GET** `/api/v1/rules/query`

**Query 参数**:
| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rule_id` | `string` | ❌ | 规则 ID（不提供则返回全部） |

**响应 (200)**:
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
      "rectification_guidance": ""
    }
  ]
}
```

**错误响应 (400)**:
```json
{
  "detail": "未知的 lib_type: 'unknown'。合法值: [...]"
}
```

**错误响应 (404)**:
```json
{
  "detail": "规则不存在: NOTEXIST"
}
```

---

### 7. 批量添加规则

**POST** `/api/v1/rules/add`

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

> **注意**：`keywords` 和 `synonyms` 由 LLM 自动生成，无需传入。`expected_clause` 字段已废弃，传入将返回 422。

**响应 (200)**:
```json
{
  "status": "success",
  "message": "批量新增完成: 成功 1, 失败/跳过 0",
  "success_count": 1,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "TECH-001",
      "status": "success",
      "message": "规则已新增",
      "mysql_id": 42
    }
  ],
  "bm25_synced": true
}
```

---

### 8. 批量更新规则

**POST** `/api/v1/rules/update`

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

**响应 (200)**:
```json
{
  "status": "success",
  "message": "批量更新完成: 成功 1, 失败/跳过 0",
  "success_count": 1,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "TECH-001",
      "status": "success",
      "message": "规则已更新",
      "mysql_id": null
    }
  ],
  "bm25_synced": true
}
```

---

### 9. 批量删除规则（软删除）

**POST** `/api/v1/rules/delete`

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

**响应 (200)**:
```json
{
  "status": "success",
  "message": "批量删除完成: 成功 2, 失败/跳过 0",
  "success_count": 2,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "TECH-001",
      "status": "success",
      "message": "规则已删除",
      "mysql_id": null
    }
  ],
  "bm25_synced": true
}
```

> **说明**：软删除设置 `is_active=0`，数据保留在数据库中，可通过硬删除彻底移除。

---

### 10. 批量物理删除规则

**POST** `/api/v1/rules/hard-delete`

**请求体**:
```json
{
  "lib_type": "technical",
  "rule_ids": ["TECH-001", "TECH-002"]
}
```

**响应 (200)**:
```json
{
  "status": "success",
  "message": "批量物理删除完成: 成功 2, 失败/跳过 0",
  "success_count": 2,
  "failed_count": 0,
  "results": [
    {
      "rule_id": "TECH-001",
      "status": "success",
      "message": "规则已物理删除",
      "mysql_id": null
    }
  ],
  "bm25_synced": true
}
```

> **说明**：物理删除执行 `DELETE FROM`，数据彻底移除，不可恢复。

---

### 11. 触发规则同步（MySQL → Qdrant + BM25）

**POST** `/api/v1/sync/rules`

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

**响应 (200)**:
```json
{
  "overall_status": "success",
  "success_count": 2,
  "failed_count": 0,
  "results": [
    {
      "lib_type": "technical",
      "status": "success",
      "message": "同步完成: standard_rule",
      "rule_count": 820,
      "qdrant_count": 818,
      "bm25_count": 815
    }
  ]
}
```

---

### 12. 从外部数据库同步规则

**POST** `/api/v1/rules/full-sync`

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

**响应 (200)**:
```json
{
  "lib_type": "technical",
  "status": "success",
  "message": "外部同步完成: ext_rule_table → standard_rule",
  "external_count": 120,
  "local_count": 120,
  "qdrant_count": 118,
  "bm25_count": 115
}
```

**错误响应 (400)**:
```json
{
  "detail": "lib_type=technical 对应的外部表名未配置，请在 .env 中设置 EXT_TABLE_<TYPE>"
}
```

---

## 运行时参数管理

### 13. 查询参数

**GET** `/api/v1/config/parameters`

**响应 (200)**:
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
    }
  ]
}
```

---

### 14. 更新参数

**PUT** `/api/v1/config/parameters`

**请求体**:
```json
{
  "parameters": [
    {
      "name": "RetrievalConfig.MMR_LAMBDA",
      "value": 0.7
    }
  ]
}
```

**响应 (200)**:
```json
{
  "status": "success",
  "message": "成功更新 1 个参数",
  "updated": [
    {
      "name": "RetrievalConfig.MMR_LAMBDA",
      "value": 0.7,
      "previous_value": 0.6
    }
  ]
}
```

---

### 15. 重置参数

**POST** `/api/v1/config/parameters/reset`

**响应 (200)**:
```json
{
  "status": "success",
  "message": "已清除 2 个参数覆盖，恢复默认值",
  "cleared_count": 2
}
```

---

## 命名规范

### 字段命名

- **snake_case**：所有字段使用下划线分隔（如 `task_id`、`rule_content`）
- **不使用 camelCase**

### 枚举值

- **小写 + 下划线**：`lib_type` 取值 `technical` / `business` / `contract` / `v2_technical` / `v2_business` / `zhaobiaoqian` / `zhaobiaohou`
- **状态值**：`pending` / `processing` / `retrieving` / `generating` / `completed` / `failed`

### 统一字段说明

V1 和 V2 规则表结构已统一，字段语义：

| 统一字段名 | V1 含义 | V2 含义 |
|---|---|---|
| `rule_content` | 历史错误示例 | 业主苛刻条款示例 |
| `standard_opinion` | 标准审查意见 | 错误原因分析 |
| `rectification_guidance` | 整改指导意见 | 期望条款/修改建议 |

> `expected_clause` 字段已废弃。V2 调用方应将原 `expected_clause` 值传给 `rectification_guidance`。

## 版本策略

### 当前版本

- API 前缀：`/api/v1`
- 所有接口均在 v1 命名空间下

### 向后兼容

- 新增字段不破坏兼容性（客户端忽略未知字段）
- 删除字段需升级版本号（如 `/api/v2`）
- 修改字段语义需升级版本号

## 分页结构

本项目当前无分页接口。规则同步为全量操作，任务查询为单条查询。

如需未来扩展分页，建议格式：

```json
{
  "page": 1,
  "page_size": 20,
  "total": 150,
  "items": [...]
}
```
