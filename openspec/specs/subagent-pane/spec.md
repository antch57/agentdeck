# subagent-pane Specification

## Purpose

How hook events are attributed to the head or a sub-agent so the sub-agent pane shows the right rows, names and results.

## Requirements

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

### Requirement: Rows keep their own result and name

`fold()` MUST NOT change a stopped row's result text from later `tool` events, and a `bind` carrying a `subagent:` tag MUST set the top-level row's name to that tag when no other running row has that name.

#### Scenario: Tool event after stop does not overwrite the result

- **GIVEN** sub-agent `x1` stopped with `RESULT: done - task 1 committed`
- **WHEN** a `tool` event for `x1` with `now` `sending a helper: task 2` is folded
- **THEN** `x1`'s row status is `done` and its `now` is `task 1 committed`.

#### Scenario: Bind corrects a guessed name

- **GIVEN** two head launches, `subagent: delta / ... task 1: a` then `subagent: foxtrot / ... task 2: b`
- **AND** `SubagentStart` arrives for `x2` before `x1`
- **WHEN** the `bind` events for `x1` (description of task 1) and `x2` (description of task 2) are folded
- **THEN** `x1`'s row is named `delta` with task `task 1: a` and `x2`'s row is named `foxtrot` with task `task 2: b`.

#### Scenario: Bind does not steal a running name

- **GIVEN** a running row named `delta` whose own `bind` carried `subagent: delta`, or that has no `bind` yet
- **WHEN** a `bind` for another running row carries `subagent: delta`
- **THEN** that other row keeps its current name (it remembers `delta` as wanted).

#### Scenario: Bind swaps with a mislabelled holder

- **GIVEN** a running row named `delta` whose own `bind` carried a different tag (for example `subagent: foxtrot`)
- **WHEN** a `bind` (or an early `bind` whose `SubagentStart` arrives now) for another running row carries `subagent: delta`
- **THEN** the two rows swap names, and the holder then claims its own tag if it is free
- **AND** when the holder has no `bind` yet, the other row keeps its guess until the holder's `bind` arrives, so names can lag by one event.

#### Scenario: A freed name goes to the row that wanted it

- **GIVEN** a running row left on a guessed name because the name its `bind` carried (`delta`) was held
- **WHEN** the holder is renamed to its own tag, freeing `delta`
- **THEN** the waiting row is renamed `delta`, and its helpers and cards (including a helper's blocked card) follow.
