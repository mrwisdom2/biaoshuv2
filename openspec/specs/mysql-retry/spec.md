## Requirements

### Requirement: MySQL connection pool initialization with exponential backoff retry
The `get_pool()` function in `app/infrastructure/db/pool.py` SHALL retry connection pool creation with exponential backoff when MySQL is unreachable. Retry parameters: initial delay 2 seconds, maximum delay 30 seconds, maximum attempts 10. After all retries are exhausted, the function SHALL raise a `RuntimeError` with a descriptive message.

#### Scenario: MySQL available on first attempt
- **WHEN** `get_pool()` is called and MySQL is reachable
- **THEN** the connection pool is created immediately with no retry delay

#### Scenario: MySQL temporarily unavailable at startup
- **WHEN** `get_pool()` is called and MySQL is unreachable for the first 3 attempts, then becomes available
- **THEN** the function retries with delays of 2s, 4s, 8s, succeeds on the 4th attempt, and logs a warning for each failed attempt

#### Scenario: MySQL persistently unavailable
- **WHEN** `get_pool()` is called and MySQL remains unreachable for all 10 attempts
- **THEN** the function raises `RuntimeError("MySQL连接失败，已重试10次")` after approximately 2+4+8+16+30+30+30+30+30+30 = 210 seconds

### Requirement: Eager pool initialization on Worker and API startup
Both the Worker (`worker.py`) and API (`main.py`) SHALL call `get_pool()` during their startup sequence to eagerly verify MySQL connectivity. If the connection fails after all retries, the process SHALL exit with code 1.

#### Scenario: Worker exits on persistent MySQL failure
- **WHEN** the Worker starts and MySQL is persistently unreachable
- **THEN** the Worker logs the error and exits with code 1 after exhausting all retries

#### Scenario: API exits on persistent MySQL failure
- **WHEN** the API starts and MySQL is persistently unreachable
- **THEN** the API process exits with code 1, preventing the container from reporting healthy
