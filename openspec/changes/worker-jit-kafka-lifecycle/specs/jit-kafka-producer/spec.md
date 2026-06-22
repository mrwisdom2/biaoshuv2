## ADDED Requirements

### Requirement: Ephemeral producer instantiation per event
The system SHALL instantiate a fresh `KafkaProducer` instance for each task completion event. The producer SHALL be configured with `max_block_ms` no greater than 3000 milliseconds, `request_timeout_ms` no greater than 5000 milliseconds, and `retries` no greater than 2. No producer instance SHALL persist across multiple task events.

#### Scenario: Producer created on demand for a task_success event
- **WHEN** a review task completes successfully and the event broadcast phase begins
- **THEN** a new `KafkaProducer` instance is created with `max_block_ms=3000`, `request_timeout_ms=5000`, `retries=2`, used for exactly one `send()` call, and destroyed before the function returns

#### Scenario: Producer created on demand for a task_failed event
- **WHEN** a review task fails and the event broadcast phase begins
- **THEN** a new `KafkaProducer` instance is created with the same timeout parameters, used for exactly one `send()` call, and destroyed before the function returns

### Requirement: Mandatory flush before close sequence
Every ephemeral producer invocation SHALL execute the following sequence in strict order: `send()` → `flush(timeout=5)` → `future.get(timeout=5)` → `close(timeout=2)`. The `flush()` call MUST occur before `close()` to prevent buffered messages from being silently discarded. The `future.get()` call MUST occur after `flush()` to confirm broker acknowledgment.

#### Scenario: Successful event delivery follows the full sequence
- **WHEN** the Kafka broker is reachable and accepts the message
- **THEN** `send()` returns a future, `flush(timeout=5)` drains the buffer, `future.get(timeout=5)` returns `RecordMetadata`, and `close(timeout=2)` releases the connection — in that exact order

#### Scenario: flush prevents silent message loss
- **WHEN** `send()` places a message into the producer's internal buffer but `close()` would be called before the buffer is transmitted
- **THEN** `flush(timeout=5)` forces the buffer to be transmitted over the network before `close()` is invoked, ensuring the message is not silently discarded

### Requirement: Producer close guaranteed in finally block
The `close()` call for every ephemeral producer SHALL be placed inside a `finally` block that executes regardless of whether `send()`, `flush()`, or `future.get()` raised an exception. The `finally` block SHALL check `if producer is not None` before calling `close()`, and any exception raised by `close()` itself SHALL be caught and logged without propagating.

#### Scenario: Producer closed after successful delivery
- **WHEN** the full `send → flush → get` sequence completes without error
- **THEN** `close(timeout=2)` is called in the `finally` block and the TCP socket is released

#### Scenario: Producer closed after KafkaError during send
- **WHEN** `send()` raises a `KafkaError` (e.g., broker unreachable, topic unknown)
- **THEN** the exception is caught, logged, and `close(timeout=2)` is still invoked in the `finally` block to release the partially-opened connection

#### Scenario: Producer closed after timeout during flush
- **WHEN** `flush(timeout=5)` raises a timeout exception because the broker is slow
- **THEN** the exception is caught, logged, and `close(timeout=2)` is still invoked in the `finally` block

#### Scenario: close() exception does not propagate
- **WHEN** `close(timeout=2)` itself raises an exception (e.g., connection already dead)
- **THEN** the exception is caught inside the `finally` block, logged as a warning, and does not propagate to the caller

### Requirement: Kafka exceptions never propagate to caller
All `KafkaError` and general `Exception` instances raised during the ephemeral producer lifecycle (instantiation, send, flush, get, close) SHALL be caught and logged at `error` or `warning` level. The `publish_task_event` function SHALL complete normally (without raising) in all code paths, regardless of Kafka cluster health.

#### Scenario: Kafka cluster completely unreachable
- **WHEN** the Kafka broker is down and `KafkaProducer()` instantiation fails or `send()` raises `KafkaError`
- **THEN** the error is logged, no exception propagates to the calling task processing code, and the Worker's `is_busy` flag is released normally

#### Scenario: Unknown exception during Kafka publish
- **WHEN** an unexpected exception (not `KafkaError`) occurs during the producer lifecycle — e.g., `OSError`, `socket.error`
- **THEN** the exception is caught by a broad `except Exception` clause, logged, and does not affect the task's recorded database status or the Worker's readiness to accept the next task

### Requirement: Ephemeral producer reads bootstrap servers from environment
The ephemeral producer SHALL read `KAFKA_BOOTSTRAP_SERVERS` from the environment (or settings) at instantiation time, not at module load time. The default value SHALL be `10.220.100.26:9092` when the environment variable is unset.

#### Scenario: Custom bootstrap servers used
- **WHEN** `KAFKA_BOOTSTRAP_SERVERS=kafka:9092` is set in the environment
- **THEN** the ephemeral producer connects to `kafka:9092`

#### Scenario: Default bootstrap servers used when unset
- **WHEN** `KAFKA_BOOTSTRAP_SERVERS` is not set in the environment
- **THEN** the ephemeral producer connects to `10.220.100.26:9092`
