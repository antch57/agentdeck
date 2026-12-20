# Design: per-group usage dashboard

## Context

See proposal.md for the why. What exists today:

- Hooks write `clients/<client>/state/events.jsonl`. `start` events carry
  `agent`, `agent_type` (the role, when launched as one) and `session_id`;
  `fold()` turns events into one card per subagent with `agent_type`
  (resolved to a team) and `parent` (set for helpers).
- `handle_hook` sees SubagentStop but stores only the result text. Claude Code
  also sends `agent_transcript_path` there; it is dropped today.
- Claude Code writes subagent transcripts to
  `~/.claude/projects/<cwd-slug>/<session_id>/subagents/agent-<agent_id>.jsonl`.
  Verified on this machine: the agent id in the file name equals the hook's
  `agent_id`, and each assistant line has `message.id`, `message.model` and
  `message.usage` with `input_tokens`, `cache_creation_input_tokens`,
  `cache_read_input_tokens`, `output_tokens`. One message is split across
  several lines that repeat the same id and usage (seen: 23 usage lines, 13
  unique ids), so naive summing over-counts.
- Group models live in `sub_agents/<group>/AGENT.md` frontmatter (`model:`);
  `agents_json()` already parses that frontmatter. A parallel change is
  adding `model:` to every group.
- Panes are plain `loop(render, client, once)` renderers; the board uses
  `fit()`, `header()`, `bar()` and `render_section()`.

## Goals / Non-Goals

Goals: show, per group, the share of tokens and the model, from data already
on disk, cheaply enough to refresh every second.

Non-goals:

- Dollar costs or price weighting (prices change; tokens are exact).
- Plan quota or rate-limit percentages: no local source exposes them.
- The head agent's own usage (it is not a group).
- Copilot token counts: Copilot hooks give no transcript; its runs count as
  runs with `n/a` tokens.
- Per-member or per-change breakdowns, charts over time, JSON export.

## Decisions

1. **Source: subagent transcripts, not hook payloads.** Hooks carry no token
   counts. Transcripts are exact and already written. Alternative: the
   `.meta.json` next to each transcript has a `model` field, but it is an
   undocumented internal file and has no tokens; we use only the documented
   hook path plus the transcript lines.
2. **Path: recorded first, located second.** Store `agent_transcript_path` on
   the `stop` event. For running subagents and history recorded before this
   change, glob `<config>/projects/*/<session_id>/subagents/agent-<id>.jsonl`
   (config = `$CLAUDE_CONFIG_DIR` or `~/.claude`). First match wins.
3. **Tokens = all four usage fields, deduplicated by `message.id`.** Lines
   without an id fall back to `requestId`, then to the line itself. This is
   the plain "tokens processed" number; cache reads are included, so long
   contexts weigh more. The user chose this basis.
4. **Percentage = share of the summed group tokens in the window.** Simple,
   always adds to ~100%, needs no config. Rounding is per row; rows may sum
   to 99-101%.
5. **Window = subagents started in the last 30 days, `--days N`, `0` = all.**
   The user asked for one month, to match the token reset cycle. A true
   billing-cycle reset date is not detectable: nothing on the machine
   exposes it, so a rolling 30-day window is the stand-in. A subagent
   belongs to the window by its `start` time, all its tokens included.
6. **Attribution.** Team from the card's `agent_type`; helpers walk `parent`
   to the top-level card and use its team; anything else is `other`. Helper
   launches do not add to the run count; only top-level members are runs.
7. **Model shown.** Configured model from frontmatter (parse with the same
   logic as `agents_json()`, extracted into a shared helper rather than
   duplicated), `inherit` when absent. Observed family = the family
   (`opus`/`sonnet`/`haiku`, matched as a substring of the model id, else the
   raw id) with the most tokens in the window. Show `(ran <family>)` when it
   differs from the configured value; for `inherit` that always shows what
   the group really ran (`triage · inherit (ran opus) · ...`).
8. **Where it lives: its own command and pane.** `agentdeck.py usage
   <client>` reuses `loop()`. The board stays about decisions; usage is a
   glanceable stat. The pane is added by splitting the last pane
   (`Lessons & Feedback`, `1.4`) so existing pane indices do not shift.
9. **Cache.** `state/usage.json`: `{path: {size, mtime, tokens_by_model}}`.
   Re-read only when size or mtime changes. Written atomically (temp file +
   replace). Corrupt cache = empty cache.

Row layout (40+ columns; `fit()` trims the tail, never the prefix):

```
GROUP USAGE · last 30 days · 3.5M tokens
build · sonnet · 34% ###....... · 1.2M tokens · 5 runs
review · opus (ran sonnet) · 21% ##........ · 735K tokens · 2 runs
qa · sonnet · 0% .......... · n/a · 2 runs
triage · inherit · 0% .......... · no runs   (no runs: no "ran" note)
```

Compact numbers: `<1000` as is, then `K` and `M` with one decimal below 10
(`1.2M`, `735K`).

## Risks / Trade-offs

- [Transcript format is Claude Code's, not a public contract] → parsing is
  defensive (skip bad lines, missing fields count 0) and covered by fixture
  tests; a format change degrades to `n/a`, never a crash.
- [Including cache reads makes long-running agents dominate] → stated in the
  header (`tokens`); the user chose this basis knowingly.
- [Glob over `~/.claude/projects` could be slow with many projects] → only
  for agents with no recorded path, and results are cached by agent id in
  the same cache file.
- [`bin/update` already respawns panes by stale indices (`1.4 stage`,
  `1.5 book`) that do not match `bin/agentdeck` (`1.4` is book)] → the pane
  task makes `bin/update` reload exactly the panes `bin/agentdeck` creates
  (sub_agents, board, book, usage) and drops the `stage` line (user's call).

## Migration Plan

Additive. Old events lack transcript paths and fall back to the glob. The
cache file is new and disposable. Rollback: remove the pane lines and the
command; recorded paths on stop events are harmless extra fields.
