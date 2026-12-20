# Design: fix-notifications

## Context (verified 2026-12-19)

- `notify(client, text)` (agentdeck.py) prefixes `AgentDeck: `, calls `desktop()`, and writes `AGENTDECK_NOTIFY_LOG` in tests. Callers: `request_head_approval()` , the blocked-subagent branch of `handle_hook()` , `SubagentStop` , all inside the hook; and `check_quiet()` , run by the board loop.
- `desktop()`  honors `desktop_notifications`, writes `AGENTDECK_DESKTOP_LOG` in tests, else `Popen(desktop_cmd(...))` fire-and-forget. `find_notifier()` prefers `~/Applications/AgentDeck.app/Contents/MacOS/terminal-notifier`, then `terminal-notifier` on PATH; `desktop_cmd()` falls back to osascript on non-zero exit.
- Live probe: AgentDeck.app exit 0, NotificationCenter log "displaying as banner" for `local.agentdeck.notifier` (47 delivered in its stack); Homebrew terminal-notifier exit 3 "Notifications are not allowed"; osascript exit 0 and delivered (Script Editor banner). Delivery is not the failure.
- `clients/agentdeck/.claude/settings.json` hooks run `/opt/homebrew/Cellar/agentdeck/0.2.1/libexec/agentdeck.py`; only `Cellar/agentdeck/0.3.0` exists (`opt/agentdeck -> ../Cellar/agentdeck/0.3.0`, 22:00). Last hook event 21:59. No `state/hook-errors.log` (the script never starts, so `handle_hook` never runs).
- `add_wait()`  only appends. `AGENTDECK.md` claims a banner.
- `render_status()`  builds the tmux status text: connectors | plugins | N waiting.

## Goals

- Every card that needs the user, including `wait` items, posts a desktop notification once hooks run.
- The user can see at a glance (status line) when hooks are broken, and check the whole path with one command.

## Non-goals

- Fixing hooks (fix-claude-hook-format). Changing the notifier stack.

## Approaches considered

1. **Only fix hooks (rely on fix-claude-hook-format).** Leaves `wait` silent and the next breakage just as invisible. Rejected.
2. **Hooks + `wait` notify + health check + doctor (chosen).** Small additions on existing seams; makes future breakage visible.
3. **Make the board raise a numbered card for broken hooks.** More visible, but computed cards do not fit the event-folded card/clear model and would need a clear path. Status segment plus doctor is enough; revisit if missed.

## Decisions

### `wait` notifies

`add_wait(client, text)` appends the event as today, then calls `notify(client, "waiting on you: " + text)`. The CLI `wait` path goes through `add_wait()`, so it is covered. No dedupe: each `wait` is a distinct head decision.

### Prefix

`notify()` passes the bare text to `desktop()`; the `AGENTDECK_NOTIFY_LOG` line keeps the `AgentDeck: ` prefix so `test_banner_comes_from_the_head` still holds. Title stays `AgentDeck: <client>`.

### `hook_problems(client) -> list[str]`

Pure, never raises. Only for `harness_name(client) == "claude"`; other harnesses return `[]`.
- settings file `client_dir(client)/.claude/settings.json` missing -> `"no Claude settings file"`; invalid JSON or not an object -> `"Claude settings unreadable"`.
- any hook entry that is a dict with `command` and no `hooks` list -> `"hooks in the old flat format"` (once).
- for each command in nested entries (and flat ones), each whitespace token ending in `agentdeck.py`: if `Path(token).expanduser()` does not exist -> `"hook script missing: <token>"` (once per path).
- no `hooks` key or no AgentDeck hook command at all -> `"no AgentDeck hooks"`.

### Status line

`render_status()` appends `#[fg=#EF4444,bold]hooks broken#[default]` as a final segment when `hook_problems()` is non-empty. Nothing is added when healthy.

### `doctor <client> [--send]`

Prints one line per check, `ok` / `FAIL` / `info`, then a summary:
- harness name; Claude settings path; each `hook_problems()` item as FAIL (or one `ok hooks`).
- last hook-written event: newest `ts` among events of type `tool`, `launch`, `start`, `stop`, `bind`, `sublaunch`, `blocked`, `head_approval`, shown as age (info; there may legitimately be none).
- `desktop_notifications` value (FAIL-free; `off` is info).
- notifier: AgentDeck.app path, terminal-notifier path, or `osascript (fallback)`.
- `--send`: runs the notifier (or osascript) synchronously with `subprocess.run(..., capture_output=True, timeout=10)` with title `AgentDeck: <client>` and message `test notification from agentdeck doctor`; prints exit code and stderr; non-zero exit is FAIL. With `AGENTDECK_DESKTOP_LOG` set it writes there instead, like `desktop()` (keeps tests off the real screen).
- Exit status 1 if any FAIL, else 0. Listed in the module `usage` docstring.

### Docs

- `AGENTDECK.md`: "(this also flashes a banner)" -> "(this also posts a desktop notification)". Also mention `doctor` in one line where notifications are discussed, if a natural spot exists; otherwise only the wait line.
- `README.md`: `desktop_notifications` row covers waiting cards and `wait` items; add `doctor` to the command list.

## Risks

- Doubled notifications if the head both `wait`s and a hook card fires for the same thing; acceptable, they are different events.
- `hook_problems()` reads settings on every status refresh (tmux status interval); the file is small.

## Left to the builder

- Exact doctor output wording and column layout.
- Where the doctor command sits in `main()`.
