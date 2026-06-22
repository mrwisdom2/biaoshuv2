## ADDED Requirements

### Requirement: V1 and V2 rule tables have identical column structure
Both `standard_rule` and `standard_rule_v2` tables SHALL contain the same set of columns: `id`, `rule_id`, `rule_content`, `standard_opinion`, `rectification_guidance`, `keywords`, `synonyms`, `category`, `is_active`, `created_at`, `updated_at`.

#### Scenario: V1 table structure remains unchanged
- **WHEN** the schema migration is applied to `standard_rule`
- **THEN** the table structure SHALL remain unchanged (V1 already has all unified columns)

#### Scenario: V2 table expected_clause renamed to rectification_guidance
- **WHEN** the schema migration is applied to `standard_rule_v2`
- **THEN** the `expected_clause` column SHALL be renamed to `rectification_guidance` using `CHANGE COLUMN`, preserving all existing data

### Requirement: Standardized field names in rule API requests
The rule add/update API request models SHALL use `standard_opinion` and `rectification_guidance` as the only field names for opinion and guidance content. The `expected_clause` field SHALL be removed from all request models.

#### Scenario: Add rule with unified field names
- **WHEN** a client sends `POST /api/v1/rules/add` with a rule containing `standard_opinion` and `rectification_guidance`
- **THEN** the system SHALL store the values in the corresponding table columns regardless of whether it is V1 or V2

#### Scenario: V2 caller maps expected_clause to rectification_guidance
- **WHEN** a V2 caller previously sent `expected_clause` in a rule add request
- **THEN** the caller SHALL send the same value as `rectification_guidance` in the unified API

#### Scenario: Reject requests with deprecated expected_clause field
- **WHEN** a client sends a rule add/update request containing `expected_clause`
- **THEN** the system SHALL return HTTP `422` (validation error) as `expected_clause` is no longer a recognized field
