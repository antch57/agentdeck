# claude-settings Specification

## Purpose

How AgentDeck generates and repairs the hooks and permission rules in a client's Claude Code settings.

## Requirements

### Requirement: Generated Claude hooks use Claude Code's format

`profile_hooks(client)` MUST return the AgentDeck hooks in Claude Code's nested format: each event maps to a list of matcher groups, each group has a `hooks` array of `{"type": "command", "command": ..., "timeout": 10}` entries, and no entry uses `timeoutSec` or carries `command` at the group level.

#### Scenario: All six events are nested

- **GIVEN** a client `acme`
- **WHEN** `profile_hooks("acme")` is called
- **THEN** it has the keys `PreToolUse`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `SessionStart` and `UserPromptSubmit`
- **AND** every group in every event has a `hooks` list whose entries have `type` `command`, the command `python3 <agentdeck.py> hook acme` and `timeout` 10
- **AND** no group or entry contains `timeoutSec`, and no group contains `command`.

#### Scenario: Matchers are kept on the group

- **GIVEN** a client `acme`
- **WHEN** `profile_hooks("acme")` is called
- **THEN** the `PreToolUse` group has `matcher` `.*`
- **AND** the `PostToolUse` group has `matcher` `Agent|Task`
- **AND** the groups of the other four events have no `matcher`.

#### Scenario: A new Claude profile writes the nested format

- **GIVEN** the global harness is `claude` and client `foobar` has no profile
- **WHEN** `init_client("foobar")` runs
- **THEN** `clients/foobar/.claude/settings.json` has `hooks` equal to `profile_hooks("foobar")`.

### Requirement: New Claude profiles omit Write permission rules

`init_client()` MUST NOT emit `Write(...)` permission rules for new Claude profiles, and MUST keep the matching `Edit(...)` rules.

#### Scenario: Only Edit rules for worktrees and openspec

- **GIVEN** the global harness is `claude` and client `foobar` has no profile
- **WHEN** `init_client("foobar")` runs
- **THEN** no entry in `permissions.allow` starts with `Write(`
- **AND** `permissions.allow` contains `Edit(<workspace>/projects/*/worktrees/**)` and `Edit(<workspace>/projects/*/repos/*/openspec/**)`.

### Requirement: Copilot hooks keep the flat format

The Copilot hook file written by `install_copilot_hooks()` MUST keep the `{"version": 1, "hooks": {event: [flat entries]}}` format with `timeoutSec`.

#### Scenario: Copilot hook file unchanged

- **GIVEN** a temporary Copilot home
- **WHEN** `install_copilot_hooks(home)` runs
- **THEN** the written file has `version` 1
- **AND** each event entry has `type`, `command` and `timeoutSec` at the top level and no `hooks` key.

### Requirement: Existing flat Claude hooks are repaired without losing edits

AgentDeck MUST convert flat hook entries in an existing client's `.claude/settings.json` to the nested format, leave every other key and every already-nested entry unchanged, keep a backup of the original, and do nothing when the file needs no repair or cannot be read safely.

#### Scenario: Flat hooks are converted and other keys kept

- **GIVEN** a client settings file with flat hooks (as generated before this change), a custom `permissions.allow` entry `Bash(make *)` and a custom env var `FOO=1`
- **WHEN** `repair_claude_settings(client)` runs
- **THEN** it returns True
- **AND** the file's `hooks` are in the nested format, with `timeoutSec` renamed to `timeout` and each entry's `matcher` moved to its group
- **AND** `permissions`, `env`, `enabledPlugins` and every other key equal their values before the repair
- **AND** `settings.json.bak` holds the original bytes.

#### Scenario: Mixed hooks convert only the flat entries

- **GIVEN** a settings file whose `PreToolUse` holds one nested user-defined group and one flat AgentDeck entry
- **WHEN** the repair runs
- **THEN** the nested group is unchanged and in its original position
- **AND** the flat entry is converted in its original position.

#### Scenario: Repair is idempotent

- **GIVEN** a settings file that is already in the nested format (for example the reference `clients/agentdeck/.claude/settings.json` shape)
- **WHEN** the repair runs
- **THEN** it returns False
- **AND** the file's bytes and modification time are unchanged and no backup is written.

#### Scenario: Unreadable settings are left alone

- **GIVEN** a settings file that is not valid JSON
- **WHEN** the repair runs
- **THEN** it returns False without raising
- **AND** the file is unchanged, no backup is written, and one warning naming the file is printed to stderr.

#### Scenario: Missing settings are ignored

- **GIVEN** a client with no `.claude/settings.json`
- **WHEN** the repair runs
- **THEN** it returns False and creates no file.

### Requirement: Repair runs at Claude launch and on init

`launch_head()` MUST run the repair before building the Claude command when the client's harness is `claude`, and `init_client()` MUST run it when the Claude settings file already exists. Neither runs it for other harnesses.

#### Scenario: Launch repairs before exec

- **GIVEN** a Claude client whose settings file has flat hooks, with `os.execvp` and `os.chdir` mocked
- **WHEN** `launch_head(client, prompt_file)` runs
- **THEN** the settings file is in the nested format before `os.execvp` is called
- **AND** the `--settings` argument passed to `execvp` names that file.

#### Scenario: Init repairs an existing file

- **GIVEN** the global harness is `claude` and an existing client settings file with flat hooks
- **WHEN** `init_client(client)` runs
- **THEN** the file's hooks are in the nested format and its other keys are unchanged.

#### Scenario: Copilot launch does not touch Claude settings

- **GIVEN** a client whose harness is `copilot` and whose `.claude/settings.json` has flat hooks, with `os.execvp` mocked
- **WHEN** `launch_head(client, prompt_file)` runs
- **THEN** the `.claude/settings.json` bytes are unchanged.

### Requirement: Fresh and restart launch when nothing is running

`agentdeck <client> fresh` and `agentdeck <client> restart` MUST go on to start the client's session when no AgentDeck tmux session or server exists.

#### Scenario: Fresh with no session

- **GIVEN** a client profile and workspace, and a stub `tmux` first on `PATH` that exits 1 for `has-session` and `kill-session` and 0 otherwise, logging every call
- **WHEN** `bin/agentdeck <client> fresh` runs with `TMUX` unset
- **THEN** it exits 0
- **AND** the stub log contains a `new-session` call and a `launch-head <client> ... --fresh` start command.

#### Scenario: Restart with no session

- **GIVEN** the same stub `tmux`
- **WHEN** `bin/agentdeck <client> restart` runs
- **THEN** it exits 0 and the stub log contains a `new-session` call without `--fresh`.

### Requirement: Generated paths survive a Homebrew upgrade

When AgentDeck runs from a versioned Homebrew path `<prefix>/Cellar/agentdeck/<version>/<rest>` and `<prefix>/opt/agentdeck/<rest>` resolves to the same file, every script path AgentDeck writes into hook files, permissions and prompts MUST use the `opt` path. Otherwise the resolved path MUST be used unchanged.

#### Scenario: Cellar path maps to opt

- **GIVEN** a temp prefix with `Cellar/agentdeck/9.9.9/libexec/agentdeck.py` and `opt/agentdeck` symlinked to `../Cellar/agentdeck/9.9.9`
- **WHEN** `agentdeck_script(<the Cellar path>)` is called
- **THEN** it returns `<prefix>/opt/agentdeck/libexec/agentdeck.py`.

#### Scenario: Non-Homebrew path unchanged

- **GIVEN** a checkout path such as `<tmp>/agentdeck/agentdeck.py`, or a Cellar path with no matching `opt` link
- **WHEN** `agentdeck_script(path)` is called
- **THEN** it returns the resolved input path.

#### Scenario: Hooks, permission and prompts use the stable path

- **GIVEN** `agentdeck_script()` returns a stable path different from the resolved script path (patched in the test)
- **WHEN** `profile_hooks()`, `install_copilot_hooks()`, `init_client()` (Claude), `role_prompt()`, `agents_json()` and `ledger_context()` are produced
- **THEN** every command and the `Bash(python3 <path> *)` rule contain the stable path
- **AND** none contains the resolved Cellar path.

#### Scenario: AgentDeck self-edit detection sees both roots

- **GIVEN** the same patched stable path
- **WHEN** `edits_agentdeck("Bash", {"command": "python3 <stable path> board acme"})` and `edits_agentdeck("Edit", {"file_path": "<stable root>/agentdeck.py"})` are evaluated
- **THEN** the first is False and the second is True.

### Requirement: Stale versioned paths are repaired

The Claude settings repair MUST rewrite every versioned `.../Cellar/agentdeck/<version>/libexec/agentdeck.py` in hook commands and `permissions.allow` entries to the current stable path, and AgentDeck MUST do the same for the global Copilot hook file at launch. Nothing else in either file changes.

#### Scenario: Stale Claude hook and permission paths rewritten

- **GIVEN** a nested-format Claude settings file whose hook commands and `Bash(python3 ... *)` rule name `/opt/homebrew/Cellar/agentdeck/0.2.1/libexec/agentdeck.py`, plus a user rule `Bash(make *)`, and a stable path that differs
- **WHEN** `repair_claude_settings(client)` runs
- **THEN** it returns True and every hook command and that rule name the stable path
- **AND** `Bash(make *)`, all other keys and the hook structure are unchanged, and `settings.json.bak` holds the original bytes.

#### Scenario: Current paths are left alone

- **GIVEN** a nested-format settings file whose paths already equal the stable path
- **WHEN** the repair runs
- **THEN** it returns False and the file is not rewritten.

#### Scenario: Global Copilot hook file repaired at launch

- **GIVEN** a global Copilot home whose `hooks/agentdeck.json` commands name a versioned Cellar path, with `os.execvp` and `os.chdir` mocked
- **WHEN** `launch_head(client, prompt_file)` runs for a Copilot client
- **THEN** that file's commands name the stable path and its `version`, events and `timeoutSec` are unchanged.

### Requirement: Generated settings load in Claude Code

A settings file produced by `init_client()` or by the repair MUST load in the real Claude Code CLI without a settings error.

#### Scenario: Manual check with the claude CLI

- **GIVEN** a settings file generated by `init_client()` for a scratch client, and a copy of a pre-change flat file after repair
- **WHEN** `claude --settings <file> -p "reply with ok"` is run for each
- **THEN** the output contains no settings validation error (such as "Hook matcher 'hooks' must be an array of hook entries" or a "settings did not load" notice).
