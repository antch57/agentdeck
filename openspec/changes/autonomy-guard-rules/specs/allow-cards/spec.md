## Purpose

Show the user each action a sub-agent was blocked from as one honest, expiring card, and make a yes on that card do what it says: authorize one replay by the head.

## ADDED Requirements

### Requirement: Identical blocks share one card

A blocked action from the same sub-agent with the same tool, command and working directory as a live ALLOW card SHALL NOT create a new card. The existing card SHALL keep its number and show how many times the action was blocked.

#### Scenario: Repeated block is deduplicated
- **GIVEN** sub-agent `a1` was denied `git push origin feat/x` in cwd `/w` once and its card is live
- **WHEN** `a1` is denied the same command in the same cwd again
- **THEN** the board shows one ALLOW card for it, with the count `x2`

#### Scenario: Different command gets its own card
- **GIVEN** sub-agent `a1` has a live ALLOW card for `git push origin feat/x`
- **WHEN** `a1` is denied `gh pr create -t x -b y`
- **THEN** the board shows two ALLOW cards

### Requirement: ALLOW cards expire

An ALLOW card for a blocked action SHALL stop showing once it is older than `allow_card_hours` (default 24), and a yes SHALL no longer authorize it.

#### Scenario: Old card is gone
- **GIVEN** a `blocked` event 25 hours old and `allow_card_hours` unset
- **WHEN** the board is drawn
- **THEN** no ALLOW card shows for it

#### Scenario: Setting changes the window
- **GIVEN** a `blocked` event 3 hours old and `allow_card_hours` set to 2
- **WHEN** the board is drawn
- **THEN** no ALLOW card shows for it

### Requirement: Card wording says what a reply does

An ALLOW card for a blocked Bash action SHALL offer `N yes (lets AgentDeck run it once) | N no`; any other blocked action SHALL offer `N yes (AgentDeck will ask the head to do it) | N no`. No card SHALL say "AgentDeck does it".

#### Scenario: Bash block wording
- **GIVEN** a live ALLOW card numbered 2 for a blocked Bash command
- **WHEN** the board is drawn
- **THEN** its reply row reads `2 yes (lets AgentDeck run it once)  |  2 no`

#### Scenario: Connector block wording
- **GIVEN** a live ALLOW card numbered 3 for a blocked MCP call
- **WHEN** the board is drawn
- **THEN** its reply row reads `3 yes (AgentDeck will ask the head to do it)  |  3 no`

### Requirement: A yes on a Bash block authorizes one replay

When the user's own prompt answers a live Bash ALLOW card with yes, AgentDeck SHALL record an authorization for that exact command and working directory and clear the card. `agentdeck.py replay <client> <card>` SHALL run it once in that directory, print its output, exit with its exit code and log the replay.

#### Scenario: Replay runs the authorized command once
- **GIVEN** a live ALLOW card 1 from a recorded `blocked` Bash event with command `echo replayed > out.txt; exit 3` and cwd `<tmp>/w`, and the user prompt `1 yes`
- **WHEN** `agentdeck.py replay acme 1` runs
- **THEN** `<tmp>/w/out.txt` contains `replayed`, replay exits with code 3, and a `replay` event is logged

#### Scenario: Second replay is refused
- **GIVEN** card 1's authorization was already replayed
- **WHEN** `agentdeck.py replay acme 1` runs again
- **THEN** it exits non-zero without running anything

#### Scenario: Replay without a yes is refused
- **GIVEN** a live ALLOW card 1 that the user has not answered
- **WHEN** `agentdeck.py replay acme 1` runs
- **THEN** it exits non-zero without running anything

#### Scenario: No clears without authorizing
- **GIVEN** a live ALLOW card 1 for a blocked Bash command
- **WHEN** the user prompt is `1 no` and then `agentdeck.py replay acme 1` runs
- **THEN** the card is cleared and replay exits non-zero without running anything

#### Scenario: Sub-agent may not replay
- **WHEN** a sub-agent runs `python3 agentdeck.py replay acme 1`
- **THEN** the hook denies it

### Requirement: Yes all does not cover ALLOW cards

A prompt of `yes all` SHALL act only on APPROVE cards. ALLOW cards SHALL need a numbered reply.

#### Scenario: Yes all leaves ALLOW cards
- **GIVEN** one live APPROVE card and one live ALLOW card
- **WHEN** the user prompt is `yes all`
- **THEN** the APPROVE card is cleared and the ALLOW card is still live and unauthorized
