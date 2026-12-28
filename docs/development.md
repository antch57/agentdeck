# Development

Commands and layout for working on AgentDeck itself.

## Developer commands

Run these from the checkout:

```sh
python3 -m unittest discover -s tests      # run the test suite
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
| `openspec/` | AgentDeck's own living specs (`specs/`) and OpenSpec changes |
| `scripts/` | Release and packaging scripts |
| `.github/workflows/` | CI, release PR, tag and release workflows |
| `personalities/`, `styles/` | Built-in personalities and technical styles |
| `docs/` | These guides |
| `tests/` | Python test suite |
| `DESIGN.md` | Architecture and behavior |
| `NEXT.md` | Current handoff and priorities |
