## Requirements

### Requirement: Dockerignore 最小排除策略
系统 SHALL 在仓库根目录提供 `.dockerignore` 文件，仅排除以下与运行无关的文件/目录：
- 版本控制：`.git/`、`.gitattributes`
- Python 缓存：`__pycache__/`、`*.pyc`、`.pytest_cache/`、`.coverage`、`*.egg-info/`
- IDE/工具：`.idea/`、`.vscode/`、`.claude/`、`.agents/`
- 大型无关文件：`patent_output.zip`、`patent_output/`、`out.txt`
- 运行时数据：`local_storage/`、`localfile/`
- 规划文件：`openspec/`、`重构/`
- Docker 自身：`docker-compose*.yml`、`Dockerfile`、`.dockerignore`

**不排除**的文件（容器内需要）：`tests/`、`conftest.py`、`run_tests.py`、`run_e2e_test.py`、`scripts/`、`.env`、`fetch_parameters.py`、`runtime_parameters.json`、根目录 `*.md`

#### Scenario: 构建上下文排除无关文件
- **WHEN** 执行 `docker build` 命令
- **THEN** 构建上下文中不包含 `.git/`、`__pycache__/`、`patent_output.zip`、`openspec/`、`local_storage/`

#### Scenario: 构建上下文保留测试和配置文件
- **WHEN** 执行 `docker build` 命令
- **THEN** 构建上下文中包含 `app/`、`main.py`、`worker.py`、`pyproject.toml`、`schema.sql`、`scripts/`、`tests/`、`conftest.py`、`.env`、`runtime_parameters.json`、`fetch_parameters.py`

### Requirement: 镜像包含调试和编辑工具
Dockerfile SHALL 在系统依赖中安装 `curl` 和 `nano`，供容器内进行接口联调和配置文件编辑。

### Requirement: 镜像包含开发依赖和测试能力
Dockerfile SHALL 使用 `pip install --no-cache-dir -e ".[dev]"` 安装依赖，确保镜像内包含 pytest、httpx 等开发测试工具。

### Requirement: .env 配置直接打包进镜像
Dockerfile SHALL 将 `.env` 文件 COPY 进镜像，部署时无需额外配置。

### Requirement: Qdrant 连接使用 docker-compose 服务名
`.env` 文件中 `QDRANT_HOST` SHALL 设置为 `qdrant`（docker-compose 服务名），而非 `localhost`。

### Requirement: Docker Compose 资源限制
docker-compose.yml SHALL set the Worker container memory limit to 16G with 16 CPUs, and the API container memory limit to 4G with 4 CPUs.

#### Scenario: Worker container has 16G memory and 16 CPUs
- **WHEN** docker-compose starts the Worker container with default settings
- **THEN** the memory limit is 16G and CPU limit is 16

#### Scenario: API container has 4G memory and 4 CPUs
- **WHEN** docker-compose starts the API container with default settings
- **THEN** the memory limit is 4G and CPU limit is 4

### Requirement: Docker Compose 日志轮转
docker-compose.yml SHALL configure all services' logging driver as `json-file` with `max-size: "50m"` and `max-file: "5"`, providing 250MB log retention per container.

#### Scenario: Log retention is 250MB per container
- **WHEN** a container runs and produces logs
- **THEN** up to 5 log files of 50MB each are retained

### Requirement: Docker Compose 健康检查
docker-compose.yml SHALL configure the Worker's healthcheck to use `scripts/worker_healthcheck.py` with interval 30s, timeout 10s, retries 3, and start_period 120s.

#### Scenario: Worker health check validates heartbeat freshness
- **WHEN** the Worker container health check runs
- **THEN** it executes the heartbeat check script and reports healthy/unhealthy based on heartbeat freshness

### Requirement: Embedding model pre-downloaded in Docker image
The Dockerfile SHALL include a build step in the `base` stage that downloads the `BAAI/bge-large-zh-v1.5` embedding model and `BAAI/bge-reranker-base` reranker model into the image layer. The `HF_HOME` environment variable SHALL be set to `/app/.cache/huggingface` before the download step. No `model_cache` volume SHALL be mounted — the model is baked into the image and available immediately at container start.

#### Scenario: Container starts without model download
- **WHEN** a new container starts from the built image
- **THEN** the embedding model loads from the image layer within 5 seconds, with no network download

#### Scenario: Model download layer cached across code changes
- **WHEN** only application code changes (not `pyproject.toml` or model names) and the image is rebuilt
- **THEN** Docker reuses the cached model download layer, and the build completes in seconds

### Requirement: BM25 cache directory migrated to dedicated path
The BM25 cache directory SHALL be changed from `local_storage/bm25_cache/` to `/app/bm25_cache/`. The `bm25_manager.py` module SHALL use this new path. docker-compose.yml SHALL mount a `bm25_cache` named volume to this path.

#### Scenario: BM25 cache uses new path
- **WHEN** BM25Manager initializes
- **THEN** the cache directory is `/app/bm25_cache/` (not under `local_storage/`)

### Requirement: Docker Compose BM25 cache volume
docker-compose.yml SHALL define a `bm25_cache` named volume and mount it to `/app/bm25_cache/` for both api and worker services.

#### Scenario: BM25 cache volume is shared
- **WHEN** both api and worker containers are running
- **THEN** both containers access the same BM25 cache via the shared named volume
