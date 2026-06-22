## ADDED Requirements

### Requirement: Pipeline annotation_text shall contain visible content
The Pipeline SHALL ensure that `RiskItem.annotation_text` contains at least one non-whitespace character. When building `annotation_text` from `matched_opinion` and `thought`, whitespace-only values SHALL be treated the same as empty/None values and skipped in favor of the next fallback.

#### Scenario: Whitespace-only thought is skipped in favor of fallback
- **WHEN** `judgment.matched_opinion` is None and `judgment.thought` is `"   "` (whitespace only)
- **THEN** `annotation_text` SHALL be `"审查意见: 存在偏离"` (the fallback), NOT `"   "`

#### Scenario: Whitespace-only matched_opinion is skipped
- **WHEN** `judgment.matched_opinion` is `"\n\n"` (whitespace only) and `judgment.thought` is `"实际分析内容"`
- **THEN** `annotation_text` SHALL be `"实际分析内容"`

#### Scenario: Valid matched_opinion is used as-is
- **WHEN** `judgment.matched_opinion` is `"需要整改"`
- **THEN** `annotation_text` SHALL be `"需要整改"`

#### Scenario: All fields empty or whitespace uses fallback
- **WHEN** `judgment.matched_opinion` is None and `judgment.thought` is `""`
- **THEN** `annotation_text` SHALL be `"审查意见: 存在偏离"`

### Requirement: Merged RiskItem shall inherit visible annotation_text
When the merge engine produces a merged RiskItem, the `annotation_text` inherited from the source item SHALL contain visible content. This is guaranteed by the Pipeline-level fix — the merge engine SHALL NOT add its own fallback logic.

#### Scenario: Merged item preserves non-whitespace annotation_text
- **WHEN** two adjacent same-section RiskItems are merged and the first item's `annotation_text` is `"需要整改"`
- **THEN** the merged RiskItem's `annotation_text` SHALL be `"需要整改"`

#### Scenario: Merged item from whitespace-source has fallback content
- **WHEN** two adjacent same-section RiskItems are merged and the source item was created with whitespace-only `thought` from the LLM
- **THEN** the merged RiskItem's `annotation_text` SHALL be the Pipeline fallback string (guaranteed by upstream fix), NOT whitespace

### Requirement: Probe tests shall verify the annotation_text data flow
The test suite SHALL include probe tests that verify `annotation_text` content at each stage of the data flow: Pipeline construction → merge engine → CommentBuilder XML output.

#### Scenario: Pipeline probe test verifies whitespace filtering
- **WHEN** a RiskItem is constructed with `matched_opinion=None` and `thought="   "`
- **THEN** the test SHALL verify `annotation_text` is `"审查意见: 存在偏离"` (not whitespace)

#### Scenario: End-to-end probe test verifies Word XML content
- **WHEN** a RiskItem with pipeline-built `annotation_text` flows through merge and CommentBuilder
- **THEN** the test SHALL verify the generated `<w:t>` element contains at least one non-whitespace character
