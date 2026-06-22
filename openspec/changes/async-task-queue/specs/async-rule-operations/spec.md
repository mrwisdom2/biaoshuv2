## ADDED Requirements

### Requirement: Async rule sync endpoint
The `POST /api/v1/sync/rules` endpoint SHALL be asynchronous. The API SHALL create an `async_task` record, enqueue the task to the Redis queue, and return `200 OK` with `{"task_id": "...", "status": "pending"}`.

#### Scenario: Sync request returns immediately
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["technical"]}`
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule sync task submitted"}` within 100ms, without performing any Qdrant or BM25 operations

#### Scenario: Sync task processed by Worker
- **WHEN** the Worker dequeues a rule_sync task
- **THEN** the Worker SHALL execute the same sync logic (Qdrant sync + BM25 rebuild) that was previously synchronous, updating progress after each lib_type completes

### Requirement: Async full sync endpoint
The `POST /api/v1/rules/full-sync` endpoint SHALL be asynchronous. The API SHALL create an `async_task` record, enqueue the task, and return `200 OK`.

#### Scenario: Full sync request returns immediately
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with body `{"lib_type": "technical"}`
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Full sync task submitted"}`

#### Scenario: Full sync processed by Worker
- **WHEN** the Worker dequeues a rule_full_sync task
- **THEN** the Worker SHALL execute the external DB read → local table replace → Qdrant sync → BM25 rebuild pipeline

### Requirement: Async batch add endpoint
The `POST /api/v1/rules/add` endpoint SHALL be asynchronous. The API SHALL enqueue the batch add operation and return `200 OK`.

#### Scenario: Batch add request returns immediately
- **WHEN** a client sends `POST /api/v1/rules/add` with a batch of rules
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule add task submitted"}`

#### Scenario: Batch add processed by Worker
- **WHEN** the Worker dequeues a rule_add task
- **THEN** the Worker SHALL perform the three-write operation (MySQL insert + Qdrant upsert + BM25 rebuild) and update progress

### Requirement: Async batch update endpoint
The `POST /api/v1/rules/update` endpoint SHALL be asynchronous. The API SHALL enqueue the batch update operation and return `200 OK`.

#### Scenario: Batch update request returns immediately
- **WHEN** a client sends `POST /api/v1/rules/update` with updated rules
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule update task submitted"}`

### Requirement: Async batch delete endpoint
The `POST /api/v1/rules/delete` endpoint SHALL be asynchronous. The API SHALL enqueue the soft-delete operation and return `200 OK`.

#### Scenario: Batch delete request returns immediately
- **WHEN** a client sends `POST /api/v1/rules/delete` with rule IDs to delete
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule delete task submitted"}`

### Requirement: Async hard delete endpoint
The `POST /api/v1/rules/hard-delete` endpoint SHALL be asynchronous. The API SHALL enqueue the hard-delete operation and return `200 OK`.

#### Scenario: Hard delete request returns immediately
- **WHEN** a client sends `POST /api/v1/rules/hard-delete` with rule IDs
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Rule hard delete task submitted"}`

### Requirement: Async consistency repair endpoint
The `POST /api/v1/admin/consistency-repair` endpoint SHALL be asynchronous. The API SHALL enqueue the repair operation and return `200 OK`.

#### Scenario: Consistency repair request returns immediately
- **WHEN** a client sends `POST /api/v1/admin/consistency-repair`
- **THEN** the API SHALL return `200` with `{"task_id": "<uuid>", "status": "pending", "message": "Consistency repair task submitted"}`

### Requirement: Rule query endpoint remains synchronous
The `GET /api/v1/rules/query` endpoint SHALL remain synchronous since it is a lightweight read operation.

#### Scenario: Query returns results directly
- **WHEN** a client sends `GET /api/v1/rules/query?lib_type=technical`
- **THEN** the API SHALL return `200` with the query results directly, without creating an async task
