# Fix the Claude hook format in generated client settings

## Problem

`init_client()` writes `clients/<client>/.claude/settings.json` for the Claude harness, and its `hooks` key comes from `profile_hooks()`, which returns Copilot's flat shape:

```json
{"PreToolUse": [{"type": "command", "command": "...", "matcher": ".*", "timeoutSec": 10}]}
```

Claude Code requires each event to hold matcher groups with a nested `hooks` array and a `timeout` key:

```json
{"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": "...", "timeout": 10}]}]}
```

Claude Code rejects the whole file ("Hook matcher 'hooks' must be an array of hook entries"), so when `launch_head()` passes it with `--settings`, neither the AgentDeck hooks nor the permissions, plugins or env are applied. The board, ledger injection, approvals and subagent tracking all silently stop working under Claude. Because `init_client()` never overwrites an existing file, every client created so far keeps its broken settings.

Claude Code also warns that `Write(path)` permission rules are not matched by file checks; only `Edit(path)` rules are. The generated profile lists both.

## Proposed change

- `profile_hooks()` returns Claude's nested format (matcher groups, `hooks` array, `timeout`). It is used only for the Claude settings file; Copilot hooks come from `install_copilot_hooks()` and the plugin's `hooks.json`, which keep the flat `version: 1` format unchanged.
- Add a repair step for existing Claude settings: when the file's `hooks` contain flat entries, convert just those entries to the nested format in place, keep every other key and every already-nested entry as written, and save a one-time backup. It runs before each Claude launch (`launch_head`) and from `init_client()` when the file already exists. Unreadable or unexpected files are left untouched with a warning.
- New profiles stop emitting the redundant `Write(...)` permission rules; existing `Write(...)` rules are left alone.
- `bin/agentdeck`: `fresh` and `restart` run `tmux kill-session` under `set -euo pipefail`; when no session (or no tmux server) exists the failing command exits the script, so the launch silently never happens. Make the kill tolerant of "nothing to kill".
- Stable script path: everything AgentDeck writes into hook files, permissions and prompts names `agentdeck.py` through `Path(__file__).resolve()`, which under Homebrew is the versioned `/opt/homebrew/Cellar/agentdeck/<version>/libexec/agentdeck.py`; `brew upgrade` deletes that directory and every hook breaks. Generate the stable `/opt/homebrew/opt/agentdeck/libexec/agentdeck.py` instead, and have the repair rewrite stale versioned paths in existing Claude settings and in the global Copilot hook file.

## Scope

- `agentdeck.py`: `profile_hooks()`, `install_copilot_hooks()`, `init_client()`, `launch_head()`, the places that write the script path into prompts (`role_prompt()`, `agents_json()`, `ledger_context()`), `edits_agentdeck()`, and new helpers for the stable path, hook conversion and file repair.
- `bin/agentdeck`: the `restart` and `fresh` branches.
- `tests/test_agentdeck.py`: Claude format, Copilot format, migration, idempotence, preservation of user edits, malformed files, stable path, stale-path repair, and the launcher with no running session.
- One manual check with the real `claude` CLI.

## Out of scope

- The Copilot hook format and the plugin `hooks.json` (it uses `$COPILOT_HOOK_DIR`, not an absolute path).
- Removing `Write(...)` rules from existing settings files, or editing plugins or env in them.
- Paths other than a versioned Homebrew `Cellar/agentdeck/<version>/.../agentdeck.py` (for example a git checkout that was moved).
- The Copilot workspace `AGENTS.md`, which `init_client()` writes once with the script path in it and never refreshes (see design, follow-ups).
- Which harness `init_client()` reads (it uses the global setting, not the client's `agentdeck.json`).
