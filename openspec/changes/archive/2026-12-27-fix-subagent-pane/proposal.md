# Fix the sub-agent pane under Claude Code

## Problem

Under the Claude harness the Sub-agents pane shows the wrong names, the wrong text and the wrong parentage, and the head agent is treated as a sub-agent. Evidence from the live log `clients/agentdeck/state/events.jsonl` (2242 events, 12-17 to 12-19):

- After a sub-agent finishes, the pane shows the head's next action as that sub-agent's result (`done: sending a helper: group-usage-dashboard task 2` on the row of the task 1 build).
- Rows carry names the head never gave: the head sent `delta` for task 1.1, `foxtrot` for 2.1, `november` for 4.1, `echo` for a review; the pane shows `alpha`, `charlie`, `echo`, `foxtrot`.
- 357 `tool`, 28 `sublaunch` and 15 `blocked` events are attributed to sub-agents that had already stopped. Every head `Agent` call after the first is logged as a `sublaunch` (a helper) of the last started sub-agent, never as a `launch`.
- The head's `git push` and `gh` calls were **blocked** with the sub-agent guard instead of **asking** the user, head approvals and the "AgentDeck's own files" check never fired, and the 3-helper limit counts the head's launches.

Cause: `normalize_hook_payload()` (agentdeck.py ~624) and `correlate_lifecycle_id()` (~676) infer a sub-agent ID from the payload's session ID, a fallback added for Copilot in commit 24be903 (12-18 00:16; ledger L1 was noted at 01:52 the same night). Claude Code sends the same `session_id` on every hook in a session, the head's and its sub-agents', and marks sub-agent calls with `agent_id` only. So a head call gets a synthetic `copilot-N` ID before any sub-agent starts, and afterwards the ID of the most recently started sub-agent (its `start` event stores the shared `session_id`). Existing tests never send `session_id` in Claude payloads, so this was not caught.

Two smaller faults make it visible: `fold()` lets a `tool` event overwrite the text of a row that has already stopped, and a `bind` (the launch result carrying the `subagent: <name>` header) never corrects the row's name when start-time matching guessed it.

## Proposed change

- Session-based identity (the session lookup and the per-session `copilot-N` IDs) applies to Copilot-shaped payloads only. A Claude-shaped `PreToolUse`/`PostToolUse` without `agent_id` is the head.
- `fold()` ignores `tool` events for a row that is not running (its result and feed stay as the stop left them).
- A `bind` sets the row's member name from its `subagent:` tag when no other running row holds that name.
- Add Claude fixtures that carry `session_id` and `transcript_path` like real Claude Code payloads; keep every Copilot fixture green.

## Scope

- `agentdeck.py`: `normalize_hook_payload()`, `correlate_lifecycle_id()`, the correlation guard in `handle_hook()`, and `fold()` (`tool` and `bind` branches).
- `tests/test_agentdeck.py`: Claude session fixtures, head restoration, fold hardening, Copilot regressions.

## Out of scope

- Hook format and Homebrew stable paths: change `fix-claude-hook-format` (branch `fix/claude-hook-format`, not in `origin/main` or 0.3.0). Until it ships, `brew upgrade` to 0.3.0 removed `Cellar/agentdeck/0.2.1`, which `clients/agentdeck/.claude/settings.json` still names, so no hook runs and the pane is frozen. That is a second, separate cause of an empty pane.
- Claude sessions not started by `agentdeck <client>` (ledger L11): they get no `--settings` and no `--agents`, so no hooks run and the roles are missing. Expected; the pane only tracks launched heads.
- Copilot identity rules, rendering layout, tmux, and existing state logs (old misattributed events are not rewritten).
- Claude Code's internal helpers (prompt suggestions, recaps) that send `SubagentStop` with no start: already ignored by `fold()`.
