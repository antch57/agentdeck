# settings Specification

## Purpose

How every AgentDeck setting is set by a CLI flag or a settings-file key, and which layer wins.

## Requirements

### Requirement: Every setting is a flag and a config key

Every user setting in `SETTINGS_SCHEMA` MUST be settable by a CLI flag and by
a key in an `agentdeck.settings.json` file, and AgentDeck MUST NOT read the retired
user-facing `AGENTDECK_*` variables (`HARNESS`, `PERSONALITY`, `HOME`,
`WORKSPACES`, `CONFIG`, `NOTIFIER_APP`) as configuration. Internal variables
are not settings and are not documented.

#### Scenario: A flag overrides every file

- **GIVEN** a global file with `"personality": "default"` and a client profile with `"personality": "calm"`
- **WHEN** AgentDeck runs with `--personality terse`
- **THEN** the effective personality is `terse` and `config` shows its source as `--personality`.

#### Scenario: An old environment variable is ignored with a pointer

- **GIVEN** `AGENTDECK_HARNESS=copilot` is set
- **WHEN** AgentDeck starts
- **THEN** it prints one stderr line naming `--harness` and the `harness` key as the replacement
- **AND** the environment value has no effect.

#### Scenario: Retired harness and personality variables are not read

- **GIVEN** `AGENTDECK_HARNESS=copilot` and `AGENTDECK_PERSONALITY=terse` are set and no file or flag sets `harness` or `personality`
- **WHEN** `config <client>` runs
- **THEN** `harness` and `personality` show their built-in values with source `built-in`.

#### Scenario: Retired notifier variable is not read

- **GIVEN** `AGENTDECK_NOTIFIER_APP=/tmp/env.app` is set and the global file sets `"notifier_app": "/tmp/file.app"`
- **WHEN** `config <client>` runs
- **THEN** `notifier_app` is `/tmp/file.app` with the global file as its source.

#### Scenario: Retired location variables are not read

- **GIVEN** `AGENTDECK_HOME`, `AGENTDECK_WORKSPACES` and `AGENTDECK_CONFIG` point at temporary paths and the global file sets `home` and `workspaces` to other paths
- **WHEN** `config <client>` runs
- **THEN** `home` and `workspaces` come from the global file and no settings are read from the `AGENTDECK_CONFIG` path.

#### Scenario: Config file comes from the flag

- **GIVEN** a settings file at a temporary path setting `"quiet_minutes": 7`
- **WHEN** AgentDeck runs with `--config <that path>` and `config <client>`
- **THEN** `quiet_minutes` is `7` with that file as its source.

### Requirement: Precedence is flag, directory, profile, global, built-in

AgentDeck MUST resolve a setting from the first layer that sets it: CLI flag,
nearest directory settings file, client profile, global file, built-in
default. Object settings (`models`, `plugins`, `skills`) MUST merge key by key
in that order.

#### Scenario: Nearest layer wins per key

- **GIVEN** global `models.build` is `sonnet` and the client profile sets `models.review` to `opus`
- **WHEN** the models are resolved
- **THEN** build is `sonnet` from the global file and review is `opus` from the profile.

#### Scenario: Repeatable object flag

- **GIVEN** a global file with `models.build` set to `sonnet`
- **WHEN** AgentDeck runs with `--model build=opus`
- **THEN** build resolves to `opus` from `--model` and other roles keep their values.

### Requirement: Boolean and number flags

Boolean settings MUST accept `--x` and `--no-x`, and number settings MUST
reject non-numeric values with an error naming the key, value and source.

#### Scenario: Negated boolean

- **WHEN** AgentDeck runs with `--no-autopilot`
- **THEN** `autopilot` resolves to false from the flag.

#### Scenario: Bad number

- **WHEN** AgentDeck runs with `--quiet-minutes soon`
- **THEN** it exits non-zero with `invalid quiet_minutes soon from --quiet-minutes: expected a number`.

### Requirement: Location keys have restricted sources

`home` and `workspaces` MUST be accepted only from a flag or the global file,
and `workspace` only from a flag or the client profile. When a directory or
profile file sets a location key it may not set, AgentDeck MUST ignore that
value, print one warning to stderr naming the file and the key and saying
that only the global file or a flag counts there, and MUST continue
normally. It MUST NOT treat this as an error.

#### Scenario: Local file sets home

- **GIVEN** a global file with no `home` key and a directory settings file containing `"home": "/tmp/x"`
- **WHEN** an AgentDeck command that loads settings (for example `config <client>`) runs from that directory
- **THEN** stderr carries one warning line naming that file and the key `home`, saying it is ignored there and only the global file or a flag counts
- **AND** the command exits with code 0
- **AND** the effective `home` is the built-in default, not `/tmp/x`.

#### Scenario: Profile file sets workspaces

- **GIVEN** a client profile settings file containing `"workspaces": "/tmp/y"` and a global file with `"workspaces": "/tmp/g"`
- **WHEN** `config <client>` runs
- **THEN** stderr carries one warning line naming the profile file and the key `workspaces`
- **AND** the command exits with code 0
- **AND** the effective `workspaces` is `/tmp/g` from the global file.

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

### Requirement: Docs match the schema

`--help` and the README settings tables MUST list each schema key with its
flag, config key and default, and a test MUST fail when any of them drifts
from `SETTINGS_SCHEMA`.

#### Scenario: Drift is caught

- **WHEN** a key is added to the schema without a README row
- **THEN** the docs-parity test fails naming that key.

#### Scenario: Agent instructions name no retired variable

- **WHEN** `AGENTDECK.md` and `AGENTS.md` are searched for the retired names (`AGENTDECK_HARNESS`, `AGENTDECK_PERSONALITY`, `AGENTDECK_HOME`, `AGENTDECK_WORKSPACES`, `AGENTDECK_CONFIG`, `AGENTDECK_NOTIFIER_APP`)
- **THEN** none is found.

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
