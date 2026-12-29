# group-usage Specification

## Purpose

How AgentDeck measures each subagent's token usage from its transcript and reports usage per group.

## Requirements

### Requirement: Record each subagent's transcript location

When a subagent stops, AgentDeck MUST store the transcript path supplied by
the harness (`agent_transcript_path`) with that subagent's stop event. When no
path was recorded, AgentDeck MUST look for the transcript at
`<claude config dir>/projects/*/<session_id>/subagents/agent-<agent_id>.jsonl`,
where the claude config dir is `$CLAUDE_CONFIG_DIR` or `~/.claude`.

#### Scenario: Stop event keeps the harness transcript path

- **GIVEN** a running subagent `a1` in client `acme`
- **WHEN** a SubagentStop hook arrives for `a1` with `agent_transcript_path` set to `/tmp/t/agent-a1.jsonl`
- **THEN** the stored stop event for `a1` carries that path.

#### Scenario: Transcript found by session id when no path was recorded

- **GIVEN** a start event for agent `a2` with session id `s9` and no recorded transcript path
- **AND** a file `projects/x/s9/subagents/agent-a2.jsonl` under the claude config dir
- **WHEN** usage is collected
- **THEN** that file is read as `a2`'s transcript.

### Requirement: Count a subagent's tokens and models from its transcript

For each subagent transcript, AgentDeck MUST total `input_tokens`,
`cache_creation_input_tokens`, `cache_read_input_tokens` and `output_tokens`
from assistant messages, counting each message id once even when the
transcript repeats it across several lines, and MUST record tokens per model
id. Lines that are not valid JSON or carry no usage MUST be skipped.

#### Scenario: Repeated message lines count once

- **GIVEN** a transcript where message `m1` appears on three lines with usage input 2, cache writes 100, cache reads 50, output 10, model `claude-sonnet-4-5`
- **AND** message `m2` appears once with input 1, output 5, same model
- **WHEN** the subagent's usage is read
- **THEN** its total is 168 tokens, all attributed to `claude-sonnet-4-5`.

#### Scenario: Malformed lines are skipped

- **GIVEN** a transcript with one invalid JSON line and one valid assistant message of 20 tokens
- **WHEN** the subagent's usage is read
- **THEN** its total is 20 tokens and no error is raised.

#### Scenario: Missing transcript means unknown usage

- **GIVEN** a subagent with no recorded path and no transcript file found (for example a Claude run whose transcript was deleted)
- **WHEN** usage is collected
- **THEN** the subagent counts as a run of its group with unknown tokens.

### Requirement: Attribute usage to groups

Each top-level subagent's usage MUST be credited to its group (its role,
one of the configured teams). A helper's usage MUST be credited to the group
of its top-level member. A subagent with no group MUST be credited to a
group named `other`. The head agent's own usage MUST NOT be counted.

#### Scenario: Helper usage rolls up to the member's group

- **GIVEN** a `design` subagent with 1000 tokens and a helper it launched with 500 tokens
- **WHEN** usage is aggregated
- **THEN** `design` shows 1500 tokens and 1 run.

#### Scenario: Ungrouped subagent lands in other

- **GIVEN** a `general-purpose` subagent with no team name in its label and 300 tokens
- **WHEN** usage is aggregated
- **THEN** a row `other` shows 300 tokens.

### Requirement: Percentage is each group's share of all group tokens

A group's percentage MUST be its tokens divided by the summed tokens of all
groups in the window, rounded to a whole percent. Runs with unknown tokens
MUST be excluded from both sides. When no tokens are known the percentage
MUST show as `0%`.

#### Scenario: Shares of the total

- **GIVEN** `build` with 600 tokens, `review` with 300 and `design` with 100 in the window
- **WHEN** the dashboard renders
- **THEN** `build` shows `60%`, `review` `30%` and `design` `10%`.

#### Scenario: Nothing recorded yet

- **GIVEN** a client with no subagent runs
- **WHEN** the dashboard renders
- **THEN** every group row shows `0%` and `no runs`.

### Requirement: Usage window

The dashboard MUST count subagents that started within the last 30 days by
default. `--days N` (or `--days=N`) MUST change the window to N days, and
`--days 0` MUST count all recorded runs. The header MUST read `last 1 day`
for a one-day window, `all time` for `--days 0`, and `last N days` otherwise. A non-numeric or negative `--days` value MUST exit
non-zero with a usage message.

#### Scenario: Old runs fall outside the default window

- **GIVEN** a `build` run started 40 days ago and a `build` run started today
- **WHEN** `agentdeck.py usage acme --once` runs
- **THEN** `build` shows 1 run
- **AND** with `--days 0` the header reads `all time` and `build` shows 2 runs.

#### Scenario: Equals form of the window

- **GIVEN** a `build` run started 10 days ago and a `build` run started today
- **WHEN** `agentdeck.py usage acme --once --days=7` runs
- **THEN** the header reads `last 7 days` and `build` shows 1 run.

#### Scenario: Bad window value is rejected

- **WHEN** `agentdeck.py usage acme --once --days soon` runs
- **THEN** it exits non-zero and prints the usage line.

### Requirement: Group-prefixed dashboard rows

`agentdeck.py usage <client>` MUST render one row per configured group, in
the configured team order, plus `other` only when it has runs. Every row MUST
begin with the group name, followed by the model, the percentage, a share
bar, the compact token total (`n/a` when unknown) and the run count,
separated by ` · `. With `--once` the command MUST print once and exit;
without it the pane MUST refresh like the board.

#### Scenario: Row format

- **GIVEN** the `models` setting maps `build` to `sonnet`, and `build` has 1,200,000 tokens in 5 runs that used `claude-sonnet-4-5`, and 34% of the total
- **WHEN** `agentdeck.py usage acme --once` runs
- **THEN** the `build` row starts with `build · sonnet · 34%` and contains `1.2M tokens` and `5 runs`.

#### Scenario: Unknown tokens

- **GIVEN** `qa` with 2 runs and no transcripts
- **WHEN** the dashboard renders
- **THEN** the `qa` row starts with `qa ·` and shows `n/a` tokens and `2 runs`.

#### Scenario: Narrow pane

- **GIVEN** a pane 40 columns wide
- **WHEN** the dashboard renders
- **THEN** no line is wider than 40 columns and each row still starts with its group name.

#### Scenario: Very narrow pane keeps the share

- **GIVEN** a pane 36 columns wide (anything under 50 columns) and the `models` setting maps `documentation` to `haiku`, holding 34% of the total
- **WHEN** the dashboard renders
- **THEN** the `documentation` row starts with `documentation · 34% · haiku`, with no bar and no `(ran …)` note
- **AND** no line is wider than 36 columns.

### Requirement: Model shown per group

The model in a group's row MUST be the group's value in the client's
resolved `models` setting (built-in defaults layered with its settings files
and flags), or `inherit` when that value is `default`. The `other` row MUST show
`mixed`. When the group's runs in the
window mostly used a different model family, the row MUST add
`(ran <family>)` after the configured model.

#### Scenario: Configured and actual model differ

- **GIVEN** the `models` setting maps `review` to `opus`, and its runs used `claude-sonnet-4-5`
- **WHEN** the dashboard renders
- **THEN** the `review` row starts with `review · opus (ran sonnet) ·`.

#### Scenario: Group left to the harness default

- **GIVEN** the `models` setting maps `triage` to `default`
- **WHEN** the dashboard renders
- **THEN** the `triage` row starts with `triage · inherit ·`.

#### Scenario: Other row model

- **GIVEN** an ungrouped `general-purpose` run
- **WHEN** the dashboard renders
- **THEN** the `other` row shows `mixed` as its model.

### Requirement: Usage cache

AgentDeck MUST cache each transcript's totals in the client's state folder,
keyed by transcript path with its size and modification time, and MUST
re-read a transcript only when either changes. Deleting the cache MUST only
cost a re-read.

#### Scenario: Unchanged transcript is not re-read

- **GIVEN** usage was collected once for transcript `T`
- **WHEN** usage is collected again and `T` has not changed
- **THEN** `T` is not opened again and the totals are the same.

#### Scenario: Grown transcript is re-read

- **GIVEN** usage was collected once for transcript `T`
- **WHEN** a new assistant message is appended to `T` and usage is collected again
- **THEN** the new message's tokens are included.

### Requirement: Usage pane in the client window

The client window MUST open the usage dashboard as its own pane titled
`Usage`, and `agentdeck update` MUST reload that pane like the other
right-hand panes.

#### Scenario: Launcher opens the pane

- **WHEN** the launcher script is read
- **THEN** it starts `agentdeck.py usage <client>` in a pane titled `Usage`
- **AND** `bash -n bin/agentdeck bin/update` passes.

#### Scenario: Update reloads exactly the launcher's panes

- **WHEN** the update script is read
- **THEN** it respawns the same pane indices and commands that the launcher creates (sub-agents, board, Lessons & Feedback, usage)
- **AND** it no longer starts the non-existent `stage` command.

#### Scenario: Update adds the Usage pane to an older window

- **GIVEN** an open window without pane 1.5 (opened before this change)
- **WHEN** `agentdeck update` reloads the panes
- **THEN** it splits pane 1.4 to start `agentdeck.py usage <client>` and titles it `Usage`, as the launcher does, instead of respawning a missing pane.
