## ADDED Requirements

### Requirement: Physical delete rules endpoint
The system SHALL provide `POST /api/v1/rules/hard-delete` that permanently removes rules from MySQL, Qdrant, and BM25.

#### Scenario: Hard delete existing rules
- **WHEN** a client sends `POST /api/v1/rules/hard-delete` with body `{"lib_type": "technical", "rule_ids": ["R001", "R002"]}`
- **THEN** the system SHALL execute `DELETE FROM` for each rule in MySQL, delete the corresponding vectors in Qdrant, rebuild the BM25 index, and return the result for each rule

#### Scenario: Hard delete non-existent rule
- **WHEN** a client sends `POST /api/v1/rules/hard-delete` with a rule_id that does not exist
- **THEN** the system SHALL return that rule's status as `"skipped"` with a message indicating the rule was not found

#### Scenario: Hard delete is irreversible
- **WHEN** a rule is hard-deleted
- **THEN** the rule data SHALL be permanently removed from MySQL and cannot be recovered (unlike soft delete)

### Requirement: Soft delete endpoint remains unchanged
The existing `POST /api/v1/rules/delete` endpoint SHALL continue to perform soft delete by setting `is_active = 0`.

#### Scenario: Soft delete sets is_active to 0
- **WHEN** a client sends `POST /api/v1/rules/delete` with body `{"lib_type": "technical", "rule_ids": ["R001"]}`
- **THEN** the system SHALL execute `UPDATE SET is_active = 0` in MySQL, delete vectors in Qdrant, rebuild BM25, and the rule SHALL remain in the database but be excluded from active queries
