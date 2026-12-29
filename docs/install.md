# Install and update

Ways to install AgentDeck, keep it current, and remove it.

## Choose an installation mode

AgentDeck has three supported installation modes:

| Mode | Install with | Includes |
| --- | --- | --- |
| Homebrew | `brew install antch57/tap/agentdeck` | The same `agentdeck` launcher and dashboard, installed from the latest release |
| Full package | Clone the repository and run `./install.sh` | `agentdeck` launcher, tmux dashboard, board, waiting cards, Lessons & Feedback, notifications, hooks, and harness integration |
| Claude plugin | Install through Claude's plugin system (see [Claude plugin](#claude-plugin)) | Head agent, groups, skills, personality, and hooks without the tmux dashboard |

### Homebrew installation

```sh
brew install antch57/tap/agentdeck
brew upgrade antch57/tap/agentdeck   # later, to move to a new release
```

The formula installs the released source archive and links `agentdeck` onto
your `PATH`; it depends on `gh`, `git`, `python` and `tmux`. Claude Code is a
separate install, and `terminal-notifier` stays optional. Upgrade with
`brew upgrade antch57/tap/agentdeck`, then relaunch (or `restart`) your
windows. Do not use `agentdeck update` on a Homebrew install: it is for source
clones.

### Full package installation

Install Claude Code first.

```sh
git clone https://github.com/antch57/agentdeck.git ~/da_lab/tooling/agentdeck
cd ~/da_lab/tooling/agentdeck
./install.sh
```

The installer:

- checks for Python 3, Git, tmux, and GitHub CLI (`gh`);
- installs missing Homebrew-managed tools;
- links the `agentdeck` command into `~/bin`; and
- never changes client state, workspaces, credentials, or harness state; and
- removes the hook file an older AgentDeck wrote for Copilot, which has ended:
  `~/.copilot/hooks/agentdeck.json`, or under `$COPILOT_HOME`, only when
  it is AgentDeck's. `--check` leaves it alone, and so does any other
  `.copilot` file. Old `<state>/copilot/` folders are not touched; delete them
  by hand.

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

Show the installed version or the main commands without selecting a client:

```sh
agentdeck --version
agentdeck --help
agentdeck                  # list clients
agentdeck <client>         # open a client's dashboard
agentdeck <client> stop    # stop its dashboard
agentdeck update           # update AgentDeck
```

If your shell cannot find `agentdeck`, add `~/bin` to your `PATH`:

```sh
export PATH="$HOME/bin:$PATH"
```

Add that line to `~/.zprofile` or `~/.bash_profile` to keep it permanently.

## Update

This is for a source clone (`./install.sh`). On a Homebrew install, use
`brew upgrade antch57/tap/agentdeck` instead.

`agentdeck update` is safe to run regularly. It fast-forwards a clean checkout
from its `origin` branch, skips source updates when local changes are present,
upgrades tmux when no
AgentDeck window is open, rebuilds the notifier if `terminal-notifier` has a
newer release, runs the test suite, and reloads the panes of open windows. The
launcher also starts the updater's quiet weekly check automatically. From a
checkout it can also be run directly as `bin/update`.

## Claude plugin

The repository carries Claude plugin metadata under `.claude-plugin/`
(`plugin.json` and `marketplace.json`), plus the shared skills and the
Claude-compatible hooks in `hooks/hooks.json`. Install it through Claude's
plugin and marketplace flow, using this repository as the plugin source.

The standalone `install.sh` remains the recommended full-package
installation, because it provides the `agentdeck` launcher and the visual
dashboard.
