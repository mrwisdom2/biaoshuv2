## 1. Database Schema

- [x] 1.1 Add `async_task` table DDL to `schema.sql` with columns: id, task_id (VARCHAR(64) UNIQUE), task_type, status, progress, total, params (JSON), result (JSON), error_message, created_at, updated_at, and indexes on status and task_type
- [x] 1.2 Add migration logic or ensure the table is created on application startup if not exists

## 2. Redis Infrastructure Extensions

- [x] 2.1 Add `REDIS_QUEUE_KEY` environment variable (default: `rule_task_queue`) to `app/core/config.py`
- [x] 2.2 Add `enqueue(queue_key, task_id)` method to `RedisManager` using `LPUSH`
- [x] 2.3 Add `dequeue(queue_key, timeout)` method to `RedisManager` using `BRPOP` with configurable timeout
- [x] 2.4 Add `set_task_progress(task_id, data)` method to `RedisManager` using `HSET` + `EXPIRE` (24h TTL)
- [x] 2.5 Add `get_task_progress(task_id)` method to `RedisManager` using `HGETALL`
- [x] 2.6 Ensure RedisManager connection handles both Pub/Sub and List/Hash operations on the same connection pool

## 3. Data Access Layer — AsyncTaskDAO

- [x] 3.1 Create `app/infrastructure/db/async_task_dao.py` with `AsyncTaskDAO` class following the existing DAO pattern
- [x] 3.2 Implement `create(task_id, task_type, params, total)` — insert new task with status=pending
- [x] 3.3 Implement `update_status(task_id, status, error_message=None)` — update status and error_message
- [x] 3.4 Implement `update_progress(task_id, progress)` — update progress and updated_at atomically
- [x] 3.5 Implement `complete(task_id, result)` — set status=completed, progress=total, store result JSON
- [x] 3.6 Implement `fail(task_id, error_message)` — set status=failed, store error details
- [x] 3.7 Implement `get_by_task_id(task_id)` — return full task record or None
- [x] 3.8 Implement `list_tasks(task_type=None, status=None, limit=50, offset=0)` — filtered paginated query

## 4. Task Queue Service Layer

- [x] 4.1 Create `app/core/task_queue.py` with `TaskQueueService` class that orchestrates task creation, enqueue, and progress tracking
- [x] 4.2 Implement `submit_task(task_type, params, total=0)` — generate UUID task_id, create DAO record, enqueue to Redis, update Redis progress cache, return task_id
- [x] 4.3 Implement `get_task_status(task_id)` — read from Redis cache first, fall back to MySQL on cache miss, repopulate cache
- [x] 4.4 Implement `list_tasks(task_type, status, limit, offset)` — delegate to DAO with progress_percent calculation
- [x] 4.5 Implement `update_task_progress(task_id, progress)` — update both Redis cache and MySQL via DAO

## 5. Worker — Rule Task Processing Thread

- [x] 5.1 Add a new thread in `worker.py` that runs the rule task dequeue loop alongside the existing review Pub/Sub loop
- [x] 5.2 Implement rule task dispatch logic: dequeue task_id → read task record from MySQL → route to handler based on task_type
- [x] 5.3 Implement `handle_rule_sync(task_id, params)` — execute Qdrant sync + BM25 rebuild per lib_type with progress updates after each library
- [x] 5.4 Implement `handle_rule_full_sync(task_id, params)` — execute external DB read → local clear → bulk insert → Qdrant sync → BM25 rebuild with progress updates
- [x] 5.5 Implement `handle_rule_add(task_id, params)` — execute MySQL insert + Qdrant upsert + BM25 rebuild with progress updates
- [x] 5.6 Implement `handle_rule_update(task_id, params)` — execute MySQL update + Qdrant overwrite + BM25 rebuild with progress updates
- [x] 5.7 Implement `handle_rule_delete(task_id, params)` — execute MySQL soft-delete + Qdrant delete + BM25 rebuild with progress updates
- [x] 5.8 Implement `handle_rule_hard_delete(task_id, params)` — execute MySQL hard-delete + Qdrant delete + BM25 rebuild with progress updates
- [x] 5.9 Implement `handle_consistency_repair(task_id, params)` — execute consistency check and repair with progress updates
- [x] 5.10 Ensure graceful shutdown stops both the review Pub/Sub loop and the rule task dequeue loop cleanly

## 6. API Endpoint Changes — Async Rule Operations

- [x] 6.1 Modify `POST /api/v1/sync/rules` in `app/api/router.py` to call `TaskQueueService.submit_task('rule_sync', params)` and return 200
- [x] 6.2 Modify `POST /api/v1/rules/full-sync` to call `TaskQueueService.submit_task('rule_full_sync', params)` and return 200
- [x] 6.3 Modify `POST /api/v1/rules/add` to call `TaskQueueService.submit_task('rule_add', params)` and return 200
- [x] 6.4 Modify `POST /api/v1/rules/update` to call `TaskQueueService.submit_task('rule_update', params)` and return 200
- [x] 6.5 Modify `POST /api/v1/rules/delete` to call `TaskQueueService.submit_task('rule_delete', params)` and return 200
- [x] 6.6 Modify `POST /api/v1/rules/hard-delete` to call `TaskQueueService.submit_task('rule_hard_delete', params)` and return 200
- [x] 6.7 Modify `POST /api/v1/admin/consistency-repair` to call `TaskQueueService.submit_task('consistency_repair', params)` and return 200
- [x] 6.8 Keep `GET /api/v1/rules/query` synchronous (no change needed)

## 7. API Endpoint Changes — Task Progress Query

- [x] 7.1 Add `GET /api/v1/tasks/{task_id}/status` endpoint — return task status, progress, total, progress_percent, result/error_message; 404 if task not found
- [x] 7.2 Add `GET /api/v1/tasks` endpoint — list tasks with optional filters (task_type, status), pagination, ordered by created_at desc
- [x] 7.3 Add response schema models for task status and task list responses

## 8. Initialization and Wiring

- [x] 8.1 Initialize `TaskQueueService` in `main.py` with shared RedisManager and database pool, inject into API route dependencies
- [x] 8.2 Initialize `AsyncTaskDAO` in Worker with shared database pool
- [x] 8.3 Wire `TaskQueueService` into router endpoints (pass as dependency or module-level singleton)

## 9. Testing and Verification

- [ ] 9.1 Add unit tests for `AsyncTaskDAO` CRUD operations
- [ ] 9.2 Add unit tests for `RedisManager` queue operations (enqueue/dequeue/progress cache)
- [ ] 9.3 Add integration test: submit async rule sync → verify 200 response → poll task status → verify completed
- [ ] 9.4 Add integration test: submit async full sync → verify 200 response → poll task status → verify completed
- [ ] 9.5 Verify Worker processes rule tasks without blocking review task processing
- [ ] 9.6 Verify Redis cache miss falls back to MySQL correctly
- [ ] 9.7 Verify 404 response for non-existent task_id on status query
