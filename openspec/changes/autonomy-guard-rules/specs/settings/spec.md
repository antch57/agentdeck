## MODIFIED Requirements

### Requirement: Every setting is a flag and a config key

Every user setting in `SETTINGS_SCHEMA` MUST be settable by a key in an
`agentdeck.settings.json` file, and by a CLI flag unless it is one of the
guard's file-only keys. AgentDeck MUST NOT read the retired user-facing
`AGENTDECK_*` variables (`HARNESS`, `PERSONALITY`, `HOME`, `WORKSPACES`,
`CONFIG`, `NOTIFIER_APP`) as configuration, the guard included.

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
- **THEN** `home` and `workspaces` come from the global file and no settings are read from the `AGENTDECK_CONFIG` path
- **AND** the guard's state file and protected settings files are not taken from `AGENTDECK_HOME` or `AGENTDECK_CONFIG` either.

#### Scenario: Config file comes from the flag

- **GIVEN** a settings file at a temporary path setting `"quiet_minutes": 7`
- **WHEN** AgentDeck runs with `--config <that path>` and `config <client>`
- **THEN** `quiet_minutes` is `7` with that file as its source.

#### Scenario: Guard keys have no flag

- **GIVEN** the guard's keys `guard_shell_parser`, `blocked_owners`, `grant_owners`, `grants` and `allow_card_hours`
- **WHEN** AgentDeck runs with `--blocked-owners x`, `--grant-owners x` or `--no-guard-shell-parser`
- **THEN** it stops with `unknown flag`
- **AND** the guard keys are still read from a directory file, the client profile or the global file, so a command line can never loosen the guard
- **AND** `blocked_owners` is the union of every settings layer, not the nearest value.

### Requirement: Config shows every setting and its source

`agentdeck.py config <client>` MUST list every schema key, including
`harness_command`, `notifier_app`, `home`, `workspaces`, `workspace` and the
guard's keys, with the source of each value (flag name, file path,
`<client> profile`, `global <path>`, or `built-in`), and `(unset)` for an
optional value with no value. `blocked_owners` shows the union the guard uses,
with source `every settings file`.

#### Scenario: Source is shown for a global value

- **GIVEN** `quiet_minutes` is set only in the global file
- **WHEN** `config` runs
- **THEN** the quiet_minutes row names the global file path as its source.

#### Scenario: Blocked owners show the union

- **GIVEN** a workspace file sets `"blocked_owners": []` and the global file sets `"blocked_owners": ["glob-org"]`
- **WHEN** `config` runs
- **THEN** the blocked_owners row is `["glob-org"]`.

### Requirement: Docs match the schema

`--help` and the README settings tables MUST list each schema key with its
flag (`none` for a file-only key), config key and default, and a test MUST
fail when any of them drifts from `SETTINGS_SCHEMA`.

#### Scenario: Drift is caught

- **WHEN** a key is added to the schema without a README row
- **THEN** the docs-parity test fails naming that key.

#### Scenario: Agent instructions name no retired variable

- **WHEN** `AGENTDECK.md` and `AGENTS.md` are searched for the retired names (`AGENTDECK_HARNESS`, `AGENTDECK_PERSONALITY`, `AGENTDECK_HOME`, `AGENTDECK_WORKSPACES`, `AGENTDECK_CONFIG`, `AGENTDECK_NOTIFIER_APP`)
- **THEN** none is found.
