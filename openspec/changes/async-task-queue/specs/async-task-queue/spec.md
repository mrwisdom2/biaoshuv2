## ADDED Requirements

### Requirement: Async task database table
The system SHALL maintain an `async_task` MySQL table to persist the state of all asynchronous operations. The table SHALL contain: `task_id` (VARCHAR(64), unique), `task_type` (VARCHAR(32)), `status` (VARCHAR(16): pending/processing/completed/failed), `progress` (INT), `total` (INT), `params` (JSON), `result` (JSON), `error_message` (TEXT), `created_at` (DATETIME), `updated_at` (DATETIME).

#### Scenario: Table created on migration
- **WHEN** the database migration is applied
- **THEN** the `async_task` table SHALL exist with indexes on `status` and `task_type` columns

#### Scenario: Task record inserted with unique task_id
- **WHEN** a new async task is created with a UUID task_id
- **THEN** the system SHALL insert a record with status `pending` and the task_id SHALL be globally unique

### Requirement: Redis List-based task queue
The system SHALL use a Redis List as a task queue, using `LPUSH` to enqueue tasks and `BRPOP` to dequeue tasks. The queue key SHALL be configurable via the `REDIS_QUEUE_KEY` environment variable with default value `rule_task_queue`.

#### Scenario: Task enqueued via LPUSH
- **WHEN** the API submits an async rule operation
- **THEN** the system SHALL `LPUSH` the task_id onto the configured Redis List key

#### Scenario: Task dequeued via BRPOP
- **WHEN** the Worker is waiting for tasks
- **THEN** the system SHALL `BRPOP` from the Redis List with a configurable timeout, blocking until a task arrives or the timeout expires

#### Scenario: FIFO ordering preserved
- **WHEN** three tasks are enqueued in order A, B, C
- **THEN** the Worker SHALL dequeue them in order A, B, C

### Requirement: Async task lifecycle state machine
Each async task SHALL follow the state machine: `pending` → `processing` → `completed` | `failed`. State transitions SHALL be persisted to MySQL.

#### Scenario: Task claimed and processed
- **WHEN** the Worker dequeues a task_id from the Redis queue
- **THEN** the system SHALL update the task status from `pending` to `processing` in MySQL before beginning work

#### Scenario: Task completes successfully
- **WHEN** the task processing finishes without errors
- **THEN** the system SHALL update status to `completed`, set `progress` equal to `total`, and store the result in the `result` JSON field

#### Scenario: Task fails with error
- **WHEN** the task processing encounters an error
- **THEN** the system SHALL update status to `failed` and store the error details in `error_message`

### Requirement: Redis progress cache
The system SHALL cache task progress in a Redis Hash (`task_progress:{task_id}`) for fast reads, with MySQL as the source of truth. The Redis cache SHALL have a TTL of 24 hours.

#### Scenario: Progress updated in both Redis and MySQL
- **WHEN** the Worker processes items within a task (e.g., syncing rule 50 of 819)
- **THEN** the system SHALL update `progress` in both the Redis Hash and the MySQL `async_task` record

#### Scenario: Redis cache miss falls back to MySQL
- **WHEN** a progress query hits a Redis cache miss (TTL expired or key absent)
- **THEN** the system SHALL read the progress from MySQL and repopulate the Redis cache

### Requirement: AsyncTaskDAO data access layer
The system SHALL provide an `AsyncTaskDAO` class for CRUD operations on the `async_task` table, following the existing DAO pattern used by `RuleDAO` and `ReviewTaskDAO`.

#### Scenario: Create task record
- **WHEN** `AsyncTaskDAO.create(task_id, task_type, params, total)` is called
- **THEN** a new record SHALL be inserted with status `pending`

#### Scenario: Update task progress
- **WHEN** `AsyncTaskDAO.update_progress(task_id, progress)` is called
- **THEN** the `progress` and `updated_at` fields SHALL be updated atomically

#### Scenario: Get task by task_id
- **WHEN** `AsyncTaskDAO.get_by_task_id(task_id)` is called
- **THEN** the full task record SHALL be returned, or `None` if not found
