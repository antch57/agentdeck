# AgentDeck

AgentDeck is a macOS workspace for coordinating Claude Code work. It gives
one client a fixed tmux layout for the head, crew, board, waiting items, and
beef book.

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

Paths may use `~`. Environment variables take precedence:

```sh
AGENTDECK_HOME=/another/profile/root
AGENTDECK_WORKSPACES=/another/workspace/root
```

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
  "connectors": ["plugin:recall:recall", "slack"],
  "allowed_mcp_prefixes": [
    "mcp__plugin_recall_recall__",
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

## Developer commands

Run these from the checkout:

```sh
python3 -m unittest tests.test_kp   # run the test suite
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
| `kp.py` | Core state, hooks, panes, and command handlers |
| `bin/agentdeck` | Main launcher and tmux layout |
| `bin/update` | Dependency, notifier, and pane updater |
| `clients/` | Default client profiles and local configuration |
| `crew/` | Crew roles and operating rules |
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
