## ADDED Requirements

### Requirement: External database connection pool
The system SHALL maintain a separate database connection pool for the external business system database, configured independently from the local database.

#### Scenario: External connection pool initialization
- **WHEN** the application starts with `EXT_DB_HOST`, `EXT_DB_PORT`, `EXT_DB_USER`, `EXT_DB_PASSWORD` configured in `.env`
- **THEN** the system SHALL create a separate connection pool to the external database (`10.1.26.200:31142`)

#### Scenario: External connection failure does not affect local operations
- **WHEN** the external database is unreachable
- **THEN** the local database operations SHALL continue to function normally, and the external connection failure SHALL be logged

### Requirement: External database configuration in environment
The system SHALL support external database connection parameters and table name mappings via environment variables.

#### Scenario: Environment variable configuration
- **WHEN** the `.env` file contains `EXT_DB_HOST=10.1.26.200`, `EXT_DB_PORT=31142`, `EXT_DB_USER=root`, `EXT_DB_PASSWORD=windey@2026.`, and external table name mappings (e.g., `EXT_TABLE_TECHNICAL=xxx`, `EXT_TABLE_BUSINESS=yyy`)
- **THEN** the system SHALL use these values to establish the external database connection pool and resolve table names per lib_type

#### Scenario: External database configuration is optional
- **WHEN** the `.env` file does not contain external database configuration
- **THEN** the system SHALL not create the external connection pool and return an error when external sync is attempted

### Requirement: Replace strategy — clear local then full import
The external sync SHALL use a replace strategy: physically clear the local rule table first, then bulk import all rules from the external table.

#### Scenario: Successful full replace sync
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with body `{"lib_type": "technical"}`
- **THEN** the system SHALL: (1) connect to the external database, (2) read all rules from the configured external table, (3) `DELETE FROM` the local table to clear all data, (4) bulk `INSERT INTO` the local table with all external rules, (5) sync all rules to Qdrant, (6) rebuild BM25

#### Scenario: External table has no data
- **WHEN** the external table is empty
- **THEN** the system SHALL still clear the local table but skip the import step, and return a result indicating 0 rules synced

#### Scenario: External sync failure preserves local data safety
- **WHEN** the import step fails after the local table has been cleared
- **THEN** the system SHALL log the failure with full details; the caller is responsible for re-triggering the sync

### Requirement: External sync triggered by manual API call
The external database sync SHALL be triggered manually via API, not by a scheduled task.

#### Scenario: Manual trigger
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with body `{"lib_type": "technical"}`
- **THEN** the system SHALL execute the full replace sync for that lib_type

#### Scenario: Invalid lib_type
- **WHEN** a client sends `POST /api/v1/rules/full-sync` with an invalid `lib_type`
- **THEN** the system SHALL return HTTP `400` with an error message

### Requirement: External table uses internal field naming convention
The external database table SHALL use the same field names as the internal rule tables: `rule_id`, `category`, `rule_content`, `standard_opinion`, `rectification_guidance`, `keywords`, `synonyms`, `is_active`.

#### Scenario: Direct field mapping
- **WHEN** reading rules from the external table
- **THEN** the system SHALL read fields by the internal naming convention without any field name transformation or mapping
