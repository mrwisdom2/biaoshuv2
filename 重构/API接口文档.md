# 智能化标书评审系统 V2.0 - API接口文档

生成日期: 2026-05-19

服务地址: http://localhost:8000
API前缀: /api

---

## 一、系统接口

### 1.1 根路径

**接口地址:** `GET /`

**功能说明:** 获取系统基本信息（版本、运行模式）

**请求参数:** 无

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| message | string | 系统名称 |
| version | string | 版本号 |
| mode | string | 运行模式（local/integration） |

**响应示例:**
```json
{
  "message": "智能化标书评审系统 API",
  "version": "2.0.0",
  "mode": "integration"
}
```

---

### 1.2 健康检查

**接口地址:** `GET /api/health`

**功能说明:** 检查服务健康状态

**请求参数:** 无

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | string | 健康状态（healthy） |
| mode | string | 运行模式（local/integration） |
| database | string | 数据库状态（connected/disabled） |
| oss | string | OSS状态（connected/disabled） |

**响应示例:**
```json
{
  "status": "healthy",
  "mode": "integration",
  "database": "connected",
  "oss": "connected"
}
```

---

## 二、标书评审业务接口

### 2.1 上传标书文件

**接口地址:** `POST /api/review/upload`

**功能说明:** 上传标书原文文件（.docx格式），存入OSS并记录到MySQL

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| file | file | 是 | 上传的Word文档文件（multipart/form-data） |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ document_id | string | 文档唯一标识ID |

**响应示例:**
```json
{
  "status": 200,
  "message": "文件上传成功",
  "resultObj": {
    "document_id": "doc-b3d0126f2978"
  }
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/review/upload" \
  -F "file=@终板.docx"
```

---

### 2.2 创建评审任务

**接口地址:** `POST /api/review/{document_id}`

**功能说明:** 对指定文档发起评审任务。任务记录写入数据库后，由**独立 Worker 进程**异步处理（不再使用 FastAPI BackgroundTasks）。

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| document_id | string | 是 | Path | 文档唯一标识ID |
| type | string | 是 | Body | 规则库类型标识（如technical） |
| tenant_id | string | 否 | Body | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 自动映射关系可在 `app/core/tenant_config.py` 的 `TYPE_TO_TENANT_MAP` 中配置
- 显式传入 `tenant_id` 可覆盖自动推断结果

**请求示例:**
```json
{
  "type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ task_id | string | 任务唯一标识ID |
| └─ status | string | 任务初始状态（pending） |

**响应示例:**
```json
{
  "status": 200,
  "message": "评审任务已创建，Worker 将自动处理",
  "resultObj": {
    "task_id": "task-6cd05ab8d890",
    "status": "pending"
  }
}
```

**cURL示例 (V1 技术评审):**
```bash
# V1 技术评审 (默认租户 default → standard_rule 表)
curl -X POST "http://localhost:8000/api/review/doc-b3d0126f2978" \
  -H "Content-Type: application/json" \
  -d '{"type": "technical"}'
```

**cURL示例 (V2 商务评审):**
```bash
# V2 商务评审 (租户 v2 → standard_rule_v2 表)
curl -X POST "http://localhost:8000/api/review/doc-b3d0126f2978" \
  -H "Content-Type: application/json" \
  -d '{"type": "business", "tenant_id": "v2"}'
```

---

### 2.3 查询评审进度

**接口地址:** `GET /api/review/tasks/{task_id}`

**功能说明:** 查询评审任务处理进度，用于前端轮询

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ status | string | 任务状态 |
| └─ progress | int | 进度百分比（0-100） |
| └─ error | string | 错误信息（空为无错误） |

**任务状态说明:**

| 状态 | 进度 | 说明 |
|------|------|------|
| pending | 0 | 等待处理 |
| retrieving | 20 | 正在检索 |
| generating | 20-80 | 正在生成批注 |
| completed | 100 | 已完成 |
| failed | 0 | 处理失败 |

**响应示例:**
```json
{
  "status": 200,
  "message": "获取进度成功",
  "resultObj": {
    "status": "generating",
    "progress": 45,
    "error": ""
  }
}
```

**cURL示例:**
```bash
curl "http://localhost:8000/api/review/tasks/task-6cd05ab8d890"
```

---

### 2.4 下载批注文档

**接口地址:** `GET /api/review/result/{task_id}/annotated-doc`

**功能说明:** 下载批注后的Word文档（任务完成后可用）

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

返回Word文档文件流（.docx格式）

**响应Header:**
- Content-Type: `application/vnd.openxmlformats-officedocument.wordprocessingml.document`
- Content-Disposition: 文件名

**错误响应:**

| HTTP状态码 | 说明 |
|------------|------|
| 404 | 任务不存在或结果文件不存在 |
| 400 | 任务尚未完成 |

**cURL示例:**
```bash
curl -o 终板_annotated.docx \
  "http://localhost:8000/api/review/result/task-6cd05ab8d890/annotated-doc"
```

---

### 2.5 下载JSON结果

**接口地址:** `GET /api/review/result/{task_id}/json`

**功能说明:** 下载JSON格式的评审结果（任务完成后可用）

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| task_id | string | 是 | Path | 任务唯一标识ID |

**响应参数:**

返回JSON文件流

**JSON结构:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| task_id | string | 任务ID |
| generated_at | string | 生成时间（YYYY-MM-DD HH:MM:SS） |
| total_risks | int | 风险总数 |
| pipeline_stats | object | 管线统计信息 |
| └─ 总条款数 | int | 解析的条款总数 |
| └─ 召回命中_条款数 | int | 有匹配规则的条款数 |
| └─ 召回命中_规则条次 | int | 规则匹配总条次 |
| └─ 门控拦截_条款数 | int | 被门控过滤的条款数 |
| └─ 精排通过_条款数 | int | 精排后保留的条款数 |
| └─ 精排通过_规则条次 | int | 精排后规则总条次 |
| └─ LLM判决_条款数 | int | LLM判决次数 |
| └─ LLM偏离_条款数 | int | 偏离判定次数 |
| details | array | 详细风险列表 |
| ┌─ 标书原文 | string | 原始条款文本 |
| ├─ 修改意见 | string | 来自规则库的建议 |
| ├─ 匹配规则ID | string | 触发风险的规则ID |
| └─ 锚点 | object | 物理定位坐标（可选） |

**响应示例:**
```json
{
  "task_id": "task-6cd05ab8d890",
  "generated_at": "2026-05-19 11:36:48",
  "total_risks": 110,
  "pipeline_stats": {
    "总条款数": 1189,
    "召回命中_条款数": 1189,
    "召回命中_规则条次": 7134,
    "门控拦截_条款数": 8,
    "精排通过_条款数": 684,
    "精排通过_规则条次": 1182,
    "LLM判决_条款数": 1182,
    "LLM偏离_条款数": 110
  },
  "details": [
    {
      "标书原文": "3.1.4 机组应有商业运行业绩...",
      "修改意见": "注意：此条款为废标项",
      "匹配规则ID": "559"
    }
  ]
}
```

**cURL示例:**
```bash
curl -o result.json \
  "http://localhost:8000/api/review/result/task-6cd05ab8d890/json"
```

---

## 三、标准库管理接口

### 3.1 查询向量库状态

**接口地址:** `GET /api/standard/status`

**功能说明:** 查询Qdrant向量库指定集合的状态

**请求参数:**

| 参数名 | 类型 | 必填 | 来源 | 说明 |
|--------|------|------|------|------|
| type | string | 是 | Query | 规则库类型标识 |
| tenant_id | string | 否 | Query | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 显式传入 `tenant_id` 可覆盖自动推断结果

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ collection_name | string | 集合名称 |
| └─ points_count | int | 向量条数 |
| └─ status | string | 集合状态 |
| └─ last_update | string | 最后更新时间 |

**响应示例:**
```json
{
  "status": 200,
  "message": "查询成功",
  "resultObj": {
    "collection_name": "rules_technical",
    "points_count": 444,
    "status": "green",
    "last_update": "2026-05-19 10:00:00"
  }
}
```

**cURL示例:**
```bash
curl "http://localhost:8000/api/standard/status?type=technical"
```

---

### 3.2 全量同步规则

**接口地址:** `POST /api/standard/full-sync`

**功能说明:** 从MySQL全量同步规则到Qdrant向量库

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| type | string | 是 | 规则库类型标识 |
| tenant_id | string | 否 | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 显式传入 `tenant_id` 可覆盖自动推断结果

**请求示例:**
```json
{
  "type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ synced_count | int | 同步条数 |
| └─ type | string | 规则库类型 |

**响应示例:**
```json
{
  "status": 200,
  "message": "全量同步完成",
  "resultObj": {
    "synced_count": 444,
    "type": "technical"
  }
}
```

**cURL示例 (V1):**
```bash
# V1 技术规则全量同步 (default → standard_rule)
curl -X POST "http://localhost:8000/api/standard/full-sync" \
  -H "Content-Type: application/json" \
  -d '{"type": "technical"}'
```

**cURL示例 (V2):**
```bash
# V2 商务规则全量同步 (v2 → standard_rule_v2)
curl -X POST "http://localhost:8000/api/standard/full-sync" \
  -H "Content-Type: application/json" \
  -d '{"type": "technical", "tenant_id": "v2"}'
```

---

### 3.3 增量新增规则

**接口地址:** `POST /api/standard/add`

**功能说明:** 向向量库新增单条规则

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| rule_id | string | 是 | 规则ID |
| type | string | 是 | 规则库类型标识 |
| tenant_id | string | 否 | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 显式传入 `tenant_id` 可覆盖自动推断结果

**请求示例:**
```json
{
  "rule_id": "rule-001",
  "type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ rule_id | string | 规则ID |
| └─ type | string | 规则库类型 |

**响应示例:**
```json
{
  "status": 200,
  "message": "规则新增成功",
  "resultObj": {
    "rule_id": "rule-001",
    "type": "technical"
  }
}
```

**cURL示例:**
```bash
curl -X POST "http://localhost:8000/api/standard/add" \
  -H "Content-Type: application/json" \
  -d '{"rule_id": "rule-001", "type": "technical"}'
```

---

### 3.4 增量修改规则

**接口地址:** `PUT /api/standard/update`

**功能说明:** 更新向量库中已有规则

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| rule_id | string | 是 | 规则ID |
| type | string | 是 | 规则库类型标识 |
| tenant_id | string | 否 | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 显式传入 `tenant_id` 可覆盖自动推断结果

**请求示例:**
```json
{
  "rule_id": "rule-001",
  "type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ rule_id | string | 规则ID |
| └─ type | string | 规则库类型 |

**响应示例:**
```json
{
  "status": 200,
  "message": "规则更新成功",
  "resultObj": {
    "rule_id": "rule-001",
    "type": "technical"
  }
}
```

**cURL示例:**
```bash
curl -X PUT "http://localhost:8000/api/standard/update" \
  -H "Content-Type: application/json" \
  -d '{"rule_id": "rule-001", "type": "technical"}'
```

---

### 3.5 增量删除规则

**接口地址:** `DELETE /api/standard/delete`

**功能说明:** 从向量库删除指定规则

**请求参数:**

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| rule_id | string | 是 | 规则ID |
| type | string | 是 | 规则库类型标识 |
| tenant_id | string | 否 | 租户标识，默认自动根据type推断 |

**自动路由说明：**
- 当 `tenant_id` 未提供或为 `"default"` 时，系统会根据 `type` 自动推断租户标识
- 显式传入 `tenant_id` 可覆盖自动推断结果

**请求示例:**
```json
{
  "rule_id": "rule-001",
  "type": "technical"
}
```

**响应参数:**

| 字段名 | 类型 | 说明 |
|--------|------|------|
| status | int | 状态码（200成功） |
| message | string | 提示信息 |
| resultObj | object | 结果对象 |
| └─ rule_id | string | 规则ID |
| └─ type | string | 规则库类型 |

**响应示例:**
```json
{
  "status": 200,
  "message": "规则删除成功",
  "resultObj": {
    "rule_id": "rule-001",
    "type": "technical"
  }
}
```

**cURL示例:**
```bash
curl -X DELETE "http://localhost:8000/api/standard/delete" \
  -H "Content-Type: application/json" \
  -d '{"rule_id": "rule-001", "type": "technical"}'
```

---

## 四、全流程测试示例

### cURL完整流程

```bash
# Step 1: 上传文档
curl -X POST "http://localhost:8000/api/review/upload" \
  -F "file=@终板.docx"
# 返回: {"resultObj": {"document_id": "doc-xxx"}}

# Step 2: 创建评审任务 (V1 技术评审)
curl -X POST "http://localhost:8000/api/review/doc-xxx" \
  -H "Content-Type: application/json" \
  -d '{"type": "technical"}'
# 返回: {"resultObj": {"task_id": "task-yyy", "status": "pending"}}

# Step 2b: 创建评审任务 (V2 商务评审)
curl -X POST "http://localhost:8000/api/review/doc-xxx" \
  -H "Content-Type: application/json" \
  -d '{"type": "business", "tenant_id": "v2"}'

# Step 3: 轮询查询进度（直到status为completed）
curl "http://localhost:8000/api/review/tasks/task-yyy"

# Step 4: 下载批注文档
curl -o 终板_annotated.docx \
  "http://localhost:8000/api/review/result/task-yyy/annotated-doc"

# Step 5: 下载JSON结果
curl -o result.json \
  "http://localhost:8000/api/review/result/task-yyy/json"
```

---

## 五、错误码说明

| HTTP状态码 | 说明 |
|------------|------|
| 200 | 成功 |
| 400 | 请求参数错误或任务状态不允许 |
| 404 | 资源不存在（文档/任务/规则） |
| 500 | 服务器内部错误 |

---

## 六、附录：数据模型

### standard_rule 表结构

| 字段名 | 类型 | 说明 |
|--------|------|------|
| rule_id | VARCHAR(50) | 规则ID（主键） |
| rule_content | TEXT | 规则内容 |
| standard_opinion | TEXT | 标准审查意见 |
| category | VARCHAR(100) | 分类 |
| rule_type | INT | 规则库类型（1=默认，2=技术） |
| keywords | VARCHAR(500) | 关键词 |
| synonyms | VARCHAR(500) | 同义词 |

### document_file 表结构

| 字段名 | 类型 | 说明 |
|--------|------|------|
| document_id | VARCHAR(50) | 文档ID（主键） |
| original_name | VARCHAR(255) | 原始文件名 |
| timestamp_name | VARCHAR(255) | 时间戳文件名 |
| file_path | VARCHAR(500) | 存储路径 |
| upload_time | DATETIME | 上传时间 |

### review_task 表结构

| 字段名 | 类型 | 说明 |
|--------|------|------|
| task_id | VARCHAR(50) | 任务ID（主键） |
| document_id | VARCHAR(50) | 文档ID（外键） |
| lib_type | VARCHAR(50) | 规则库类型 |
| status | VARCHAR(20) | 任务状态（pending/processing/completed/failed） |
| progress | INT | 进度百分比 |
| result_oss_key | VARCHAR(500) | 批注文档OSS路径 |
| result_json_key | VARCHAR(500) | JSON结果OSS路径 |

---

## 七、多租户路由说明

系统支持**多租户隔离**，通过 `tenant_id` 和 `type` 参数自动路由到对应的数据库表和向量库集合：

| type | tenant_id | MySQL 表 | Qdrant 集合 | PromptBuilder |
|------|-----------|----------|-------------|---------------|
| technical | default (省略) | standard_rule | technical | TechPromptBuilder |
| business | v2 | standard_rule_v2 | v2_technical | BizPromptBuilder |
| contract | v2 | standard_rule_v2 | v2_technical | BizPromptBuilder |

---

## 八、部署架构

### 独立 Worker 进程

评审任务**不再使用 FastAPI BackgroundTasks**，而是由独立 Worker 进程通过轮询数据库处理：

```bash
# 启动 API 服务
python -m app.main

# 启动 Worker（可启动多个实例实现并发）
WORKER_MAX_CONCURRENT=2 python -m app.worker
```

Worker 特性：
- 轮询 `review_task` 表获取 `pending` 状态任务
- 支持并发控制（`WORKER_MAX_CONCURRENT`）
- 支持优雅停止（SIGINT/SIGTERM 信号）
- 每个任务独立创建 `ReviewPipeline` 实例，避免并发串台

### 独立 Qdrant Server

生产环境使用 Docker 部署独立 Qdrant Server：

```bash
# 启动 Qdrant Server
docker-compose up -d qdrant

# 环境变量配置 (.env)
QDRANT_HOST=localhost
QDRANT_PORT=6333
```

| 版本 | 日期 | 说明 |
|------|------|------|
| 2.1.0 | 2026-05-23 | 多租户架构、独立Worker、独立Qdrant、PromptBuilder工厂模式 |
| 2.0.0 | 2026-05-19 | 全局锚点索引穿透、六层管线架构 |
| 1.0.0 | 2026-05-13 | 基础四层管线架构 |

---

**文档结束**