### Requirement: Query current parameters
The system SHALL expose `GET /api/v1/config/parameters` that returns all tunable parameters with their current effective value, default value, parameter type, and whether the current value is overridden.

#### Scenario: Query all parameters with no overrides
- **WHEN** a client sends `GET /api/v1/config/parameters` and no parameters have been modified
- **THEN** the system SHALL return a JSON array where every item has `current_value` equal to `default_value` and `is_overridden` is `false`

#### Scenario: Query parameters after partial override
- **WHEN** a client has previously updated `RetrievalConfig.SIMILARITY_GATE_THRESHOLD` to `0.5` and sends `GET /api/v1/config/parameters`
- **THEN** the system SHALL return `RetrievalConfig.SIMILARITY_GATE_THRESHOLD` with `current_value: 0.5`, its original `default_value`, and `is_overridden: true`; all other parameters SHALL have `is_overridden: false`

### Requirement: Update parameters
The system SHALL expose `PUT /api/v1/config/parameters` that accepts a JSON body with a list of `{name, value}` pairs and updates each parameter's runtime value.

#### Scenario: Successful single parameter update
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8}]`
- **THEN** the system SHALL validate the value is a float within [0.0, 1.0], apply the override, and return `200` with a success response listing the updated parameter

#### Scenario: Successful batch parameter update
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "RetrievalConfig.MMR_LAMBDA", "value": 0.8}, {"name": "PipelineConfig.CHUNK_SIZE", "value": 100}]`
- **THEN** the system SHALL apply all valid overrides atomically and return `200` with each parameter's update status

#### Scenario: Reject unknown parameter name
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "RetrievalConfig.NON_EXISTENT", "value": 1}]`
- **THEN** the system SHALL return `400` with an error message indicating the parameter name is not recognized, and SHALL NOT apply any overrides from the request

#### Scenario: Reject invalid parameter type
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "RetrievalConfig.MMR_LAMBDA", "value": "not_a_number"}]`
- **THEN** the system SHALL return `400` with an error message indicating the value type is invalid (expected float), and SHALL NOT apply any overrides

#### Scenario: Reject out-of-range parameter value
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "RetrievalConfig.SIMILARITY_GATE_THRESHOLD", "value": 5.0}]`
- **THEN** the system SHALL return `400` with an error message indicating the value is out of the allowed range [0.0, 1.0], and SHALL NOT apply any overrides

#### Scenario: Reject protected parameter
- **WHEN** a client sends `PUT /api/v1/config/parameters` with body `[{"name": "Settings.db_password", "value": "hacked"}]`
- **THEN** the system SHALL return `400` with an error message indicating the parameter is not modifiable, and SHALL NOT apply any overrides

### Requirement: Reset parameters to defaults
The system SHALL expose `POST /api/v1/config/parameters/reset` that clears all runtime overrides and restores every parameter to its default value.

#### Scenario: Reset all overrides
- **WHEN** a client has previously overridden multiple parameters and sends `POST /api/v1/config/parameters/reset`
- **THEN** the system SHALL clear all overrides and return `200` with a confirmation message; subsequent `GET /api/v1/config/parameters` SHALL show all parameters with `is_overridden: false`

#### Scenario: Reset with no overrides
- **WHEN** no parameters have been overridden and a client sends `POST /api/v1/config/parameters/reset`
- **THEN** the system SHALL return `200` (idempotent) with a message indicating no overrides were present

### Requirement: Thread-safe parameter access
The ParameterManager SHALL guarantee that concurrent reads and writes to parameters do not produce race conditions or inconsistent state.

#### Scenario: Concurrent read during write
- **WHEN** one thread is updating parameters via `PUT /api/v1/config/parameters` while another thread reads parameters via the engine layer (e.g., `RetrievalConfig.FINAL_TOP_K`)
- **THEN** the reading thread SHALL receive either the old value or the new value (never a corrupted or partial value)

### Requirement: Engine layer transparent adoption
The existing engine code that accesses `RetrievalConfig.*`, `PipelineConfig.*`, `DocumentConfig.*` class attributes SHALL continue to work without modification after the ParameterManager is introduced.

#### Scenario: Engine reads updated retrieval threshold
- **WHEN** `RetrievalConfig.SIMILARITY_GATE_THRESHOLD` is updated to `0.5` via the API, and the retrieval filter subsequently evaluates `RetrievalConfig.SIMILARITY_GATE_THRESHOLD`
- **THEN** the filter SHALL receive the value `0.5`

#### Scenario: Engine reads default after reset
- **WHEN** all parameters are reset via the API, and the document parser subsequently reads `DocumentConfig.MAX_CHUNK_LENGTH`
- **THEN** the parser SHALL receive the original default value `300`
