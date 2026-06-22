## Requirements

### Requirement: Worker memory limit set to 16G for large-scale deployment
docker-compose.yml SHALL set the Worker container memory limit to 16G and the API container memory limit to 4G, supporting 5+ concurrent tasks with embedding model (~1.3G), BM25 index, and processing overhead.

#### Scenario: Container resource limits match large-scale requirements
- **WHEN** docker-compose starts the containers
- **THEN** Worker has 16G memory limit and 16 CPU limit, API has 4G memory limit and 4 CPU limit

### Requirement: Worker thread count configurable via environment variable
The `WORKER_THREADS` value in `app/orchestration/pipeline.py` SHALL be read from the `WORKER_THREADS` environment variable (default: 16). The hardcoded value of 8 SHALL be replaced.

#### Scenario: Default thread count is 16
- **WHEN** `WORKER_THREADS` environment variable is not set
- **THEN** the pipeline uses 16 concurrent threads for clause processing

#### Scenario: Custom thread count via environment variable
- **WHEN** `WORKER_THREADS=24` is set in the environment
- **THEN** the pipeline uses 24 threads regardless of CPU count

### Requirement: Database connection pool sized for large-scale concurrency
The `DB_POOL_MAX_CONNECTIONS` default SHALL be increased from 20 to 40 in `app/core/config.py` to support the peak concurrent database access from 5 concurrent tasks × 16 threads.

#### Scenario: Connection pool supports 40 connections
- **WHEN** `DB_POOL_MAX_CONNECTIONS` is not explicitly set
- **THEN** the connection pool allows up to 40 simultaneous connections

### Requirement: LLM concurrency limit sized for large-scale
The `LLM_CONCURRENCY_LIMIT` default SHALL be increased from 20 to 40 in `app/core/config.py` to match the peak LLM call volume from concurrent tasks.

#### Scenario: LLM thread pool supports 40 concurrent calls
- **WHEN** `LLM_CONCURRENCY_LIMIT` is not explicitly set
- **THEN** the LLM client's thread pool allows up to 40 concurrent API calls

### Requirement: Recommended CHUNK_SIZE reduced for multi-task throughput
The `CHUNK_SIZE` default in `app/core/parameter_manager.py` SHALL be reduced from 50 to 30 to allow faster chunk completion and thread release, improving throughput under 5+ concurrent tasks.

#### Scenario: Default chunk size is 30
- **WHEN** `CHUNK_SIZE` is not overridden via runtime parameters
- **THEN** the pipeline processes clauses in chunks of 30
