## 为什么要做这件事

当前的 `KafkaManager` 在 Worker 启动时初始化一个长驻的 `KafkaProducer`，并将其持有至整个进程生命周期结束。当 Kafka 集群不可用或出现瞬时网络抖动时，该 Producer 默认的 60 秒元数据阻塞超时（`max_block_ms=60000`）会导致 Worker 的 `finally` 清理路径卡死整整一分钟——延迟容器释放、阻碍 K8s 滚动更新，最严重的情况下还会持续泄漏文件描述符，直到容器耗尽 FD 配额后直接崩溃。此外，Kafka 故障与任务状态上报路径之间缺乏完整的异常隔离，一次 Kafka 抖动就可能把数据库中已成功计算的任务结果覆盖为 `FAILED`。

解决方案是用 **JIT（即时）短连接 Producer** 模式替换长驻 Producer：在任务结束的瞬间，临时拉起一个全新的 Producer，配置严格的亚 5 秒超时参数，执行一次 `send → flush → close` 闭环后立即销毁。这彻底消除了持久连接状态，将 Kafka 导致的最坏情况卡死时间压缩到 5 秒以内，并干净利落地将「真理落库」（HTTP/DB）阶段与「事件广播」（Kafka）阶段解耦——Kafka 的任何动荡都永远无法污染数据库中的权威任务状态。

## 有哪些具体变更

- **从 `KafkaManager.__init__` 中移除长驻 KafkaProducer**：`KafkaManager` 不再在 Worker 整个生命周期内持有一个持久化的 Producer 实例。
- **引入即时短连接的 `publish_event()` 方法**：每次调用时临时实例化一个全新的 `KafkaProducer`，配置 `max_block_ms=3000`、`request_timeout_ms=5000`、`retries=2`，在严格的 `try/finally` 块中执行 `send() → flush(timeout=5) → future.get(timeout=5) → close(timeout=2)`，并吞没所有 Kafka 相关异常（仅记录日志）。
- **将 Worker 任务生命周期重构为三个彻底解耦的阶段**：(1) 计算阶段——Pipeline 执行，期间不存在任何 Kafka 连接；(2) 真理落库阶段——通过 HTTP 回调或直接写 DB 将最终状态持久化到 MySQL；(3) 事件广播阶段——在隔离的 `finally` 块中执行即时 Kafka 发布，该块不允许向状态释放逻辑传播任何异常。
- **强制执行异常隔离边界**：所有 Kafka 相关代码路径都必须被 `except Exception` 块包裹，只记录日志并吞没异常——任何 Kafka 异常都不得逃逸到调用方，不得影响 `_BUSY` 标志的释放。
- **为即时 Producer 生命周期补充单元测试**：验证 `flush()` 一定在 `close()` 之前调用、`send()` 期间发生的异常不会向上传播、`close()` 在所有代码路径（成功、KafkaError、未知异常）中都被调用。

## 能力清单

### 新增能力

- `jit-kafka-producer`：定义即时 Producer 的函数契约——实例化参数、强制的 `send → flush → get → close` 执行序列、超时上界、以及防止 Kafka 故障影响业务状态的异常隔离边界。
- `worker-lifecycle-phase-isolation`：定义 Worker 任务的三阶段生命周期（计算 → 真理落库 → 事件广播），以及「事件广播阶段绝不允许向真理落库或 `_BUSY` 释放路径传播异常」这条不变量。

### 修改的能力

- `kafka-service`：现有 spec 中「Worker 通过 Docker 服务名连接 Kafka」和「Kafka 连接故障不阻塞 Worker」两条需求描述的是长驻 Producer 模型。这两条需求将被修订为即时 Producer 模式——Worker 不再「启动时连接」，而是每次任务完成事件时建立临时连接，用有界的超时参数替换原来无界的默认值。

## 影响范围

- **`worker.py`**：`_process_task` 和 `_process_diagnosis_task` 方法将被重构，把 DB 状态更新步骤与 Kafka 发布步骤分离。`_kafka_manager` 字段可能保留，也可能被替换为直接调用新的即时函数，取决于设计阶段的最终决策。
- **`app/infrastructure/messaging/kafka_manager.py`**：将被重构——要么整个类被模块级 `publish_task_event()` 函数替换，要么保留类但其 `__init__` 和 `publish_event` 方法被改写为内部使用即时模式。
- **`tests/test_unit/test_kafka_manager.py`**：针对长驻 Producer 模式的现有测试将被替换为覆盖即时生命周期的测试（flush-before-close 不变量、异常吞没、超时参数验证）。
- **无 API 或数据库 Schema 变更**：本次变更完全局限在 Worker 进程内部。对外契约（MySQL 中的任务状态、Kafka topic 上的消息结构）保持不变。
- **Kafka 客户端依赖**：`kafka-python` 版本无需变更；现有依赖已支持所有必需参数（`max_block_ms`、`request_timeout_ms`）。
- **K8s / Docker**：无需部署变更。更严格的超时参数会改善滚动更新响应速度（最坏情况从原来的 60 秒降至 5 秒）。
