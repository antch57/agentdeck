# Proposal: per-group usage dashboard

## Why

Each sub-agent group is being pinned to a model tier (opus for heavy-logic
groups, sonnet for most work, haiku for light writing). The user has no way
to see whether that split is paying off: which groups burn the most tokens,
and which model each group is actually running on. Claude Code already writes
per-subagent transcripts with exact token counts and model ids, and AgentDeck
already knows which group each subagent belongs to, so the data exists; it is
just not shown.

## What Changes

- AgentDeck records where each subagent's transcript lives when the subagent
  stops (Claude Code's `agent_transcript_path`), with a fallback lookup by
  session id and agent id for running or older subagents.
- A usage reader totals each subagent's tokens (input, cache writes, cache
  reads, output) and models from its transcript, counting each API message
  once, and caches the totals so a live pane stays cheap.
- Usage rolls up per group: helpers count toward their top-level member's
  group; subagents with no group land in an `other` row.
- A new `agentdeck.py usage <client> [--once] [--days N]` command renders a
  live-refreshing dashboard, one row per group, every row starting with the
  group name: `build · sonnet · 34% ###....... · 1.2M tokens · 5 runs`.
  The model shown is the group's configured model (from its `AGENT.md`
  frontmatter, `inherit` when unset), with a note when the runs actually
  used a different one.
- The dashboard opens as a fifth tmux pane ("Usage") in the client window,
  and `agentdeck update` reloads it.

## Capabilities

### New Capabilities

- `group-usage`: collecting per-subagent token usage and models, attributing
  it to groups, and showing a per-group usage dashboard.

### Modified Capabilities

None (no specs exist yet under `openspec/specs/`).

## Impact

- `agentdeck.py`: `handle_hook` (SubagentStop records the transcript path),
  new usage helpers and renderer, `main` dispatch, module help text.
- `bin/agentdeck`, `bin/update`: one more pane.
- `README.md`: the new command and pane.
- `tests/test_agentdeck.py`: new usage tests with fake transcripts.
- New state file `clients/<client>/state/usage.json` (cache, safe to delete).
- No new dependencies; no network calls. Copilot runs have no transcripts,
  so their tokens show as `n/a`.
