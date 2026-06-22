## 背景

Worker（`worker.py`）是一个独立进程，在 8002 端口上运行 FastAPI HTTP 服务。任务通过 `POST /tasks/dispatch` 分发到 Worker，由 `ThreadPoolExecutor` 在后台线程中执行，状态通过 `ReviewTaskDAO` 写入 MySQL 追踪。目前，Worker 在启动时通过 `KafkaManager.__init__()` 初始化一个长驻的 `KafkaProducer`，在关闭时才销毁。这个设计在生产环境中暴露出三个缺陷：

1. **60 秒元数据卡死**：当 Kafka 不可达时，Producer 默认的 `max_block_ms=60000` 导致 `publish_event()` 在 Worker 的 `finally` 清理路径中阻塞整整一分钟，严重拖延 K8s Pod 终止和滚动更新。
2. **文件描述符泄漏**：如果发布路径中某行代码抛出未捕获异常导致 `close()` 没有被执行，TCP Socket 会永久残留在进程里，随着任务不断累积，容器最终触发 `EMFILE`（Too many open files）。
3. **状态污染风险**：当前 `_process_task` 方法在同一个 `except` 块中既处理 Pipeline 失败又调用 `self._kafka_manager.publish_event()`——如果 Kafka 调用本身抛出异常并且逃逸，可能把本来成功的任务结果覆盖成失败。

现有 `kafka-service` spec 描述的是长驻 Producer 模型，将被修订。同时引入两个新能力：`jit-kafka-producer`（即时 Producer 契约）和 `worker-lifecycle-phase-isolation`（三阶段任务生命周期不变量）。

## 目标 / 非目标

**目标：**
- 无论 Kafka 集群健康状况如何，将 Kafka 导致的最坏卡死时间限制在 8 秒以内（3 秒元数据 + 5 秒请求）。
- 保证每条 Kafka 消息在 Producer 关闭之前都已 flush 到网络——杜绝静默消息丢失。
- 保证每个 Producer 的 TCP Socket 都通过 `finally` 释放——杜绝文件描述符泄漏。
- 保证 Kafka 故障永远不会改变 MySQL 中的权威任务状态，也永远不会延迟 Worker 接受下一个任务的 readiness。
- 保证 Kafka 集群恢复后自动重连——不存在需要重启 Worker 才能恢复的陈旧长驻连接。

**非目标：**
- 不修改 Kafka topic 结构、消息 Schema 或 Consumer 端代码。Consumer 不受影响。
- 不在 Worker 中引入 Kafka Consumer 功能。
- 不从 `kafka-python` 切换到其他 Kafka 客户端库（如 `confluent-kafka`）。现有依赖已支持所有必需参数。
- 不修改 Pipeline 执行逻辑本身——计算阶段保持不变。
- 不在即时 Producer 失败后添加重试逻辑——对于事件广播通道，「单次尝试 + 有界超时」才是正确行为。

## 技术决策

### 决策一：即时 Producer 用模块级函数还是重构现有类？

**选择**：保留 `KafkaManager` 的类接口，但将其内部实现替换为即时模式。`__init__` 只存储配置（bootstrap servers、topic 名称、enabled 标志），**不再**实例化 Producer。`publish_event` 方法在每次调用时实例化、使用、销毁一个 Producer。

**理由**：`KafkaManager` 类已经在 `ReviewWorker.__init__()` 中注入，在 `worker.py` 中被多处引用。如果换成模块级函数，需要修改所有调用方和构造函数签名。保留类既维护了现有的依赖注入模式和 `KAFKA_ENABLE=false` 的短路逻辑，又在内部实现了相同的即时行为。

**考虑过的替代方案**：裸的 `publish_task_event()` 模块函数（如提案代码示例所示）。这种写法更简洁，但会破坏现有的依赖注入模式，也让测试中的 mock 变得更困难（需要全局 patch 模块而不是替换实例）。

### 决策二：Topic 命名——单 topic + event_type 字段，还是按状态拆分 topic？

**选择**：保留现有的单 topic 设计（`KAFKA_TOPIC_REVIEW_EVENTS`，从 settings 读取，默认 `topic_review_events`）。消息 payload 内部的 `event_type` 字段（`task_completed` 或 `task_failed`）用于区分事件类型。

**理由**：现有 `kafka-service` spec 和所有 Consumer 都期望单 topic + `event_type` 判别字段的模式。如果切换到按状态拆分的 topic（如 `task_success`、`task_failed`），需要协调 Consumer 端同步更新，这是与 Producer 生命周期重构无关的另一件事。

### 决策三：超时参数的具体取值

**选择**：`max_block_ms=3000`、`request_timeout_ms=5000`、`retries=2`、`flush(timeout=5)`、`future.get(timeout=5)`、`close(timeout=2)`。

**理由**：
- `max_block_ms=3000`：Kafka Producer 元数据拉取超时。3 秒足以扛过一次短暂的网络抖动，但 Broker 真的宕机时也能快速认输。原来默认的 60000ms 正是本次生产事故的直接元凶。
- `request_timeout_ms=5000`：单次请求的 Broker ACK 超时。5 秒可以容忍负载较高的慢 Broker，同时卡住时间有上限。
- `retries=2`：kafka-python 遇到瞬态 Broker 错误（如 `NOT_LEADER_FOR_PARTITION`）时内部最多重试 2 次。这覆盖了分区 Leader 切换的常见场景，又不会引入无界重试循环。
- `flush(timeout=5)` 和 `future.get(timeout=5)`：在内网环境下推送一条消息，5 秒已是相当宽裕的上界——如果 5 秒都推不出去，说明真的有问题，应该放弃。
- `close(timeout=2)`：2 秒足够优雅关闭一条 TCP 连接。如果 Broker 不可达，操作系统会在这个超时后强制回收 Socket。

**最坏情况总耗时上界**：3 秒（元数据）+ 5 秒（send+flush）+ 2 秒（close）= 10 秒。实际上，失败比成功更快退出——完全不可达的 Broker 在元数据阶段 3 秒就会失败。

### 决策四：Kafka 发布调用放在 Worker 任务生命周期的什么位置？

**选择**：将 Kafka 发布调用放在 `_process_task` 和 `_process_diagnosis_task` 的外层 `finally` 块中，包裹在自己独立的嵌套 `try/except Exception` 块里。DB 状态更新保留在内层 `try/except` 块中。

```
def _process_task(self, task_id, document_id, lib_type):
    status = "failed"
    event_payload = {"task_id": task_id, "document_id": document_id}
    try:
        # 阶段 1：计算
        ... pipeline.execute() ...
        # 阶段 2：真理落库
        ReviewTaskDAO.update_status(task_id, "completed", ...)
        status = "completed"
    except Exception as e:
        # 阶段 2（失败路径）：真理落库
        ReviewTaskDAO.update_status(task_id, "failed", error_message=...)
        event_payload["error"] = str(e)
    finally:
        # 阶段 3：事件广播——隔离
        try:
            self._kafka_manager.publish_event(f"task_{status}", event_payload)
        except Exception:
            logger.exception("Kafka 事件广播失败（已吞没）")
```

**理由**：`finally` 块无论阶段 1 成功还是失败都会执行，保证 Kafka 事件始终被尝试发送。`finally` 内部的嵌套 `try/except` 是关键隔离边界——它保证任何 Kafka 异常都无法阻止 `_BUSY = False`（由 `_run_pipeline_in_thread` 的外层 `finally` 设置）的执行。

**考虑过的替代方案**：在 `try` 和 `except` 两个块的末尾都放 Kafka 调用（避免用 `finally`）。否决原因：代码重复会带来漂移风险，而且如果 `except` 块中的 DB 更新路径抛出异常，Kafka 调用会被完全跳过——违反「始终尝试广播」的不变量。

### 决策五：是否保留 `KafkaManager.close()` 方法？

**选择**：将 `close()` 保留为 no-op（只打一行 debug 日志）。该方法仍被 `ReviewWorker._shutdown()` 调用，删除它需要修改关闭流程。

**理由**：不再有持久化 Producer 需要关闭，该方法实际上无事可做。保留为 no-op 维护了现有的关闭契约，也方便将来如果需要添加清理逻辑（如关闭连接池）时无需改动调用方。

## 风险与权衡

- **[风险] 每次任务都实例化 Producer 会增加约 100–300ms 的 TCP 握手开销** → 缓解：单次任务耗时 20–60 分钟。在 20 分钟任务末尾多花 300ms，占总时长的 0.025%——完全可以忽略不计。换来的可靠性收益（无陈旧连接、无 FD 泄漏、有界卡死时间）远大于这点开销。

- **[风险] kafka-python 在并发 Worker 中实例化即时 Producer 的线程安全性** → 缓解：Worker 的 `ThreadPoolExecutor(max_workers=1)` 保证同一时间只有一个任务在运行。即便将来增大 `max_workers`，`KafkaProducer` 的实例化也是线程安全的——每个线程会获得自己独立的 Producer 实例和独立的连接池。

- **[风险] 静默失败：Kafka 挂了好几天都没人发现，因为异常都被吞了** → 缓解：所有 Kafka 故障都以 `error` 级别记录完整异常信息。生产日志聚合系统（ELK/Loki）应对 `Kafka.*异常` 或 `Kafka.*failed` 日志行设置告警。现有的 `KAFKA_ENABLE=false` 配置也为不需要 Kafka 的环境提供了显式关闭开关，避免噪音。

- **[风险] 提案代码中的 `api_version=(0, 10, 1)` 参数可能与实际 Kafka Broker 版本不匹配** → 缓解：当前 `KafkaManager` 并未设置 `api_version`，依赖自动检测。重构后的代码也应省略 `api_version`，让 kafka-python 自动协商——除非在预发环境发现了特定的兼容性问题。

## 迁移方案

**部署**：本次变更是纯内部替换，无 Schema 或 API 变更。合并代码后重新构建 Worker Docker 镜像即可部署，无需与 API 或 Consumer 服务协调发布节奏。

**回滚**：如果即时 Producer 出现意外问题（如 kafka-python 的 bug 导致消息丢失），直接 revert 提交。旧的 `KafkaManager` 代码完全自包含，只需还原 `kafka_manager.py` 和 `worker.py` 的相关部分即可恢复。

**预发验证清单**（上线前必做）：
1. 跑一个成功的评审任务，确认 `task_completed` 事件到达 Kafka（通过 `kafka-console-consumer` 验证）。
2. 跑一个故意使用畸形文档的任务触发失败，确认 `task_failed` 事件到达 Kafka。
3. 在预发环境中 kill 掉 Kafka Broker，跑一个任务，确认：(a) MySQL 状态正确写入 `completed` 或 `failed`，(b) Worker 日志中记录了 Kafka 错误，(c) `_BUSY` 在 10 秒内释放，(d) Worker 立即接受下一个任务。
4. 重启 Kafka Broker，跑下一个任务，确认 Kafka 事件成功发布（自动恢复，无需重启 Worker）。
5. 连续跑 10 个任务，每次任务结束后检查 `lsof -p <worker_pid>`（或容器内执行 `ss -tnp`），确认 Kafka TCP 连接零残留。

## 待解决的问题

- `KAFKA_ENABLE=false` 配置是否应该在重构后的 `KafkaManager` 中保留？即时模式下，「Kafka 被禁用」和「即时发布失败」在行为上是等价的（都被优雅处理），这个开关是否还有独立存在的意义？
- 是否值得增加 Prometheus 计数器 `kafka_publish_attempts_total` / `kafka_publish_failures_total`，让静默失败更容易被发现，而不必依赖日志解析？
