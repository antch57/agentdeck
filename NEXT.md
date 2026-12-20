# AgentDeck: what's next

Ideas to pick up, ranked by how much time they save. Read DESIGN.md
first for how everything works today.

## Where things stand (2026-12-17)

- One coordinator per client ("AgentDeck") hands work to sub-agent groups;
  you only talk to it.
- The active local harness is Copilot CLI. The global selection lives in
  `~/.agentdeck/agentdeck.settings.json`; the current checkout is `antch57/agentdeck`
  on `main`.
- The full package is installed through `./install.sh`. The launcher is
  `~/bin/agentdeck`, Copilot hooks are registered at
  `~/.copilot/hooks/agentdeck.json`. The only file AgentDeck writes into a
  workspace is `agentdeck.settings.json`; Copilot's agents live in the
  client's `state/copilot/.github/agents/`.
- Run `agentdeck update` to fetch a fast-forward update from `origin`, refresh
  dependencies and open panes, and run the test suite. It skips source updates
  when the checkout has local changes. The launcher also performs a quiet
  weekly update check.
- Sub-agents go out as ten groups, one type of work each: design (Design),
  build (Build), review (Review), research (Research), QA, security,
  documentation, release, integrations, and triage. Each role's default model is in
  the built-in defaults; any settings file overrides any role (plus `orchestrator` and
  `subagents`) in its own `agentdeck.settings.json`.
  Group rules live in `sub_agents/`; the Claude adapter loads them with
  `claude --agents`, while other harnesses receive the shared head prompt
  through their configured command template.
- Go mode: an approved change's tasks run back to back; AgentDeck stops
  for failures, questions, outward or hard-to-undo steps, and the end.
- Memory: open threads go to the ledger (board section OPEN THREADS), handed
  to AgentDeck at every
  start, resume and condensing, with a voice reminder.
- Feedback book (own pane): sub-agents file feedback about each other's work, the
  real issue first, then relevant context. Settling records a lesson (note,
  brief, rule, nothing); weekly review sessions look for repeats. Rule changes
  wait for the user.
- Safety: sub-agents are blocked from anything outward. AgentDeck's outward
  or destructive actions, repo code edits and AgentDeck file edits make
  Claude Code ask the user, even in auto mode.
- 150 tests, all passing: `python3 -m unittest tests.test_agentdeck`.

## Next, in order

### 1. Pull request watcher
The board already polls each change's pull request every minute
(read-only `gh`). Also count new review comments and failed checks
(Bugbot, Sonar, people). When one shows up, AgentDeck sends a build to
fix it in go mode and asks the user only for judgment calls. Pushes
still need a yes. Today foxtrot was sent by hand for Bugbot and Sonar on
the refactor pull request.

### 2. Stats
`agentdeck.py stats <client>`: per team and per day, jobs, median time, helpers
used, failures and questions, feedback_items, and how often the user was
prompted. Read it before and after a change to see if it helped (go
mode, briefs, the helper cap).

### 3. Fresh start every morning, with a morning brief
Now that the ledger carries open threads, start AgentDeck with
`fresh` once a day (long chats get condensed and drift: voice, old
habits). It opens with a short brief: open threads, cards waiting,
pull request states, what finished since yesterday.

### 4. Merge duplicate cards
Cards for the same change and the same next step fold into one, so the
user answers once. Seen: #56 and #59 both pointed at the crud change's
task 4.1.

### 5. Parallel tasks inside a change (bigger, later)
When `tasks.md` marks tasks as independent, send two build sub-agents at once
in separate worktrees and merge after. Do this once the stats show
where the time goes.

## Daily workflow

```sh
cd ~/da_lab/personal_projects/github/agentdeck
agentdeck update
agentdeck agentdeck
```

Use `agentdeck agentdeck restart` after changing harness configuration or
workspace instructions. If an old tmux session has the wrong pane layout,
stop it first, then start the client again:

```sh
agentdeck agentdeck stop
agentdeck agentdeck
```

If `agentdeck` is not found, add `~/bin` to `PATH`:

```sh
export PATH="$HOME/bin:$PATH"
```

## Current next steps

## Watch after the next restart

- AgentDeck uses the voice and fills the ledger (the
  start-of-chat note now tells him to).
- Feedback items arrive with the issue first and relevant context, and settled feedback carries a
  lesson.
- Approval prompts appear for pushes, connector writes and AgentDeck file
  edits, and AgentDeck says what each is for.
- Unverified: the feedback highlight and review session reminders in a real run.

## On a new laptop

AgentDeck runs on macOS and expects Python 3, Git, tmux, and GitHub CLI (`gh`).
Homebrew is used for missing command-line tools and the optional
`terminal-notifier`. Install the AI harness selected in AgentDeck config;
Copilot is the current local adapter.

Client profiles do not have to live in the checkout. Put `home` and
`workspaces` in `~/.agentdeck/agentdeck.settings.json`. `AGENTDECK_HOME` and `AGENTDECK_WORKSPACES` override
those values for a shell or process. The old `clients/` and
`~/da_lab/clients/` locations remain the defaults.

The shorter developer setup is in `README.md`; the full bootstrap is:

```sh
git clone <repository-url> ~/da_lab/tooling/agentdeck
cd ~/da_lab/tooling/agentdeck
./install.sh
```

The installer is safe to rerun. It validates prerequisites, installs missing
Homebrew formulas, and links `agentdeck` into `~/bin` without touching client
profiles, Claude state, workspaces or client state. If `~/bin` is not on
`PATH`, add it with `export PATH="$HOME/bin:$PATH"` (and put that in your
shell profile).

Remove the launcher later with `bash uninstall.sh`; add
`--remove-notifier` to remove the optional `AgentDeck.app` too. Shared
Homebrew dependencies and client data are intentionally kept.

For a check without changes, use `./install.sh --check`. To build the
optional desktop notifier after installation, run `bin/make-notifier`.

Create or use a client:

```sh
mkdir -p ~/da_lab/clients/<client>/projects
agentdeck                 # list clients
agentdeck <client>        # open or reattach the tmux layout
agentdeck <client> stop   # stop it when finished
```

Run the test suite from the checkout:

```sh
python3 -m unittest tests.test_agentdeck
```

Client state (`clients/*/state/`: board events, ledger, Lessons & Feedback) is not in
git; it starts empty.
