# Design: fix-subagent-pane

## Context

- Hook flow: head `Agent`/`Task` PreToolUse appends `launch`; a sub-agent's appends `sublaunch` with `parent`; PostToolUse appends `bind` when the response carries an agent ID; `SubagentStart`/`SubagentStop` append `start`/`stop`; sub-agent tool calls append `tool`. `fold()` builds rows; `subagent_state()` picks what the pane shows.
- "Who is calling" is decided by `aid = norm_id(d.get("agent_id"))` in `handle_hook()` (~1048). Empty `aid` means the head: head approvals, the AgentDeck-files check, the role deny, and `launch` (not `sublaunch`) all depend on it.
- Claude Code contract (observed in the log): every hook carries `hook_event_name`, `session_id`, `transcript_path`; tool hooks from inside a sub-agent also carry `agent_id`; the head's never do. Two concurrent sub-agents (21:03-21:05) each got their own `tool` events, so `agent_id` is reliable.
- Copilot payloads use a camelCase envelope (`sessionId`, `toolCalls`/`toolName`/`toolArgs`, `agentType`, `hookEventName`, `lastAssistantMessage`) and may omit IDs; the session fallback exists for them (tests ~291-385).
- `main()` runs `normalize_hook_payload()` and `handle_hook()` runs it again, so detection must give the same answer on a normalized dict.

## Goals

- Under Claude, the head is never given an agent ID; head launches are `launch` events.
- Rows keep the name the head gave and the result their stop gave.
- Copilot behavior and tests unchanged.

## Non-goals / anti-goals

- No change to Copilot correlation rules (the head/sub-agent conflation possible when Copilot shares a `sessionId` is a follow-up, not touched here).
- No rewrite of existing `events.jsonl`; no renderer or tmux changes.
- Anti-goal: a fix that keys on the client's configured harness only. The entry point is the strongest signal, but `hook-auto` itself is shared: the Claude plugin (`hooks/hooks.json`) and the Copilot plugin (repo-root `hooks.json`) both run `hooks/agentdeck-hook.sh` -> `agentdeck.py hook-auto`. Only Copilot's own hook files pass `--copilot` (the repo-root `hooks.json` and `install_copilot_hooks()`), and only then does `handle_auto_hook()` mark payloads Copilot (`_copilot`). Bare `hook-auto` (Claude plugin) and `hook <client>` keep payload shape (`is_copilot_payload()`) as the judge. Never tag every `hook-auto` payload Copilot: that puts the Claude head back on a `copilot-N` row.

## Approaches considered

1. **Gate session inference on payload shape (chosen).** Claude-shaped payloads never use session inference. Smallest change that removes the cause; Copilot path untouched.
2. **Store the head's session ID and exclude it.** Claude sub-agents share that session ID, so it cannot separate the two. Rejected.
3. **Make `_agent_for_session()` ignore stopped agents.** Head calls would still get a running sub-agent's ID (or `copilot-N`) whenever one is out. Rejected.

## Decisions

### Payload shape

A helper `is_copilot_payload(d)` returns true when `d` has any Copilot envelope key: `toolCalls`, `toolName`, `toolArgs`, `sessionId`, `hookEventName`, `agentType`, `lastAssistantMessage`, or the `_copilot` marker. Normalization only adds snake_case keys and `_copilot`, so the answer is the same before and after normalization. Everything else is Claude-shaped.

### Where it applies

- `normalize_hook_payload()`: the block starting `session_id = _session_id(d)` / `if session_id and not lifecycle_id(d):` runs only for Copilot payloads. The later identifier-less `SubagentStart`/`SubagentStop` block is unchanged (Claude always sends `agent_id` on those, so it is inert for Claude).
- `correlate_lifecycle_id()`: the `_agent_for_session()` lookup runs only for Copilot payloads.
- `handle_hook()`: the correlation guard (~1054) no longer triggers on `_session_id(d)` alone for Claude payloads: for a Claude-shaped `PreToolUse`/`PostToolUse` with no `agent_id`, `aid` stays empty.

### Fold hardening

- `tool` branch (~1288): when the row's status is not `running`, skip the event (no change to `now`, `feed` or `last`). A resumed agent gets a new `start` first, so it is unaffected.
- `bind` branch (~1270): when the row exists and the bind carries a `subagent` tag, set `c["name"]` to it if no other running row has that name; helpers (rows with `parent`) keep their helper names. Cards already raised for that row get the new name in `id`.

## Risks

- A Copilot payload with none of the listed camelCase keys would lose session inference. Mitigated by keeping every existing Copilot fixture green; the builder adds the shape to the key list if a fixture shows another key.
- Turning the head checks back on under Claude means the head's pushes and AgentDeck-file edits prompt the user again. This is the documented behavior (AGENTS.md "Outside the machine"), silently off since 12-18.

## Left to the builder

- Helper name and placement, as long as tests target it.
