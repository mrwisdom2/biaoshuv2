## MODIFIED Requirements

### Requirement: Batch sync multiple rule libraries
The system SHALL accept `POST /api/v1/sync/rules` with a JSON body containing `lib_types: list[str]`. The endpoint SHALL be asynchronous: it SHALL create an `async_task` record with `task_type='rule_sync'`, enqueue the task to the Redis rule task queue, and return `200 OK` with `{"task_id": "...", "status": "pending"}`. The actual synchronization of each rule library from MySQL to Qdrant and BM25 SHALL be performed by the Worker process.

#### Scenario: Sync request returns 200 immediately
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["technical", "business"]}`
- **THEN** the system SHALL return `200 OK` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule sync task submitted"}` without performing any Qdrant or BM25 operations inline

#### Scenario: Worker processes sync task with progress
- **WHEN** the Worker dequeues a `rule_sync` task
- **THEN** the Worker SHALL sync each library sequentially, updating `progress` after each library completes, and store the aggregated result (overall_status, results array) in the task's `result` JSON field upon completion

#### Scenario: Empty lib_types array still rejected
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": []}`
- **THEN** the system SHALL return `422` (validation error from FastAPI `min_length=1` constraint) before creating any async task

### Requirement: Sync result details per library
The task `result` JSON field (queried via `GET /api/v1/tasks/{task_id}/status`) SHALL contain the same structure as the previous synchronous response: `overall_status`, `success_count`, `failed_count`, and a `results` array with per-library details.

#### Scenario: Completed task result structure
- **WHEN** a `rule_sync` task completes and the client queries `GET /api/v1/tasks/{task_id}/status`
- **THEN** the `result` field SHALL contain: `overall_status` (str), `success_count` (int), `failed_count` (int), and `results` array with entries containing `lib_type`, `status`, `message`, `rule_count`, `qdrant_count`, `bm25_count`

### Requirement: Overall status aggregation
The async task result SHALL include `overall_status`, `success_count`, and `failed_count` fields, computed identically to the previous synchronous implementation.

#### Scenario: All success in async result
- **WHEN** all libraries sync successfully in the Worker
- **THEN** the task `result.overall_status` SHALL be `"success"`, `result.failed_count` SHALL be `0`

#### Scenario: Partial failure in async result
- **WHEN** some libraries succeed and some fail in the Worker
- **THEN** the task `result.overall_status` SHALL be `"partial"`

#### Scenario: All failure in async result
- **WHEN** all libraries fail to sync in the Worker
- **THEN** the task `result.overall_status` SHALL be `"failed"`, `result.success_count` SHALL be `0`, and the task status SHALL be `failed`
