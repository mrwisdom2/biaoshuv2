## 1. Dockerfile Environment Fix

- [x] 1.1 Add `NPY_DISABLE_CPU_OPTIMIZATION=1` to the `runtime` stage ENV block in `Dockerfile`, alongside existing `TRANSFORMERS_OFFLINE=1` and `HF_HUB_OFFLINE=1`
- [x] 1.2 Ensure `numpy>=1.24.0` version pin remains unpinned (no upper bound) in both `Dockerfile` and `pyproject.toml`

## 2. Build & Push

- [x] 2.1 Build both `api` and `worker` Docker images via `docker build --target api` and `docker build --target worker`
- [x] 2.2 Push images to internal registry `10.1.26.200:31500` via `docker push`

## 3. Deploy & Verify

- [ ] 3.1 Pull updated images on production server and restart containers (`docker compose pull && docker compose up -d`)
- [ ] 3.2 Verify Worker startup: confirm no NumPy `RuntimeError` in `docker compose logs worker`
- [ ] 3.3 Verify Worker log contains `"规则任务循环已启动"` — rule task thread initialized successfully
- [ ] 3.4 Trigger `POST /api/v1/sync/rules` with `{"lib_types": ["technical", "business"]}` and confirm sync completes (status transitions to `completed` with `overall_status: "success"`)
