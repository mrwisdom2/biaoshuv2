## Requirements

### Requirement: Batch add rules reports Qdrant write failures accurately
The `batch_add_rules` endpoint SHALL NOT count a rule as successful if its Qdrant write fails. The response SHALL include separate counts for `mysql_success`, `qdrant_success`, and `qdrant_failed`, with failed rule IDs listed in `failed_rule_ids`. When any Qdrant write fails, the response `status` SHALL be `"partial"`.

#### Scenario: All Qdrant writes succeed
- **WHEN** 10 rules are batch-added and all Qdrant writes succeed
- **THEN** the response returns `{"mysql_success": 10, "qdrant_success": 10, "qdrant_failed": 0, "failed_rule_ids": [], "status": "success"}`

#### Scenario: Some Qdrant writes fail
- **WHEN** 10 rules are batch-added and 2 fail to write to Qdrant
- **THEN** the response returns `{"mysql_success": 10, "qdrant_success": 8, "qdrant_failed": 2, "failed_rule_ids": ["id-1", "id-2"], "status": "partial"}`

### Requirement: Batch update and delete rules report Qdrant failures accurately
The `batch_update_rules`, `batch_delete_rules`, and `batch_hard_delete_rules` endpoints SHALL apply the same Qdrant failure reporting pattern as `batch_add_rules`: separating `mysql_success` from `qdrant_success`, listing `failed_rule_ids`, and returning `status: "partial"` when Qdrant writes fail.

#### Scenario: Qdrant delete failure is reported
- **WHEN** 5 rules are batch-deleted and 1 Qdrant delete fails
- **THEN** the response returns `{"mysql_success": 5, "qdrant_success": 4, "qdrant_failed": 1, "failed_rule_ids": ["id-1"], "status": "partial"}`

### Requirement: full_sync_rules uses transactional DELETE+INSERT
The `full_sync_rules` operation SHALL wrap the DELETE and INSERT operations in a single MySQL transaction. If the INSERT fails, the DELETE SHALL be rolled back, preserving existing rules.

#### Scenario: INSERT failure rolls back DELETE
- **WHEN** `full_sync_rules` deletes all rules from the local table but the subsequent INSERT from the external database fails
- **THEN** the DELETE is rolled back and the original rules remain intact in MySQL

#### Scenario: Successful full sync commits atomically
- **WHEN** both DELETE and INSERT succeed
- **THEN** the transaction is committed and the local table contains the new rules

### Requirement: Consistency check endpoint
The system SHALL expose `GET /admin/consistency-check?lib_type=<type>` that compares rules across MySQL, Qdrant, and BM25 index, returning a report of inconsistencies: rules in MySQL but missing from Qdrant, rules in Qdrant but missing from MySQL (orphans), and BM25 index staleness indicator.

#### Scenario: All stores consistent
- **WHEN** all rules in MySQL have corresponding entries in Qdrant and BM25 is current
- **THEN** the response returns `{"consistent": true, "missing_in_qdrant": [], "orphans_in_qdrant": [], "bm25_stale": false}`

#### Scenario: Rules missing from Qdrant
- **WHEN** 3 rules exist in MySQL but not in Qdrant
- **THEN** the response returns `{"consistent": false, "missing_in_qdrant": ["rule-id-1", "rule-id-2", "rule-id-3"], "orphans_in_qdrant": [], "bm25_stale": false}`

#### Scenario: Orphan rules in Qdrant
- **WHEN** 2 rules exist in Qdrant but were deleted from MySQL
- **THEN** the response returns `{"consistent": false, "missing_in_qdrant": [], "orphans_in_qdrant": ["orphan-id-1", "orphan-id-2"], "bm25_stale": true}`

### Requirement: Consistency repair endpoint
The system SHALL expose `POST /admin/consistency-repair?lib_type=<type>` that: (1) upserts rules missing from Qdrant by reading them from MySQL and writing to Qdrant, (2) deletes orphan rules from Qdrant, (3) triggers a full BM25 index rebuild. The response SHALL include a detailed repair report.

#### Scenario: Repair missing Qdrant entries and delete orphans
- **WHEN** 3 rules are missing from Qdrant and 2 orphans exist, and the repair endpoint is called
- **THEN** the missing rules are embedded and inserted into Qdrant, orphans are deleted, and the response returns `{"repaired_in_qdrant": 3, "deleted_orphans": 2, "bm25_rebuilt": true}`

#### Scenario: Repair triggers BM25 rebuild
- **WHEN** the repair endpoint is called
- **THEN** after all Qdrant repairs complete, a full BM25 index rebuild is triggered for the specified `lib_type`
