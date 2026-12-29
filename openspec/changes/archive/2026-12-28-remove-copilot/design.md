# Design

## Context

See proposal.md (Why). The harness choice is threaded through four layers today:

- **Launch:** `harness_name()` reads the `harness` setting. `harness_command()` has a Claude branch, a Copilot branch (agent files from `ensure_copilot_agents()`, model ids from `COPILOT_MODELS`, plugins from `copilot_session_plugins()`) and a custom `harness_command` branch. `launch_head()` also calls `install_copilot_hooks()` and applies `harness_env()`.
- **Client files:**
  - `init_client()` writes `"harness": <name>` into every new profile, and writes `.claude/settings.json` only for Claude;
  - the status bar reads `.github/copilot/settings.json` for Copilot;
  - `plugin_install_path()` also searches `~/.copilot`;
  - `style_text()` adds a Copilot trailer through `HARNESS_TRAILERS`.
- **Hooks:**
  - `normalize_hook_payload()` translates Copilot envelopes and camelCase keys, derives agents from `sessionId`, and invents `copilot-N` ids;
  - `correlate_lifecycle_id()`, `fold()` (a FIFO queue for `copilot-` agents), `is_role_launch()` and `pre_tool_use()` (`agentdeck-<group>` names) carry the rest;
  - `hook-auto --copilot` marks a payload as Copilot.
- **Settings, launcher, packaging:**
  - `SETTINGS_SCHEMA` has `harness` (any string) and `harness_command`;
  - `parse_cli_flags()` and `settings_flag_names()` special-case `--claude` and `--copilot`;
  - `bin/agentdeck` captures and checks the harness, and stores `@agentdeck_harness`;
  - `package_version()` reads the root `plugin.json`, which is Copilot's plugin manifest (`agents`, `skills`, `hooks` → root `hooks.json`).

Constraints:
- The Homebrew formula runs `libexec.install Dir["*"]`, which skips dot-folders, so `.claude-plugin/` never reaches a Homebrew install. `install.sh` runs from the checkout. Any version source must be a non-dot top-level file.
- CI runs on `ubuntu-latest`, and `install.sh` exits at its macOS check there.
- Claude Code sends `agent_id` on `SubagentStart`, `SubagentStop` and every sub-agent tool call, and the `Agent` tool's `tool_response` nests `agentId`. Task 6.1 confirms this live.
- slim-attention (approved, waiting) also edits the `settings` and `claude-settings` specs and adds a retired-settings mechanism. This change lands first, so it owns the mechanism and slim-attention extends it.

## Goals / Non-Goals

**Goals:**
- Delete every Copilot code path, file, test and doc line, with every Claude behavior and every guard decision for Claude payloads unchanged.
- Keep `harness` as a real, validated setting, so a later harness is one choice-list entry plus one launch branch.
- Old settings files, stored tmux pane flags and old event logs keep working. Retired keys and flags warn or are ignored, and never crash. A non-Claude `harness` value is a clear error.
- Introduce `RETIRED_SETTINGS` in the shape slim-attention's design D5 already describes.

**Non-Goals:**
- Adding, or promising, another harness.
- Changing the guard's fail-closed payload detection (`is_pre_tool_use()`, `no_client_call()`, and `edit_path()` reading `tool_input.path`). Only their docstrings change. slim-guard owns that code.
- The `gh copilot` entry in the guard's read-only `gh` subcommand list. It is about the `gh` CLI.
- Deleting `<state>/copilot/` folders, or any Copilot file other than AgentDeck's own hook file (D8).
- `AGENTDECK.md` and `sub_agents/`: neither names Copilot.
- The Homebrew tap formula (an external repo). The formula needs no change for `VERSION`.

## Decisions

### D1. The harness stays as a one-value choice

- The `harness` schema entry gains `"choices": ["claude"]`, its help becomes "AI harness (supported: claude)", and the default stays `claude`.
- `validate_setting()` checks `choices` for `str` settings and raises `invalid harness copilot from <source>: expected claude`. When there are several choices, the text lists them all (`expected claude or x`).
- Flags are validated while they are parsed, so `--harness copilot` fails on every command, the launcher's `ad flags` check included. File values are validated when they are read: by `config`, `harness` and the head launch. Hooks and panes never read `harness`, so they keep working.
- `harness_name()` and the `harness` command stay.
- `init_client()` stops writing `harness` into new profiles, so they follow the built-in default like every other setting.

*Room for later:* a second harness is a new `choices` entry plus a branch in `head_command()`. Nothing else in the launch reads the harness.

*Alternative:* retire `harness` with the rest. Rejected by the user (12-28): keep the option, defaulting to Claude.

### D2. One launch path: `head_command()`

`harness_command()` becomes `head_command(client, prompt_file, fresh=False)`, with the body of today's Claude branch. It starts with `if harness_name(client) != "claude": raise RuntimeError(...)`, a guard that validation makes unreachable today. `launch_head()` becomes build, `chdir` and `execvp`.

Deleted:
- the launch helpers `harness_env()`, `ensure_copilot_agents()` and `install_copilot_hooks()`;
- the Copilot agent and model pieces: `copilot_agent_dir()`, `copilot_agent_file()`, `copilot_model()`, `COPILOT_MODELS`, `COPILOT_AGENT_MARKER`, `COPILOT_HEAD_AGENT` and `COPILOT_HEAD_NOTE`;
- the Copilot plugin pieces: `copilot_installed_plugins()`, `copilot_session_plugins()` and `copilot_home()`;
- the `install-hooks` branch of `main()`.

`main()` reaches `client = argv[2]` for any unknown command, so it gains a length check that prints the help and returns 1.

*Alternative:* keep the name `harness_command()`. Rejected, because it matches the retired `harness_command` key and would make the verification greps ambiguous.

### D3. Client files are Claude's

- `init_client()` always writes `.claude/settings.json` when it is missing.
- The status bar reads `<profile>/.claude/settings.json` only.
- `plugin_install_path(plugin)` drops its harness parameter and its Copilot search.
- `HARNESS_TRAILERS` goes, and `style_text()` always says "Keep any co-author trailer the harness adds."
- `role_prompt()`'s appended heading becomes "## Sub-agent feedback instructions".

### D4. Hook payloads are Claude's

`normalize_hook_payload()` keeps only `canonical_tool_name()` on `tool_name`. Removed from it:
- the event-name map (Claude sends exact names);
- the `toolCalls`/`toolName`/`toolArgs` envelope;
- the camelCase fallbacks;
- event inference when `hook_event_name` is missing;
- the session fallback;
- both synthetic `copilot-N` paths.

Deleted with it: `COPILOT_KEYS`, `is_copilot_payload()`, `_copilot`, `copilot_role()` and `COPILOT_ROLE_PREFIX`.

`lifecycle_id()` stays unchanged, because Claude's `Agent` `tool_response` nests `agentId`. Without the Copilot fallbacks, `correlate_lifecycle_id()` reduces to `lifecycle_id()`, so it is deleted along with `_queued_lifecycle_candidates()`. `handle_hook()` uses `lifecycle_id(d)` when `agent_id` is empty, and returns `None` for a `SubagentStart` or `SubagentStop` that still has no id.

Other edits:
- `fold()` drops the `copilot-` FIFO branch, and `pop_queued()` if that leaves it unused.
- `free_names()` and `locate_transcript()` drop their Copilot bits.
- `is_role_launch()` keeps only `subagent_type in TEAMS`.
- The role-launch deny in `pre_tool_use()` always names `subagent_type`.
- `handle_auto_hook()` and `run_auto_hook()` lose `copilot`, and `main()` ignores any word after `hook-auto`.

*Alternative:* keep the identifier-less fallbacks as harness-neutral safety. Rejected: they exist only for Copilot, they invent agents, and Claude never needs them. Task 6.1 checks a real dispatch.

### D5. `RETIRED_SETTINGS`: warn once, ignore, never crash

```python
RETIRED_SETTINGS = {
    "harness_command": {"flags": {"--harness-command": True},
                        "note": "AgentDeck runs on Claude Code only"},
    None: {"flags": {"--claude": False, "--copilot": False},
           "note": "use --harness claude"},
}
```

The entry with no key holds flag-only retirements, because `--claude` and `--copilot` were shortcuts with no key of their own. The `flags` map holds each flag form and whether it takes a value. slim-attention adds its six keys in the same shape.

- **Flags:** `parse_cli_flags()` checks retired flags before it raises "unknown flag". It skips the flag and its value, and appends the flag to `CLI["retired"]`. `main()` prints `warning: --copilot is retired and ignored; use --harness claude` (or the key's note), once per flag, inside the existing `if cmd not in ("hook", "hook-auto")` block that prints retired environment lines.
- **Files:** `scoped()` drops a retired key before its scope check. It warns once per file and key through `WARNED` (`warning: <path> sets "harness_command", which is retired and ignored; AgentDeck runs on Claude Code only`), and stays silent when `CLI["hook"]` is set. `main()` sets `CLI["hook"]` for `hook` and `hook-auto` before any settings are read.
- **`CLI` literal:** it gains `"retired": []` and `"hook": False`. `cli_override()` restores with `CLI.update(saved)`, which never removes a key, so the keys must exist from the start.
- **`flags` command:** prints `settings_flag_names()` and then each retired flag with its arity, so `bin/agentdeck` keeps the client name after `--copilot`. `settings_flag_names()` lists schema flags only (`--harness` stays). `skip_settings_flags()` therefore stops at a retired flag, and a sub-agent's `agentdeck.py --copilot feedback …` is denied, which fails closed.
- **Environment:** `RETIRED_ENV["AGENTDECK_HARNESS"]` still points at `harness`, so its pointer line is unchanged.
- **Help:** `settings_help()` drops the `--claude, --copilot` line.
- **Cleanup:** the `command` setting type (`validate_setting()`, `cli_flags()`, `METAVARS`) loses its only user, `harness_command`, and is deleted.

### D6. Launcher

In `bin/agentdeck`:
- delete the `harness` capture, the "Unknown harness" check, the "already running on" block and the `@agentdeck_harness` line;
- the launcher's existing `ad flags` call already validates every flag, `--harness` included;
- the header comment's flag examples become `--personality NAME, --model ROLE=NAME`.

Panes respawned by `bin/update` from a stored `@agentdeck_flags` holding `--copilot` warn once and run. A stored `--harness copilot` makes those panes exit with the harness error; `agentdeck <client> restart` without the flag fixes it (Risks).

### D7. Version file and plugin manifests

Version source: a new root **`VERSION`** file, one line (`0.8.2` plus a newline). `package_version()` reads `Path(__file__).with_name("VERSION")`. It is a non-dot top-level file, so `Dir["*"]` (Homebrew), the checkout (`install.sh`) and the release archives (all tracked files) carry it.

The release tooling moves to the three version files `VERSION`, `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`:
- `VERSION_FILES` in `scripts/package.py` and `scripts/release_version.py` change to those three.
- Both scripts' read and write loops handle `VERSION` as plain text: strip it to read, write `version + "\n"`.
- The `git add` line in `scripts/release_branch.sh` changes to the same three files.
- `.github/workflows/*.yml` name no manifest and need no change.
- `tests/test_package.py` reads `VERSION`, and its release fixture writes `VERSION` as text.
- `docs/release.md` lists the three files.

Deleted: the root `plugin.json` and `hooks.json`, `.github/plugin/marketplace.json`, and `agents/agentdeck.agent.md`. That last file is a short head-agent summary that duplicates `AGENTDECK.md`; `DesignRoleTest` reads it today, so that test narrows to `AGENTDECK.md`.

*Alternatives:*
- Read the version from `.claude-plugin/plugin.json`. Rejected: it is absent from Homebrew installs.
- A `__version__` in `agentdeck.py`. Rejected: the release scripts would have to edit Python source.

### D8. The old Copilot hook file

`install.sh` used to write `${COPILOT_HOME:-~/.copilot}/hooks/agentdeck.json` when `copilot` was on `PATH`. One exists on the user's machine, next to an `agentdeck.json.disable`. The two scripts and the `agentdeck` launcher get the same small block (the launcher because a Homebrew upgrade never runs `install.sh`):
- the path is `"${COPILOT_HOME:-$HOME/.copilot}/hooks/agentdeck.json"`;
- the file is deleted only when it is a regular file whose text contains both `agentdeck.py` and `hook-auto`;
- the script prints `Removed old Copilot hook: <path>`;
- anything else is left alone, and a missing file prints nothing.

In `install.sh` the block runs right after argument parsing, before the macOS check, and is skipped with `--check`. Before the macOS check, so the test can run on CI's Linux runner with a stub `uname`. Skipped with `--check`, because a check changes nothing.

The launcher runs the block at startup, after the `--help` early exit and before the tmux session is created. It prints the same line only when it deletes, and is silent otherwise.

The block is duplicated (about 8 lines) rather than shared. The scripts are standalone, and the tests pin all three.

### D9. Docs

- `docs/harnesses.md` is deleted. Its plugin-install part becomes a "Claude plugin" section in `docs/install.md`.
- `DESIGN.md` gets one dated "Claude only" entry that marks the Copilot entries below it as history.
- `NEXT.md`'s current-state Copilot lines are rewritten.
- The rest (`README.md`, `docs/launch.md`, `docs/settings.md`, `docs/install.md`, `docs/troubleshooting.md`, `docs/guard.md` and `docs/release.md`) is edited in the task that changes the behavior each describes.

## Risks / Trade-offs

- [A profile or global file still says `"harness": "copilot"`, so `config` and the head launch stop with an error after upgrade] → The error names the file and the fix (`expected claude`), and the README upgrade note says to remove the key or set it to `claude`. Hooks and panes keep working. The head should check the user's own profiles before release.
- [A tmux window stored `--harness copilot` in `@agentdeck_flags`] → Its panes exit with the harness error after `agentdeck update`. `agentdeck <client> restart` without the flag fixes it.
- [Claude omits `agent_id` on some lifecycle event, and rows go missing] → Claude Code documents the field on both events. Task 6.1 dispatches a real sub-agent and checks its row.
- [`install.sh` and `uninstall.sh` delete a user file] → Only the exact path, only when it is AgentDeck's by content. `.disable` and foreign files are kept, and the tests pin all three cases.
- [Deleting about 80 tests hides a Claude regression] → Each task names the classes to delete or rewrite. Every `Guard*` class, `BlockedOwnerTest` and the Claude-shaped tests in `HookFlowTest` and `ClaudeSessionTest` keep their decisions.
- [The version source moves] → `package.py --check` compares all three files in CI, and `--version` gets its own test.
- [slim-attention conflicts] → Expected and listed in the hand-off. slim-attention rebases onto this change, and its three ADDED retired-settings requirements become MODIFIED.

## Migration Plan

- No data migration. Retired keys and flags warn, and old `copilot-N` rows fold and age out.
- `install.sh` and `uninstall.sh` remove an old AgentDeck Copilot hook file. `<state>/copilot/` folders can be deleted by hand (documented).
- Users with `"harness": "copilot"` remove the key or set it to `claude` (README upgrade note).
- Release: squash-merge as `refactor(harness): run AgentDeck on Claude Code only`. That makes a patch release (v0.8.3), because `refactor` is in `RELEASE_TYPES`. The first release PR bumps `VERSION` and both `.claude-plugin` files.
- Rollback: revert the merge commit. The old code reads the root `plugin.json`, which the revert restores. Profiles lose no keys.
