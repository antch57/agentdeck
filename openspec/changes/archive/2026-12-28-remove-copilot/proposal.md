# Proposal

## Why

AgentDeck carries a second harness, GitHub Copilot CLI, through its launch code, its hook payload handling, its plugin manifests, its settings, its tests and its docs. The user's call on 12-28: AgentDeck runs on Claude Code. The `harness` option stays, so another harness can be added later, but `claude` is its default and only value. The Copilot paths are a large share of `agentdeck.py`'s launch and hook code and about 80 tests. Removing them first makes every later slim-down change (slim-attention, slim-window, slim-guard) smaller.

This is change 4 of the slim-down split (`openspec/changes/slim-attention/followups.md`, ledger L32), moved to the front by the user. It ships as a plain `refactor`, with no `!` and no `BREAKING CHANGE` footer (the user's call on 12-28).

## What Changes

- **Kept: the `harness` option.** The `harness` setting and `--harness` flag stay in the schema, `--help`, `config`, the settings docs and the `agentdeck.py harness <client>` command, with default `claude`. Any other value stops the command with `invalid harness <value> from <source>: expected claude`.
- **Removed: the Copilot harness.** The head always launches with `claude`. Gone: the Copilot launch branch and the custom `harness_command` branch, the generated Copilot agent files, the Copilot model-id map, Copilot plugin discovery, `COPILOT_PLUGIN_DIR_ONLY` and the Copilot co-author trailer.
- **Removed: the Copilot hook entry points.** The `install-hooks` command goes, and `install.sh` no longer installs a Copilot hook. `install.sh` and `uninstall.sh` now delete an old AgentDeck `~/.copilot/hooks/agentdeck.json` if it is present. `hook-auto` stays for the Claude plugin (`hooks/hooks.json`), and a trailing `--copilot` word is ignored.
- **Removed: Copilot payload handling.** The hook reads only Claude Code's snake_case payloads. It no longer translates Copilot envelopes or camelCase keys, derives identity from sessions, invents `copilot-N` ids, or maps `agentdeck-<group>` agent names.
- **Removed: the Copilot plugin files.** The root `plugin.json` and `hooks.json`, `.github/plugin/marketplace.json`, and `agents/agentdeck.agent.md` (it duplicates `AGENTDECK.md`) all go.
- **New: a root `VERSION` file** becomes the package version source, read by `agentdeck --version` and the release tooling. It replaces the root `plugin.json`, which a Homebrew install needs, because the formula copies `Dir["*"]` and skips `.claude-plugin/`. The version rule becomes three files: `VERSION`, `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`.
- **Retired settings.** These have no meaning left:
  - the `harness_command` key and its `--harness-command` flag, because a custom command only ran for a non-Claude harness;
  - the `--claude` and `--copilot` shortcuts, because `--harness claude` is the one way to name the harness, and Copilot is gone.

  A retired flag warns once and is ignored, with its value. A retired key in a settings file warns once per file and is ignored. This change adds the shared retired-settings mechanism that slim-attention later extends.
- **The launcher** no longer captures or records the harness: no `@agentdeck_harness` tmux option and no "already running on" check. `agentdeck.py` validates `--harness`.
- **Docs.** `docs/harnesses.md` is deleted, and its plugin-install section moves to `docs/install.md`. The README, `docs/*.md`, `NEXT.md` and `DESIGN.md` describe Claude Code only.
- **Tests.** Copilot tests are deleted. Tests that used Copilot only as a sample value move to another setting.

## Capabilities

### New Capabilities

- `claude-harness`:
  - the `harness` setting names Claude Code, and the head launches on Claude Code;
  - hook payloads are read in Claude Code's shape, and plugins are found in Claude's plugin folder;
  - the Copilot entry points are gone, and the old Copilot hook file is removed;
  - the version comes from a root `VERSION` file.

### Modified Capabilities

- `claude-settings`:
  - REMOVED: "Copilot hooks keep the flat format";
  - "Generated Claude hooks use Claude Code's format": its flags example no longer uses `--harness copilot`, and the profile scenario drops "the global harness is `claude`";
  - "New Claude profiles omit Write permission rules": the same drop;
  - "Generated paths survive a Homebrew upgrade": the stable-path scenario no longer names the Copilot installer.
- `subagent-pane`:
  - REMOVED: "Copilot identity is unchanged";
  - "Claude head calls are never attributed to a sub-agent" no longer refers to Copilot.
- `settings`:
  - "Config shows every setting and its source" lists `harness` in place of `harness_command`;
  - "Flags reach subprocesses" uses `--personality focused` as its example;
  - ADDED: "Retired settings are not schema settings", "Retired flags warn once and are ignored" and "Retired keys in settings files warn once and are ignored". slim-attention adds its keys to these same requirements.

## Impact

- **Code (`agentdeck.py`):**
  - launch: `harness_command()` becomes `head_command()`; `harness_name()` and the `harness` schema entry stay, with a one-value choice list; `launch_head()`, `init_client()`, `style_text()`, `role_prompt()`, `plugin_install_path()`, `subagent_plugin_roots()`, `render_skill_refs()` and the status bar's settings lookup change; the `copilot_*` functions, `COPILOT_*` constants, `HARNESS_TRAILERS`, `harness_env()`, `ensure_copilot_agents()` and `install_copilot_hooks()` are deleted;
  - hooks: `normalize_hook_payload()`, `handle_hook()`, `handle_auto_hook()`, `run_auto_hook()`, `is_role_launch()`, `pre_tool_use()`, `fold()`, `free_names()` and `locate_transcript()` change; `correlate_lifecycle_id()`, `is_copilot_payload()` and `COPILOT_KEYS` are deleted;
  - settings: `SETTINGS_SCHEMA`, `BUILTIN_DEFAULTS`, `validate_setting()` (choices), `settings_help()`, `settings_flag_names()`, `parse_cli_flags()`, `scoped()` and the `flags` and `install-hooks` branches of `main()` change; `RETIRED_SETTINGS` is new;
  - `package_version()` reads `VERSION`.
- **Scripts:** `bin/agentdeck`, `hooks/agentdeck-hook.sh` (a comment), `install.sh`, `uninstall.sh`, `scripts/package.py`, `scripts/release_version.py` and `scripts/release_branch.sh`.
- **Files:**
  - added: `VERSION`;
  - deleted: `plugin.json`, `hooks.json`, `.github/plugin/marketplace.json`, `agents/agentdeck.agent.md` and `docs/harnesses.md`.
- **Tests:** `tests/test_agentdeck.py` (about 80 Copilot tests deleted or rewritten) and `tests/test_package.py` (version files, installer cleanup).
- **User-visible:**
  - `--harness copilot`, or `"harness": "copilot"` in a settings file, now stops `config`, `harness` and the head launch with a clear error;
  - `--harness-command`, `--claude` and `--copilot` warn and do nothing;
  - `agentdeck.py install-hooks` prints the help and exits 1;
  - running `install.sh` or `uninstall.sh` deletes an old AgentDeck Copilot hook file.
- **Not touched:** `AGENTDECK.md` and the role files under `sub_agents/` (neither names Copilot), and `.claude-plugin/` and `hooks/hooks.json` (the Claude plugin).
