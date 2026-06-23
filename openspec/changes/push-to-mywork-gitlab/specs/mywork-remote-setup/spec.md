## ADDED Requirements

### Requirement: Git user identity configuration
The system SHALL configure the project-level Git user identity with `user.name` set to `张子凡` and `user.email` set to `zhangzf@windeyenergy.com`.

#### Scenario: Configure user identity for the project
- **WHEN** the git configuration commands are executed
- **THEN** `git config user.name` SHALL return `张子凡` and `git config user.email` SHALL return `zhangzf@windeyenergy.com`

#### Scenario: User identity does not affect global config
- **WHEN** project-level git config is set
- **THEN** `git config --global user.name` SHALL remain unchanged from its previous value

### Requirement: Add mywork remote
The system SHALL add a new git remote named `mywork` pointing to `http://10.220.100.30/zhangzf/mywork.git`.

#### Scenario: Add mywork remote successfully
- **WHEN** `git remote add mywork` is executed with the target URL
- **THEN** `git remote -v` SHALL list `mywork` with fetch and push URLs set to `http://10.220.100.30/zhangzf/mywork.git`

#### Scenario: Existing remotes are preserved
- **WHEN** the `mywork` remote is added
- **THEN** `origin` (GitHub) and `datacenter` (internal GitLab) remotes SHALL remain unchanged

### Requirement: Verify remote connectivity
The system SHALL verify network connectivity to the `mywork` remote before proceeding with push operations.

#### Scenario: Remote is reachable
- **WHEN** `git ls-remote mywork` is executed and the GitLab server is accessible
- **THEN** the command SHALL return successfully (with or without refs listed)

#### Scenario: Remote is unreachable
- **WHEN** `git ls-remote mywork` is executed and the GitLab server is not accessible
- **THEN** the command SHALL fail with a network error, and the process SHALL stop before attempting push
