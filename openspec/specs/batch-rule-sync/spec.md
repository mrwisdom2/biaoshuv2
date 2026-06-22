# batch-rule-sync Specification

## Purpose
TBD - created by archiving change batch-sync-rules. Update Purpose after archive.
## Requirements
### Requirement: Batch sync multiple rule libraries
The system SHALL accept `POST /api/v1/sync/rules` with a JSON body containing `lib_types: list[str]` and synchronize each specified rule library from MySQL to Qdrant and BM25. The sync SHALL work with the unified table structure where both V1 and V2 tables use `rectification_guidance` instead of `expected_clause`.

#### Scenario: Successful sync of multiple libraries
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["technical", "business"]}`
- **THEN** the system SHALL sync each library sequentially using the unified field structure and return `200` with `overall_status: "success"` and a `results` array containing one entry per library

#### Scenario: Successful sync of a single library
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["technical"]}`
- **THEN** the system SHALL sync the technical library and return `200` with `overall_status: "success"` and `results` containing one entry

#### Scenario: Partial success when one library fails
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["technical", "unknown_type"]}`
- **THEN** the system SHALL sync the technical library successfully, mark the unknown_type as failed, and return `200` with `overall_status: "partial"`

#### Scenario: All libraries fail
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": ["unknown_type"]}`
- **THEN** the system SHALL return `200` with `overall_status: "failed"` and `success_count: 0`

#### Scenario: Empty lib_types array
- **WHEN** a client sends `POST /api/v1/sync/rules` with body `{"lib_types": []}`
- **THEN** the system SHALL return `422` (validation error from FastAPI `min_length=1` constraint)

### Requirement: Sync result details per library
Each entry in the response `results` array SHALL contain the library type, sync status, message, and counts.

#### Scenario: Result item structure
- **WHEN** a sync completes (success or failure)
- **THEN** each result item SHALL contain: `lib_type` (str), `status` (str: "success"/"failed"/"empty"), `message` (str), `rule_count` (int), `qdrant_count` (int), `bm25_count` (int)

### Requirement: Overall status aggregation
The response SHALL include `overall_status`, `success_count`, and `failed_count` fields.

#### Scenario: All success
- **WHEN** all libraries sync successfully
- **THEN** `overall_status` SHALL be `"success"`, `failed_count` SHALL be `0`

#### Scenario: Partial failure
- **WHEN** some libraries succeed and some fail
- **THEN** `overall_status` SHALL be `"partial"`

#### Scenario: All failure
- **WHEN** all libraries fail to sync
- **THEN** `overall_status` SHALL be `"failed"`, `success_count` SHALL be `0`

