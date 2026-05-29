# 智能化标书评审系统 V2.0

基于大语言模型（LLM）的智能标书自动评审系统，专为风电行业设计。系统能够自动解析 Word 文档，通过向量检索和关键词匹配获取相关规则，使用 LLM 进行条款合规性判断，并在文档中直接标注风险点。

## 核心特性

- **智能文档解析**：支持 Word 文档（.docx/.doc）的自动解析和条款提取
- **混合检索引擎**：结合向量检索（Qdrant）和关键词检索（BM25），通过 RRF 融合排序
- **多层过滤机制**：相似度门控、MMR 多样性优化、Cross-Encoder 精排、观点去重
- **LLM 智能判断**：基于通义千问（qwen-plus）的条款合规性审查
- **自动批注**：在原文档中直接标注风险点（黄色高亮 + 红色批注）
- **多租户支持**：支持不同规则库类型（技术标/商务标/合同等）
- **水平扩展**：API + Worker 分离架构，支持容器化部署

## 技术栈

| 层级 | 技术 |
|------|------|
| **Web 框架** | FastAPI |
| **数据库** | MySQL (pymysql + DBUtils PooledDB) |
| **向量数据库** | Qdrant |
| **检索算法** | BM25 + RRF (Reciprocal Rank Fusion) |
| **LLM** | DashScope (通义千问 qwen-plus / qwen-flash) |
| **文档解析** | python-docx |
| **对象存储** | Aliyun OSS |
| **消息队列** | Kafka (可选) |
| **Embedding** | sentence-transformers (BAAI/bge-large-zh-v1.5) |
| **Cross-Encoder** | BAAI/bge-reranker-base |
| **部署** | Docker Compose |
| **测试** | pytest + pytest-asyncio + httpx |

## 项目结构

```
biaoshuv2/
├── main.py                      # FastAPI 入口
├── worker.py                    # 后台任务 Worker
├── schema.sql                   # MySQL DDL
├── docker-compose.yml           # Docker 编排
├── Dockerfile
├── pyproject.toml               # 依赖管理
├── .env.example                 # 环境变量示例
├── app/
│   ├── api/
│   │   └── router.py            # HTTP API 路由
│   ├── core/
│   │   ├── config.py            # 配置管理
│   │   ├── constants.py         # 全局常量
│   │   ├── context.py           # 评审上下文
│   │   ├── exceptions.py        # 自定义异常
│   │   ├── logger.py            # 日志模块
│   │   ├── parameter_manager.py # 运行时参数管理
│   │   └── schemas.py           # Pydantic DTO
│   ├── engines/
│   │   ├── document/            # 文档解析引擎
│   │   ├── judgment/            # LLM 判断引擎
│   │   └── retrieval/           # 检索引擎
│   ├── infrastructure/
│   │   ├── db/                  # MySQL DAO
│   │   ├── index/               # BM25 索引管理
│   │   ├── llm/                 # LLM 客户端
│   │   ├── messaging/           # Kafka 消息队列
│   │   ├── storage/             # OSS 存储
│   │   └── vector/              # Qdrant 向量存储
│   └── orchestration/
│       └── pipeline.py          # 评审流水线编排
├── tests/                       # 测试套件
├── scripts/                     # 工具脚本
└── resources/                   # 停用词等资源
```

## 快速开始

### 1. 环境要求

- Python >= 3.10
- MySQL 8.0+
- Qdrant 向量数据库
- (可选) Kafka

### 2. 安装依赖

```bash
# 使用 pip
pip install -e .

# 或使用 poetry (如已安装)
poetry install
```

### 3. 配置环境变量

复制 `.env.example` 为 `.env`，并根据实际环境修改：

```bash
cp .env.example .env
# 编辑 .env 文件，配置以下关键参数：
# - 数据库连接信息
# - Qdrant 地址
# - DashScope API Key
# - OSS 配置
```

### 4. 初始化数据库

```bash
# 执行 SQL 脚本创建表结构
mysql -u root -p < schema.sql

# 或使用脚本初始化
python scripts/init_db.py
```

### 5. 同步规则到向量库

```bash
python scripts/sync_rules_cli.py --lib-type technical
python scripts/sync_rules_cli.py --lib-type business
```

### 6. 启动服务

```bash
# 方式 1：直接运行（开发环境）
python main.py
python worker.py  # 另开终端启动 Worker

# 方式 2：使用 Docker Compose（生产环境）
docker-compose up -d
```

### 7. 访问 API 文档

服务启动后访问：http://localhost:8000/docs

## API 文档

### 核心接口

#### 文件上传
```
POST /api/v1/upload
```
上传 Word 文档，返回 `document_id`。

#### 提交评审任务
```
POST /api/v1/review/submit
```
提交评审任务，返回 `task_id`。

#### 查询任务状态
```
GET /api/v1/review/{task_id}/status
```
查询评审任务状态和统计信息。

#### 下载评审结果
```
GET /api/v1/review/{task_id}/download      # 下载批注后的 Word 文档
GET /api/v1/review/{task_id}/download-json # 下载 JSON 格式结果
```

### 规则管理

#### 批量添加规则
```
POST /api/v1/rules/add
```

#### 批量更新规则
```
POST /api/v1/rules/update
```

#### 批量删除规则
```
POST /api/v1/rules/delete
```

#### 同步规则
```
POST /api/v1/sync/rules
```

### 运行时参数管理

#### 查询参数
```
GET /api/v1/config/parameters
```
返回所有可调参数的当前值、默认值、类型和覆盖状态。

#### 更新参数
```
PUT /api/v1/config/parameters
```
批量更新运行时参数（如检索阈值、LLM 配置等），无需重启服务。

#### 重置参数
```
POST /api/v1/config/parameters/reset
```
恢复所有参数为默认值。

## 架构设计

### 评审流水线

```
文档上传 → 文档解析 → 条款提取 → 规则检索 → LLM 判断 → 批注生成 → 结果上传
```

### 检索策略

1. **向量检索**：基于 Embedding 的语义相似度（Qdrant）
2. **关键词检索**：基于 BM25 的关键词匹配
3. **RRF 融合**：Reciprocal Rank Fusion 合并两路结果
4. **多层过滤**：
   - 相似度门控（SIMILARITY_GATE_THRESHOLD）
   - MMR 多样性优化
   - Cross-Encoder 精排
   - 观点去重

### 多租户设计

通过 `lib_type` 区分不同规则库：
- `technical` / `v2_technical`：技术标评审
- `business` / `v2_business`：商务标评审
- `contract`：合同评审

每个租户独立维护规则表、Qdrant Collection 和 BM25 索引。

## 开发指南

### 运行测试

```bash
# 运行所有测试
pytest

# 运行单元测试
pytest tests/test_unit/

# 运行 API 测试
pytest tests/test_api/

# 运行特定测试
pytest tests/test_unit/test_parameter_manager.py -v
```

### 代码结构约定

- **app/api/**：仅包含 HTTP 路由和请求/响应模型，不包含业务逻辑
- **app/engines/**：独立的引擎模块，通过接口通信
- **app/infrastructure/**：基础设施层，封装第三方服务
- **app/orchestration/**：业务编排层，协调各引擎完成复杂流程
- **app/core/**：全局配置、常量、异常等公共定义

### 参数调优

系统支持运行时动态调整参数，详见 [参数管理文档](app/api/api-contract.md)：

- **检索阈值**：`SIMILARITY_GATE_THRESHOLD`、`CROSS_ENCODER_THRESHOLD`
- **Top-K 配置**：`HYBRID_SEARCH_TOP_K`、`FINAL_TOP_K`、`MMR_TOP_K`
- **LLM 配置**：`llm_model`、`llm_concurrency_limit`、`llm_request_timeout`

通过 API 修改参数后，新请求立即生效，无需重启服务。

## 部署

### Docker Compose 部署

```bash
# 启动所有服务
docker-compose up -d

# 查看日志
docker-compose logs -f api
docker-compose logs -f worker

# 停止服务
docker-compose down
```

### 环境变量说明

详见 `.env.example`，关键配置包括：

- `DB_HOST` / `DB_USER` / `DB_PASSWORD`：数据库连接
- `QDRANT_HOST` / `QDRANT_PORT`：Qdrant 地址
- `DASHSCOPE_API_KEY`：通义千问 API Key
- `OSS_ENDPOINT` / `OSS_BUCKET`：OSS 存储配置
- `KAFKA_BOOTSTRAP_SERVERS`：Kafka 地址（可选）

## License

Internal use only.

## 联系方式

内部项目，请联系开发团队。
