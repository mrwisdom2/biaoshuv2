## ADDED Requirements

### Requirement: Query rules by lib_type and rule_id
The system SHALL provide `GET /api/v1/rules/query` that accepts `lib_type` (required) and `rule_id` (optional) as query parameters and returns rule information from the corresponding rule library.

#### Scenario: Query single rule by lib_type and rule_id
- **WHEN** a client sends `GET /api/v1/rules/query?lib_type=technical&rule_id=R001`
- **THEN** the system SHALL return the rule with `rule_id=R001` from the `standard_rule` table, including fields: `rule_id`, `category`, `rule_content`, `standard_opinion`, `rectification_guidance`

#### Scenario: Query all rules by lib_type only
- **WHEN** a client sends `GET /api/v1/rules/query?lib_type=business`
- **THEN** the system SHALL return all active rules from the `standard_rule_v2` table

#### Scenario: Query with invalid lib_type
- **WHEN** a client sends `GET /api/v1/rules/query?lib_type=invalid_type`
- **THEN** the system SHALL return HTTP `400` with an error message indicating invalid lib_type

#### Scenario: Query with non-existent rule_id
- **WHEN** a client sends `GET /api/v1/rules/query?lib_type=technical&rule_id=NOTEXIST`
- **THEN** the system SHALL return HTTP `404` with an error message indicating rule not found

### Requirement: Query response includes unified fields only
The query API response SHALL only include the standardized rule fields, excluding internal fields like `keywords`, `synonyms`, and database metadata.

#### Scenario: Response field set
- **WHEN** a rule query returns successfully
- **THEN** the response SHALL contain exactly: `rule_id`, `category`, `rule_content`, `standard_opinion`, `rectification_guidance`
