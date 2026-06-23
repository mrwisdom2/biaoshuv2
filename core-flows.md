# 核心业务流程

## 流程一：标书评审全流程

### 概述

用户提交标书文档 → API 分发到 Worker → 系统自动解析 → 混合检索规则 → LLM 判决 → 生成批注文档。

### 参与方

- **API** (`app/api/router.py`) — 接收请求、写入任务、HTTP dispatch 到 Worker
- **Worker** (`worker.py`) — HTTP 接收任务、执行 Pipeline
- **Pipeline** (`app/orchestration/pipeline.py`) — 编排六步流水线
- **四大引擎** — 文档解析、检索、判决、批注

### 流程步骤

```
1. 用户上传文件
   POST /api/v1/upload
   ├── 校验文件类型 (.docx / .doc)
   ├── 生成 document_id (UUID)
   ├── 保存到 local_storage/uploads/
   ├── 上传到 OSS（失败时降级本地）
   └── 写入 document 表
   返回: { document_id, file_name, oss_key }

2. 用户提交评审任务
   POST /api/v1/review/submit
   ├── 校验 lib_type 合法性（ReviewContextFactory）
   ├── 生成 task_id (UUID)
   ├── 写入 review_task 表 (status=pending)
   └── HTTP POST 分发到 Worker:
       POST http://{WORKER_HOST}:{WORKER_HTTP_PORT}/tasks/dispatch
       ├── Worker 背压检查: _BUSY → 返回 429
       └── Worker 接受 → BackgroundTasks 后台线程执行
   返回: { task_id, status="pending" }

3. Worker 后台线程处理
   _run_pipeline_in_thread(task_id)
   ├── 从 MySQL 查询任务详情 (ReviewTaskDAO.get_task)
   ├── 创建 ReviewContext（tenant_id → db_table → qdrant_collection）
   └── 调用 Pipeline.execute()

4. Pipeline 六步流水线
   ├── Step 1: 文档解析
   │   ├── DocumentEngine.extract_clauses(file_path)
   │   ├── 段落遍历 + 表格遍历（含嵌套表格，深度 ≤ 3）
   │   ├── 零宽字符清理 + 滑动窗口分块
   │   └── 输出: List[Clause]（每个 Clause 绑定 DocumentAnchor）
   │
   ├── Step 2: 状态推进
   │   └── UPDATE status='retrieving'
   │
   ├── Step 3: 分块循环（CHUNK_SIZE=50）
   │   FOR each chunk of 50 clauses:
   │   ├── RetrievalEngine.search(clause, context)
   │   │   ├── HybridRetriever: Qdrant + BM25 并发检索
   │   │   ├── RRFFuser: 倒数秩融合 (k=60) → Top-20
   │   │   ├── SimilarityGateFilter: top-1 score ≥ 0.30（否则短路）
   │   │   ├── MMRFilter: λ=0.6, Top-20 → Top-6
   │   │   ├── CrossEncoderFilter: bge-reranker, 阈值 ≥ 0.65, Top-2
   │   │   └── OpinionDeduplicator: standard_opinion Set 去重
   │   │   输出: 1~2 条候选规则
   │   │
   │   ├── JudgmentEngine.evaluate(clause_text, candidates, context)
   │   │   ├── 路由策略: STRATEGY_MAP[context.strategy_type]
   │   │   ├── TechPromptStrategy: 核增/非核增双轨
   │   │   │   ├── _classify_rules() → audit_rules / error_rules
   │   │   │   ├── _filter_by_keywords() → 关键词前置过滤
   │   │   │   ├── _build_audit_prompt() 或 _build_error_prompt()
   │   │   │   ├── LLMClient.call(system_prompt, user_prompt)
   │   │   │   └── parse_response() → JudgmentResult
   │   │   └── BizPromptStrategy: 自动化评审
   │   │       ├── _filter_by_keywords() → 关键词+同义词过滤
   │   │       ├── _format_rules() → 规则列表式 Prompt
   │   │       ├── LLMClient.call(system_prompt, user_prompt)
   │   │       └── parse_response() → JudgmentResult
   │   │   输出: JudgmentResult { is_violation, thought, matched_rule_id }
   │   │
   │   └── IF is_violation:
   │       ├── 构建 RiskItem { clause, judgment, annotation_text }
   │       └── 收集到 risks 列表
   │
   ├── Step 4: 状态推进
   │   └── UPDATE status='generating'
   │
   ├── Step 5: 批注写入
   │   ├── AnnotationEngine.apply_annotations(doc_obj, risks, output_path)
   │   │   ├── 防重指纹: (para_idx/cell_addr + opinion[:20])
   │   │   ├── 倒序排序: risks.sort(key=para_idx, reverse=True)
   │   │   ├── FOR each risk:
   │   │   │   ├── IF anchor_type == 'paragraph':
   │   │   │   │   ├── 标黄: Run 拆分 + highlight_color = YELLOW
   │   │   │   │   ├── 创建红字批注段落
   │   │   │   │   └── target_para._p.addnext(new_p._p)  # O(1) 物理指针
   │   │   │   └── IF anchor_type == 'table':
   │   │   │       ├── 定位单元格: doc.tables[i].rows[j].cells[k]
   │   │   │       ├── 标黄单元格内 Run
   │   │   │       └── cell.add_paragraph(opinion)
   │   │   └── doc.save(output_path)
   │   └── 上传结果到 OSS
   │
   └── Step 6: 聚合统计
       ├── 构建 PipelineStats
       ├── UPDATE status='completed', stats_json=...
       └── (可选) Kafka 发布 task_completed 事件

5. 用户查询结果
   GET /api/v1/review/{task_id}/status
   返回: { status="completed", stats={...}, download_url="..." }

6. 用户下载批注文档
   GET /api/v1/review/{task_id}/download
   返回: { download_url="https://oss...?Expires=..." }
```

### 异常处理

- **文档解析失败**: 捕获 `DocumentParseError`，写入 `error_message`，status=failed
- **LLM 调用失败**: tenacity 重试 3 次（2s 间隔），最终失败则跳过该条款
- **Qdrant 检索失败**: 捕获 `VectorStoreError`，跳过该条款，继续处理下一个
- **Pipeline 顶层兜底**: 任何未捕获异常 → status=failed + error_message
- **Worker 繁忙**: HTTP dispatch 返回 429，客户端可重试

---

## 流程二：规则同步（异步任务模式）

### 概述

API 提交同步任务到异步队列 → Worker 消费执行 → 从 MySQL 读取规则 → 同步到 Qdrant + BM25。

### 触发方式

1. **API 触发**: `POST /api/v1/sync/rules`（异步）
2. **API 触发**: `POST /api/v1/rules/full-sync`（外部数据库全量同步，异步）

### 流程步骤

```
1. API 提交异步任务
   TaskQueueService.submit_task(task_type="rule_sync", params={lib_type})
   ├── 生成 UUID task_id
   ├── 写入 async_task 表 (status=pending)
   ├── Redis LPUSH 推入队列
   └── Redis 写入进度缓存
   返回: { task_id, status="pending" }

2. Worker _rule_task_loop 消费
   ├── Redis BRPOP 阻塞等待
   ├── 从 MySQL 读取任务详情
   └── RuleTaskHandler.dispatch(task_id, task)

3. RuleTaskHandler 执行同步
   ├── 校验 lib_type
   ├── ReviewContextFactory.create(lib_type)
   ├── 从 MySQL 全量读取: RuleDAO.get_all_rules(db_table)
   ├── 同步到 Qdrant: QdrantVectorStore.sync_rules()
   │   ├── ensure_collection()
   │   ├── encode(texts) — 本地 sentence-transformers 编码
   │   └── upsert(points) — 分批 100 条
   ├── 同步到 BM25: BM25Manager.full_sync()
   │   ├── 获取 filelock
   │   ├── jieba.lcut + 停用词过滤
   │   ├── BM25Okapi 构建索引
   │   └── 缓存到 local_storage/bm25_cache/
   └── 更新 async_task 状态 (completed)

4. 查询任务进度
   GET /api/v1/tasks/{task_id}/status
   返回: { status="completed", progress=120, total=120, result={...} }
```

### 降级策略

- **Qdrant 同步失败**: 记录 ERROR 日志，不阻断 BM25 同步
- **BM25 同步失败**: 记录 ERROR 日志，不阻断 Qdrant 同步

---

## 流程三：外部数据库同步（Replace 策略，异步）

### 概述

从外部业务系统数据库拉取规则，采用 Replace 策略：先清空本地表，再全量导入。通过异步任务队列执行。

### 触发方式

**API 触发**: `POST /api/v1/rules/full-sync`（异步）

### 流程步骤

```
1. API 提交异步任务
   TaskQueueService.submit_task(task_type="rule_full_sync", params={lib_type})
   返回: { task_id }

2. Worker 消费 → RuleTaskHandler.dispatch()

3. 执行全量同步
   ├── 从外部数据库读取: ExternalRuleDAO.get_all_rules(ext_table)
   ├── MySQL 事务: DELETE + INSERT（Replace 策略）
   ├── 全量同步 Qdrant + 重建 BM25
   └── 更新 async_task 状态

4. 降级策略
   ├── 外部数据库连接失败: 任务标记 failed，不影响本地数据
   └── INSERT 失败: 事务回滚 DELETE
```

---

## 流程四：规则增量操作（异步任务模式）

### 概述

规则的增删改操作通过异步任务队列执行，保证 MySQL + Qdrant + BM25 三写一致性。

### 4.1 新增规则

```
POST /api/v1/rules/add (异步)
├── TaskQueueService.submit_task(task_type="rule_add", params={lib_type, rules})
└── Worker → RuleTaskHandler:
    ├── MySQL: RuleDAO.insert_rule() → mysql_id
    ├── Qdrant: QdrantVectorStore.upsert_single()
    ├── BM25: 从 MySQL 全量重建
    └── 更新 async_task (completed, result={mysql_id, qdrant_synced, bm25_synced})
```

### 4.2 删除规则（软删除）

```
POST /api/v1/rules/delete (异步)
├── TaskQueueService.submit_task(task_type="rule_delete", params={lib_type, rule_ids})
└── Worker → RuleTaskHandler:
    ├── MySQL: RuleDAO.delete_rule() → UPDATE is_active=0
    ├── Qdrant: QdrantVectorStore.delete_by_rule_id()
    ├── BM25: 从 MySQL 全量重建
    └── 更新 async_task (completed)
```

### 4.3 物理删除规则

```
POST /api/v1/rules/hard-delete (异步)
├── TaskQueueService.submit_task(task_type="rule_hard_delete", params={...})
└── Worker → RuleTaskHandler:
    ├── MySQL: DELETE FROM（数据彻底移除）
    ├── Qdrant: delete_by_rule_id()
    ├── BM25: 全量重建
    └── 更新 async_task (completed)
```

### 4.4 更新规则

```
POST /api/v1/rules/update (异步)
├── TaskQueueService.submit_task(task_type="rule_update", params={...})
└── Worker → RuleTaskHandler:
    ├── MySQL: RuleDAO.update_rule()
    ├── Qdrant: upsert_single()（重新编码）
    ├── BM25: 全量重建
    └── 更新 async_task (completed)
```

### 4.5 查询规则（同步）

```
GET /api/v1/rules/query?lib_type=technical&rule_id=TECH-001
├── 校验 lib_type（ReviewContextFactory）
├── IF rule_id 提供:
│   └── RuleDAO.get_rule_by_rule_id() → 单条规则（不存在返回 404）
├── ELSE:
│   └── RuleDAO.get_all_rules() → 全部活跃规则
└── 返回统一字段: rule_id, category, rule_content, standard_opinion, rectification_guidance
```

### 三写一致性保证

1. **MySQL 优先**: 先写 MySQL，再同步 Qdrant/BM25
2. **降级容错**: Qdrant/BM25 失败不阻断 MySQL 写入
3. **状态标识**: 结果中 `qdrant_synced` / `bm25_synced` 标识实际状态
4. **BM25 重建策略**: 单条变更后从 MySQL 活跃规则全量重建

---

## 流程五：Worker 任务调度（双模式）

### 概述

Worker 是独立的 FastAPI HTTP 服务进程（端口 8002），同时运行两条任务处理链路：

1. **HTTP dispatch 链路**: API 通过 `POST /tasks/dispatch` 直接分发评审/诊断任务
2. **Redis 队列链路**: 独立线程通过 `BRPOP` 消费规则操作异步任务

### 启动流程

```
1. Worker 启动
   python worker.py
   ├── 初始化基础设施（LLM、Qdrant、BM25、OSS、Kafka、Redis）
   ├── 初始化四大引擎 + ReviewPipeline + DiagnosisPipeline
   ├── 初始化 RuleTaskHandler
   ├── 启动 FastAPI HTTP 服务（守护线程，端口 8002）
   ├── 启动规则任务处理线程（_rule_task_loop）
   └── 主线程进入心跳保活循环

2. HTTP dispatch 端点
   POST /tasks/dispatch { task_id: "xxx" }
   ├── 背压检查: _BUSY → 429 拒绝
   ├── _BUSY = True
   ├── BackgroundTasks.add_task(_run_pipeline_in_thread)
   └── 返回: { status: "accepted", task_id: "xxx" }

3. 后台线程执行
   _run_pipeline_in_thread(task_id)
   ├── 从 MySQL 查询任务详情
   ├── IF task_type == "diagnosis":
   │   └── _process_diagnosis_task()
   ├── ELSE:
   │   └── _process_task()（评审流程）
   └── finally: _BUSY = False

4. 规则任务处理循环（独立线程）
   _rule_task_loop()
   ├── WHILE running:
   │   ├── Redis BRPOP (timeout=3s)
   │   ├── IF task_id is None: continue
   │   ├── 从 MySQL 读取 async_task
   │   ├── RuleTaskHandler.dispatch(task_id, task)
   │   └── 更新 async_task 状态
   └── 退出时记录日志

5. 心跳保活
   ├── 每 30s 写入 /tmp/worker_heartbeat
   ├── 健康检查: GET /health → {"status": "ok"}
   └── 探针脚本: scripts/worker_healthcheck.py (超时 300s)
```

### 背压机制

- **HTTP dispatch**: Worker 当前有评审任务执行时，`_BUSY=True`，返回 429
- **规则任务**: 串行消费（单线程 BRPOP），自然限流

---

## 流程六：检索管道

### 概述

混合检索（Vector + BM25）+ 多级过滤（相似度门控 → MMR → CrossEncoder → 意见去重）。

### 流程步骤

```
输入: clause_text (待审条款文本)
      context (ReviewContext)

1. HybridRetriever.search()
   ├── 并发调用:
   │   ├── QdrantVectorStore.search(clause_text, top_k=20)
   │   └── BM25Manager.search(clause_text, top_k=20)
   ├── RRFFuser.fuse(vector_results, bm25_results, k=60)
   │   └── score = Σ 1/(k + rank_i)  # 倒数秩融合
   └── 输出: Top-20 候选规则

2. SimilarityGateFilter.filter()
   ├── IF top-1 vector_score < 0.30:
   │   └── 返回空集（短路退出）
   └── 输出: Top-20（通过门控）

3. MMRFilter.filter()
   ├── λ=0.6（相关性 vs 多样性权衡）
   ├── 计算向量相似度矩阵
   ├── 贪心选择最大化 MMR 得分
   └── 输出: Top-6

4. CrossEncoderFilter.filter()
   ├── 加载 bge-reranker-base 模型
   ├── FOR each candidate:
   │   ├── 拼接: [clause_text, rule_content]
   │   ├── 截断至 400 字符
   │   └── cross_encoder.predict() → score
   ├── 过滤: score ≥ 0.65
   └── 输出: Top-2

5. OpinionDeduplicator.filter()
   ├── 提取 standard_opinion
   ├── Set 去重（保留首个）
   └── 输出: 1~2 条最终候选

输出: List[候选规则字典]
```

### 短路保护

- 任一过滤器输出空集 → 立即返回，不调用下游
- 避免无效 LLM 调用（节省成本）

---

## 流程七：批注写入

### 概述

在 Word 原文档中写入批注（标黄 + 红字意见），使用倒序插入防止索引漂移。

### 流程步骤

```
输入: doc_obj (python-docx Document 对象)
      risks: List[RiskItem]
      output_path: str

1. 防重指纹
   FOR each risk:
   ├── fingerprint = (para_idx/cell_addr + opinion[:20])
   └── IF fingerprint in seen: 跳过

2. 倒序排序
   risks.sort(key=lambda r: r.clause.anchor.para_idx, reverse=True)
   # 从后往前插入，防止索引漂移

3. 段落批注
   FOR each risk WHERE anchor_type == 'paragraph':
   ├── target_para = doc.paragraphs[anchor.para_idx]
   ├── 标黄:
   │   ├── Run 拆分（在匹配文本前后断开）
   │   └── highlight_color = WD_COLOR_INDEX.YELLOW
   ├── 创建批注段落:
   │   ├── new_p = OxmlElement('w:p')
   │   ├── 添加 Run: 【审查意见】{opinion}
   │   └── 设置字体: 红色 (RGBColor(255, 0, 0))
   └── 插入: target_para._p.addnext(new_p._p)  # O(1) 物理指针

4. 表格批注
   FOR each risk WHERE anchor_type == 'table':
   ├── cell = doc.tables[table_idx].rows[row_idx].cells[col_idx]
   ├── 标黄: cell.paragraphs[cell_para_idx].runs
   └── 追加批注: cell.add_paragraph(opinion)

5. 保存文档
   doc.save(output_path)

输出: output_path (批注后的 Word 文件路径)
```

### 倒序插入原理

假设原文档有 3 段（索引 0, 1, 2），需要在第 1 段和第 2 段后各插入一条批注：

**正序插入（错误）**:
```
插入第 1 段后 → 原文档变为 4 段（0, 1, 批注, 2）
插入第 2 段后 → 目标索引 2 现在指向"批注"，而不是原来的第 2 段 ❌
```

**倒序插入（正确）**:
```
插入第 2 段后 → 原文档变为 4 段（0, 1, 2, 批注）
插入第 1 段后 → 目标索引 1 仍指向原来的第 1 段 ✅
```

---

## 流程八：诊断分析

### 概述

独立的诊断管线，复用评审引擎实例，用于文档质量分析和规则匹配验证。

### 触发方式

**API 触发**: `POST /api/v1/diagnosis/submit`（异步）

### 流程步骤

```
1. API 接收诊断请求
   ├── 校验 lib_type
   ├── 写入 review_task 表 (task_type="diagnosis", status=pending)
   └── HTTP dispatch 到 Worker

2. Worker 后台线程
   _process_diagnosis_task(task_id, document_id, lib_type, task)
   ├── 创建 ReviewContext
   ├── 从 OSS 下载文档
   ├── DiagnosisPipeline.execute()
   │   ├── 文档解析（复用 DocumentEngine）
   │   ├── 混合检索（复用 HybridRetriever）
   │   ├── 判决分析（复用 JudgmentEngine）
   │   └── 生成诊断报告
   ├── 上传报告到 OSS
   └── 更新 task status=completed

3. 查询诊断报告
   GET /api/v1/diagnosis/{task_id}/report
   返回: { status="completed", report_url="..." }
```

---

## 流程九：运行时参数管理

### 概述

通过 `ParameterManager` + `_ParameterMeta` 元类实现运行时动态调参，修改后新请求立即生效。

### 架构

```
constants.py 中的可调常量类:

  class RetrievalConfig(metaclass=_ParameterMeta):
      SIMILARITY_GATE_THRESHOLD = ...
      CROSS_ENCODER_THRESHOLD = ...
      ...

  _ParameterMeta.__getattr__ → ParameterManager.get(name) → 运行时值

  API PUT /config/parameters → ParameterManager.set(name, value) → 更新内存 + MySQL
```

### API 操作

```
GET /api/v1/config/parameters
├── ParameterManager.get_all()
└── 返回: { parameters: [{name, value, default, description}, ...] }

PUT /api/v1/config/parameters
├── 校验参数名和值
├── ParameterManager.batch_update(updates)
│   ├── 更新内存字典
│   └── 持久化到 MySQL（可选）
└── 返回: { updated: [...], failed: [...] }

POST /api/v1/config/parameters/reset
├── ParameterManager.reset_all()
└── 返回: { reset_count: N }
```

### 可调参数分类

- **检索参数** (`RetrievalConfig`): 阈值、Top-K、MMR λ
- **管线参数** (`PipelineConfig`): CHUNK_SIZE、并发数
- **文档参数** (`DocumentConfig`): 分块长度、重叠、表格深度

---

## 流程十：异步任务队列生命周期

### 概述

异步任务从提交到完成的完整生命周期，连接 API 和 Worker。

### 参与方

- **TaskQueueService** (`app/core/task_queue.py`) — API 端提交和查询
- **AsyncTaskDAO** (`app/infrastructure/db/async_task_dao.py`) — MySQL 持久化
- **RedisManager** (`app/infrastructure/messaging/redis_manager.py`) — 队列 + 进度缓存
- **RuleTaskHandler** (`app/engines/rule_task_handler.py`) — Worker 端执行

### 生命周期

```
提交阶段 (API):
  1. TaskQueueService.submit_task(task_type, params, total)
     ├── 生成 UUID task_id
     ├── AsyncTaskDAO.create() → MySQL INSERT (status=pending)
     ├── RedisManager.enqueue(queue_key, task_id) → LPUSH
     └── RedisManager.set_task_progress() → 进度缓存

消费阶段 (Worker):
  2. _rule_task_loop 线程
     ├── RedisManager.dequeue(queue_key, timeout=3s) → BRPOP
     ├── AsyncTaskDAO.get_by_task_id() → MySQL SELECT
     ├── AsyncTaskDAO.update_status(processing) → MySQL UPDATE
     └── RuleTaskHandler.dispatch(task_id, task)

执行阶段 (RuleTaskHandler):
  3. dispatch() 根据 task_type 分发
     ├── rule_sync → 增量同步
     ├── rule_full_sync → 全量同步（Replace）
     ├── rule_add → 批量新增（三写）
     ├── rule_update → 批量更新（三写）
     ├── rule_delete → 批量软删除（三写）
     ├── rule_hard_delete → 批量物理删除（三写）
     └── consistency_repair → 一致性修复

完成阶段:
  4. RuleTaskHandler 更新结果
     ├── AsyncTaskDAO.update_status(completed, result=...) → MySQL
     └── RedisManager.set_task_progress() → 更新缓存

查询阶段 (API):
  5. TaskQueueService.get_task_status(task_id)
     ├── 优先查 Redis 缓存（终态: completed/failed）
     ├── 回退到 MySQL（处理中: pending/processing）
     └── 返回: { task_id, status, progress, total, progress_percent, result/error }
```

### 任务类型

| task_type | 说明 | 三写一致性 |
|-----------|------|-----------|
| `rule_sync` | 外部数据库增量同步 | ✅ |
| `rule_full_sync` | 外部数据库全量同步（Replace） | ✅ |
| `rule_add` | 批量新增规则 | ✅ |
| `rule_update` | 批量更新规则 | ✅ |
| `rule_delete` | 批量软删除规则 | ✅ |
| `rule_hard_delete` | 批量物理删除规则 | ✅ |
| `consistency_repair` | MySQL vs Qdrant 一致性修复 | ✅ |
