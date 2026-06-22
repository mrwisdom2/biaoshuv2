## ADDED Requirements

### Requirement: Task status query endpoint
The system SHALL provide `GET /api/v1/tasks/{task_id}/status` to query the current status and progress of any async task. The response SHALL include `task_id`, `task_type`, `status`, `progress`, `total`, `progress_percent`, and `result` or `error_message`.

#### Scenario: Query pending task
- **WHEN** a client sends `GET /api/v1/tasks/{task_id}/status` for a task with status `pending`
- **THEN** the system SHALL return `200` with `{"task_id": "...", "task_type": "rule_sync", "status": "pending", "progress": 0, "total": 819, "progress_percent": 0.0}`

#### Scenario: Query processing task with progress
- **WHEN** a client sends `GET /api/v1/tasks/{task_id}/status` for a task that has processed 200 of 819 items
- **THEN** the system SHALL return `200` with `{"task_id": "...", "status": "processing", "progress": 200, "total": 819, "progress_percent": 24.4}`

#### Scenario: Query completed task
- **WHEN** a client sends `GET /api/v1/tasks/{task_id}/status` for a completed task
- **THEN** the system SHALL return `200` with `{"task_id": "...", "status": "completed", "progress": 819, "total": 819, "progress_percent": 100.0, "result": {...}}`

#### Scenario: Query failed task
- **WHEN** a client sends `GET /api/v1/tasks/{task_id}/status` for a failed task
- **THEN** the system SHALL return `200` with `{"task_id": "...", "status": "failed", "error_message": "..."}`

#### Scenario: Query non-existent task
- **WHEN** a client sends `GET /api/v1/tasks/{task_id}/status` with an unknown task_id
- **THEN** the system SHALL return `404` with `{"error": "Task not found"}`

### Requirement: Progress percentage calculation
The `progress_percent` field SHALL be calculated as `(progress / total) * 100` rounded to one decimal place. When `total` is 0, `progress_percent` SHALL be `0.0`.

#### Scenario: Progress percentage with zero total
- **WHEN** a task has `total: 0` (e.g., empty rule library)
- **THEN** `progress_percent` SHALL be `0.0` to avoid division by zero

#### Scenario: Progress percentage precision
- **WHEN** a task has `progress: 1` and `total: 3`
- **THEN** `progress_percent` SHALL be `33.3`

### Requirement: Task list query endpoint
The system SHALL provide `GET /api/v1/tasks` to list async tasks with optional filtering by `task_type` and `status`, ordered by `created_at` descending, with pagination.

#### Scenario: List all tasks
- **WHEN** a client sends `GET /api/v1/tasks`
- **THEN** the system SHALL return the most recent 50 tasks ordered by `created_at` descending

#### Scenario: Filter by task type
- **WHEN** a client sends `GET /api/v1/tasks?task_type=rule_sync`
- **THEN** the system SHALL return only tasks of type `rule_sync`

#### Scenario: Filter by status
- **WHEN** a client sends `GET /api/v1/tasks?status=processing`
- **THEN** the system SHALL return only tasks with status `processing`

### Requirement: Task progress fast-read from Redis cache
The task status query endpoint SHALL first attempt to read progress from the Redis cache (`task_progress:{task_id}`). On cache miss, it SHALL fall back to MySQL and repopulate the cache.

#### Scenario: Cache hit returns fast response
- **WHEN** the Redis cache contains progress data for the requested task_id
- **THEN** the system SHALL return the response using cached data without querying MySQL

#### Scenario: Cache miss triggers MySQL read
- **WHEN** the Redis cache does not contain data for the requested task_id
- **THEN** the system SHALL query MySQL, return the result, and write the data to the Redis cache with a 24-hour TTL
