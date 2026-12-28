# open-threads Specification

## Purpose

How the CLI saves, lists and closes open threads on a client's ledger, and how they reach the head agent's context.

## Requirements

### Requirement: Save an open thread durably

The CLI MUST provide `agentdeck.py thread <client> save <text...>` and append the thread to the selected client’s existing ledger without replacing prior entries.

#### Scenario: Saved thread survives a new process

- **GIVEN** a client with no ledger entries
- **WHEN** the user runs `agentdeck.py thread acme save "follow up on the API review"`
- **THEN** the command reports a new ledger identifier
- **AND** a later `agentdeck.py thread acme list` shows `L1` and the saved text
- **AND** the entry is stored under the client’s existing state directory.

#### Scenario: Empty text is rejected

- **GIVEN** a client
- **WHEN** the user runs `agentdeck.py thread acme save` with no text
- **THEN** the command exits non-zero with a concise usage/error message
- **AND** no new ledger entry is created.

### Requirement: Retrieve open threads

The CLI MUST provide `agentdeck.py thread <client> list` using the existing ledger rendering and MUST continue to inject open threads into session-start, resume, and compact contexts.

#### Scenario: Retrieval excludes closed entries

- **GIVEN** open entry `L1` and closed entry `L2`
- **WHEN** the user lists threads or a session context is generated
- **THEN** `L1` and its text are present
- **AND** `L2` and its closed text are absent from the open-thread listing.

#### Scenario: Board retains the saved thread

- **GIVEN** an open saved thread
- **WHEN** the board is rendered
- **THEN** it appears in the `OPEN THREADS` section with its existing ID, age, and ordering.

### Requirement: Close threads without breaking compatibility

The CLI MUST provide `agentdeck.py thread <client> close <id...>` with the existing ID normalization and close-event semantics, and MUST preserve the legacy `note`, `ledger`, and `close` commands as aliases.

#### Scenario: Close through the new workflow

- **GIVEN** an open thread `L1`
- **WHEN** the user runs `agentdeck.py thread acme close L1`
- **THEN** exactly one thread is reported closed
- **AND** subsequent open-thread listings omit its text
- **AND** the existing recently-closed board check behavior remains available.

#### Scenario: Legacy commands remain usable

- **GIVEN** an existing client profile and ledger
- **WHEN** the user uses `agentdeck.py note`, `agentdeck.py ledger`, or `agentdeck.py close`
- **THEN** the commands retain their current output and storage semantics.

### Requirement: Document the workflow

The main CLI help and the head-agent ledger guidance MUST describe the save/list/close workflow and identify compatibility aliases.

#### Scenario: A new user can discover saving

- **GIVEN** the user runs `agentdeck.py --help`
- **WHEN** the help text is displayed
- **THEN** it includes the `thread <client> save|list|close` workflow and does not imply that ledger state is transient.
