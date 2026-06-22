## Why

Production server throws `RuntimeError: NumPy was built with baseline optimizations: (X86_V2) but your machine doesn't support: (X86_V2)`. NumPy >= 1.25 ships pre-built wheels with X86_V2 (SSE4.2) CPU instructions, but the server CPU is too old to support them. This crashes the Worker process — specifically the rule task thread that handles BM25 indexing — causing all sync and review tasks to hang indefinitely.

## What Changes

- Add `NPY_DISABLE_CPU_OPTIMIZATION=1` environment variable in Dockerfile `runtime` stage, telling NumPy to fall back to baseline (non-vectorized) operations at runtime
- Keep NumPy version unpinned (`>=1.24.0`) to maintain compatibility with scipy and sentence-transformers
- Document the CPU compatibility constraint in deployment notes

## Capabilities

### New Capabilities
- `numpy-cpu-compat`: Ensure NumPy runs correctly on production server CPUs that lack X86_V2 instruction set support

### Modified Capabilities

_(None — no existing spec-level behavior changes)_

## Impact

- **Dockerfile**: `runtime` stage ENV block gains `NPY_DISABLE_CPU_OPTIMIZATION=1`
- **Dependencies**: No version changes; NumPy, scipy, sentence-transformers remain as-is
- **Performance**: Negligible — BM25 scoring and vector operations may be marginally slower without SIMD, but correctness is preserved
- **Deployment**: Requires rebuild and redeploy of both `api` and `worker` images
