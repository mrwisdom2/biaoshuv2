## MODIFIED Requirements

### Requirement: Worker connects to Kafka via Docker service name
The Worker SHALL connect to the Kafka broker at the address specified by `KAFKA_BOOTSTRAP_SERVERS` (default: `kafka:9092` in Docker Compose, `10.220.100.26:9092` in bare-metal/on-prem environments). The Worker SHALL NOT maintain a persistent Kafka producer across its entire lifetime. Instead, it SHALL instantiate an ephemeral `KafkaProducer` at the moment each task completion event needs to be published, and SHALL destroy that producer immediately after the single send operation completes.

#### Scenario: Worker publishes task_completed event to Kafka
- **WHEN** a review task completes successfully
- **THEN** an ephemeral `KafkaProducer` is instantiated with `max_block_ms=3000` and `request_timeout_ms=5000`, sends a message to topic `topic_review_events` (or `task_success`) on the configured bootstrap servers, flushes, confirms acknowledgment, and is closed — all within a single function invocation

#### Scenario: Worker publishes task_failed event to Kafka
- **WHEN** a review task fails
- **THEN** an ephemeral `KafkaProducer` is instantiated with the same parameters, sends a failure event, flushes, confirms acknowledgment, and is closed within a single function invocation

### Requirement: Kafka connection failure does not block Worker
If the Kafka broker is unreachable at the moment a task completion event is published, the ephemeral producer SHALL fail within `max_block_ms` (3 seconds) plus `request_timeout_ms` (5 seconds) — a hard upper bound of 8 seconds total. The failure SHALL be logged at `error` level and SHALL NOT affect: (a) the task status already written to MySQL, (b) the `is_busy` flag release, or (c) the Worker's ability to accept the next task. No Kafka-related exception SHALL propagate beyond the event broadcast function.

#### Scenario: Kafka unavailable at task completion
- **WHEN** a task completes and the ephemeral producer attempts to connect to an unreachable Kafka broker
- **THEN** the producer instantiation fails within 3 seconds (`max_block_ms=3000`), the error is logged, and the Worker releases `is_busy` and accepts the next task without delay

#### Scenario: Kafka becomes unreachable mid-send
- **WHEN** the ephemeral producer successfully connects but the broker drops the connection during `send()` or `flush()`
- **THEN** the error is caught within 5 seconds (`request_timeout_ms=5000`), logged, the producer is closed in `finally`, and no exception propagates to the task processing code

#### Scenario: No persistent producer to become stale
- **WHEN** the Kafka broker experiences an outage lasting hours and then recovers
- **THEN** the Worker does not hold a stale long-lived producer that failed during the outage — each new task event creates a fresh producer with current metadata, so recovery is automatic with no Worker restart required

## REMOVED Requirements

### Requirement: Worker connects to Kafka on startup with persistent producer
**Reason**: The long-lived producer pattern is the root cause of the 60-second metadata hang, file descriptor leaks, and stale-connection-after-outage issues that this change resolves.
**Migration**: The `KafkaManager.__init__` no longer instantiates a `KafkaProducer` at startup. The `KafkaManager.close()` method no longer needs to flush and close a persistent producer. The Kafka dependency is invoked only inside the ephemeral `publish_task_event()` function at task completion time.
