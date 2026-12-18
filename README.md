# AgentDeck

AgentDeck is a macOS workspace for coordinating Claude Code work. You talk
to one head agent; it delegates work to focused sub-agent groups, combines
their reports, and gives you a concise readout. The tmux layout shows the
head agent, active groups, board, waiting items, and feedback log.

## Quick start

### 1. Install Claude Code

Install Claude Code using its [official instructions](https://docs.anthropic.com/en/docs/claude-code/quickstart).

### 2. Clone and install AgentDeck

```sh
git clone https://github.com/antch57/agentdeck.git ~/da_lab/tooling/agentdeck
cd ~/da_lab/tooling/agentdeck
./install.sh
```

The installer:

- checks for Python 3, Git, tmux, GitHub CLI (`gh`), and Claude Code;
- installs missing Homebrew-managed tools;
- links the `agentdeck` command into `~/bin`; and
- never changes client state, workspaces, credentials, or Claude state.

It is safe to run again. Check an existing installation without changing
anything:

```sh
./install.sh --check
```

To remove the launcher link without removing the checkout or dependencies:

```sh
bash uninstall.sh
```

To also remove the optional desktop notifier:

```sh
bash uninstall.sh --remove-notifier
```

If your shell cannot find `agentdeck`, add `~/bin` to your `PATH`:

```sh
export PATH="$HOME/bin:$PATH"
```

Add that line to `~/.zprofile` or `~/.bash_profile` to keep it permanently.

## Choose where data lives

You do not need to keep client profiles inside the AgentDeck checkout.
Put the settings in `~/.agentdeck/config.json`:

```sh
mkdir -p ~/.agentdeck
cat > ~/.agentdeck/config.json <<'JSON'
{
  "home": "~/.agentdeck/profiles",
  "workspaces": "~/agentdeck-workspaces"
}
JSON
```

`home` contains each client's profile, connector settings, and local state.
`workspaces` contains the client workspaces. A checkout-local
`.agentdeck/config.json` is also supported. Environment variables
`AGENTDECK_HOME` and `AGENTDECK_WORKSPACES` override the JSON settings, which
override the backward-compatible defaults: profiles in `clients/` in the
checkout and workspaces in `~/da_lab/clients/`.

### Global config options

| Key | Purpose | Default |
| --- | --- | --- |
| `home` | Directory containing client profiles and state | `<checkout>/clients` |
| `workspaces` | Directory containing client workspaces | `~/da_lab/clients` |
| `personality` | Built-in name or path to a Markdown personality file | `default` |

Paths may use `~`. Environment variables take precedence:

```sh
AGENTDECK_HOME=/another/profile/root
AGENTDECK_WORKSPACES=/another/workspace/root
```

## Choose a personality

The default personality is normal, chill, and lightly playful. It keeps facts,
approvals, blockers, and verification precise while making day-to-day work
feel less stiff.

Use a built-in preset:

```sh
agentdeck personality list
agentdeck personality use default
agentdeck personality use focused
agentdeck personality use playful
```

Create your own Markdown personality:

```sh
agentdeck personality create my-style
$EDITOR ~/.agentdeck/personalities/my-style.md
agentdeck personality use my-style
```

Install a community or shared preset from a local Markdown file:

```sh
agentdeck personality install ~/Downloads/team-style.md
agentdeck personality use team-style
```

Personality files shape the tone of every interaction, including safety
boundaries, approval requests, group handoffs, blockers, and evidence reports.
They can change how those rules are explained, but not whether the rules
apply or whether facts must be verified.

## Start AgentDeck

Create a client workspace, then launch the client:

```sh
mkdir -p "$HOME/agentdeck-workspaces/<client>/projects"
agentdeck                  # list clients
agentdeck <client>         # open or reattach the client
agentdeck <client> fresh   # start a new Claude conversation
agentdeck <client> stop    # stop the client session
```

On first launch, AgentDeck creates a default client profile. Add connectors
to the generated profile only when needed. With the settings above, profiles
live under `~/.agentdeck/profiles/<client>/` and workspaces under
`~/agentdeck-workspaces/<client>/`.

### Per-client config

Each client has an `agentdeck.json` inside the configured `home` directory:

```json
{
  "workspace": "~/workspaces/special-client",
  "quiet_minutes": 10,
  "desktop_notifications": true,
  "connectors": ["slack"],
  "allowed_mcp_prefixes": [
    "mcp__slack__"
  ]
}
```

| Key | Purpose | Default |
| --- | --- | --- |
| `workspace` | Override this client's workspace path | `<workspaces>/<client>` |
| `quiet_minutes` | Minutes before inactive crew creates a waiting card | `10` |
| `desktop_notifications` | Enable desktop notifications for waiting cards | `true` |
| `connectors` | Connector names shown in the client status | `[]` |
| `allowed_mcp_prefixes` | MCP tool prefixes allowed without an extra approval | `[]` |

The generated client directory also contains `.mcp.json` for MCP server
definitions and `.claude/settings.json` for Claude Code permissions and hooks.
Keep credentials in environment variables or the MCP configuration mechanism;
do not commit secrets.

## How the agent structure works

```text
You
└── AgentDeck (head agent)
    ├── Research group  → facts, lookups, and read-only investigation
    ├── Design group    → plans, requirements, OpenSpec, and acceptance criteria
    ├── Build group     → implementation, tests, and commits in worktrees
    ├── Review group    → correctness, safety, and maintainability checks
    ├── QA group        → behavior checks, regressions, and edge cases
    ├── Security group  → threat modeling and vulnerability review
    ├── Documentation   → user and developer guidance
    ├── Release group   → packaging, rollout, and rollback planning
    ├── Integrations    → APIs, connectors, schemas, and boundaries
    └── Triage group    → issue reproduction, classification, and prioritization
```

You only need to talk to AgentDeck. It chooses the group, gives each
sub-agent one bounded assignment, tracks the work, and combines the results.
Groups can use their own helpers when useful, but the head agent remains the
single point of coordination and reports blockers or approvals back to you.

## Developer commands

Run these from the checkout:

```sh
python3 -m unittest tests.test_agentdeck   # run the test suite
./install.sh --check                # verify local prerequisites
bash uninstall.sh                   # remove the launcher link
bin/make-notifier                   # build the optional desktop notifier
```

The launcher and updater can also be run directly:

```sh
bin/agentdeck <client>
bin/update
```

## How it is organized

| Path | Purpose |
| --- | --- |
| `agentdeck.py` | Core state, hooks, panes, and command handlers |
| `bin/agentdeck` | Main launcher and tmux layout |
| `bin/update` | Dependency, notifier, and pane updater |
| `clients/` | Default client profiles and local configuration |
| `sub_agents/` | Group directories, each with `AGENT.md` and `GUIDE.md` |
| `tests/` | Python test suite |
| `DESIGN.md` | Architecture and behavior |
| `NEXT.md` | Current handoff and priorities |

## Troubleshooting

**`agentdeck: command not found`**

Add `~/bin` to `PATH`, then start a new shell:

```sh
export PATH="$HOME/bin:$PATH"
```

**The installer reports that Claude Code is missing**

Install Claude Code using the official instructions, then rerun:

```sh
./install.sh --check
```

**A client does not appear**

Create its workspace directory and launch AgentDeck again:

```sh
mkdir -p "${AGENTDECK_WORKSPACES:-$HOME/da_lab/clients}/<client>/projects"
agentdeck
```

## Project status

AgentDeck is currently macOS-only. Read `DESIGN.md` before changing the
orchestration model, and `NEXT.md` for the next planned improvements.
