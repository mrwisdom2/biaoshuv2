## Requirements

### Requirement: Remove unused file log handler code
The `setup_logger()` function in `app/core/logger.py` SHALL NOT contain the `RotatingFileHandler` code block. Since no callers pass `log_file`, the file handler code is dead code and SHALL be removed to simplify the module.

#### Scenario: Logger module has no file handler code
- **WHEN** `app/core/logger.py` is inspected
- **THEN** there is no `RotatingFileHandler` import or usage, and the `log_file` parameter is removed from `setup_logger()`

### Requirement: Docker log driver increased to 250MB
docker-compose.yml SHALL configure all services' logging driver as `json-file` with `max-size: "50m"` and `max-file: "5"`, providing a total log retention of 250MB per container (up from 30MB).

#### Scenario: Log retention is 250MB per container
- **WHEN** a container runs and produces logs
- **THEN** up to 5 log files of 50MB each are retained, and older logs are rotated out

#### Scenario: Logs accessible via docker logs
- **WHEN** `docker logs <container>` is executed
- **THEN** logs from the current and previous 4 rotated files are accessible
