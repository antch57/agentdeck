# AgentDeck

AgentDeck is a macOS workspace for coordinating Claude Code sub-agent groups. You talk to one
head agent; it hands work to focused sub-agent groups (design, build, review,
research, QA, security and more), combines their reports, and gives you a
concise readout. A tmux dashboard shows who is working on what.

## Quick start

**1. Install.** You need macOS and [Claude Code](https://claude.com/claude-code).

```sh
brew install antch57/tap/agentdeck
```

(No Homebrew? Clone the repository and run `./install.sh`; see
[Install and update](docs/install.md).)

**2. Launch a client.** A client is one body of work with its own profile,
workspace and history. Create its workspace folder, then open it:

```sh
mkdir -p ~/da_lab/clients/acme/projects
agentdeck acme
```

The first launch creates the client profile. Workspaces live under
`~/da_lab/clients` unless you [change it](docs/settings.md).

**3. Your first five minutes.** The window has five panes:

| Pane | Shows |
| --- | --- |
| Head agent (left) | Your chat. This is the only pane you type in. |
| Sub-agents | Who is running or just finished |
| Board | What needs you, open threads, active and finished changes |
| Lessons & Feedback | What the groups learned from each other's work |
| Usage | Tokens per group |

Ask for something in plain words, for example:

> Add a `--json` flag to the export command in the acme-api repo.

The head agent sends the design group to plan it with OpenSpec, then asks you
to approve the proposal. After you approve, the build group works through the
tasks, a review runs, and nothing is pushed until you say yes. When the head
agent needs a decision, a card appears on the Board under **Needs Your
Attention**; answer in the head agent pane.

## Main commands

```sh
agentdeck                    # list clients
agentdeck <client>           # open or reattach a client's dashboard
agentdeck <client> stop      # stop it
agentdeck <client> restart   # close and reopen, resuming the last chat
agentdeck <client> fresh     # start a new chat
agentdeck update             # update a source clone (Homebrew: see docs/install.md)
agentdeck --help             # every command and settings flag
python3 agentdeck.py config <client>   # from a clone: every setting's value and source
```

Settings are flags or keys in an `agentdeck.settings.json` file, never
environment variables: `agentdeck acme --model build=opus` for one run, or a
file for good. The `agentdeck` launcher does not route `config`: on a Homebrew
install run `python3 /opt/homebrew/opt/agentdeck/libexec/agentdeck.py config <client>`.
A guard in AgentDeck's hook can keep agents out of GitHub accounts you list ([guard](docs/guard.md)). If `agentdeck` is not found, add `~/bin` to your `PATH`.

## Learn more

- [Install and update](docs/install.md): Homebrew, full package, uninstall, `agentdeck update` for source clones
- [Launching clients](docs/launch.md): stop, restart, fresh, picking a harness
- [Settings](docs/settings.md): settings files, the settings table, flags, models, personality, technical style, retired environment variables
- [The dashboard](docs/board.md): board, open threads, usage
- [How work flows](docs/workflow.md): groups, OpenSpec, go mode, Lessons & Feedback
- [The guard](docs/guard.md): blocking work or other accounts, and what the guard cannot do
- [How releases ship](docs/release.md): release PR, tag, Homebrew tap
- [Development](docs/development.md): tests and repository layout
- [Troubleshooting](docs/troubleshooting.md)

**Upgrading from a Copilot version.** Copilot support ended: AgentDeck runs
on Claude Code only. `--harness` accepts only `claude`, so remove the
`"harness": "copilot"` setting (it has ended) from your settings files.
`--harness-command`, `--claude` and `--copilot` are retired: they warn and do
nothing. Homebrew upgrades do not run `install.sh`, so the launcher removes
AgentDeck's old `~/.copilot/hooks/agentdeck.json` (only that file, only when it
is AgentDeck's) the next time you run `agentdeck`.

`DESIGN.md` explains the architecture and `NEXT.md` lists what is planned.
AgentDeck is currently macOS-only.
