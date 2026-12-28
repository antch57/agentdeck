# Build brief: settings-parity

## Test

- Full suite (what CI runs): `python3 -m unittest discover -s tests -p 'test_*.py'`
- One class: `python3 -m unittest tests.test_agentdeck.ClientConfigTest`
- Baseline on `main` at `3282b44` (measured by design): 320 tests in ~24 s, 3 failures and 2 errors, all in `ClientConfigTest` (`test_global_settings_apply_but_nearer_layers_win`, `test_orchestrator_model_is_passed_to_claude`, `test_without_overrides_roles_use_the_repo_defaults`, and errors in `test_launch_settings_layer_client_choices_over_its_claude_settings`, `test_new_claude_client_gets_an_empty_workspace_settings_file`). They depend on this machine's real settings. "Green" means no new failures. Task 1.1 re-measures in its own worktree and records the number here.
- Worktree baseline (task 1.1, branch rebased onto `origin/main` `e868877`, v0.6.1): `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests` ran 356 tests, OK (no failures in the isolated worktree). After 1.1: 366 OK. After 1.2: 371 OK. After 2.1: 379 OK. After 3.1: 380 OK. After 3.2: 382 OK (also OK with `AGENTDECK_HARNESS`/`AGENTDECK_PERSONALITY` set, so `env -u` is no longer needed). After 3.3: 387 OK (also OK with the retired location variables set to junk paths). After 4.1: 393 OK (also OK with `AGENTDECK_HARNESS`/`AGENTDECK_PERSONALITY` set). After 5.1: 400 OK (same). After 5.2: 401 OK. After review fixes: 405 OK.
- CI also runs `bash -n install.sh uninstall.sh bin/agentdeck bin/update bin/make-notifier hooks/agentdeck-hook.sh` and `python3 scripts/package.py --check`.

## House style

- Python 3, standard library only, four-space indent, snake_case, one file `agentdeck.py` split by `# ---------- section ----------` comments. Put the schema and flag parser in the settings section.
- No linter or formatter config; match surrounding code.
- Commits: Conventional Commits `type(scope): subject`, e.g. `feat(settings-parity): ...`; code only, never `openspec/`. Branch `feat/settings-parity` from `main`.

## Key files

- `agentdeck.py`: `BUILTIN_DEFAULTS`, `setting()`, `setting_source()`, `effective_config()`, `harness_name()`, `profile_hooks()`, `install_copilot_hooks()`, `agentdeck_script()`, `is_agentdeck_hook_group`, `client_for_path()`, `main()`.
- `bin/agentdeck` (flag parsing, `--harness`), `bin/update` (update stamp), `README.md`, `DESIGN.md`.
- `tests/test_agentdeck.py`: `Base`, `run_hook()`, `ClientConfigTest`.

## Decisions (user, 2026-12-20)

- Settings are flags and config files only; user-facing env vars are retired.
- Internal env vars that simplify plumbing or tests may stay, undocumented (`ROOT`, `CLIENT`, `DESKTOP_LOG`, `NOTIFY_LOG`, `UPDATE_STAMP`, `CLAUDE_PROJECTS`). Nobody needs log paths as settings.
- A local or profile file setting `home` or `workspaces` is NOT an error (user, 2026-12-27): ignore the value, print one stderr warning naming the file and key, start normally (exit 0).
- `AGENTDECK_NOTIFY_LOG` and `AGENTDECK_DESKTOP_LOG` stay internal, test-only env vars: no settings keys, no docs (user, 2026-12-27).
- Commit titles: Conventional Commits with scope `settings-parity`, e.g. `feat(settings-parity): add settings schema and flags`.
- Task 5.2 edits AgentDeck's own files and needs the user's explicit go.

## Gotchas

- `wait`, `note` and `feedback` take free text; settings flags go before the subcommand in `agentdeck.py`.
- Copilot's `hook-auto` carries no flags; document that a one-off flag does not reach it.
- `tests/test_agentdeck.py` `Base.setUp` points the global file at a temp path via `AGENTDECK_CONFIG` (line 57, popped at 66). Task 3.3 retires that variable, so tests must switch to the 1.1 override helper in-process and `--config FILE` for subprocesses in the same commit, or every test reads the real `~/.agentdeck` file.
- Location-key warning (3.3): print once per file and key per process (`settings_layers()` runs many times); tests assert one stderr line and exit 0, never `SystemExit`.
- `--config FILE` (global flag) and the `config <client>` subcommand share a word; parse flags before the subcommand so they never collide.
- `parse_cli_flags` stops at the first non-flag and at `--help`/`--version`; tests use `agentdeck.cli_override([...])` (context manager, restores `CLI`) for in-process flags.
- `validate_setting(key, value, source)` is the one check (flags pass text, files pass JSON; a source starting with `--` counts as a flag). `merged_section(client, key)` no longer takes checker args. `harness_command` has schema type `command` (string or list of words); `config` rows follow schema order and show `(unset)` for None or an empty object.
- 2.1: `agentdeck_command()` is script plus `cli_flags()` (shell-quoted) for hooks and `{agentdeck}`. `bin/agentdeck` calls Python through `ad` (array, keeps spaces) and builds tmux strings from `$AGENTDECK` (flags `printf %q`); it stores them in tmux `@agentdeck_flags` and `bin/update` respawns each window's panes with them. It no longer exports `AGENTDECK_HARNESS`, so 3.1 only has to drop the Python reads.
- 3.1: `harness_name()` and `personality_name()` are now plain `setting()` calls (the CLI layer is already inside `setting_source()`); `init_client()` reads `CLI["values"]` then the global file. README and AGENTDECK.md still mention `AGENTDECK_PERSONALITY`: left for 5.1/5.2.
- 3.2: `find_notifier(client=None)` reads `setting(client, "notifier_app")`; tests point it at a fake app via the global file or `cli_override(["--notifier-app", ...])`. The separate `fix-notifications` change's brief/spec still tell tests to use `AGENTDECK_NOTIFIER_APP`: that no longer works after this change.
- 3.3: `--config` is a schema key with scope `flag` (no file may set it); `home`/`workspaces`/`workspace` resolve through `setting(None, ...)` / `CLI` and `settings_layers()` drops out-of-scope keys via `scoped()` with a once-per-(file, key) warning (`WARNED` set). `config <client>` shows `config` as `(unset) built-in` when no flag is given.
- 3.3 tests: `Base` applies `--config <tmp>` and `--workspaces <tmp>` through `self.set_flags()` (nested `cli_override` now layers over the active flags); `self.drop_flag(key)` removes one; subprocesses use `ad(...)` so they get the same flags; exact command-text asserts append `self.tail` (the base flags, which `cli_flags()` emits after any test flags, in schema order). A plain plugin hook line cannot carry flags, so `run_entry` isolates with `HOME=<tmp>` instead. Never drop `--config` in a test: the real `~/.agentdeck` file then leaks in (it sets `home`).
- 4.1: `RETIRED_ENV` (name -> schema key) and `retired_env_line()` live after `SCHEMA_BY_KEY`; `main()` warns for every command except `hook`/`hook-auto`. `bin/agentdeck` calls `agentdeck.py retired-env` once (warns, prints the names) and `unset`s them so later calls and new panes stay quiet. `tests/test_agentdeck.py` pops the six names from `os.environ` at import, so exact-stderr asserts hold in a shell that still sets them. 5.1's Upgrading table should be checked against `RETIRED_ENV`.
- 5.1: README tables live between `<!-- settings-table:start/end -->` and `<!-- upgrading-table:start/end -->`; `DocsParityTest` parses them (cells: key, flag via `flag_text()` (`--[no-]x` for booleans), "Set in" via `scope_text()`, last cell default via `doc_default()`; `DOC_DEFAULTS` holds the run-time ones). A new schema key needs a README row and, if it has no plain default, a `DOC_DEFAULTS` entry. README/DESIGN/NEXT may not name a retired variable outside the Upgrading block. Left for 5.2: `AGENTDECK.md` lines 14, 16, 46 (`AGENTDECK_HOME`, `AGENTDECK_WORKSPACES`, `AGENTDECK_PERSONALITY`).
- 5.2: `AGENTS.md` is git-ignored (no longer written by init), so only `AGENTDECK.md` changed in git; `DocsParityTest.test_agent_instructions_name_no_retired_variable` checks `AGENTDECK.md` always and `AGENTS.md` only where it exists. The main checkout's stale untracked `AGENTS.md` (Dec 18 copy) still names the old variables.
- Review fixes: a boolean flag with an inline value (`--x=false`, `--no-x=1`, `--claude=x`) is an error (`bool_flag_takes_no_value()`). `__main__` runs `cli_main()`, which turns any `RuntimeError` into one stderr line and exit 1, except for `hook`/`hook-auto` (they keep their own handling). Numeric strings in files (`"quiet_minutes": "10"`) are still accepted by `validate_setting`; only string booleans fail, so the README note names booleans.
- Known follow-ups from echo's review (not done): no range check on `quiet_minutes` (0 or negative accepted); `printf %q` output in `bin/agentdeck` is bash-specific; `$AGENTDECK` path is unquoted in places in `bin/agentdeck`.
