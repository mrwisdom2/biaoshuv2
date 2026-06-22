## ADDED Requirements

### Requirement: NumPy runtime CPU compatibility
The system SHALL ensure NumPy operates correctly on CPUs that do not support the X86_V2 instruction set (SSE4.2 and related extensions).

#### Scenario: NumPy import on legacy CPU
- **WHEN** the application starts on a CPU without X86_V2 support
- **THEN** NumPy SHALL import successfully without raising `RuntimeError: NumPy was built with baseline optimizations: (X86_V2) but your machine doesn't support: (X86_V2)`

#### Scenario: NumPy operations in BM25 indexing
- **WHEN** the Worker performs BM25 scoring operations using NumPy arrays
- **THEN** all numerical computations SHALL produce correct results without CPU instruction set errors

#### Scenario: NumPy operations in vector store
- **WHEN** the system performs vector similarity computations involving NumPy
- **THEN** operations SHALL complete without X86_V2 related runtime errors

### Requirement: Disable NumPy CPU dispatching via environment variable
The Dockerfile `runtime` stage SHALL set the environment variable `NPY_DISABLE_CPU_OPTIMIZATION=1` to disable NumPy's CPU feature dispatching at import time.

#### Scenario: Environment variable present in runtime image
- **WHEN** the `api` or `worker` container starts from the `runtime` Docker stage
- **THEN** `NPY_DISABLE_CPU_OPTIMIZATION` SHALL be set to `1` in the process environment

#### Scenario: NumPy version compatibility preserved
- **WHEN** `NPY_DISABLE_CPU_OPTIMIZATION=1` is set
- **THEN** NumPy version SHALL remain unpinned (`>=1.24.0`) to preserve compatibility with scipy and sentence-transformers
