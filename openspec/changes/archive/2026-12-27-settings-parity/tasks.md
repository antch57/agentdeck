# Tasks

## 1. Schema and flags

- [x] 1.1 Add `SETTINGS_SCHEMA`, the flag parser (flags before the subcommand), the CLI layer in the settings resolver, `agentdeck.py flags`, and an in-process override helper for tests. Verify: scenarios "A flag overrides every file", "Nearest layer wins per key", "Repeatable object flag", "Negated boolean" pass; full suite shows no new failures against the brief's baseline.
- [x] 1.2 One validation function for flags and file values with the `invalid <key> <value> from <source>: expected <what>` format; `config` lists every schema key with sources and `(unset)`. Verify: scenarios "Bad number", "Source is shown for a global value" pass; no new failures.

## 2. Flags reach subprocesses

- [x] 2.1 `cli_flags()`; prefix it on tmux pane commands, the `profile_hooks` command and the `{agentdeck}` placeholder; widen `is_agentdeck_hook_group`'s regex to match old and new text; make `bin/agentdeck` accept flags after the client and learn names from `agentdeck.py flags`. Verify: scenarios "Pane command carries the flag" and "Old hook text still matches" pass; `bash -n bin/agentdeck`; no new failures.

## 3. Retire user-facing env vars

- [x] 3.1 Stop reading `AGENTDECK_HARNESS` and `AGENTDECK_PERSONALITY`; tests that set them move to flags or files. Verify: scenario "Retired harness and personality variables are not read" passes; no new failures.
- [x] 3.2 Stop reading `AGENTDECK_NOTIFIER_APP` (schema key `notifier_app` and flag). Internal `AGENTDECK_DESKTOP_LOG`, `AGENTDECK_NOTIFY_LOG`, `AGENTDECK_UPDATE_STAMP`, `AGENTDECK_CLAUDE_PROJECTS` stay as is: test-only, no settings keys, no docs. Verify: scenario "Retired notifier variable is not read" passes; `bash -n bin/update`; no new failures.
- [x] 3.3 Stop reading `AGENTDECK_HOME`, `AGENTDECK_WORKSPACES`, `AGENTDECK_CONFIG` (becomes `--config FILE`); `ROOT` and `CLIENT` stay internal. Enforce location-key sources: a directory or profile file that sets `home`, `workspaces` (or a directory file that sets `workspace`) is ignored with one stderr warning naming the file and key, exit code unchanged (never an error); delete `AGENTDECK_POPUP_LOG` from tests. Verify: scenarios "Retired location variables are not read", "Config file comes from the flag", "Local file sets home" and "Profile file sets workspaces" pass (warning on stderr, exit 0, value ignored); no new failures.

## 4. Migration

- [x] 4.1 Print one stderr line for each retired variable still set, naming its replacement, and ignore its value. Verify: scenario "An old environment variable is ignored with a pointer" passes; a test checks every retired name has a replacement; no new failures.

## 5. Docs

- [x] 5.1 README settings tables and "Upgrading" table, `--help` text and `DESIGN.md`, generated from or checked against the schema. Verify: scenario "Drift is caught" passes; `python3 scripts/package.py --check`; no new failures.
- [x] 5.2 Update `AGENTDECK.md` and `AGENTS.md` mentions of env vars (needs the user's go: edits AgentDeck's own files). Verify: scenario "Agent instructions name no retired variable" holds (grep of both files finds none of the six retired names); no new failures.

## 6. Review

- [x] 6.1 Review fixes (echo's review of 6653ea1): boolean flags reject `=value`, config/settings errors are one stderr line (exit 1), README note on string booleans, `--help` says where flags go.
