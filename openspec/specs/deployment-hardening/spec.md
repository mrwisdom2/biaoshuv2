## Requirements

### Requirement: Qdrant image version pinned
docker-compose.yml SHALL use a specific Qdrant version tag (e.g., `qdrant/qdrant:v1.9`) instead of `latest` to ensure reproducible deployments and prevent unexpected breaking changes from upstream updates.

#### Scenario: Docker Compose uses pinned Qdrant version
- **WHEN** `docker compose pull` is executed
- **THEN** the exact pinned version of the Qdrant image is pulled, not a newer version

### Requirement: Docker Compose file descriptor limits configured
docker-compose.yml SHALL set `ulimits.nofile` for api and worker services to 65535 (soft and hard) to prevent file descriptor exhaustion under load.

#### Scenario: Container has elevated file descriptor limit
- **WHEN** `docker exec <container> ulimit -n` is run inside the api or worker container
- **THEN** the output shows 65535

### Requirement: BM25 cache persisted via Docker named volume
docker-compose.yml SHALL mount a named volume `bm25_cache` to `/app/bm25_cache/` for both api and worker services. The BM25 index cache directory SHALL be changed from `local_storage/bm25_cache/` to `/app/bm25_cache/`.

#### Scenario: BM25 cache survives container recreation
- **WHEN** the Worker container is removed and recreated with `docker compose up --force-recreate`
- **THEN** the BM25 cache volume is reattached and the BM25 index loads from cache without full rebuild

#### Scenario: BM25 cache shared between API and Worker
- **WHEN** the API triggers a BM25 full_sync (e.g., via rule sync)
- **THEN** the updated cache is written to the shared volume and the Worker can load it on next access
