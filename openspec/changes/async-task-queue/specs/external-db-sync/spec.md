## MODIFIED Requirements

### Requirement: External sync triggered by manual API call
The external database sync SHALL be triggered manually via `POST /api/v1/rules/full-sync`. The endpoint SHALL be asynchronous: it SHALL create an `async_task` record with `task_type='rule_full_sync'`, enqueue the task to the Redis rule task queue, and return `200 OK` with `{"task_id": "...", "status": "pending"}`. The actual full replace sync (external DB read → local table clear → bulk insert → Qdrant sync → BM25 rebuild) SHALL be performed by the Worker process.

#### Scenario: Full sync returns 200 immediately
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with body `{"lib_type": "technical"}`
- **THEN** the system SHALL return `200 OK` with `{"task_id": "<uuid>", "status": "pending", "message": "Full sync task submitted"}` without connecting to the external database or modifying local tables

#### Scenario: Worker processes full sync task
- **WHEN** the Worker dequeues a `rule_full_sync` task
- **THEN** the Worker SHALL: (1) connect to the external database, (2) read all rules from the configured external table, (3) clear the local table, (4) bulk insert all external rules, (5) sync to Qdrant, (6) rebuild BM25, and (7) update the task status and result

#### Scenario: Invalid lib_type rejected before async submission
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with an invalid `lib_type`
- **THEN** the system SHALL return HTTP `400` with an error message without creating an async task

### Requirement: Replace strategy — clear local then full import
The Worker SHALL execute the replace strategy asynchronously: physically clear the local rule table first, then bulk import all rules from the external table, followed by Qdrant sync and BM25 rebuild.

#### Scenario: Successful async full replace sync
- **WHEN** the Worker processes a `rule_full_sync` task for lib_type `technical`
- **THEN** the Worker SHALL complete the full pipeline and set the task `result` to `{"lib_type": "technical", "rule_count": N, "status": "success"}`

#### Scenario: External table has no data in async flow
- **WHEN** the Worker processes a `rule_full_sync` task and the external table is empty
- **THEN** the Worker SHALL still clear the local table, skip the import, and set the task `result` to indicate 0 rules synced with status `success`

#### Scenario: External sync failure in async flow
- **WHEN** the Worker encounters an error during the import step
- **THEN** the Worker SHALL set the task status to `failed` and store the error details in `error_message`
