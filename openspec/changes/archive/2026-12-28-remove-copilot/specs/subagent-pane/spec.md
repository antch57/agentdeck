# Spec Delta

## MODIFIED Requirements

### Requirement: Claude head calls are never attributed to a sub-agent

AgentDeck MUST treat a `PreToolUse` or `PostToolUse` without `agent_id` as the head's, whatever its `session_id`, and MUST NOT infer or synthesize an agent ID from the session.

#### Scenario: Head launch after a sub-agent started is a launch

- **GIVEN** Claude-shaped payloads that all carry `session_id` `S` and a `transcript_path`
- **AND** the head launched sub-agent `x1` (`subagent: delta / repo: api / change: c / task 1: a`) and `SubagentStart` with `agent_id` `x1` was handled
- **WHEN** the head sends a second `Agent` PreToolUse with `session_id` `S`, no `agent_id`, and `subagent: foxtrot / repo: api / change: c / task 2: b`
- **THEN** the event log gets a `launch` event for it and no `sublaunch`
- **AND** no `tool` event is appended for `x1`.

#### Scenario: Head call before any sub-agent gets no synthetic ID

- **GIVEN** an empty event log
- **WHEN** a Claude-shaped `PreToolUse` for `Bash` with `session_id` `S` and no `agent_id` is handled
- **THEN** no event with a non-empty `agent` is appended.

#### Scenario: Head's outside actions ask instead of being blocked

- **GIVEN** a running sub-agent `x1` started with `session_id` `S`
- **WHEN** a Claude-shaped head `PreToolUse` for `Bash` `git push origin main` with `session_id` `S` and no `agent_id` is handled
- **THEN** the hook returns `permissionDecision` `ask`
- **AND** no `blocked` event is appended.

#### Scenario: Head launches do not count toward a sub-agent's helper limit

- **GIVEN** a running sub-agent `x1` started with `session_id` `S`
- **WHEN** the head sends four `Agent` PreToolUse calls with `subagent_type` `build`, `session_id` `S` and no `agent_id`
- **THEN** none of them is denied
- **AND** four `launch` events are appended.

#### Scenario: Sub-agent tool calls still reach their row

- **GIVEN** running sub-agents `x1` and `x2` started with the same `session_id` `S`
- **WHEN** a Claude-shaped `PreToolUse` for `Bash` `pytest` with `agent_id` `x2` and `session_id` `S` is handled
- **THEN** a `tool` event is appended for `x2` and the pane row for `x2` shows `pytest`.

## REMOVED Requirements

### Requirement: Copilot identity is unchanged

**Reason**: AgentDeck runs on Claude Code only. Copilot payloads, session-based identity and the `hook-auto --copilot` entry are gone. The Claude-side behavior this requirement also covered is kept by "Claude head calls are never attributed to a sub-agent" and by `claude-harness` ("Hook payloads are read in Claude Code's shape").

**Migration**: None. Old event logs that hold `copilot-N` agents still fold. Those rows age out like any finished row.
