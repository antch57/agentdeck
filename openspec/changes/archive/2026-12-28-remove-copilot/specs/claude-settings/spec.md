# Spec Delta

## MODIFIED Requirements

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

- **GIVEN** settings flags `--style conventional --personality "two words"` are active
- **WHEN** `profile_hooks("acme")` is called
- **THEN** the command is `python3 <agentdeck.py> --personality 'two words' --style conventional hook acme`, each word shell-quoted, in schema order.

#### Scenario: A new Claude profile stores no AgentDeck paths

- **GIVEN** client `foobar` has no profile
- **WHEN** `init_client("foobar")` runs
- **THEN** `clients/foobar/.claude/settings.json` has no `hooks` key and does not contain `agentdeck.py`.

### Requirement: New Claude profiles omit Write permission rules

`init_client()` MUST NOT emit `Write(...)` permission rules for new Claude profiles, and MUST keep the matching `Edit(...)` rules.

#### Scenario: Only Edit rules for worktrees and openspec

- **GIVEN** client `foobar` has no profile
- **WHEN** `init_client("foobar")` runs
- **THEN** no entry in `permissions.allow` starts with `Write(`
- **AND** `permissions.allow` contains `Edit(<workspace>/projects/*/worktrees/**)` and `Edit(<workspace>/projects/*/repos/*/openspec/**)`.

### Requirement: Generated paths survive a Homebrew upgrade

When AgentDeck runs from a versioned Homebrew path `<prefix>/Cellar/agentdeck/<version>/<rest>` and `<prefix>/opt/agentdeck/<rest>` resolves to the same file, every script path AgentDeck writes into launch settings, permissions and prompts MUST use the `opt` path. Launch-time files are rewritten at every launch, so none keeps a stale versioned path. Otherwise the resolved path MUST be used unchanged.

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
- **WHEN** `profile_hooks()`, `launch_settings()`, `role_prompt()`, `agents_json()` and `ledger_context()` are produced
- **THEN** every command and the `Bash(python3 <path> *)` rule contain the stable path
- **AND** none contains the resolved Cellar path.

#### Scenario: AgentDeck self-edit detection sees both roots

- **GIVEN** the same patched stable path
- **WHEN** `edits_agentdeck("Bash", {"command": "python3 <stable path> board acme"})` and `edits_agentdeck("Edit", {"file_path": "<stable root>/agentdeck.py"})` are evaluated
- **THEN** the first is False and the second is True.

## REMOVED Requirements

### Requirement: Copilot hooks keep the flat format

**Reason**: AgentDeck runs on Claude Code only. `install_copilot_hooks()` and the `install-hooks` command are gone, so no Copilot hook file is written.

**Migration**: `install.sh`, `uninstall.sh` and the `agentdeck` launcher remove an old AgentDeck `~/.copilot/hooks/agentdeck.json` (`claude-harness`, "The old Copilot hook file is removed").
