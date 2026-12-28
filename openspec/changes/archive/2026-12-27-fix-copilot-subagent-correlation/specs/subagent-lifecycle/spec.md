# Subagent lifecycle correlation

## Requirements

### Requirement: Materialize Copilot-launched subagents

The hook handler MUST correlate Copilot launch, start, tool, and stop payloads to one canonical identity when Copilot uses an alternate identifier field or nesting.

#### Scenario: Copilot head launch becomes visible

- **GIVEN** a head `Agent` or `Task` call records `launch`
- **AND** Copilot returns its asynchronous launch response and lifecycle start payload
- **WHEN** AgentDeck folds the event log
- **THEN** the sub-agent pane contains one row retaining repository, change, task, and role label
- **AND** later tool and stop events update that row

#### Scenario: Copilot identifier shape differs

- **GIVEN** a Copilot response or lifecycle payload carries its ID with Copilot's alternate spelling or nesting instead of Claude's `agent_id`
- **WHEN** the hook processes it
- **THEN** the ID is extracted and canonicalized, the bind/start relationship is consumed, and the launch is not left queued

#### Scenario: Copilot lifecycle callback has no usable top-level ID

- **GIVEN** a callback omits a usable top-level ID and one compatible launch/sublaunch is queued for its parent/description
- **WHEN** AgentDeck folds the events
- **THEN** it correlates that launch, creates a stable identity for later tool/stop events, and matches two compatible launches FIFO

#### Scenario: Copilot helper retains its parent

- **GIVEN** a Copilot subagent launches a helper with Copilot-shaped lifecycle IDs
- **WHEN** AgentDeck folds the events
- **THEN** the helper appears beneath its parent with existing helper naming/color behavior and creates no head waiting card on completion

### Requirement: Preserve existing Claude and test behavior

The change MUST preserve the current Claude lifecycle contract and card, label, result, and helper semantics.

#### Scenario: Claude lifecycle remains compatible

- **GIVEN** current Claude `agent_id` lifecycle payloads and an `agentId` tool response
- **WHEN** AgentDeck processes and folds them
- **THEN** the existing row, labels, status, tool feed, and waiting-card behavior remain unchanged

#### Scenario: Unknown stop remains ignored

- **GIVEN** a stop with no matching start and no explicit result line
- **WHEN** AgentDeck folds it
- **THEN** it creates neither a row nor a waiting item

#### Scenario: Existing helper and card rules remain unchanged

- **GIVEN** current helper, failed-result, question-result, and completed-build fixtures
- **WHEN** focused and full tests run
- **THEN** they pass without renderer or tmux changes
