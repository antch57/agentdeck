# Build brief: group-usage-dashboard

## Test

- Full suite (what CI runs): `python3 -m unittest discover -s tests -p 'test_*.py'`
- One file: `python3 -m unittest tests.test_agentdeck`; one class: `python3 -m unittest tests.test_agentdeck.RenderTest`
- Baseline: 203 tests OK (186 `test_agentdeck` + 17 `test_package`, ~18 s), measured on `feat/group-usage-dashboard` at base `2362ff7` before task 1.1. After 1.1: 215 OK.
- CI also runs `bash -n install.sh uninstall.sh bin/agentdeck bin/update bin/make-notifier hooks/agentdeck-hook.sh`.

## House style

- Python 3, standard library only, four-space indent, snake_case functions, one file `agentdeck.py` split by `# ---------- section ----------` comments.
- Panes are `render_x(client, width) -> str` plus `loop(render_x, client, "--once" in argv)` in `main()`; trim lines with `fit()`.
- Client state lives in `state_dir(client)` (`clients/<client>/state/`); tolerate malformed JSON lines.
- Commits: Conventional Commits `type(scope): subject` (see `sub_agents/build/AGENT.md`); code only, never `openspec/`.

## Key files

- `agentdeck.py` `handle_hook()`: SubagentStop branch, where the transcript path gets stored on the `stop` event.
- `agentdeck.py` `fold()`: cards with `agent_type`, `parent`, `start`; use it for attribution.
- `agentdeck.py` `TEAMS`, `team_of()`: group order and names.
- `agentdeck.py` `agents_json()`: frontmatter parsing to extract and share.
- `agentdeck.py` `bar()`, `fit()`, `header()`, `render_section()`, `loop()`, `main()`, module docstring help (top).
- `bin/agentdeck` `split-window` lines: pane layout; `bin/update` `respawn-pane` lines: pane reloads.
- `tests/test_agentdeck.py`: `Base` sets `AGENTDECK_ROOT`/`AGENTDECK_CONFIG` to a temp client; `run_hook()` drives hooks through a subprocess.

## Gotchas

- Real transcript lines repeat the same `message.id` (and usage) once per content block: dedupe or totals inflate (seen 23 lines, 13 ids).
- Real transcript path shape: `~/.claude/projects/<cwd-slug>/<session_id>/subagents/agent-<agent_id>.jsonl`; `agent_id` matches the hook's id. Tests must set `CLAUDE_CONFIG_DIR` to a temp dir and pop it in `tearDown`; never read the real `~/.claude`.
- Copilot agent ids look like `copilot-1` and have no transcript: expect `n/a`, never an exception.
- `fold()` replays the whole event log; do not call it per row. Fold once per render.
- `bin/update` today respawns `1.4` as `stage` (no such command) and `1.5` as `book`, while `bin/agentdeck` puts book at `1.4`. Task 4 fixes it (user approved): book at 1.4, usage at 1.5, no `stage`.
- Default window is 30 days (user wanted one month to match the token reset; the real reset date is not detectable).
- `sub_agents/*/AGENT.md` `model:` lines are being added by a parallel change. `agents_json()` reads the repo's own `sub_agents/` (next to `agentdeck.py`), so give the shared frontmatter helper (or the configured-model lookup) a directory argument and point tests at a temp dir instead of asserting the repo's values.
- Do not edit `AGENTDECK.md`, `sub_agents/` or profiles; this change needs none of them. Edits happen in your worktree, never the main checkout.
- Task 1.1 API: `collect_usage(client, events=None)` returns `{agent_id: {model: tokens} | None}` for every agent with a start/stop event (helpers included); `read_transcript_usage(path)`, `locate_transcript(aid, session_id)`; cache `state/usage.json` also holds a `_located` map (agent id -> found path), so skip keys starting with `_` if you iterate it.
