# Tasks

One branch, `refactor/remove-copilot`, from current `main`, and one PR: `refactor(harness): run AgentDeck on Claude Code only`. Every task is one build run and one commit, in order, and each leaves the full suite green. No `!` and no `BREAKING CHANGE` footer (the user's call on 12-28).

Each task is test first: write or rewrite the failing tests for the named scenarios, run them and watch them fail for the right reason, then change the code. Scenario names refer to `specs/<capability>/spec.md` in this change.

"Full suite" means `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests`, with no failures or errors. The test count drops as Copilot tests go, so each task report gives the new count.

Task 6.1 needs an interactive Claude Code session, so the head or the user runs it, not a build sub-agent.

Each task also rewords the comments and docstrings that name Copilot in the code it touches. Examples:
- the `autopilot` and `subagent_plugins` comments in `BUILTIN_DEFAULTS` (task 1.2);
- the docstrings of `lifecycle_id()`, `is_role_launch()`, `edit_path()` and `no_client_output()` (task 2.1).

Task 5.1's grep catches what is left.

## 1. Launch and client files

- [x] 1.1 Start the head on Claude Code only (design D2):
  - Write the tests first, for these scenarios:
    - `claude-harness`: "The launch command is Claude's", "A retired harness command is not run", "install-hooks is not a command" and "The installer installs no Copilot hook";
    - `claude-settings`: update "Hooks, permission and prompts use the stable path" so it no longer calls `install_copilot_hooks()`.
  - Rename `harness_command()` to `head_command()`, keeping only the Claude branch behind an `if harness_name(client) != "claude": raise RuntimeError(...)` guard. `launch_head()` becomes build, `chdir` and `execvp`.
  - Delete `harness_env()`, `ensure_copilot_agents()`, `install_copilot_hooks()`, `copilot_home()`, `copilot_agent_dir()`, `copilot_agent_file()`, `copilot_model()`, `copilot_installed_plugins()` and `copilot_session_plugins()`, and the constants `COPILOT_MODELS`, `COPILOT_AGENT_MARKER`, `COPILOT_HEAD_AGENT` and `COPILOT_HEAD_NOTE`.
  - These stay for later tasks:
    - `copilot_role()` and `COPILOT_ROLE_PREFIX` (task 2.1);
    - the `harness_command` schema entry (task 3.1);
    - `plugin_install_path()`'s Copilot search (task 1.2), which gets a local `~/.copilot` (or `COPILOT_HOME`) path in place of `copilot_home()`.
  - Delete the `install-hooks` branch of `main()` and its help line. Add a length check before `client = argv[2]`, so an unknown command with no client prints the help and returns 1.
  - In `install.sh`, delete the `have copilot` prerequisite lines and the "Copilot global hooks" step. A missing `claude` says "claude: not installed (required)".
  - Tests:
    - Delete every test that calls a deleted function or builds a Copilot command:
      - in `NewClientTest`: every `test_copilot_*` test, `test_clients_can_select_different_harnesses_concurrently`, both `test_custom_harness_command_*` tests, and the `copilot_agents` helper;
      - `HarnessAgnosticSkillsTest.test_copilot_launch_rewrites_its_global_hook_file` and `HarnessAgnosticSkillsTest.test_harness_command_comes_from_any_settings_layer`;
      - `LaunchRegenerationTest.test_copilot_launch_rewrites_its_global_hook_file`;
      - `ClaudeSessionTest.test_installed_copilot_hook_marks_a_snake_case_payload_copilot`.
    - Drop the Copilot half of `StablePathTest.test_hooks_permission_and_prompts_use_the_stable_path`, and the `COPILOT_HOME` entry in `LauncherNoSessionTest`'s environment.
    - Rewrite `NewClientTest.test_claude_remains_the_default_harness_command` and `test_autopilot_can_be_turned_off` (it patches `copilot_installed_plugins`) onto `head_command()`. Every other test call of `harness_command()`, such as the `ClientConfigTest` helper, becomes `head_command()`.
  - Docs: in `docs/install.md`, drop "Copilot CLI is also supported" and the Copilot prerequisite line.
  - Suggested commit: `refactor(launch): start the head on Claude Code only`.
  - Verify: the full suite passes, `grep -n "install_copilot_hooks\|harness_env\|ensure_copilot_agents\|COPILOT_MODELS\|def harness_command" agentdeck.py` prints nothing, and `bash -n install.sh` is clean.
- [x] 1.2 Make client files and plugin lookup Claude's (design D1, D3):
  - Write the tests first, for these scenarios:
    - `claude-harness`: "No Copilot files are written", "A skill reference points at Claude's copy", "A Copilot-only plugin is not found" and "The role prompt has the plain trailer line";
    - `claude-settings`: "A new Claude profile stores no AgentDeck paths" and "Only Edit rules for worktrees and openspec", with no harness in their setup.
  - `init_client()` writes no `harness` key, and always writes `.claude/settings.json` when it is missing.
  - The status bar's settings lookup reads `<profile>/.claude/settings.json` only.
  - `plugin_install_path(plugin)` drops the `harness` parameter and the Copilot search. `subagent_plugin_roots()` and `render_skill_refs()` stop passing a harness.
  - Delete `HARNESS_TRAILERS`. `style_text()` always says "Keep any co-author trailer the harness adds."
  - `role_prompt()`'s feedback heading becomes `## Sub-agent feedback instructions`.
  - Tests:
    - Rewrite the harness setup in `NewClientTest`: `test_init_creates_a_working_profile`, `test_new_claude_profile_omits_write_rules`, `test_new_claude_profile_stores_no_agentdeck_paths`, and `test_workspace_defaults_to_da_lab_clients` (its global file sets `"harness": "copilot"`).
    - Delete `NewClientTest.test_new_copilot_client_writes_no_harness_files_into_the_workspace`.
    - `SettingsFlagsTest.test_retired_harness_and_personality_variables_are_not_read` asserts `profile["harness"] == "claude"` after `init_client()`. Change it to assert that `harness` is not in the new profile.
    - Delete the `HarnessAgnosticSkillsTest.set_harness` helper once nothing calls it.
    - In `HarnessAgnosticSkillsTest`, replace `test_copilot_groups_read_copilots_copy_and_may_read_it`, `test_copilot_plugins_come_from_the_users_copilot_home` and `test_each_harness_finds_its_own_copy_first` with the two plugin scenarios.
    - Replace `StyleSplitTest.test_copilot_trailer_only_for_copilot` with the trailer scenario.
  - Docs: in `docs/settings.md`, drop the Copilot paragraphs on models ("On Copilot …"), plugin lookup ("either harness") and the co-author trailer.
  - Suggested commit: `refactor(profile): drop Copilot client files and plugin lookup`.
  - Verify: the full suite passes, and `grep -n "copilot" agentdeck.py` shows only `copilot_role`, `COPILOT_ROLE_PREFIX`, the hook payload code (task 2.1), the `--copilot` flag code (task 3.1) and the `gh copilot` guard entry.

## 2. Hook payloads

- [x] 2.1 Read only Claude Code hook payloads (design D4):
  - Write the tests first, for these scenarios:
    - every scenario of "Hook payloads are read in Claude Code's shape" and "Sub-agent identity comes only from Claude's agent ids" (`claude-harness`);
    - every scenario of "Claude head calls are never attributed to a sub-agent" (`subagent-pane`), with "Head call before any sub-agent gets no synthetic ID" in its new wording.
  - `normalize_hook_payload()` keeps only `canonical_tool_name()` on `tool_name`. Delete `COPILOT_KEYS`, `is_copilot_payload()`, `correlate_lifecycle_id()`, `_queued_lifecycle_candidates()`, `copilot_role()`, `COPILOT_ROLE_PREFIX` and the `_copilot` marker.
  - `handle_hook()`: when `agent_id` is empty, use `lifecycle_id(d)`. Return `None` for a `SubagentStart` or `SubagentStop` that still has no id.
  - `fold()`: drop the `copilot-` FIFO branch, and `pop_queued()` if nothing else calls it.
  - `free_names()` drops `copilot_role()`, and `locate_transcript()` drops the `copilot-` check.
  - `is_role_launch()` keeps only `subagent_type in TEAMS`. The role-launch deny in `pre_tool_use()` always names `subagent_type`.
  - `handle_auto_hook()` and `run_auto_hook()` lose the `copilot` parameter, and `main()`'s `hook-auto` branch ignores later words.
  - In `hooks/agentdeck-hook.sh`, drop the "Copilot's hook files pass --copilot" comment.
  - Keep the behavior of `is_pre_tool_use()`, `no_client_call()`, `edit_path()` (it still reads `tool_input.path`) and the `gh copilot` guard entry; only docstrings change. Rename `GuardTest.test_copilot_edit_path_is_checked_like_file_path` to `test_edit_path_is_checked_like_file_path`.
  - Tests:
    - In `HookFlowTest`, delete the Copilot fixtures: every `test_copilot_*` test, `test_identifierless_copilot_starts_match_launches_fifo`, `test_identifierless_stop_matches_the_only_active_agent`, `test_identifierless_stop_with_concurrent_agents_is_ignored`, `test_numbered_approval_consumes_through_normalized_copilot_hook` and `test_role_agent_name_counts_even_when_the_payload_is_not_recognised_as_copilot`.
    - In `ClaudeSessionTest`, delete `test_copilot_plugin_entry_marks_a_snake_case_payload_copilot` and `test_shape_detection_survives_double_normalization`. Keep `test_hook_client_keeps_the_same_snake_case_payload_claude` and `test_claude_plugin_entry_keeps_the_head_on_the_head`, minus any Copilot comparison.
    - In `GuardClassTest.test_hook_auto_with_no_client_decides_only_on_a_match`, reword the "normal Copilot session" comment. No decision changes.
    - Replace the `copilot-1` sample ids with plain ids in `UsageCollectTest.test_missing_transcript_means_unknown_usage`, `UsageAggregateTest.test_unknown_tokens_excluded_from_both_sides` and `UsageDashboardTest.test_unknown_tokens`.
  - Docs: in `docs/guard.md`, describe `hook-auto` as the Claude plugin's entry and drop "installed globally for Copilot".
  - Suggested commit: `refactor(hook): read only Claude Code hook payloads`.
  - Verify: the full suite passes, every `Guard*` class and `BlockedOwnerTest` keep their decisions, and `grep -n "_copilot\|is_copilot_payload\|copilot_role\|copilot-%d\|COPILOT_" agentdeck.py` prints nothing.

## 3. Settings and launcher

- [x] 3.1 Validate the harness and retire the dead harness flags (design D1, D5, D6):
  - Write the tests first, for these scenarios:
    - every scenario of "The harness setting names Claude Code" (`claude-harness`);
    - every scenario under "Retired settings are not schema settings", "Retired flags warn once and are ignored" and "Retired keys in settings files warn once and are ignored" (`settings`);
    - the modified "Pane command carries the flag" (`settings`);
    - "The hook command carries the active flags" (`claude-settings`);
    - "The launcher records no harness" (`claude-harness`).
  - Give the `harness` schema entry `"choices": ["claude"]` and the help "AI harness (supported: claude)". `validate_setting()` enforces `choices` for `str` settings with `expected claude` (choices joined with " or ").
  - Remove `harness_command` from `SETTINGS_SCHEMA`, and the now-unused `command` type (in `validate_setting()`, `cli_flags()` and `METAVARS`).
  - Add `RETIRED_SETTINGS` (`harness_command`, plus the key-less `--claude`/`--copilot` entry). Handle it as in design D5:
    - `parse_cli_flags()` skips a retired flag and records it in `CLI["retired"]`;
    - `scoped()` drops a retired key, and warns unless `CLI["hook"]` is set;
    - the `flags` command lists the retired flags;
    - `main()` sets `CLI["hook"]` for `hook` and `hook-auto`, and prints retired-flag lines next to the retired-environment lines;
    - add `"retired": []` and `"hook": False` to the `CLI` literal.
  - `settings_flag_names()` and `parse_cli_flags()` lose the `--claude`/`--copilot` special case. `settings_help()` loses its `--claude, --copilot` line. `RETIRED_ENV` is unchanged.
  - `harness_name()`, the `harness` command and `"harness"` in `SUBAGENT_CLI` stay. Fix `skip_settings_flags()`'s docstring example.
  - In `bin/agentdeck`, delete the harness capture, the "Unknown harness" check, the "already running on" block and the `@agentdeck_harness` line. The header comment's flag examples become `--personality NAME, --model ROLE=NAME`.
  - Tests:
    - `HarnessFlagTest`: keep `test_settings_apply_without_the_flag` (onto `claude`) and `test_bad_harness_name_is_refused` (it now expects `expected claude`). Delete `test_flag_wins_over_the_settings_for_this_launch` and `test_new_client_takes_the_flags_harness`.
    - `LauncherNoSessionTest`:
      - rewrite `test_bad_harness_name_is_refused` to the launcher-refuses scenario;
      - delete `test_short_harness_flags`;
      - rewrite `test_harness_flag_reaches_every_pane` onto `--personality focused`, with no `@agentdeck_harness` line;
      - rewrite `test_flags_reach_a_subcommand` onto `harness --harness claude`, which prints `claude`.
    - `SettingsFlagsTest`:
      - delete `test_harness_shortcuts_and_value_forms`;
      - in `test_config_lists_every_schema_key`, `test_every_schema_key_has_a_unique_flag`, `test_flags_command_lists_every_flag`, `test_help_after_flags_still_prints_help` and `test_one_validation_function_for_flags_and_files`, use `harness` with `claude` only, and move any `harness_command` sample off;
      - keep `test_retired_harness_and_personality_variables_are_not_read`, since its env var behavior is unchanged.
    - Move `--harness copilot` samples onto `--personality focused`, `--style` or `--autopilot` in:
      - `FlagsReachSubprocessesTest` (all four tests);
      - `RetiredEnvTest` (wherever it passes `--harness copilot` as a flag, not the env var);
      - `GuardSettingsSchemaTest` (both tests);
      - `UsagePaneTest.test_update_pane_reload_against_fake_tmux` (its stored pane flags);
      - `DocsParityTest.test_help_lists_every_setting`.
    - `GuardSettingsSchemaTest.test_subagent_cli_skips_settings_flags_before_the_subcommand` keeps its allow with a live flag. The "fails closed" scenario is a separate test.
  - Docs:
    - `docs/settings.md`: the `harness` row says "Harness that launches the head (supported: `claude`)"; remove the `harness_command` row; the `AGENTDECK_HARNESS` Upgrading row drops "(or `--claude`, `--copilot`)"; add a "Retired settings" note listing `harness_command`, `--harness-command`, `--claude` and `--copilot`.
    - `docs/launch.md`: `--harness` accepts only `claude`; remove the restart-to-switch example, the one-harness-at-a-time paragraph and the `{ "harness": "copilot" }` example.
    - `docs/troubleshooting.md`: replace "A configured harness cannot be started" with "invalid harness …: expected claude" and its fix.
  - Suggested commit: `refactor(settings): accept only the claude harness and retire its custom flags`.
  - Verify:
    - the full suite passes (`DocsParityTest` included);
    - `bash -n bin/agentdeck` is clean;
    - `grep -n 'harness_command\|--claude\|--copilot\|agentdeck_harness' agentdeck.py bin/agentdeck` shows only `RETIRED_SETTINGS`;
    - sub-agents may not run `agentdeck.py config` directly (the guard denies it), so the subprocess scenarios run inside `unittest`.

## 4. Version file, plugin files and installers

- [x] 4.1 Move the version to a root VERSION file and drop the Copilot plugin files (design D7, D9):
  - Write the tests first, in `tests/test_package.py`, for every scenario of "The version comes from a root VERSION file" (`claude-harness`):
    - point `test_package_version_matches_plugin_manifest`, `test_release_tag_matches_package_version` and `test_build_contains_installable_source_files` at `VERSION`;
    - the release fixture writes `VERSION` as text and the two `.claude-plugin` files as JSON.
  - Add `VERSION`, holding the current version and a newline. `package_version()` in `agentdeck.py` reads it.
  - `VERSION_FILES` in `scripts/package.py` and `scripts/release_version.py` become `VERSION`, `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`. Their read and write loops treat `VERSION` as plain text.
  - The `git add` line in `scripts/release_branch.sh` names the same three files.
  - Delete the root `plugin.json` and `hooks.json`, `.github/plugin/marketplace.json` and `agents/agentdeck.agent.md`.
  - `DesignRoleTest.test_head_docs_describe_the_design_role_the_same_way` narrows to `AGENTDECK.md`.
  - Delete `docs/harnesses.md`. Move its plugin-install steps into a "Claude plugin" section of `docs/install.md`.
  - Docs:
    - `docs/release.md` lists the three version files;
    - in `docs/install.md`, the "Harness plugin" row becomes "Claude plugin";
    - in `README.md`, drop the `docs/harnesses.md` link line and "picking a harness" on the launch link.
  - Suggested commit: `refactor(release): read the version from a VERSION file and drop the Copilot plugin files`.
  - Verify:
    - the full suite passes;
    - `python3 scripts/package.py --check` and `python3 scripts/release_version.py --dry-run` pass;
    - `bash -n scripts/release_branch.sh` is clean;
    - `python3 agentdeck.py --version` prints the `VERSION` content;
    - `git ls-files plugin.json hooks.json .github/plugin agents docs/harnesses.md` prints nothing;
    - every remaining `*.json` parses.
- [x] 4.2 Remove the old Copilot hook file in install.sh and uninstall.sh (design D8):
  - Write the tests first, in `tests/test_package.py`, for every scenario of "The old Copilot hook file is removed" (`claude-harness`). Run the scripts with a temporary `HOME`, `COPILOT_HOME` and `--prefix`. For `install.sh`, put a stub `uname` that prints `Linux` first on `PATH`.
  - Add the cleanup block to `uninstall.sh` (after the launcher step), and to `install.sh` (right after argument parsing, skipped with `--check`). It deletes `"${COPILOT_HOME:-$HOME/.copilot}/hooks/agentdeck.json"` only when that is a regular file whose text contains both `agentdeck.py` and `hook-auto`, and prints `Removed old Copilot hook: <path>`.
  - Update both scripts' header comments: `uninstall.sh` "never removes" list, `install.sh` "never modifies harness state" line, and the usage text.
  - Docs: in `docs/install.md`, add that `install.sh` and `uninstall.sh` remove an old AgentDeck Copilot hook file, and that `<state>/copilot/` folders can be deleted by hand.
  - Suggested commit: `fix(install): remove the old AgentDeck Copilot hook file`.
  - Verify: the full suite passes, `bash -n install.sh uninstall.sh` is clean, and no test touches the real `~/.copilot`.

## 5. Remaining docs

- [x] 5.1 Describe AgentDeck as Claude-only everywhere else (design D9):
  - Write the test first: a `DocsParityTest` test that no line of `README.md` or `docs/*.md` contains `copilot`, in any case, unless the line also contains `retired`, `ended` or `.copilot`. Those words cover the README upgrade note, the `docs/settings.md` retired note and the `docs/install.md` cleanup note.
  - `README.md`:
    - the intro says AgentDeck coordinates Claude Code sub-agent groups, and the install step names Claude Code as required;
    - add an upgrade note: Copilot support ended; `--harness` accepts only `claude`, so remove `"harness": "copilot"` from settings files; `--harness-command`, `--claude` and `--copilot` warn and do nothing.
  - The module docstring's first line (the help text) becomes "AgentDeck: coordinate Claude Code and focused sub-agent groups."
  - `NEXT.md`: rewrite the lines that call Copilot the active harness or name its hooks and agents.
  - `DESIGN.md`: add one dated entry, "Update 2026-12-28: Claude only", marking the Copilot entries below as history. Do not rewrite those entries.
  - Do not edit `AGENTDECK.md` or any file under `sub_agents/`.
  - Suggested commit: `docs(harness): describe AgentDeck as Claude Code only`.
  - Verify: the full suite passes, and `git grep -n -i copilot -- . ':!openspec' ':!tests' ':!DESIGN.md'` shows only:
    - `RETIRED_SETTINGS`;
    - the `gh copilot` guard entry;
    - the installers' cleanup block;
    - the README upgrade note and the docs notes above.

## 6. Live check

- [x] 6.1 Live check before the PR (the head or the user):
  - Live check run by the head 2026-12-28: `--copilot` printed `warning: --copilot is retired and ignored; use --harness claude`; `--harness copilot` stopped with `invalid harness copilot from --harness: expected claude`; sub-agent start/stop events are keyed by Claude agent ids in the live event log (no pane run).
  - In a scratch git repo, start a scratch client with `agentdeck <scratch-client> --copilot`. Confirm one "retired" warning line, and that the head starts on Claude Code.
  - Run `agentdeck <scratch-client> --harness copilot`, and confirm it stops with `expected claude` before opening a window.
  - Ask the head to dispatch one small `research` sub-agent. Confirm its row appears in the Sub-agents pane and finishes with its RESULT line, which shows that Claude sends `agent_id` on start and stop.
  - If the row never appears, stop and report; do not open the PR.
  - Verify: paste the warning line, the error line and the pane row into the task report, and run `openspec validate remove-copilot --strict`.

## Workflow follow-up

- Before release, check every profile and the global settings file for `"harness": "copilot"`. A sub-agent's read of the profile folder was blocked by the guard, so the head runs this check.
- Before the PR, run `superpowers:requesting-code-review` and fix the Critical and Important findings. Re-confirm with the user that the PR ships as plain `refactor` with no `!`. Push and PR wait for the user's yes.
- After merge:
  - close L32 in the ledger;
  - archive this change;
  - rebase `slim-attention` onto it.
