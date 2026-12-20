# Build brief: fix-notifications

## Objective

Cards and `wait` items reach the user as desktop notifications, and broken hooks are visible (status line, `doctor`). Hook repair itself is fix-claude-hook-format: land that first.

## Test

- Full suite: `python3 -m unittest tests.test_agentdeck` (baseline on fix/notifications at 4cdff4f, before task 1, 2026-12-19: 279 tests, OK, ~21s; after task 1: 283 tests, OK). Key files below are named by function, not line number.
- One test: `python3 -m unittest tests.test_agentdeck.<Class>.<test_name>`.

## House style

- Python 3, four-space indentation, standard library only, single file `agentdeck.py`.
- JSON written with `json.dumps(data, indent=2) + "\n"`.
- Conventional commits (`fix(notify): ...`, `feat(doctor): ...`, `test(notify): ...`); never stage `openspec/`.

## Key files

- `agentdeck.py` `desktop()`, `find_notifier()`, `desktop_cmd()`, `notify()`.
- `agentdeck.py` `add_wait()`; CLI `wait`; `desktop` CLI; `main()`; usage docstring top of file.
- `agentdeck.py` `render_status()`; `harness_name()`; `client_dir()`; `read_events()`.
- `tests/test_agentdeck.py`: `Base` sets `AGENTDECK_NOTIFY_LOG`/`AGENTDECK_DESKTOP_LOG` ; desktop tests (`fake_notifier`, `set_cfg`); `test_banner_comes_from_the_head`; status test; subprocess env helper.
- `AGENTDECK.md` (wait line), `README.md` (`desktop_notifications`) and command list.

## Gotchas

- Tests must never post a real notification: keep `AGENTDECK_DESKTOP_LOG` set, or use `fake_notifier` + `AGENTDECK_NOTIFIER_APP` (which expects `<app>/Contents/MacOS/terminal-notifier`).
- `Base` writes `{}` global config, so the harness defaults to `claude`; hook health tests must write `clients/acme/.claude/settings.json` in the temp root.
- `render_status()` spawns an MCP refresh when its cache is stale; the existing status test shows how it is handled.
- Do not reintroduce tmux banners (`test_notifications_do_not_render_bottom_tmux_banners`).
- Do not edit real `clients/*` profiles. The live agentdeck profile's hooks point at the deleted `Cellar/agentdeck/0.2.1`; that is fixed by fix-claude-hook-format's repair, not here.
- `AGENTDECK.md` and `README.md` edits are AgentDeck's own files: the harness will prompt; approval of this proposal covers them.
