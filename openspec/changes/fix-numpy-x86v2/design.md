## Context

Production server (10.1.26.200) CPUs lack X86_V2 instruction set support (SSE4.2). NumPy >= 1.25 PyPI wheels are built with X86_V2 baseline optimizations, causing a `RuntimeError` at import time. This crashes the Worker's rule task thread during initialization (which imports BM25/scipy), preventing all sync and review tasks from being processed.

Current state:
- Dockerfile uses `python:3.11-slim` base image
- NumPy is installed as a transitive dependency of scipy, sentence-transformers, and directly via `numpy>=1.24.0`
- Both `api` and `worker` images share the same `runtime` stage

## Goals / Non-Goals

**Goals:**
- Fix NumPy RuntimeError on production server CPUs without X86_V2
- Maintain compatibility with scipy and sentence-transformers (which require NumPy >= 1.25 for `numpy.exceptions` module)
- Zero code changes — fix is purely at the deployment/environment level

**Non-Goals:**
- Optimizing NumPy performance (SIMD is intentionally disabled)
- Supporting arbitrary CPU architectures beyond this specific server
- Changing NumPy, scipy, or sentence-transformers version pins

## Decisions

### Decision 1: Use `NPY_DISABLE_CPU_OPTIMIZATION=1` env var over version pinning

**Chosen**: Set `NPY_DISABLE_CPU_OPTIMIZATION=1` in Dockerfile ENV.

**Alternatives considered**:
1. **Pin `numpy<1.25`**: Rejected — scipy >= 1.12 requires `numpy.exceptions` module (introduced in NumPy 1.25). Pinning numpy lower causes `ModuleNotFoundError: No module named 'numpy.exceptions'` during model-cache build stage.
2. **Install NumPy from source (`--no-binary`)**: Rejected — adds gcc/fortran compiler dependencies (~200MB), increases build time by 5+ minutes, and requires BLAS/LAPACK libraries.
3. **Upgrade server CPU**: Rejected — infrastructure change, not in scope.

**Rationale**: `NPY_DISABLE_CPU_OPTIMIZATION=1` is an official NumPy environment variable that disables CPU feature detection at import time. NumPy falls back to baseline C implementations. This is a one-line Dockerfile change with no dependency conflicts.

### Decision 2: Apply env var in `runtime` stage (shared by both api and worker)

**Chosen**: Add to the `runtime` stage ENV block alongside existing `TRANSFORMERS_OFFLINE` and `HF_HUB_OFFLINE`.

**Rationale**: Both api and worker inherit from `runtime`. Setting it once in `runtime` covers both services without duplication.

## Risks / Trade-offs

- **[Performance]** BM25 scoring and vector operations lose SIMD acceleration → Negligible impact; the system is I/O and LLM-bound, not CPU-bound for numerical ops
- **[Future regression]** A future NumPy version could deprecate `NPY_DISABLE_CPU_OPTIMIZATION` → Monitor NumPy release notes; consider `--no-binary` approach if this happens
- **[Scope]** Only fixes NumPy; other packages (scipy, torch) could theoretically have similar issues → Currently scipy and torch CPU wheels don't enforce X86_V2, but worth monitoring
