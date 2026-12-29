# Brief: remove-copilot

**Test**
- Full suite (repo root or worktree): `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests`. Baseline: **610 tests, OK**, about 79 s. This was run 12-28 on 0d8216f, whose only diff from `main` 39599e9 is `docs/settings.md`.
- One file: `env -u AGENTDECK_HARNESS python3 -m unittest tests.test_package`. One class: `env -u AGENTDECK_HARNESS python3 -m unittest tests.test_agentdeck.LedgerTest` (7 tests, OK). `tests.test_package` alone: 33 tests, OK.
- CI also runs `python3 scripts/package.py --check`, `python3 scripts/release_version.py --dry-run`, `bash -n` over the shell scripts (the list in `ci.yml`/`release.yml`, pinned by `tests/test_package.py`) and a JSON parse of every `*.json`.

**House style**
- Branch `refactor/remove-copilot` from current `main`. One commit per task, `type(scope): imperative subject`; tasks.md suggests each title. Keep the harness's co-author trailer. Never amend. No `!` and no `BREAKING CHANGE` footer (the user's 12-28 call).
- Python: one module (`agentdeck.py`), 4-space indent, snake_case functions, UPPER_CASE constants, short docstrings that say why.
- Tests: `unittest` classes in `tests/test_agentdeck.py`, most extending `Base` (a temp `AGENTDECK_ROOT` with client `acme`). Helpers: `ad()`, `make_client()`, `run_hook(root, payload)`. Launcher tests: `LauncherNoSessionTest.run_launcher()` with a stub `tmux`.
- No formatter or linter config exists. Match the surrounding code. Shell is bash, checked with `bash -n`.

**Key files**
- `agentdeck.py`:
  - launch: `harness_command()`→`head_command()`, `launch_head()`, `init_client()`, `style_text()`/`HARNESS_TRAILERS`, `role_prompt()`, `plugin_install_path()`, `subagent_plugin_roots()`, `render_skill_refs()`, and the `copilot_*` functions;
  - hooks: `normalize_hook_payload()`, `correlate_lifecycle_id()`, `lifecycle_id()` (keep), `handle_hook()`, `handle_auto_hook()`, `run_auto_hook()`, `is_role_launch()`, `pre_tool_use()`, `fold()`, `free_names()` and `locate_transcript()`;
  - settings: `SETTINGS_SCHEMA`, `BUILTIN_DEFAULTS`, `RETIRED_ENV`, `retired_env_line()`, `settings_flag_names()`, `parse_cli_flags()`, `scoped()`/`WARNED`, `cli_flags()`, `validate_setting()`, `settings_help()`, `skip_settings_flags()`, `SUBAGENT_CLI` and `main()`. The module docstring is the help text.
- `bin/agentdeck`: launcher (harness capture at the flag loop, `@agentdeck_harness`). `hooks/agentdeck-hook.sh`. `install.sh` and `uninstall.sh` (Copilot hook cleanup, task 4.2).
- Root `plugin.json` (`package_version()` reads it today) → new root `VERSION`. Kept: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and `hooks/hooks.json`. Deleted: root `hooks.json`, `.github/plugin/marketplace.json` and `agents/agentdeck.agent.md`.
- `scripts/package.py` and `scripts/release_version.py` (`VERSION_FILES`, JSON read/write loops), `scripts/release_branch.sh` (the `git add` line), `tests/test_package.py`.
- Docs: `README.md`, `docs/settings.md`, `docs/launch.md`, `docs/install.md`, `docs/troubleshooting.md`, `docs/guard.md`, `docs/release.md`, `docs/harnesses.md` (delete), `NEXT.md` and `DESIGN.md`.

**Gotchas**
- The guard also blocks `bash -n hooks/agentdeck-hook.sh`, `git status` chained with it, and any `python3` script run against `tests/test_agentdeck.py` ("running agentdeck.py ..."). Delete tests with the Edit tool; the suite's `test_package` already runs the `bash -n` check.
- `run_hook()` adds `subagent_type: build` to head `Agent` launches; pass `as_sent=True` to test a launch without it.
- AgentDeck's own PreToolUse guard runs on build sub-agents:
  - Bash or inline code that names hook words (`authoriz`, `UserPromptSubmit`, `handle_hook`) together with "agentdeck" is denied. Put test logic in files that `unittest` runs, not in `python3 -c` or heredocs.
  - Builds may not run `agentdeck.py config`, `launch-head` or `prompt`.
  - Use the Edit tool, not `sed -i`: a `sed -i` over these files was denied as "editing AgentDeck's settings".
- Sub-agents may edit only under `<workspace>/projects/*/worktrees/` or `openspec/changes/*/`. For client `agentdeck`, the workspace is this repo. Never stage `projects/` or `openspec/`.
- Never touch the real `~/.copilot` or `~/.claude`. This machine has a live `~/.copilot/hooks/agentdeck.json`. Tests that check a Copilot home set `COPILOT_HOME` to a temp folder.
- The Homebrew formula installs `Dir["*"]`, which skips `.claude-plugin/`. That is why the version source is a root `VERSION` file (plain text, not JSON).
- CI runs on `ubuntu-latest`, and `install.sh` exits at its macOS check there. The installer tests put a stub `uname` (printing `Linux`) first on `PATH` and pass `--no-notifier`, so they never reach `brew`.
- `harness` stays a schema setting (choices `["claude"]`). A test that still sets `"harness": "copilot"` as setup now errors when the setting is read, so move it to `claude` or delete it.
- `DocsParityTest` compares `docs/settings.md` and `--help` with `SETTINGS_SCHEMA`; task 3.1 edits both together.
- `cli_override()` (tests) restores `CLI` with `CLI.update(saved)`, which never removes a key added inside the block. Put `"retired": []` and `"hook": False` in the `CLI = {...}` literal so they are always restored, and reset `CLI["retired"]` at the start of each `main()` run.
- `HookFlowTest` and the guard classes build real `git init` repos, so they are slow-ish.
- Do not touch `AGENTDECK.md`, `sub_agents/`, or `openspec/changes/slim-attention/`, `slim-down/`, `autonomy-guard-rules/`, `fix-notifications/` or `model-scorecard/`.
- Task 6.1 is for the head or the user (interactive Claude and tmux).
