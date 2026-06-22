## ADDED Requirements

### Requirement: Three-phase task lifecycle
The Worker SHALL execute each task through three strictly ordered, decoupled phases: (1) **Compute phase** — Pipeline execution with no Kafka connection active; (2) **Truth persistence phase** — HTTP callback or direct DB write to record the authoritative final status (`completed` or `failed`) in MySQL; (3) **Event broadcast phase** — ephemeral Kafka publish. Phase 3 SHALL begin only after Phase 2 has completed. Phase 3 SHALL NOT be able to alter the status written in Phase 2.

#### Scenario: Compute phase has no Kafka connection
- **WHEN** the Worker is executing the Pipeline (document parsing, retrieval, judgment, annotation)
- **THEN** no Kafka producer instance exists in memory and no Kafka connections are open during this phase

#### Scenario: Truth persistence completes before event broadcast
- **WHEN** a task finishes computing (success or failure)
- **THEN** the Worker writes the final status to MySQL (via `ReviewTaskDAO.update_status` or HTTP callback) before any Kafka producer is instantiated

#### Scenario: Event broadcast cannot alter recorded status
- **WHEN** the event broadcast phase encounters a Kafka failure
- **THEN** the status already written to MySQL in the truth persistence phase remains unchanged — a task recorded as `completed` stays `completed` regardless of Kafka outcome

### Requirement: Exception isolation between phases
Exceptions raised in the event broadcast phase (Phase 3) SHALL be caught and contained within that phase. They SHALL NOT propagate into the truth persistence phase (Phase 2), the `is_busy` flag release, or the calling task-processing function. The `is_busy` flag SHALL be set to `False` in a `finally` block that executes after all three phases, regardless of any exception in any phase.

#### Scenario: Kafka failure does not affect is_busy release
- **WHEN** the event broadcast phase raises any exception (KafkaError, timeout, OSError)
- **THEN** the exception is logged and swallowed, and the `finally` block still executes `_BUSY = False`, allowing the Worker to accept the next task

#### Scenario: Kafka failure does not overwrite successful task status
- **WHEN** Phase 2 has written `completed` to MySQL and Phase 3 then fails due to Kafka being down
- **THEN** the MySQL record remains `completed` — no code path exists that can update it to `failed` based on a Kafka error

#### Scenario: Kafka failure does not overwrite failed task status
- **WHEN** Phase 2 has written `failed` to MySQL (because the Pipeline raised an exception) and Phase 3 then also fails due to Kafka being down
- **THEN** the MySQL record remains `failed` with the original Pipeline error message intact — the Kafka error is logged but does not replace or append to the error message

### Requirement: Event broadcast phase wrapped in independent try/except
The event broadcast phase SHALL be enclosed in its own `try/except Exception` block, separate from the `try/except` that governs the compute and truth persistence phases. This structural separation SHALL be visible in the code — the Kafka publish call SHALL NOT appear inside the same `try` block as the Pipeline execution or the DB status update.

#### Scenario: Kafka publish in its own try block in finally
- **WHEN** reviewing the source code of `_process_task` or `_process_diagnosis_task`
- **THEN** the call to `publish_task_event()` appears inside a `finally` block that has its own nested `try/except Exception`, distinct from the `try` block that contains the Pipeline execution and DB update

#### Scenario: Diagnosis task follows the same isolation pattern
- **WHEN** a diagnosis task completes or fails
- **THEN** the same three-phase lifecycle applies: compute (DiagnosisPipeline) → truth persistence (ReviewTaskDAO.update_status) → event broadcast (publish_task_event), with identical exception isolation boundaries

### Requirement: Compute phase duration does not include Kafka time
The compute phase duration (from Pipeline start to Pipeline end) SHALL NOT include any time spent establishing or tearing down Kafka connections. Kafka connection time is accounted for entirely in the event broadcast phase, which occurs after compute and truth persistence are both complete.

#### Scenario: 60-minute Pipeline with 5-second Kafka phase
- **WHEN** a Pipeline takes 60 minutes to execute and the subsequent Kafka publish takes 5 seconds (including timeouts)
- **THEN** the compute phase is recorded as 60 minutes, and the event broadcast phase adds at most 5 seconds to the total task wall-clock time — not 60 minutes and 65 seconds of Kafka connection holding
