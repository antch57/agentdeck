# Repair AgentDeck notification delivery and attention signaling

## Why

AgentDeck's cards and desktop notifications stopped reaching the user. Investigation on the user's Mac (macOS 27.3, 2026-12-19) found:

1. **The hooks are not running, so almost nothing is signaled.** Every desktop notification except the "gone quiet" card is raised from inside `agentdeck.py hook` (head approvals, blocked subagent actions, finished/failed/questions cards). `clients/agentdeck/.claude/settings.json` runs `python3 /opt/homebrew/Cellar/agentdeck/0.2.1/libexec/agentdeck.py hook agentdeck`, but `brew upgrade` moved AgentDeck to `Cellar/agentdeck/0.3.0` at 22:00 and deleted 0.2.1. The last hook-written event in `state/events.jsonl` is at 21:59; no event has been recorded since, even though subagents have been launched. Clients created by `init_client()` also get Claude settings in Copilot's flat hook format, which Claude Code rejects as a whole. Both causes are already scoped in `openspec/changes/fix-claude-hook-format/` (tasks 1-3 format and repair, tasks 5-6 stable path and stale-path repair). This change depends on that one and does not duplicate it.
2. **`wait` never notifies.** `AGENTDECK.md` tells the head that `agentdeck.py wait` "also flashes a banner", but `add_wait()` only appends a `wait` event; it never calls `notify()`. Proposals to approve and pushes to allow appear on the board only.
3. **Broken hooks are silent.** Nothing tells the user that hooks are dead: the board just stops changing, and there is no command to check the notification path end to end.
4. **Duplicated prefix.** `notify()` prefixes the message with `AgentDeck: ` while `desktop()` already titles it `AgentDeck: <client>`, so every banner reads "AgentDeck: agentdeck / AgentDeck: delta says ...".

The delivery layer itself works: `~/Applications/AgentDeck.app` (`local.agentdeck.notifier`, terminal-notifier 3.1.0) exits 0 and the unified log shows NotificationCenter "displaying as banner" for it; `osascript display notification` also delivers. Plain Homebrew `terminal-notifier` is refused ("Notifications are not allowed for this application", exit 3); `desktop_cmd()` already falls back to osascript in that case.

## What Changes

- `wait <client> "<text>"` posts a desktop notification through `notify()` (respecting `desktop_notifications`).
- Desktop banners drop the duplicated `AgentDeck: ` message prefix; the title stays `AgentDeck: <client>`.
- New pure check `hook_problems(client)` for Claude clients: settings missing or unreadable, flat (non-nested) hook entries, or a hook command whose `agentdeck.py` path does not exist.
- The tmux status line (`status <client>`) shows a red `hooks broken` segment while `hook_problems()` reports anything.
- New `agentdeck.py doctor <client> [--send]`: prints each check (harness, settings, hook format, hook script path, last hook event age, `desktop_notifications`, chosen notifier) and, with `--send`, posts one test notification synchronously and reports the notifier's exit code and stderr. Exits 1 when any check fails.
- Docs: `AGENTDECK.md` says `wait` posts a desktop notification; README documents `doctor` and that `desktop_notifications` covers `wait` items.

## Capabilities

- New: `notifications`.

## Impact

- `agentdeck.py`: `add_wait()`, `notify()`/`desktop()`, `render_status()`, new `hook_problems()` and `doctor` command, `usage` text.
- `tests/test_agentdeck.py`.
- `AGENTDECK.md`, `README.md` (AgentDeck's own files: covered by approving this proposal).

## Depends on

- `fix-claude-hook-format` must land first (or on the same branch before task 1). Without it hooks stay broken and only `wait` and "gone quiet" notifications can reach the user.

## Out of scope

- Hook format conversion, stable script path and stale-path repair (all in `fix-claude-hook-format`).
- Changing notifier choice, rebuilding `AgentDeck.app`, notification grouping, sounds, or Focus/Do Not Disturb.
- Copilot hook health checks (the plugin uses `$COPILOT_HOOK_DIR`, not an absolute path).
- Reintroducing tmux bottom banners (removed on purpose; `test_notifications_do_not_render_bottom_tmux_banners`).
