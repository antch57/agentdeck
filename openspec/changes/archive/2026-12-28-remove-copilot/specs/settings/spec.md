# Spec Delta

## MODIFIED Requirements

### Requirement: Config shows every setting and its source

`agentdeck.py config <client>` MUST list every schema key, including
`harness`, `notifier_app`, `home`,
`workspaces` and `workspace`, with the source of each value (flag name, file
path, `<client> profile`, `global <path>`, or `built-in`), and `(unset)` for an
optional value with no value.

#### Scenario: Source is shown for a global value

- **GIVEN** `quiet_minutes` is set only in the global file
- **WHEN** `config` runs
- **THEN** the quiet_minutes row names the global file path as its source.

### Requirement: Flags reach subprocesses

Active flags MUST be passed to pane commands, the hook command and the
`{agentdeck}` prompt placeholder, and the hook-group matcher MUST still match
the old flag-less hook command.

#### Scenario: Pane command carries the flag

- **WHEN** a dashboard starts with `--personality focused`
- **THEN** the sub-agents pane command includes `--personality focused`.

#### Scenario: Old hook text still matches

- **GIVEN** a settings file holding the old flag-less AgentDeck hook command
- **WHEN** hooks are reinstalled
- **THEN** the old group is replaced rather than duplicated.

## ADDED Requirements

### Requirement: Retired settings are not schema settings

The key `harness_command` MUST NOT be in the settings schema, `--help`, `config` output or the settings docs table. The `harness` key stays a schema setting.

#### Scenario: Retired keys are not listed as settings

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --help` runs, `agentdeck.py config acme` runs and the settings table in `docs/settings.md` is read
- **THEN** `--help` has no `[key harness_command;` line and no `--claude, --copilot` line
- **AND** `config` has no row whose key is `harness_command`
- **AND** the table has no row for `harness_command`
- **AND** all three still list `harness`.

### Requirement: Retired flags warn once and are ignored

A retired flag (`--harness-command`, `--claude`, `--copilot`) MUST print one stderr line per run naming it as retired, and MUST be ignored together with its value when it takes one. The command MUST go on. `agentdeck.py flags` MUST still list each retired flag with its arity, so the launcher keeps the client name. The guard MUST NOT skip a retired flag when it reads a sub-agent's `agentdeck.py` command, so such a command fails closed.

#### Scenario: Retired flag with a value

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --harness-command "my-ai {prompt}" config acme` runs
- **THEN** it exits 0
- **AND** stderr has exactly one line, naming `--harness-command` as retired
- **AND** stdout does not contain `my-ai` and has no `harness_command` row.

#### Scenario: Retired shortcut flag

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --copilot config acme` runs
- **THEN** it exits 0, stderr has exactly one line naming `--copilot` as retired, and the `harness` row shows `claude` with source `built-in`.

#### Scenario: Retired claude shortcut

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --claude config acme` runs
- **THEN** it exits 0 and stderr has exactly one line naming `--claude` as retired.

#### Scenario: The flags command lists retired flags

- **WHEN** `agentdeck.py flags` runs
- **THEN** its output has the lines `--harness value`, `--harness-command value`, `--claude none` and `--copilot none`.

#### Scenario: Launcher keeps the client after a retired flag

- **GIVEN** the stub `tmux` used by the launcher tests, with no session running
- **WHEN** `bin/agentdeck acme --copilot restart` runs
- **THEN** it exits 0
- **AND** the logged `new-session` start command contains `agentdeck.py --copilot` and `launch-head acme`, with `acme` kept as the client.

#### Scenario: A sub-agent command with a retired flag fails closed

- **GIVEN** a running sub-agent `x1` of client `acme`
- **WHEN** `x1` sends a `Bash` `PreToolUse` running `python3 <agentdeck.py> --copilot feedback acme x1 delta "text"`
- **THEN** the hook returns `permissionDecision` `deny`.

### Requirement: Retired keys in settings files warn once and are ignored

A retired key in any settings file MUST print one stderr line per file and key naming it as retired, and MUST have no effect. The command MUST go on. The `hook` and `hook-auto` commands MUST NOT print these lines, so a hook's stderr stays clean.

#### Scenario: A retired key in the global file

- **GIVEN** the global settings file sets `"harness_command": "my-ai {prompt}"`
- **WHEN** `agentdeck.py config acme` runs
- **THEN** it exits 0
- **AND** stderr has exactly one line, which contains `"harness_command"` (with the quotes) and says retired
- **AND** stdout has no `harness_command` row.

#### Scenario: Hooks stay quiet about retired keys

- **GIVEN** client `acme`'s profile sets `"harness_command": "my-ai {prompt}"`
- **WHEN** `agentdeck.py hook acme` reads a `SessionStart` payload
- **THEN** it exits 0 and stderr is empty.
