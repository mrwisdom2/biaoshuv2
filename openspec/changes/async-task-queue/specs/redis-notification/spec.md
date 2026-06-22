## ADDED Requirements

### Requirement: Redis List queue for rule tasks
In addition to the existing Pub/Sub notification channel, the `RedisManager` SHALL support Redis List operations for the rule task queue. It SHALL provide `enqueue(queue_key, task_id)` using `LPUSH` and `dequeue(queue_key, timeout)` using `BRPOP`.

#### Scenario: Enqueue a rule task
- **WHEN** `RedisManager.enqueue("rule_task_queue", "task-123")` is called
- **THEN** the task_id SHALL be pushed to the left of the Redis List `rule_task_queue`

#### Scenario: Dequeue with blocking wait
- **WHEN** `RedisManager.dequeue("rule_task_queue", timeout=5)` is called and the queue is empty
- **THEN** the method SHALL block for up to 5 seconds waiting for an item, returning the task_id when one arrives or `None` on timeout

#### Scenario: Dequeue returns immediately when queue has items
- **WHEN** `RedisManager.dequeue("rule_task_queue", timeout=5)` is called and the queue contains items
- **THEN** the method SHALL return the task_id immediately without blocking

### Requirement: Redis Hash for task progress caching
The `RedisManager` SHALL support Redis Hash operations for caching task progress. It SHALL provide `set_task_progress(task_id, data)` using `HSET` + `EXPIRE` and `get_task_progress(task_id)` using `HGETALL`.

#### Scenario: Set task progress with TTL
- **WHEN** `RedisManager.set_task_progress("task-123", {"status": "processing", "progress": 50, "total": 100})` is called
- **THEN** the data SHALL be stored in Redis Hash `task_progress:task-123` with a 24-hour TTL

#### Scenario: Get task progress from cache
- **WHEN** `RedisManager.get_task_progress("task-123")` is called and the key exists
- **THEN** the method SHALL return the cached progress data as a dictionary

#### Scenario: Get task progress on cache miss
- **WHEN** `RedisManager.get_task_progress("task-999")` is called and the key does not exist
- **THEN** the method SHALL return `None`

### Requirement: Queue key configurable via environment
The Redis queue key SHALL be configurable via the `REDIS_QUEUE_KEY` environment variable with default value `rule_task_queue`.

#### Scenario: Default queue key
- **WHEN** `REDIS_QUEUE_KEY` is not set in the environment
- **THEN** the system SHALL use `rule_task_queue` as the Redis List key for rule tasks

#### Scenario: Custom queue key
- **WHEN** `REDIS_QUEUE_KEY=custom_queue` is set in the environment
- **THEN** the system SHALL use `custom_queue` as the Redis List key for rule tasks
