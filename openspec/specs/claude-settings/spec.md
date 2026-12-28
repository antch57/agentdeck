# claude-settings Specification

## Purpose

How AgentDeck generates the hooks and permission rules in a client's Claude Code launch settings, and keeps its script paths stable across Homebrew upgrades.

## Requirements

### Requirement: Generated Claude hooks use Claude Code's format

`profile_hooks(client)` MUST return the AgentDeck hooks in Claude Code's nested format: each event maps to a list of matcher groups, each group has a `hooks` array of `{"type": "command", "command": ..., "timeout": 10}` entries, and no entry uses `timeoutSec` or carries `command` at the group level. The command MUST be `python3 <agentdeck_command()> hook <client>`, where `agentdeck_command()` is the shell-quoted script path followed by the active settings flags.

#### Scenario: All six events are nested

- **GIVEN** a client `acme`
- **WHEN** `profile_hooks("acme")` is called
- **THEN** it has the keys `PreToolUse`, `PostToolUse`, `SubagentStart`, `SubagentStop`, `SessionStart` and `UserPromptSubmit`
- **AND** every group in every event has a `hooks` list whose entries have `type` `command`, the command `python3 <agentdeck_command()> hook acme` and `timeout` 10
- **AND** no group or entry contains `timeoutSec`, and no group contains `command`.

#### Scenario: Matchers are kept on the group

- **GIVEN** a client `acme`
- **WHEN** `profile_hooks("acme")` is called
- **THEN** the `PreToolUse` group has `matcher` `.*`
- **AND** the `PostToolUse` group has `matcher` `Agent|Task`
- **AND** the groups of the other four events have no `matcher`.

#### Scenario: The hook command carries the active flags

- **GIVEN** settings flags `--harness copilot --personality "two words"` are active
- **WHEN** `profile_hooks("acme")` is called
- **THEN** the command is `python3 <agentdeck.py> --harness copilot --personality 'two words' hook acme`, each word shell-quoted.

#### Scenario: A new Claude profile stores no AgentDeck paths

- **GIVEN** the global harness is `claude` and client `foobar` has no profile
- **WHEN** `init_client("foobar")` runs
- **THEN** `clients/foobar/.claude/settings.json` has no `hooks` key and does not contain `agentdeck.py`.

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

### Requirement: AgentDeck hooks and command rule are regenerated at every Claude launch

`launch_settings(client)` MUST build the settings file passed with `--settings` from the client's `.claude/settings.json` (or an empty object when it is missing), drop every hook group whose command runs `agentdeck.py ... hook` and every `Bash(python3 <...>agentdeck.py *)` rule, then append `profile_hooks(client)` per event and `Bash(python3 <agentdeck_script()> *)`. Every other hook group, rule and key MUST be kept. The stored client file is not rewritten.

#### Scenario: Stale AgentDeck hooks and rule are replaced and others kept

- **GIVEN** a client settings file whose `PreToolUse` holds an AgentDeck group naming `/old/worktree/agentdeck.py` and a user group `{"matcher": "Bash", ...}`, a user `Stop` hook, and `permissions.allow` of `Bash(python3 /old/worktree/agentdeck.py *)` and `Bash(make *)`
- **WHEN** `launch_settings("acme")` runs
- **THEN** the output contains no `/old/worktree`
- **AND** `PreToolUse` is the user group followed by `profile_hooks("acme")["PreToolUse"]`, and `Stop` is unchanged
- **AND** `permissions.allow` is `Bash(make *)` followed by `Bash(python3 <agentdeck_script()> *)`.

#### Scenario: Hooks exist without stored settings

- **GIVEN** a client with no `.claude/settings.json`
- **WHEN** `launch_settings("acme")` runs
- **THEN** its `hooks` equal `profile_hooks("acme")`.

#### Scenario: Launch is idempotent

- **GIVEN** a client settings file equal to a previous `launch_settings` output
- **WHEN** `launch_settings("acme")` runs again
- **THEN** the output is unchanged, with one AgentDeck group per event.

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

When AgentDeck runs from a versioned Homebrew path `<prefix>/Cellar/agentdeck/<version>/<rest>` and `<prefix>/opt/agentdeck/<rest>` resolves to the same file, every script path AgentDeck writes into hook files, launch settings, permissions and prompts MUST use the `opt` path. Launch-time files are rewritten at every launch, so none keeps a stale versioned path. Otherwise the resolved path MUST be used unchanged.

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
- **WHEN** `profile_hooks()`, `install_copilot_hooks()`, `launch_settings()` (Claude), `role_prompt()`, `agents_json()` and `ledger_context()` are produced
- **THEN** every command and the `Bash(python3 <path> *)` rule contain the stable path
- **AND** none contains the resolved Cellar path.

#### Scenario: AgentDeck self-edit detection sees both roots

- **GIVEN** the same patched stable path
- **WHEN** `edits_agentdeck("Bash", {"command": "python3 <stable path> board acme"})` and `edits_agentdeck("Edit", {"file_path": "<stable root>/agentdeck.py"})` are evaluated
- **THEN** the first is False and the second is True.

### Requirement: Generated settings load in Claude Code

A settings file produced by `launch_settings()` MUST load in the real Claude Code CLI without a settings error.

#### Scenario: Manual check with the claude CLI

- **GIVEN** a settings file generated by `launch_settings()` for a scratch client created by `init_client()`
- **WHEN** `claude --settings <file> -p "reply with ok"` is run
- **THEN** the output contains no settings validation error (such as "Hook matcher 'hooks' must be an array of hook entries" or a "settings did not load" notice).
