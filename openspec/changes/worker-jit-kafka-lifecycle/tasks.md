## 1. Refactor KafkaManager to ephemeral producer pattern

- [x] 1.1 Remove `KafkaProducer` instantiation from `KafkaManager.__init__`. Store only configuration: `bootstrap_servers`, `topic`, `enabled` flag. Do NOT create a producer at init time.
- [x] 1.2 Rewrite `KafkaManager.publish_event()` to instantiate a fresh `KafkaProducer` per call with `max_block_ms=3000`, `request_timeout_ms=5000`, `retries=2`, `value_serializer=json.dumps(...).encode('utf-8')`. Execute the strict sequence: `send()` → `flush(timeout=5)` → `future.get(timeout=5)`.
- [x] 1.3 Wrap the entire producer lifecycle inside `publish_event()` in a `try/except KafkaError` + `except Exception` block. All exceptions MUST be logged and swallowed — nothing propagates to the caller.
- [x] 1.4 Place `producer.close(timeout=2)` inside a `finally` block. The `finally` block MUST check `if producer is not None` before calling `close()`, and MUST catch any exception from `close()` itself (log as warning, do not propagate).
- [x] 1.5 Remove the `api_version=(0, 10, 1)` parameter from producer instantiation (let kafka-python auto-negotiate with the broker, matching the current behavior).
- [x] 1.6 Convert `KafkaManager.close()` to a no-op that logs a debug message ("Kafka ephemeral manager — no persistent producer to close"). Retain the method signature so `ReviewWorker._shutdown()` requires no changes.

## 2. Restructure Worker task lifecycle into three phases

- [x] 2.1 Refactor `_process_task` in `worker.py`: move the `self._kafka_manager.publish_event("task_completed", ...)` and `self._kafka_manager.publish_event("task_failed", ...)` calls out of the inner `try`/`except` blocks and into the outer `finally` block, wrapped in their own nested `try/except Exception`.
- [x] 2.2 Ensure Phase 2 (truth persistence — `ReviewTaskDAO.update_status`) always executes before Phase 3 (event broadcast). The DB write MUST be inside the inner `try`/`except`, the Kafka publish MUST be inside the outer `finally`.
- [x] 2.3 Introduce a `status` variable (defaulting to `"failed"`) and an `event_payload` dict at the top of `_process_task`, updated to `"completed"` only after the successful DB write. Pass both to the Kafka publish call in `finally`.
- [x] 2.4 Apply the identical three-phase restructuring to `_process_diagnosis_task` — move Kafka publish (currently absent, add it) into the outer `finally` with nested `try/except Exception`.
- [x] 2.5 Verify that `_run_pipeline_in_thread`'s existing `finally: _BUSY = False` block still executes correctly after the restructuring — it is the outermost `finally` and must run after all three phases.

## 3. Update unit tests

- [x] 3.1 Replace existing tests in `tests/test_unit/test_kafka_manager.py` that verify long-lived producer behavior (init at startup, close at shutdown) with tests for the ephemeral pattern.
- [x] 3.2 Add test: `test_publish_event_creates_and_destroys_producer` — verify that `KafkaProducer` is instantiated exactly once per `publish_event()` call and that `close()` is called exactly once, using `unittest.mock.patch` on `kafka.KafkaProducer`.
- [x] 3.3 Add test: `test_flush_called_before_close` — verify call order: `send` → `flush` → `close` using `mock.call_args_list` on the mocked producer instance.
- [x] 3.4 Add test: `test_close_called_on_kafka_error` — mock `send()` to raise `KafkaError`, verify that `close()` is still called (the `finally` invariant).
- [x] 3.5 Add test: `test_close_called_on_flush_timeout` — mock `flush()` to raise `Exception("flush timeout")`, verify that `close()` is still called.
- [x] 3.6 Add test: `test_exception_does_not_propagate` — mock every producer method to raise, call `publish_event()`, assert it returns normally without raising.
- [x] 3.7 Add test: `test_producer_timeout_parameters` — verify that `KafkaProducer` is instantiated with `max_block_ms=3000`, `request_timeout_ms=5000`, `retries=2` by inspecting the mock call kwargs.
- [x] 3.8 Add test: `test_disabled_skips_publish` — set `KAFKA_ENABLE=false`, call `publish_event()`, verify no `KafkaProducer` is instantiated.

## 4. Integration tests for Worker lifecycle isolation

- [x] 4.1 Add test: `test_kafka_failure_does_not_affect_task_status` — mock `_kafka_manager.publish_event` to raise, run `_process_task` end-to-end with mocked Pipeline, verify MySQL status is `completed` and `_BUSY` is `False` after the call.
- [x] 4.2 Add test: `test_kafka_failure_does_not_overwrite_failed_status` — mock Pipeline to raise and mock Kafka to also raise, verify MySQL status is `failed` with the Pipeline error message (not the Kafka error).
- [x] 4.3 Add test: `test_diagnosis_task_publishes_kafka_event` — verify that `_process_diagnosis_task` now calls `publish_event` (it previously did not), with the correct `task_completed` or `task_failed` event type.

## 5. Staging verification checklist

- [ ] 5.1 Deploy the refactored Worker to staging. Run one successful review task and confirm `task_completed` event arrives in Kafka (verify via `kafka-console-consumer`).
- [ ] 5.2 Run one task with a deliberately malformed document to trigger a failure. Confirm `task_failed` event arrives in Kafka.
- [ ] 5.3 Kill the Kafka broker in staging. Run a task. Confirm: (a) MySQL shows `completed` or `failed` correctly, (b) Worker logs a Kafka error, (c) `_BUSY` is released within 10 seconds, (d) the Worker accepts the next task immediately.
- [ ] 5.4 Restart the Kafka broker. Run the next task. Confirm the Kafka event is published successfully without restarting the Worker (automatic recovery).
- [ ] 5.5 Run 10 consecutive tasks and inspect `lsof -p <worker_pid>` (or `ss -tnp` inside the container) after each task. Confirm zero lingering Kafka TCP connections between tasks.
