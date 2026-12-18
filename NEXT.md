# AgentDeck: what's next

Ideas to pick up, ranked by how much time they save. Read DESIGN.md
first for how everything works today.

## Where things stand (2026-12-17)

- One head per client (Don Alessandro "Ristretto" Salvatori) hands work
  to crew; you only talk to him.
- Crew go out as four roles, one team each: spec (the Bookkeepers),
  builder (the Muscle), reviewer (the Eyes), scout (the Runners, on
  Sonnet). Rules live in `crew/`, loaded with `claude --agents`.
- Go mode: an approved change's tasks run back to back; Ristretto stops
  for failures, questions, outward or hard-to-undo steps, and the end.
- Memory: decisions and facts go to Recall; open threads go to the
  ledger (board section OPEN THREADS), handed to Ristretto at every
  start, resume and condensing, with a voice reminder.
- Beef book (own pane): crew file beefs about each other's work, the
  real issue first, then a joke. Settling records a lesson (recall,
  brief, rule, nothing); weekly sit-downs look for repeats. Rule changes
  wait for the boss.
- Safety: crew are blocked from anything outward. Ristretto's outward
  or destructive actions, repo code edits and AgentDeck file edits make
  Claude Code ask the boss, even in auto mode.
- 142 tests, all passing: `python3 -m unittest tests.test_kp`.

## Next, in order

### 1. Pull request watcher
The board already polls each change's pull request every minute
(read-only `gh`). Also count new review comments and failed checks
(Bugbot, Sonar, people). When one shows up, Ristretto sends a builder to
fix it in go mode and asks the boss only for judgment calls. Pushes
still need a yes. Today frankie was sent by hand for Bugbot and Sonar on
the refactor pull request.

### 2. Stats
`kp.py stats <client>`: per team and per day, jobs, median time, helpers
used, failures and questions, beefs, and how often the boss was
prompted. Read it before and after a change to see if it helped (go
mode, briefs, the helper cap).

### 3. Fresh start every morning, with a morning brief
Now that the ledger and Recall carry memory, start Ristretto with
`fresh` once a day (long chats get condensed and drift: voice, old
habits). He opens with a short brief: open threads, cards waiting,
pull request states, what finished since yesterday.

### 4. Merge duplicate cards
Cards for the same change and the same next step fold into one, so the
boss answers once. Seen: #56 and #59 both pointed at the crud change's
task 4.1.

### 5. Parallel tasks inside a change (bigger, later)
When `tasks.md` marks tasks as independent, send two builders at once
in separate worktrees and merge after. Do this once the stats show
where the time goes.

## Parked

- Plugin packaging, so other people can install AgentDeck.

## Watch after the next restart

- Ristretto uses the voice and fills the ledger and Recall (the
  start-of-chat note now tells him to).
- Beefs arrive in the issue-then-joke form, and settled beefs carry a
  lesson.
- Approval prompts appear for pushes, connector writes and AgentDeck file
  edits, and Ristretto says what each is for.
- Unverified: the beef stare-down and sit-down reminders in a real run.

## On a new laptop

AgentDeck runs on macOS and expects Python 3, Git, tmux, GitHub CLI (`gh`)
and Claude Code. Homebrew is used for missing command-line tools and the
optional `terminal-notifier`. Install Claude Code separately using its current
official instructions.

Client profiles do not have to live in the checkout. Put `home` and
`workspaces` in `~/.agentdeck/config.json` (or a checkout-local
`.agentdeck/config.json`). `AGENTDECK_HOME` and `AGENTDECK_WORKSPACES` override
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
python3 -m unittest tests.test_kp
```

Client state (`clients/*/state/`: board events, ledger, beef book) is not in
git; it starts empty.
