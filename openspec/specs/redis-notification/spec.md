### Requirement: Redis service in Docker Compose
docker-compose.yml SHALL include a `redis` service using the `redis:7-alpine` image, exposed on port 6379, with a named volume `redis_data` for persistence. The `api` and `worker` services SHALL declare `depends_on` with `condition: service_healthy` on redis.

#### Scenario: Redis container starts healthy
- **WHEN** `docker compose up -d` is executed
- **THEN** the redis container starts, passes its healthcheck, and both api and worker containers start after redis is healthy

### Requirement: Redis connection configuration
The system SHALL read Redis connection parameters from environment variables: `REDIS_HOST` (default: `redis`), `REDIS_PORT` (default: `6379`), `REDIS_PASSWORD` (default: empty), `REDIS_CHANNEL` (default: `task_notifications`).

#### Scenario: Default configuration
- **WHEN** no Redis environment variables are set
- **THEN** the system connects to `redis:6379` with no password and subscribes to channel `task_notifications`

### Requirement: RedisManager infrastructure component
A new `RedisManager` class SHALL be created in `app/infrastructure/messaging/redis_manager.py`. It SHALL provide `publish(channel, message)` and `subscribe(channel)` methods, and handle connection lifecycle (connect, close, auto-reconnect on subscribe).

#### Scenario: Publish task notification
- **WHEN** `RedisManager.publish("task_notifications", {"task_id": "abc-123"})` is called
- **THEN** the message is published to the Redis channel and all subscribers receive it

#### Scenario: Subscribe and receive notification
- **WHEN** `RedisManager.subscribe("task_notifications")` is called
- **THEN** the method blocks until a message arrives and returns the parsed message payload

### Requirement: API publishes task notification on submit
After `POST /review/submit` successfully inserts a task record into MySQL, the API SHALL dispatch the task to the Worker via HTTP POST to `http://{WORKER_HOST}:{WORKER_HTTP_PORT}/tasks/dispatch` containing the `task_id`. Redis PUB/SUB notification for review task dispatch is no longer used.

#### Scenario: Task submission triggers HTTP dispatch
- **WHEN** a user calls `POST /review/submit` with a valid document
- **THEN** the task is inserted into MySQL with status 'pending' AND an HTTP POST request containing the task_id is sent to the Worker dispatch endpoint

#### Scenario: HTTP dispatch failure does not block task submission
- **WHEN** the task is successfully inserted into MySQL but HTTP dispatch fails
- **THEN** the API still returns a success response with the task_id (the task remains in pending state in MySQL)

### Requirement: Worker receives tasks via HTTP dispatch
The Worker SHALL receive review tasks via the HTTP dispatch endpoint (`POST /tasks/dispatch`) instead of Redis PUB/SUB subscription. The Worker's main loop SHALL dequeue tasks from an internal queue populated by the HTTP handler.

#### Scenario: Worker claims task on HTTP dispatch
- **WHEN** an HTTP dispatch request arrives with a valid task_id
- **THEN** the Worker enqueues the task_id and begins processing after the current task completes

#### Scenario: Multiple workers and task safety
- **WHEN** multiple Worker instances are running and an HTTP dispatch is sent to one
- **THEN** only the targeted Worker processes the task (no contention via Redis PUB/SUB)
