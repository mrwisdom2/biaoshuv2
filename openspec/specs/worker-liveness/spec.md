## Requirements

### Requirement: Worker heartbeat file
The Worker SHALL write a heartbeat timestamp to `/tmp/worker_heartbeat` at the following points: (1) on startup after all components are initialized, (2) after each Redis subscribe iteration (whether a task was processed or not), (3) after each database polling iteration. The file SHALL contain a single line with the Unix timestamp of the last heartbeat.

#### Scenario: Heartbeat written on startup
- **WHEN** the Worker finishes initializing all components (LLM, Qdrant, BM25, OSS, Redis)
- **THEN** `/tmp/worker_heartbeat` is created with the current Unix timestamp

#### Scenario: Heartbeat updated after each main loop iteration
- **WHEN** the Worker completes one iteration of its main loop (Redis subscribe or DB poll)
- **THEN** `/tmp/worker_heartbeat` is updated with the current Unix timestamp

### Requirement: Worker healthcheck script
A script `scripts/worker_healthcheck.py` SHALL verify Worker liveness by reading `/tmp/worker_heartbeat` and comparing the timestamp to the current time. If the heartbeat is older than `WORKER_HEARTBEAT_TIMEOUT` seconds (default: 300), the script SHALL exit with code 1 (unhealthy). Otherwise, it SHALL exit with code 0 (healthy). If the heartbeat file does not exist, the script SHALL exit with code 1.

#### Scenario: Worker is alive with fresh heartbeat
- **WHEN** the healthcheck script runs and the heartbeat is within 300 seconds
- **THEN** the script exits with code 0

#### Scenario: Worker is stuck with stale heartbeat
- **WHEN** the healthcheck script runs and the heartbeat is older than 300 seconds
- **THEN** the script exits with code 1

#### Scenario: Heartbeat file missing
- **WHEN** the healthcheck script runs and `/tmp/worker_heartbeat` does not exist
- **THEN** the script exits with code 1

### Requirement: Docker Compose Worker healthcheck uses liveness script
docker-compose.yml SHALL configure the Worker's healthcheck to execute `python /app/scripts/worker_healthcheck.py` with interval 30s, timeout 10s, retries 3, and start_period 120s (to allow time for model loading on first start).

#### Scenario: Docker detects unhealthy Worker
- **WHEN** the Worker's heartbeat becomes stale (e.g., stuck in Redis subscribe)
- **THEN** Docker's healthcheck detects the failure after 3 consecutive unhealthy checks and restarts the container per the restart policy
