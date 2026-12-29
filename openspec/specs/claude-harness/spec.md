# claude-harness Specification

## Purpose

AgentDeck runs on Claude Code only. This capability covers how the head launches, how the `harness` setting is validated, which settings and flags are retired, and how the old Copilot hook file is cleaned up.

## Requirements

### Requirement: The harness setting names Claude Code

The `harness` setting and its `--harness` flag MUST stay in the settings schema, `--help`, `config` and the settings docs, with default `claude`. `claude` MUST be the only accepted value. Any other value MUST stop the command with `invalid harness <value> from <source>: expected claude` when the setting is resolved: at flag parsing for `--harness`, and when a command reads the setting from a file (`config`, `harness`, the head launch).

#### Scenario: The default is claude

- **GIVEN** a client `acme` and no file or flag that sets `harness`
- **WHEN** `agentdeck.py config acme` runs
- **THEN** it exits 0 and the `harness` row shows `claude` with source `built-in`.

#### Scenario: claude is accepted from a flag

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --harness claude config acme` runs
- **THEN** it exits 0 and the `harness` row shows `claude` with source `--harness`.

#### Scenario: Another harness from a flag is refused

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py --harness copilot config acme` runs
- **THEN** it exits 1
- **AND** stderr has the line `invalid harness copilot from --harness: expected claude` and no `Traceback`.

#### Scenario: Another harness from a settings file is refused

- **GIVEN** client `acme`'s profile sets `"harness": "copilot"`
- **WHEN** `agentdeck.py config acme` runs
- **THEN** it exits 1
- **AND** stderr has one line starting `invalid harness copilot from acme profile` and ending `expected claude`.

#### Scenario: The harness command prints the harness

- **GIVEN** a client `acme`
- **WHEN** `agentdeck.py harness acme` runs
- **THEN** it prints `claude` and exits 0.

#### Scenario: The launcher refuses another harness

- **GIVEN** the stub `tmux` used by the launcher tests, with no session running
- **WHEN** `bin/agentdeck acme --harness copilot` runs
- **THEN** it exits non-zero, its output names `expected claude`, and the stub log has no `new-session` call.

### Requirement: The head launches on Claude Code

The head of every client MUST start with the `claude` command. AgentDeck MUST NOT write Copilot agent files or touch a Copilot home, except to remove its own old hook file (see "The old Copilot hook file is removed").

#### Scenario: The launch command is Claude's

- **GIVEN** a client `acme` with a profile and a prompt file
- **WHEN** the head command for `acme` is built
- **THEN** its first word is `claude`
- **AND** it contains `--agents`, `--settings`, `--mcp-config` and `--append-system-prompt`.

#### Scenario: A retired harness command is not run

- **GIVEN** client `acme`'s profile sets `"harness_command": "my-ai {prompt}"`
- **WHEN** the head command for `acme` is built
- **THEN** its first word is `claude` and it does not contain `my-ai`.

#### Scenario: No Copilot files are written

- **GIVEN** `COPILOT_HOME` points at an empty temporary folder and client `acme` has no profile
- **WHEN** `agentdeck.py init acme` runs and the head command for `acme` is built
- **THEN** the `COPILOT_HOME` folder is still empty
- **AND** `acme`'s state folder has no `copilot` folder, and its workspace has no `.github/copilot` folder
- **AND** `acme`'s profile has `.claude/settings.json`, and its `agentdeck.settings.json` has no `harness` key.

### Requirement: The Copilot entry points are gone

`agentdeck.py install-hooks` MUST NOT be a command. `install.sh` MUST NOT install a Copilot hook, and the `agentdeck` launcher MUST NOT record a harness in tmux.

#### Scenario: install-hooks is not a command

- **GIVEN** `COPILOT_HOME` points at an empty temporary folder
- **WHEN** `agentdeck.py install-hooks` runs
- **THEN** it exits 1 and prints the help text
- **AND** stderr has no `Traceback`
- **AND** the `COPILOT_HOME` folder is still empty.

#### Scenario: The installer installs no Copilot hook

- **WHEN** `install.sh` is read
- **THEN** it does not contain `install-hooks`, and it runs no `copilot` command.

#### Scenario: The launcher records no harness

- **GIVEN** the stub `tmux` used by the launcher tests, with no session running
- **WHEN** `bin/agentdeck acme` runs
- **THEN** the stub log has a `new-session` call
- **AND** no logged call names `@agentdeck_harness`.

### Requirement: The old Copilot hook file is removed

`install.sh` (except with `--check`, and before its macOS check) and `uninstall.sh` MUST delete `<copilot home>/hooks/agentdeck.json` (`$COPILOT_HOME`, else `~/.copilot`) when it exists and is AgentDeck's: its text names both `agentdeck.py` and `hook-auto`. They MUST leave any other file alone, including an `agentdeck.json` that is not AgentDeck's and `agentdeck.json.disable`. A missing file is not an error.

#### Scenario: uninstall.sh removes AgentDeck's Copilot hook file

- **GIVEN** a temporary `HOME` with no launcher link, and `COPILOT_HOME/hooks/agentdeck.json` holding a command `python3 /x/agentdeck.py hook-auto --copilot`
- **WHEN** `bash uninstall.sh --prefix <temp bin>` runs
- **THEN** it exits 0, the file is gone, and stdout names the removed path.

#### Scenario: install.sh removes AgentDeck's Copilot hook file

- **GIVEN** the same AgentDeck hook file under a temporary `COPILOT_HOME`, a temporary `HOME`, and a stub `uname` first on `PATH` that prints `Linux` (so the run stops at the macOS check)
- **WHEN** `bash install.sh --no-notifier --prefix <temp bin>` runs
- **THEN** the file is gone, whatever the exit code, and stdout names the removed path.

#### Scenario: install.sh --check removes nothing

- **GIVEN** the same AgentDeck hook file and stub `uname`
- **WHEN** `bash install.sh --check --prefix <temp bin>` runs
- **THEN** the file is unchanged.

#### Scenario: A foreign hook file is kept

- **GIVEN** `COPILOT_HOME/hooks/agentdeck.json` holding `{"hooks": {}}`, and `COPILOT_HOME/hooks/agentdeck.json.disable` holding an AgentDeck hook command
- **WHEN** `bash uninstall.sh --prefix <temp bin>` runs
- **THEN** it exits 0 and both files are unchanged.

#### Scenario: No hook file is not an error

- **GIVEN** an empty temporary `COPILOT_HOME`
- **WHEN** `bash uninstall.sh --prefix <temp bin>` runs
- **THEN** it exits 0 and the `COPILOT_HOME` folder is still empty.

### Requirement: The launcher removes the old Copilot hook file

Homebrew upgrades never run `install.sh`, so the `agentdeck` launcher MUST run the same guarded removal at startup, before it creates the tmux session. It prints `Removed old Copilot hook: <path>` only when it deletes, and is silent otherwise.

#### Scenario: The launcher removes AgentDeck's Copilot hook file

- **GIVEN** a temporary `COPILOT_HOME/hooks/agentdeck.json` holding an AgentDeck hook command, and another file beside it
- **WHEN** `agentdeck <client> fresh` runs with a stub `tmux`
- **THEN** the hook file is gone, stdout names the removed path once, and the other file is unchanged.

#### Scenario: The launcher keeps a foreign or symlinked hook file

- **GIVEN** an `agentdeck.json` that is not AgentDeck's, or a symlink to an AgentDeck hook file
- **WHEN** the launcher runs
- **THEN** the file is unchanged and nothing is printed about it.

### Requirement: Hook payloads are read in Claude Code's shape

The hook MUST read Claude Code's snake_case payload fields (`hook_event_name`, `tool_name`, `tool_input`, `agent_id`, `agent_type`, `session_id`). It MUST NOT translate Copilot envelopes (`toolCalls`, `toolName`, `toolArgs`) or camelCase top-level keys, and MUST NOT map an `agentdeck-<group>` agent name to a group.

#### Scenario: A Copilot envelope is not translated

- **GIVEN** a client `acme` with an empty event log
- **WHEN** `agentdeck.py hook acme` reads `{"hookEventName": "preToolUse", "toolName": "bash", "toolArgs": "{\"command\": \"pytest\"}", "sessionId": "s1"}`
- **THEN** it exits 0 and prints nothing
- **AND** the event log is still empty.

#### Scenario: hook-auto ignores a trailing --copilot

- **GIVEN** a client `acme` whose workspace contains the payload's `cwd`, and an empty event log
- **AND** a Claude head payload: `PreToolUse` for `Agent`, `session_id` `S`, no `agent_id`, `subagent_type` `build` and the prompt `subagent: delta / repo: api / change: c / task 1: a`
- **WHEN** it is sent through `agentdeck.py hook-auto --copilot`
- **THEN** the output is the same as through `agentdeck.py hook-auto` with a fresh log
- **AND** the event log has one `launch` event, and no event has an `agent` or `parent` of the form `copilot-N`.

#### Scenario: An agentdeck-group name is not a role

- **GIVEN** a client `acme`
- **WHEN** the head sends an `Agent` `PreToolUse` with no `agent_id`, no `subagent_type`, `agent_type` `agentdeck-build`, and the prompt `subagent: delta / repo: api / change: c / task 1: a`
- **THEN** the hook returns `permissionDecision` `deny`
- **AND** the reason says to set `subagent_type` to one of the groups, and does not contain `agentdeck-build`.

### Requirement: Sub-agent identity comes only from Claude's agent ids

A sub-agent MUST be identified only by the `agent_id` in the payload, or by an agent id nested in a tool response (such as the `Agent` tool's `agentId`). AgentDeck MUST NOT derive an agent from a session id or synthesize a `copilot-N` id. A `SubagentStart` or `SubagentStop` with no agent id MUST be ignored.

#### Scenario: An identifier-less start is ignored

- **GIVEN** a client `acme` with one `launch` event in its log
- **WHEN** `agentdeck.py hook acme` reads a `SubagentStart` payload with `hook_event_name`, `session_id` and `agent_type` `build` but no agent id anywhere in it
- **THEN** it prints nothing
- **AND** the event log still holds only the `launch` event.

#### Scenario: An identifier-less stop is ignored

- **GIVEN** a client `acme` whose only running sub-agent is `x1` (its `SubagentStart` with `agent_id` `x1` was handled)
- **WHEN** `agentdeck.py hook acme` reads a `SubagentStop` payload with `hook_event_name`, `session_id` and a `last_assistant_message`, but no agent id anywhere in it
- **THEN** it prints nothing
- **AND** no `stop` event is appended, and `x1`'s row is still running.

#### Scenario: A nested agent id in the Agent tool response is still read

- **GIVEN** a client `acme` whose head launched `subagent: delta / repo: api / change: c / task 1: a`
- **WHEN** `agentdeck.py hook acme` reads the head's `PostToolUse` for `Agent`, with no top-level `agent_id` and a `tool_response` holding `{"agentId": "x1"}`
- **THEN** a `bind` event with `agent` `x1` and an empty `parent` is appended.

### Requirement: Plugins resolve from Claude's plugin folder

Sub-agent plugin skills MUST be found under Claude's plugin folder (`~/.claude/plugins`) only. A Copilot plugin folder MUST NOT be searched.

#### Scenario: A skill reference points at Claude's copy

- **GIVEN** `superpowers` is installed both in a temporary `~/.claude/plugins` cache and in a temporary `COPILOT_HOME/installed-plugins`
- **WHEN** `{skill:superpowers:brainstorming}` is rendered for client `acme`
- **THEN** the text names the `SKILL.md` path under the Claude cache
- **AND** it names no path under `COPILOT_HOME`.

#### Scenario: A Copilot-only plugin is not found

- **GIVEN** `superpowers` is installed only in a temporary `COPILOT_HOME/installed-plugins`
- **WHEN** `{skill:superpowers:brainstorming}` is rendered for client `acme`
- **THEN** the text names no path under `COPILOT_HOME`.

### Requirement: The technical style names no harness trailer

The technical style in every role prompt MUST say to keep any co-author trailer the harness adds. It MUST NOT name a Copilot trailer.

#### Scenario: The role prompt has the plain trailer line

- **GIVEN** a client `acme`
- **WHEN** `acme`'s role prompt is built
- **THEN** it contains `Keep any co-author trailer the harness adds.`
- **AND** it does not contain `Co-authored-by: Copilot`.

### Requirement: The version comes from a root VERSION file

The package version MUST live in a root `VERSION` file: one line, `MAJOR.MINOR.PATCH`, then a newline. A Homebrew install (which copies `Dir["*"]`) and a checkout both carry it. `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` MUST carry the same version. The repository MUST NOT ship the Copilot plugin files.

#### Scenario: The Copilot plugin files are gone

- **WHEN** the repository's tracked files are listed
- **THEN** none of `plugin.json` (at the root), `hooks.json` (at the root), `.github/plugin/marketplace.json`, `agents/agentdeck.agent.md` and `docs/harnesses.md` is among them
- **AND** `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` and `hooks/hooks.json` are.

#### Scenario: VERSION matches the Claude plugin manifests

- **WHEN** the root `VERSION` file and the two `.claude-plugin` manifests are read
- **THEN** `VERSION` is one semantic version line
- **AND** it equals the `version` in `.claude-plugin/plugin.json` and in `.claude-plugin/marketplace.json`.

#### Scenario: The version prints from VERSION

- **WHEN** `agentdeck.py --version` runs
- **THEN** it prints `AgentDeck <version>`, where `<version>` is the content of `VERSION` without its newline.

#### Scenario: The release tooling uses the three version files

- **WHEN** the version-file lists of `scripts/package.py` and `scripts/release_version.py` and the `git add` line of `scripts/release_branch.sh` are read
- **THEN** each names `VERSION`, `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json`, and none names a root `plugin.json` or `.github/plugin/marketplace.json`
- **AND** `python3 scripts/package.py --check` exits 0.

#### Scenario: A release bump rewrites VERSION

- **GIVEN** a temporary copy of the three version files at `0.1.0`, with `release_version.py`'s version-file list pointed at it
- **WHEN** its metadata update applies version `0.1.1`
- **THEN** `VERSION` reads `0.1.1` plus a newline, and both `.claude-plugin` manifests carry `0.1.1`.

#### Scenario: Version files that disagree are caught

- **GIVEN** `VERSION` says `9.9.9` while the `.claude-plugin` manifests say `0.8.2` (in a temporary copy)
- **WHEN** the package version check runs
- **THEN** it fails with a `version mismatch` error naming `VERSION`.

#### Scenario: The release archive carries VERSION

- **WHEN** `scripts/package.py` builds the release archives
- **THEN** both the tarball and the zip contain `agentdeck-<version>/VERSION`.
