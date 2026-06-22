## Requirements

### Requirement: Worker FastAPI HTTP dispatch server
The Worker SHALL start a FastAPI HTTP server (uvicorn) on port 8002 (configurable via `WORKER_HTTP_PORT`) that serves task dispatch and health check endpoints. The server SHALL run in a daemon thread and MUST NOT block the main processing logic.

#### Scenario: Worker HTTP server starts on launch
- **WHEN** the Worker process starts
- **THEN** a uvicorn server begins listening on port 8002 serving POST `/tasks/dispatch` and GET `/health`

#### Scenario: Health endpoint on dispatch port
- **WHEN** a GET request is received at `/health` on port 8002
- **THEN** the server responds with `200 OK` and `{"status": "ok"}` if the Worker is ready, or `503` if not ready

### Requirement: Task dispatch endpoint
The Worker SHALL expose a `POST /tasks/dispatch` endpoint that accepts a JSON body containing `task_id`. Upon receiving a valid request, the Worker SHALL enqueue the task to a background thread via `BackgroundTasks` and immediately respond with an acceptance confirmation.

#### Scenario: Valid task dispatch request
- **WHEN** `POST /tasks/dispatch` is called with body `{"task_id": "abc-123"}`
- **THEN** the Worker responds with `200 OK`, body `{"status": "accepted", "task_id": "abc-123"}`, and the task is dispatched to a background thread for processing

#### Scenario: Long-running task does not block HTTP response
- **WHEN** a dispatch request triggers a task that takes 20-60 minutes to complete
- **THEN** the HTTP response is returned within milliseconds, and the task continues executing in a background thread

#### Scenario: Worker busy returns 429 backpressure
- **WHEN** `POST /tasks/dispatch` is called while the Worker is already processing a task
- **THEN** the Worker responds with `429 Too Many Requests` and body `{"detail": "Worker is currently busy"}`, and the calling API logs a warning while the task remains in MySQL pending state

#### Scenario: Missing task_id in request body
- **WHEN** `POST /tasks/dispatch` is called without a `task_id` field
- **THEN** the Worker responds with `422 Unprocessable Entity` (Pydantic validation error)

### Requirement: Worker configuration for HTTP dispatch
The system SHALL read Worker HTTP configuration from environment variables: `WORKER_HOST` (default: `worker.platform`), `WORKER_HTTP_PORT` (default: `8002`).

#### Scenario: Default Worker HTTP configuration
- **WHEN** no Worker HTTP environment variables are set
- **THEN** the API dispatches tasks to `http://worker.platform:8002/tasks/dispatch`

#### Scenario: Custom Worker HTTP configuration
- **WHEN** `WORKER_HOST=10.1.2.3` and `WORKER_HTTP_PORT=9002` are set
- **THEN** the API dispatches tasks to `http://10.1.2.3:9002/tasks/dispatch`

### Requirement: API dispatches tasks via HTTP
After `POST /review/submit` successfully inserts a task record into MySQL, the API SHALL dispatch the task to the Worker by sending an HTTP POST request to `http://{WORKER_HOST}:{WORKER_HTTP_PORT}/tasks/dispatch` with the `task_id`.

#### Scenario: Task submission triggers HTTP dispatch
- **WHEN** a user calls `POST /review/submit` with a valid document
- **THEN** the task is inserted into MySQL with status 'pending' AND an HTTP POST request containing the task_id is sent to the Worker dispatch endpoint

#### Scenario: HTTP dispatch failure does not block task submission
- **WHEN** the task is successfully inserted into MySQL but the HTTP dispatch to Worker fails (connection error, timeout, non-200 response)
- **THEN** the API logs a warning and still returns a success response with the task_id (the task remains in pending state in MySQL)

### Requirement: Background task execution via ThreadPoolExecutor
The Worker SHALL execute Pipeline processing in a `ThreadPoolExecutor` thread (not in the uvicorn event loop) to prevent blocking the HTTP server during long-running tasks.

#### Scenario: Pipeline runs in separate thread
- **WHEN** a dispatch request is received
- **THEN** the Pipeline processing executes in a ThreadPoolExecutor thread, and the uvicorn event loop remains responsive to health checks and other HTTP requests

#### Scenario: Sequential task processing
- **WHEN** multiple dispatch requests arrive while a task is processing
- **THEN** the first request is accepted, subsequent requests receive 429, and after completion the Worker is ready to accept the next task

### Requirement: Background task function MUST be synchronous
The function passed to `BackgroundTasks.add_task()` for Pipeline execution SHALL be defined as a regular `def` (not `async def`). FastAPI executes `async def` background tasks in the event loop, which would block uvicorn for the entire 20-60 minute Pipeline duration.

#### Scenario: Sync background task runs in thread pool
- **WHEN** a sync `def` function is passed to `BackgroundTasks.add_task()`
- **THEN** FastAPI automatically executes it in a thread pool via anyio, keeping the event loop responsive

#### Scenario: Async background task would block (forbidden)
- **WHEN** an `async def` function containing sync blocking code is passed to `BackgroundTasks.add_task()`
- **THEN** it would execute in the event loop and block uvicorn — this pattern is prohibited
