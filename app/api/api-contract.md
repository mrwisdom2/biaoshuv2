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
| `400` | 参数错误 | lib_type 非法、字段缺失、规则不存在 |
| `404` | 资源不存在 | task_id / rule_id 未找到 |
| `409` | 冲突 | rule_id 重复 |
| `422` | 请求体验证失败 | Pydantic 校验失败 |
| `500` | 服务器内部错误 | DB/Qdrant/LLM 异常 |

### 错误响应示例

**参数错误 (400)**:
```json
{
  "detail": "未知的 lib_type: 'unknown'。合法值: ['technical', 'business', 'contract', 'v2_technical', 'v2_business']"
}
```

**资源不存在 (404)**:
```json
{
  "detail": "任务不存在"
}
```

**冲突 (409)**:
```json
{
  "detail": "规则已存在: TECH-001"
}
```

**验证失败 (422)**:
```json
{
  "detail": [
    {
      "loc": ["body", "rule_id"],
      "msg": "field required",
      "type": "value_error.missing"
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

## 接口列表

### 1. 提交评审任务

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
| `lib_type` | `string` | ✅ | 规则库类型：`technical` / `business` / `contract` / `v2_technical` / `v2_business` |

**响应 (200)**:
```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "message": "任务已提交，等待 Worker 处理"
}
```

---

### 2. 查询任务状态

**GET** `/api/v1/review/{task_id}/status`

**响应 (200)**:
```json
{
  "task_id": "550e8400-e29b-41d4-a716-446655440000",
  "document_id": "doc-001",
  "lib_type": "technical",
  "status": "completed",
  "stats": {
    "total_clauses": 150,
    "llm_judged": 45,
    "llm_deviate": 12,
    "retrieval_time_ms": 2340,
    "judgment_time_ms": 8920,
    "total_time_ms": 15600
  },
  "error_message": null,
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/...?Expires=...",
  "created_at": "2026-05-27 14:32:15",
  "updated_at": "2026-05-27 14:33:01"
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
| `download_url` | `string \| null` | 结果文件 OSS 签名 URL（仅 completed 时有值，有效期 1 小时） |
| `created_at` | `string` | 创建时间 |
| `updated_at` | `string` | 更新时间 |

---

### 3. 下载批注结果

**GET** `/api/v1/review/{task_id}/download`

**响应 (200)**:
```json
{
  "download_url": "https://oss-cn-hangzhou.aliyuncs.com/results/abc-123.docx?Expires=1716820381&OSSAccessKeyId=..."
}
```

**错误响应 (400)**:
```json
{
  "detail": "任务尚未完成 (当前状态: processing)"
}
```

---

### 4. 上传文件

**POST** `/api/v1/upload`

**请求**: `multipart/form-data`
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `file` | `file` | ✅ | Word 文档（.docx / .doc） |

**响应 (200)**:
```json
{
  "document_id": "550e8400-e29b-41d4-a716-446655440000",
  "file_name": "技术规范书.docx",
  "oss_key": "uploads/550e8400-e29b-41d4-a716-446655440000.docx",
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

### 5. 新增规则

**POST** `/api/v1/rules/add`

**请求体**:
```json
{
  "lib_type": "technical",
  "rule_id": "TECH-001",
  "rule_content": "投标方未提供变压器出厂检测报告",
  "standard_opinion": "必须提供变压器出厂检测报告",
  "rectification_guidance": "",
  "expected_clause": "",
  "keywords": "变压器,检测报告",
  "synonyms": "变电设备,试验报告",
  "category": ""
}
```

**字段说明**:
| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `lib_type` | `string` | ✅ | 规则库类型 |
| `rule_id` | `string` | ✅ | 业务规则 ID（唯一） |
| `rule_content` | `string` | ❌ | 规则内容 / 历史错误示例 |
| `standard_opinion` | `string` | ❌ | V1: 标准审查意见 / V2: 错误原因分析 |
| `rectification_guidance` | `string` | ❌ | 整改指导（V1，实际恒为空） |
| `expected_clause` | `string` | ❌ | 期望条款（V2） |
| `keywords` | `string` | ❌ | 关键词，逗号分隔 |
| `synonyms` | `string` | ❌ | 同义词，逗号分隔（V1/V2 共有） |
| `category` | `string` | ❌ | 规则分类（V1 恒为空） |

**响应 (200)**:
```json
{
  "status": "success",
  "message": "规则已新增: TECH-001",
  "rule_id": "TECH-001",
  "mysql_id": 42,
  "qdrant_synced": true,
  "bm25_synced": true
}
```

**降级响应 (200)**:
```json
{
  "status": "success",
  "message": "规则已新增: TECH-001",
  "rule_id": "TECH-001",
  "mysql_id": 42,
  "qdrant_synced": false,
  "bm25_synced": true
}
```

---

### 6. 删除规则

**POST** `/api/v1/rules/delete`

**请求体**:
```json
{
  "lib_type": "technical",
  "rule_id": "TECH-001"
}
```

**响应 (200)**:
```json
{
  "status": "success",
  "message": "规则已删除: TECH-001",
  "rule_id": "TECH-001",
  "mysql_id": null,
  "qdrant_synced": true,
  "bm25_synced": true
}
```

---

### 7. 更新规则

**POST** `/api/v1/rules/update`

**请求体**（仅传入需要更新的字段）:
```json
{
  "lib_type": "technical",
  "rule_id": "TECH-001",
  "standard_opinion": "更新后的审查意见",
  "keywords": "变压器,检测报告,出厂报告"
}
```

**响应 (200)**:
```json
{
  "status": "success",
  "message": "规则已更新: TECH-001",
  "rule_id": "TECH-001",
  "mysql_id": null,
  "qdrant_synced": true,
  "bm25_synced": true
}
```

**错误响应 (400)**:
```json
{
  "detail": "没有提供需要更新的字段"
}
```

---

### 8. 触发规则同步

**POST** `/api/v1/sync/rules`

**请求体**:
```json
{
  "lib_type": "technical"
}
```

**响应 (200)**:
```json
{
  "status": "success",
  "message": "同步完成: standard_rule",
  "rule_count": 120,
  "qdrant_count": 118,
  "bm25_count": 115
}
```

---

## 命名规范

### 字段命名

- **snake_case**：所有字段使用下划线分隔（如 `task_id`、`rule_content`）
- **不使用 camelCase**

### 枚举值

- **小写 + 下划线**：`lib_type` 取值 `technical` / `business` / `contract`
- **状态值**：`pending` / `processing` / `completed` / `failed`

### 时间格式

- **格式**：`YYYY-MM-DD HH:MM:SS`（MySQL DATETIME 格式）
- **时区**：服务器本地时区（未指定时默认 UTC+8）
- **示例**：`"2026-05-27 14:32:15"`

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
