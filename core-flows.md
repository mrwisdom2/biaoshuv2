# 核心业务流程

## 流程一：标书评审全流程

### 概述

用户提交标书文档 → 系统自动解析 → 混合检索规则 → LLM 判决 → 生成批注文档。

### 参与方

- **API** (`app/api/router.py`) — 接收请求、写入任务
- **Worker** (`worker.py`) — 轮询抢占、执行 Pipeline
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
   └── 写入 review_task 表 (status=pending)
   返回: { task_id, status="pending" }

3. Worker 轮询抢占
   worker.py 每 5s 执行一次
   ├── ReviewTaskDAO.claim_pending_task()
   │   ├── SELECT ... FOR UPDATE SKIP LOCKED
   │   └── UPDATE status='processing'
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
       └── UPDATE status='completed', stats_json=...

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

---

## 流程二：规则同步（全量）

### 概述

从 MySQL 规则表全量读取 → 同步到 Qdrant（向量化）→ 同步到 BM25（分词）。

### 触发方式

1. **API 触发**: `POST /api/v1/sync/rules`
2. **CLI 触发**: `python scripts/sync_rules_cli.py --type technical`

### 流程步骤

```
1. 校验 lib_type
   ReviewContextFactory.create(lib_type)
   └── 确定 db_table / qdrant_collection / bm25_index_key / stopwords_path

2. 从 MySQL 全量读取
   RuleDAO.get_all_rules(db_table)
   └── SELECT * FROM {table_name} WHERE is_active = 1
   输出: List[规则字典]

3. 同步到 Qdrant
   QdrantVectorStore.sync_rules(collection_name, rules)
   ├── ensure_collection() — 确保 Collection 存在
   ├── 提取文本: rule_content（fallback: standard_opinion / rectification_guidance）
   ├── encode(texts) — 本地 sentence-transformers 编码
   ├── 构建 points: { id, vector, payload }
   │   └── payload 基础字段: rule_id, rule_content, standard_opinion, keywords
   │       可选字段（非空时写入）: synonyms, category, rectification_guidance
   └── upsert(points) — 分批写入（每批 100 条）
   输出: qdrant_count

4. 同步到 BM25
   BM25Manager.full_sync(bm25_index_key, rules, stopwords_path)
   ├── 获取 filelock（跨进程保护）
   ├── 加载停用词表
   ├── FOR each rule:
   │   ├── 拼接文本: rule_content + standard_opinion + keywords + synonyms
   │   ├── jieba.lcut(text) — 分词
   │   └── 停用词过滤
   ├── BM25Okapi(tokenized_corpus) — 构建索引
   ├── 缓存到磁盘: local_storage/bm25_cache/{index_key}.pkl
   └── 释放 filelock
   输出: bm25_count

5. 返回同步结果
   {
     "status": "success",
     "rule_count": 120,
     "qdrant_count": 118,
     "bm25_count": 115
   }
```

### 降级策略

- **Qdrant 同步失败**: 记录 ERROR 日志，不阻断 BM25 同步，响应中 `qdrant_count=0`
- **BM25 同步失败**: 记录 ERROR 日志，不阻断 Qdrant 同步，响应中 `bm25_count=0`

---

## 流程三：外部数据库同步（Replace 策略）

### 概述

从外部业务系统数据库拉取规则，采用 Replace 策略：先清空本地表，再全量导入。手动通过 API 触发。

### 触发方式

**API 触发**: `POST /api/v1/rules/sync-from-external`

### 流程步骤

```
1. 校验 lib_type
   ReviewContextFactory.create(lib_type)
   └── 确定本地 db_table / qdrant_collection / bm25_index_key

2. 获取外部表名
   从 .env 读取 EXT_TABLE_<TYPE>（如 EXT_TABLE_TECHNICAL）
   └── 未配置则返回 400

3. 从外部数据库读取
   ExternalRuleDAO.get_all_rules(ext_table)
   └── 使用 ExternalConnectionPool（独立连接池）
   输出: List[规则字典]（字段名与内部一致，无需映射）

4. 清空本地表
   DELETE FROM {local_table}
   └── 物理清空所有数据

5. 批量写入本地表
   INSERT INTO {local_table} ...
   └── 逐条插入

6. 全量同步 Qdrant + 重建 BM25
   QdrantVectorStore.sync_rules() + BM25Manager.full_sync()

7. 返回同步结果
   {
     "status": "success",
     "external_count": 120,
     "local_count": 120,
     "qdrant_count": 118,
     "bm25_count": 115
   }
```

### 降级策略

- **外部数据库连接失败**: 返回 failed 状态，不影响本地数据
- **批量写入失败**: 返回失败信息，已写入条数

---

## 流程四：规则增量操作（增/删/改）

### 概述

单条规则的 CRUD 操作，保证 MySQL + Qdrant + BM25 三写一致性。

### 3.1 新增规则

```
POST /api/v1/rules/add
├── 校验 lib_type
├── 检查 rule_id 是否已存在（409 Conflict）
├── MySQL: RuleDAO.insert_rule() → mysql_id
├── Qdrant: QdrantVectorStore.upsert_single(point_id=mysql_id, rule)
│   ├── encode([rule_content])
│   └── upsert([{ id, vector, payload }])
├── BM25: 从 MySQL 全量重建（_rebuild_bm25）
└── 返回: { mysql_id, qdrant_synced, bm25_synced }
```

### 3.2 删除规则（软删除）

```
POST /api/v1/rules/delete
├── 校验 lib_type
├── 检查 rule_id 是否存在（404 Not Found）
├── MySQL: RuleDAO.delete_rule() → UPDATE is_active=0（软删除，数据保留）
├── Qdrant: QdrantVectorStore.delete_by_rule_id()
│   ├── scroll(filter=rule_id) → 查找 point_id
│   └── delete(points_selector=[point_id])
├── BM25: 从 MySQL 全量重建
└── 返回: { results[], bm25_synced }
```

### 3.3 物理删除规则

```
POST /api/v1/rules/hard-delete
├── 校验 lib_type
├── 检查 rule_id 是否存在（不存在则标记 skipped）
├── MySQL: RuleDAO.hard_delete_rule() → DELETE FROM（数据彻底移除，不可恢复）
├── Qdrant: QdrantVectorStore.delete_by_rule_id()
├── BM25: 从 MySQL 全量重建
└── 返回: { results[], bm25_synced }
```

### 3.4 更新规则

```
POST /api/v1/rules/update
├── 校验 lib_type
├── 检查 rule_id 是否存在（404 Not Found）
├── 提取非空更新字段（400 无字段）
├── MySQL: RuleDAO.update_rule(rule_id, update_fields)
├── Qdrant: QdrantVectorStore.upsert_single()
│   ├── get_point_id_by_rule_id() → 查找现有 point_id
│   ├── 重新读取 MySQL 获取完整规则
│   └── upsert_single(point_id, full_rule)
├── BM25: 从 MySQL 全量重建
└── 返回: { qdrant_synced, bm25_synced }
```

### 3.5 查询规则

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
3. **状态标识**: 响应中 `bm25_synced` 标识实际状态
4. **BM25 重建策略**: 单条变更后从 MySQL 活跃规则全量重建（简单可靠）

---

## 流程五：Worker 任务调度

### 概述

多 Worker 并发轮询，通过悲观锁抢占任务，保证同一任务只被一个 Worker 处理。

### 流程步骤

```
1. Worker 启动
   worker.py
   ├── 初始化 ConnectionPool
   ├── 初始化 ReviewPipeline（注入四大引擎）
   └── 进入轮询循环

2. 轮询抢占（每 5s）
   ReviewTaskDAO.claim_pending_task()
   ├── BEGIN TRANSACTION
   ├── SELECT ... WHERE status='pending'
   │   ORDER BY created_at ASC
   │   LIMIT 1
   │   FOR UPDATE SKIP LOCKED  ← 多 Worker 安全
   ├── IF task is None: COMMIT, 返回 None
   ├── UPDATE status='processing'
   └── COMMIT
   输出: task 字典

3. 执行 Pipeline
   ├── 创建 ReviewContext
   ├── 从 OSS 下载文档到 local_storage/
   ├── Pipeline.execute(task_id, document_id, file_path, context)
   ├── 上传结果到 OSS
   └── UPDATE status='completed', result_oss_key=...

4. 异常处理
   ├── 捕获 PipelineError / InfrastructureError
   ├── UPDATE status='failed', error_message=...
   └── 记录 ERROR 日志

5. 继续轮询
   sleep(worker_polling_interval)
```

### 多 Worker 安全

- **FOR UPDATE SKIP LOCKED**: MySQL 8.0+ 特性，跳过已被其他事务锁定的行
- **无长事务**: Pipeline 执行期间不持有 DB 连接
- **幂等性**: 同一 task_id 不会被重复处理（status 状态机保护）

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
