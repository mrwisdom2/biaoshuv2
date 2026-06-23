## ADDED Requirements

### Requirement: Stage and commit uncommitted changes
The system SHALL stage all uncommitted changes and create a descriptive commit before pushing.

#### Scenario: Commit modified and untracked files
- **WHEN** there are modified files and untracked files in the working directory
- **THEN** `git add -A` SHALL stage all changes, and `git commit` SHALL create a commit with a descriptive message summarizing the changes

#### Scenario: No changes to commit
- **WHEN** the working directory is clean (no modified or untracked files)
- **THEN** the system SHALL skip the commit step and proceed directly to push

### Requirement: Push current branch to mywork remote
The system SHALL push the current branch (`zifan`) with its complete commit history to the `mywork` remote.

#### Scenario: Successful push to mywork
- **WHEN** `git push -u mywork zifan` is executed
- **THEN** the `mywork` remote SHALL contain all commits from the `zifan` branch, and the local branch SHALL track `mywork/zifan`

#### Scenario: Push with authentication
- **WHEN** the push command is executed and GitLab requires authentication
- **THEN** the user SHALL be prompted for credentials, or cached credentials SHALL be used automatically

### Requirement: Verify push success
The system SHALL verify that the push completed successfully by comparing local and remote commit history.

#### Scenario: Local and remote are in sync
- **WHEN** push completes successfully
- **THEN** `git log mywork/zifan --oneline -1` SHALL match `git log zifan --oneline -1`

#### Scenario: Origin remote is unaffected
- **WHEN** push to `mywork` completes
- **THEN** `git log origin/zifan` (if it exists) SHALL remain at its previous state, unchanged by the push
