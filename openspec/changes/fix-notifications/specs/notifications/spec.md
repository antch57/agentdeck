# Notifications

## ADDED Requirements

### Requirement: Wait items post a desktop notification

`add_wait(client, text)` (and so `agentdeck.py wait <client> <text>`) MUST record the wait event and post a desktop notification containing the text, unless the client's `desktop_notifications` is `false`.

#### Scenario: wait posts a desktop notification

- **GIVEN** client `acme` with default config and `AGENTDECK_DESKTOP_LOG` set
- **WHEN** `add_wait("acme", "approve proposal x")` runs
- **THEN** the desktop log has one line with title `AgentDeck: acme` containing `approve proposal x`
- **AND** `waiting_items("acme")` contains a `wait` item with that text.

#### Scenario: wait from the shell notifies

- **GIVEN** a temp `AGENTDECK_ROOT` with client `acme` and `AGENTDECK_DESKTOP_LOG` set
- **WHEN** `python3 agentdeck.py wait acme approve the push` runs
- **THEN** it exits 0 and the desktop log contains `approve the push`.

#### Scenario: wait respects the off switch

- **GIVEN** `acme`'s `agentdeck.json` has `"desktop_notifications": false`
- **WHEN** `add_wait("acme", "x")` runs
- **THEN** no desktop log is written and the wait item still exists.

### Requirement: Banner text is not doubled

The desktop notification message MUST NOT start with `AgentDeck: `; the title MUST be `AgentDeck: <client>`.

#### Scenario: banner text is not doubled

- **GIVEN** `AGENTDECK_DESKTOP_LOG` set
- **WHEN** `notify("acme", "alpha hit a problem")` runs
- **THEN** the desktop log line is `AgentDeck: acme | alpha hit a problem`
- **AND** the notify log line still contains `AgentDeck`.

### Requirement: Hook health is detected

`hook_problems(client)` MUST return an empty list for a Claude client whose settings hold nested AgentDeck hook entries whose `agentdeck.py` path exists, and a non-empty list describing the problem otherwise. It MUST NOT raise, and MUST return an empty list for non-Claude harnesses.

#### Scenario: healthy hooks

- **GIVEN** a Claude client whose settings hooks are nested and run `python3 <existing agentdeck.py> hook acme`
- **WHEN** `hook_problems("acme")` is called
- **THEN** it returns `[]`.

#### Scenario: missing hook script

- **GIVEN** nested hooks whose command names `<tmp>/Cellar/agentdeck/0.2.1/libexec/agentdeck.py`, which does not exist
- **WHEN** `hook_problems("acme")` is called
- **THEN** it returns one item mentioning that path.

#### Scenario: flat hook format

- **GIVEN** settings hooks in the flat format (`{"type", "command", "matcher", "timeoutSec"}` entries) with an existing script path
- **WHEN** `hook_problems("acme")` is called
- **THEN** it returns an item mentioning the flat format.

#### Scenario: missing or unreadable settings

- **GIVEN** a Claude client with no settings file, and separately one whose settings file is not valid JSON
- **WHEN** `hook_problems("acme")` is called for each
- **THEN** each returns one non-empty item and neither raises.

#### Scenario: other harnesses are not checked

- **GIVEN** a client whose harness is `copilot` and that has no Claude settings file
- **WHEN** `hook_problems` is called
- **THEN** it returns `[]`.

### Requirement: Status line shows broken hooks

`render_status(client)` MUST include `hooks broken` when `hook_problems(client)` is non-empty, and MUST NOT include it otherwise.

#### Scenario: broken hooks on the status line

- **GIVEN** a Claude client whose hook script path does not exist
- **WHEN** `strip_tmux(render_status("acme"))` is produced
- **THEN** it contains `hooks broken`.

#### Scenario: healthy status line unchanged

- **GIVEN** a Claude client with healthy hooks
- **WHEN** the status is produced
- **THEN** it does not contain `hooks broken`.

### Requirement: Doctor checks the notification path

`agentdeck.py doctor <client> [--send]` MUST print the result of each check (harness, Claude settings and hooks, last hook event, `desktop_notifications`, chosen notifier), exit 1 if any check fails and 0 otherwise, and with `--send` MUST post one test notification synchronously and report the notifier's exit code.

#### Scenario: doctor reports broken hooks

- **GIVEN** a Claude client whose hook script path does not exist
- **WHEN** `python3 agentdeck.py doctor acme` runs
- **THEN** it exits 1 and its output names the missing path.

#### Scenario: doctor passes on healthy hooks

- **GIVEN** a Claude client with healthy hooks
- **WHEN** `python3 agentdeck.py doctor acme` runs
- **THEN** it exits 0 and its output names the notifier it would use.

#### Scenario: doctor --send reports the notifier result

- **GIVEN** healthy hooks and a fake notifier (via `AGENTDECK_NOTIFIER_APP`) that exits 3 and prints `not allowed` to stderr, with `AGENTDECK_DESKTOP_LOG` unset
- **WHEN** `python3 agentdeck.py doctor acme --send` runs
- **THEN** it exits 1 and its output contains the exit code `3` and `not allowed`.

#### Scenario: doctor --send in test mode

- **GIVEN** healthy hooks and `AGENTDECK_DESKTOP_LOG` set
- **WHEN** `python3 agentdeck.py doctor acme --send` runs
- **THEN** it exits 0 and the desktop log contains `test notification`.
