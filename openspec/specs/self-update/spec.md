# self-update Specification

## Purpose

Defines what `agentdeck update` may change and when. It updates AgentDeck's own source checkout and never any other repository.

## Requirements

### Requirement: The source update touches only AgentDeck's own checkout

The update's source step MUST run git commands that write (fetch, merge) only when git's toplevel for AgentDeck's install folder is that same folder. In every other case it MUST NOT fetch, merge or change any repository. It MUST print one `source:` line that names `brew upgrade antch57/tap/agentdeck`, and it MUST end without stopping the update.

#### Scenario: Keg-like folder inside an outer git repo is skipped and untouched

- **GIVEN** an outer git repo whose `origin` has a commit the outer repo lacks, and an AgentDeck install folder nested two or more levels inside it at an ignored path (like `Cellar/agentdeck/<version>/libexec` inside `/opt/homebrew`)
- **WHEN** the source step runs for that install folder
- **THEN** the outer repo's `HEAD`, its `refs/remotes/origin/*` and its `FETCH_HEAD` are the same as before the run, byte for byte or absent as before
- **AND** the output has exactly one line starting with `source:`, and that line contains `brew upgrade antch57/tap/agentdeck`
- **AND** the output does not contain `update stopped`, and the step's exit status is 0

#### Scenario: Install folder with no git metadata is skipped

- **GIVEN** an AgentDeck install folder that is not inside any git repo
- **WHEN** the source step runs for that install folder
- **THEN** the output has exactly one line starting with `source:`, and that line contains `brew upgrade antch57/tap/agentdeck`
- **AND** the output does not contain `update stopped`, and the step's exit status is 0

#### Scenario: A clean source checkout behind its origin still fast-forwards

- **GIVEN** an AgentDeck install folder that is itself the toplevel of a clean git checkout on branch `main`, whose `origin/main` is one commit ahead
- **WHEN** the source step runs for that install folder
- **THEN** the checkout's `HEAD` equals the commit `origin/main` had before the run
- **AND** the output contains `source: updated to` followed by that commit's short hash, and the step's exit status is 0

#### Scenario: A source checkout with local changes is still left alone

- **GIVEN** an AgentDeck install folder that is the toplevel of a git checkout with an uncommitted change to a tracked file, whose `origin/main` is one commit ahead
- **WHEN** the source step runs for that install folder
- **THEN** the checkout's `HEAD` and the changed file are the same as before the run
- **AND** the output contains `source: local changes detected; skipped automatic source update`
