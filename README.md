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

## Start AgentDeck

Create a client workspace, then launch the client:

```sh
mkdir -p ~/da_lab/clients/<client>/projects
agentdeck                  # list clients
agentdeck <client>         # open or reattach the client
agentdeck <client> fresh   # start a new Claude conversation
agentdeck <client> stop    # stop the client session
```

On first launch, AgentDeck creates a default client profile. Add connectors
to the generated profile only when needed. Client state lives under
`clients/*/state/` and is intentionally not committed.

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
| `clients/` | Client profiles and local configuration |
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
mkdir -p ~/da_lab/clients/<client>/projects
agentdeck
```

## Project status

AgentDeck is currently macOS-only. Read `DESIGN.md` before changing the
orchestration model, and `NEXT.md` for the next planned improvements.
