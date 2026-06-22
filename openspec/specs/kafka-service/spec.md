## Requirements

### Requirement: Kafka service in Docker Compose (KRaft mode)
docker-compose.yml SHALL include a `kafka` service using the `bitnami/kafka` image in KRaft mode (no Zookeeper required), exposed on port 9092. The `worker` service SHALL declare `depends_on` with `condition: service_healthy` on kafka. The service SHALL use a named volume `kafka_data` for persistence.

#### Scenario: Kafka container starts healthy
- **WHEN** `docker compose up -d` is executed
- **THEN** the kafka container starts in KRaft mode, passes its healthcheck, and the worker container starts after kafka is healthy

#### Scenario: Kafka data persists across restarts
- **WHEN** the kafka container is restarted
- **THEN** the `kafka_data` volume retains topic data and consumer offsets

### Requirement: Kafka healthcheck configured
The kafka service SHALL have a healthcheck that verifies the broker is accepting connections on port 9092, with interval 15s, timeout 10s, retries 5, and start_period 30s.

#### Scenario: Kafka healthcheck passes when broker is ready
- **WHEN** the kafka broker is accepting connections
- **THEN** the healthcheck exits with code 0 and the container is marked healthy

### Requirement: Worker connects to Kafka via Docker service name
The `.env` file SHALL set `KAFKA_BOOTSTRAP_SERVERS=kafka:9092` (using the docker-compose service name) and `KAFKA_ENABLE=true`. The existing `KafkaManager` in `worker.py` SHALL connect to this address on startup and publish events.

#### Scenario: Worker publishes task_completed event to Kafka
- **WHEN** a review task completes successfully
- **THEN** `KafkaManager.publish_event("task_completed", {...})` sends a message to topic `topic_review_events` on `kafka:9092`

#### Scenario: Worker publishes task_failed event to Kafka
- **WHEN** a review task fails
- **THEN** `KafkaManager.publish_event("task_failed", {...})` sends a message to topic `topic_review_events` on `kafka:9092`

### Requirement: Kafka connection failure does not block Worker
If Kafka connection fails on startup or event publishing fails, the `KafkaManager` SHALL log a warning and continue operating without blocking task processing. The existing graceful degradation behavior (setting `_enabled = False` on init failure) SHALL be preserved.

#### Scenario: Kafka unavailable at Worker startup
- **WHEN** the Kafka broker is unreachable when the Worker starts
- **THEN** the Worker logs a warning, sets Kafka to disabled, and continues processing tasks without Kafka event publishing

#### Scenario: Kafka becomes unavailable during operation
- **WHEN** Kafka connection is lost after Worker startup
- **THEN** event publishing failures are logged as warnings, and task processing continues normally
