# AgentDeck: a Chief of Staff workspace, design

Date: 2026-12-16. Status: approved 2026-12-16.

Names: the tool and the coordinating session are the **agentdeck**; the
helper agents it starts are the **crew**.

## Intent

One terminal window where Anthony works with a "Chief of Staff" Claude
session for one client at a time. The agentdeck talks with him, plans work
across that client's repos, and hands each piece to a crew member agent
(a Claude Code subagent). He watches the crew members and approves each step
without leaving the terminal.

The existing global rules in `~/.claude/CLAUDE.md` have worked well and
stay exactly as they are: spec first with OpenSpec, one task then stop,
ask before every push, AWS read-only only, no `openspec/` in commits.
This workspace adds parallel crew members and a live view on top of those
rules. It does not loosen them.

## Goals

- `agentdeck ooma` opens a tmux window with a fixed three-pane layout and
  starts the Ooma agentdeck.
- Left half: the agentdeck's Claude session. The only pane he types in.
- Top right: live list of crew members, two lines each: repo, task and
  status (running, done, failed) with elapsed time, then what it is doing
  now (from the hooks: the command it is running or the file it is
  editing). When it finishes, the second line becomes its one-line
  result.
- Bottom right: "Waiting on you" at the top (highlighted), then every
  OpenSpec change in progress across the client's repos, read from each
  change's `tasks.md` checkboxes, with the next open task.
- One profile per client: which MCP servers (tool connectors) are on,
  client rules, and which repo folders belong to the client. Switching
  client means running `agentdeck <other-client>`, in its own tmux session.
- Looks good: colored pane borders, pane titles, a status bar showing
  the client and how many items are waiting.

## Non-goals

- Running several clients inside one agentdeck.
- Packaging as a plugin (later).
- Letting crew members run a whole change unattended (rejected: option 2).
- Cloud or remote agents. Everything runs on this Mac.
- Changing the global `~/.claude/CLAUDE.md` or global settings.

## Anti-goals (would make this a failure even if it works)

- A crew member changes something outside the machine (Jira, Slack, git
  push, AWS) without Anthony saying yes first.
- The panes show something that is not true (a crew member listed as running
  after it stopped, a task shown done that is not ticked).
- A crew member for one client can touch another client's repos or tools.
- Recall is missing from any client profile.

## Constraints

- macOS, zsh, Homebrew, Python 3.9 (system), jq available. No extra
  Python packages.
- tmux is not installed yet; install with `brew install tmux`.
- Claude Code 2.1.350. Project settings (`.claude/settings.json`,
  `.mcp.json`, `CLAUDE.md`) are read from the folder a session starts in.
- Claude Code ignores a folder's allow rules until its trust dialog has
  been accepted once interactively. Setup includes one manual trust step
  per client folder.
- The Recall plugin must be enabled in every client profile.
- Ooma repos: `~/repos/fluentstream/` and `~/repos/mech/`.
  `~/repos/toner-industries/` is not Ooma.

## Approaches considered

How the top-right pane learns what crew members are doing:

- A. Claude Code hooks write status files (picked). Hooks are scripts
  Claude Code runs itself at set moments (a tool is about to run, a
  crew member starts, a crew member stops). Driven by the harness, so it cannot
  drift because the model forgot to report.
- B. The agentdeck writes status itself. Simplest, but depends on the model
  remembering every time, so the pane would drift.
- C. Claude Code "agent teams" split panes. Breaks the fixed layout, is
  experimental, shows raw output not status, crew members cannot start
  crew members.

Picked A.

## How it works

### Folder layout (`~/da_lab/tooling/agentdeck/`)

- `DESIGN.md`: this file.
- `bin/agentdeck`: launcher. `agentdeck <client>` attaches to that client's tmux
  session or creates it. `agentdeck` with no argument lists the clients
  (folders under `clients/`) with none marked as default.
- `tmux/agentdeck.tmux.conf`: look and feel. Used only by agentdeck sessions
  (dedicated tmux server socket, `tmux -L agentdeck`), so it never changes
  any other tmux use.
- `hooks/`: hook script(s) that append events to the client's state.
- `panes/`: the two right-hand renderers (Python, stdlib only, ANSI
  colors, redraw about every 2 seconds, cope with narrow panes).
- `clients/ooma/`: the Ooma profile and the folder the agentdeck starts in.
  - `CLAUDE.md`: the agentdeck role and Ooma rules (below).
  - `.claude/settings.json`: enabled plugins, permission rules, hooks.
  - `.mcp.json`: any extra MCP servers for Ooma (may be empty).
  - `repos.txt` (or a field in settings): the repo roots for Ooma.
  - `state/`: event log and waiting items. Never committed.

The folder is a local git repo for history. No remote, nothing pushed.

### Roles

- The agentdeck: runs in the left pane, started in `clients/<client>/`. It
  talks with Anthony, runs the OpenSpec clarify and propose steps with
  him (these need the conversation), keeps track of which change and
  task each repo is on, starts crew members, reads their reports, and checks
  them against the spec's acceptance scenarios. It does not write
  product code itself.
- A crew member: one crew member per unit of work, started by the agentdeck in the
  background. A unit is one `tasks.md` task, or one research or
  review job, or one read-only lookup (Jira, Datadog, Confluence).
  Build crew members work in a separate git worktree per change, never in the
  main checkout, at `~/repos/.worktrees/<repo>/<branch>`. A build crew member
  does its one task with test-driven development, verifies, ticks the
  box in `tasks.md`, and stops with a short report.

### Specs, branches and commits (builder's calls, marked for review)

- Call: the OpenSpec change folder lives only in the repo's main
  checkout (`<repo>/openspec/changes/<change>/`), uncommitted where the
  repo does not commit `openspec/`. The agentdeck writes the proposal,
  design, specs and `tasks.md` there itself during clarify and propose.
  Worktrees never get a copy. Build crew members read and tick `tasks.md` in
  the main checkout by absolute path. The spec pane reads main checkouts
  only, so a change is never counted twice.
- Call: the Jira key is captured during clarify. When the proposal is
  approved, the agentdeck creates the branch (`type/ticket-short-name`) and
  its worktree. Each build crew member commits its own task's code in the
  worktree as one Conventional Commit, staging code files only, never
  `openspec/`. Pushing stays with the agentdeck, after Anthony says yes.
- Call: the agentdeck may edit files under `openspec/` in the client's repo
  checkouts and its own client folder, and nothing else in the repos.

### The stop rule across repos (option 1, picked)

Each repo's change stops after every task, as the global rules say.
Several repos may have a crew member running at the same time. A finished
task becomes a "Waiting on you" item. Anthony approves in the agentdeck pane
("go on with sms-delivery"), and only then does the agentdeck start the
crew member for the next task in that change.

### Actions outside the machine

Crew members may read anything their client's tools allow. They may not
change anything outside the machine: no `git push`, no Jira or
Confluence writes, no Slack or email sends, no AWS changes. A
PreToolUse hook enforces this for crew members: it blocks the call, tells the
crew member to put the proposed action in its report instead, and logs a
"Waiting on you" item. The agentdeck then asks Anthony and, after a yes,
does it itself, so the normal permission prompt appears in the left
pane. Which MCP tools count as writes is decided by tool name (create,
update, edit, save, send, post, transition, comment, reply, delete,
merge, and similar), with an explicit list in the profile that can
override.

### Status data (hooks)

Hook events append one JSON line each to `clients/<client>/state/`.
Events needed: crew member started (with its task label), crew member used a tool
(for the "now:" line), crew member stopped (done or failed), a write was
blocked. The agentdeck labels each crew member when it starts one: the Agent
call's description and the first line of its prompt carry
`<repo> / <change> / task <n>: <task name>`, which the hook reads.

Also check whether the stop event carries the crew member's final
report; if not, the "done:" line shows the task name until the agentdeck
has read the report.

First build step is a short check of what this Claude Code version's
hooks actually provide (which events fire for background subagents,
and whether a crew member's start and stop can be tied to its label). If a
needed event is missing, stop and bring it back to Anthony before
choosing a fallback.

### "Waiting on you" items

- A crew member finished a task: waiting for "go on" (cleared when the next
  crew member for that change starts, or the change is archived).
- A proposal is ready for approval (cleared when its first build crew member
  starts).
- A blocked outside action from a crew member (cleared when the agentdeck runs
  that action, or Anthony clears it).
- A crew member failed.
- `agentdeck clear <n>` (or similar) clears an item by hand.

### Spec progress pane

Reads every `openspec/changes/*/tasks.md` (skipping `archive/`) under
the client's repo roots, and in their worktrees, and shows per change:
repo, change name, done/total as a bar, next unchecked task. Nothing is
cached; the files are the source of truth.

### Client profile: Ooma

Everything client-specific lives in `clients/<client>/`, so the tool can
later be packaged as a plugin where you pick a client and it knows
where to look.

- Plugins: every plugin is off except `recall` and `superpowers`, which
  are on in every profile. Recall is pinned to the FluentStream org for
  Ooma, and the agentdeck checks the org at startup and says so if it is
  wrong. Mech Memory is off.
- Connectors (MCP servers) for Ooma: Atlassian (Jira and Confluence,
  current endpoint), Datadog, the Ooma MCP and Slack. They are declared
  in the profile's `.mcp.json`. Anything that does not fit there is
  left for later.
- claude.ai connectors are attached to the account. Check during build
  whether they can be hidden per folder. If not, the profile denies
  every claude.ai connector not listed above by permission rule, which
  Claude Code enforces.
- The OpenSpec skills in `~/.claude/skills` stay available (they are
  not plugins).
- Client `CLAUDE.md` holds the agentdeck role and how this client's crew
  works: the repo roots, the Jira project keys and ticket format, that
  OpenSpec changes stay uncommitted (a FluentStream rule, not built
  into the tool), and that the global rules apply in full. The agentdeck
  briefs each crew member from it, and crew members may read it
  themselves. Running `agentdeck ooma` counts as Anthony naming the
  client.

### What crew members may do without asking

- Read anything, anywhere, including read-only tools and read-only AWS
  (`fsprod-read`).
- Inside their own worktree: edit files, run tests, linters and builds,
  `git add` and `git commit`, start local Docker containers.
- Everything else is blocked and becomes a "Waiting on you" item:
  anything that goes outside the machine (push, Jira, Confluence,
  Slack, any AWS change), installing packages or tools, database
  migrations (even local), and writing outside their worktree.

### Hooked up (status bar)

The tmux status bar along the bottom shows, left to right: the client,
each connector with whether it is connected, the plugins that are on,
the number of items waiting, and the time. Connector checks refresh
about once a minute; the rest every few seconds.

### Look

- No emojis anywhere. Plain symbols and color only (for example a dot
  for running, a check for done, an x for failed, a block bar for spec
  progress).
- Two panes on the right, as sketched below. Pane borders carry titles
  ("AgentDeck: ooma", "Crew", "Waiting on you / Specs"); the active pane
  border is colored.
- Mouse on, so panes can be scrolled and clicked.
- Finished crew members stay listed, dimmed, until their item is
  cleared.

```
+--------------------------+------------------------------+
|                          | CREW                         |
|                          | * fluentcloud-api . task 2   |
|                          |   now: running npm test      |
|   AgentDeck: ooma          | v sms-delivery . task 3      |
|   (you talk here)        |   done: retry queue + 4 tests|
|                          +------------------------------+
|                          | WAITING ON YOU               |
|                          | ! sms-delivery task 3 ok?    |
|                          | SPECS                        |
|                          | sms-delivery  ###.. 3/5      |
|                          |   next: 4. dead-letter alarm |
+--------------------------+------------------------------+
 ooma | atlassian ok  datadog ok  ooma ok  slack down | recall superpowers | 2 waiting | 14:32
```

## Left to the builder

- Exact file formats for state, the renderer's colors and spacing,
  refresh rate, how many finished crew members to keep.
- Whether one hook script handles all events or several.
- Exact write-tool name patterns, as long as the anti-goals hold.
- Where `agentdeck` is put on PATH (for example a link in `~/bin`).

## Later (not now)

- Package as a plugin: pick a client and org, and it knows where to
  look.
- More clients: add a folder under `clients/`.

## Update 2026-12-16: dispatcher mode

After the first live run, Anthony wants the agentdeck to be only his
interface to the crew, not a worker he watches.

- The agentdeck hands every request to a background crew member at once,
  replies in one line, and never does or waits on the work itself.
- It speaks only for issues: blocked, failed, questions, or a finished
  task that needs his go-ahead. It relays his answers to the crew.
- When a change or job wraps up it gives a high-level summary, one line
  per task, built from `kp.py summary <client>`.
- The OpenSpec clarify and propose steps move to a spec crew member,
  which returns its questions (`RESULT: questions - ...`) as items.
  Approval before build is unchanged.
- The Crew pane shows each running crew member's last three actions.
- A new "Waiting on you" item flashes a tmux banner.

## Update 2026-12-16: client workspaces

`~/repos` is out. Each client's work lives in `~/da_lab/clients/<client>/`:
`projects/<project>/repos/<repo>` (clones), `projects/<project>/worktrees/
<repo>/<branch>` (crew working copies) and `projects/<project>/docs/`.
AgentDeck finds a client's workspace by name (override with `workspace` in
`agentdeck.json`), reads specs from every project's repos, and lets crew
write only in that workspace's worktrees and OpenSpec change folders.
Ooma's folder was moved to `~/da_lab/clients/ooma` on 2026-12-16;
`~/da_lab/fluentstream` is now a link to it so old paths keep working.
`~/repos` was retired (moved to the Trash).

## Update 2026-12-16: agentdeck starts in the client workspace

`agentdeck <client>` starts Claude in `~/da_lab/clients/<client>`, so the
agentdeck's chat history is kept with the client. The profile is passed in
at launch (`--settings`, `--mcp-config`, and the role through
`--append-system-prompt`, built by `kp.py prompt <client>` with
AGENTDECK.md inlined), not placed in the workspace, so ordinary Claude
sessions in the client's repos never pick up the agentdeck role. Hooks
passed with `--settings` were checked to run.

## Update 2026-12-17: crew names, cards, easy exit

- Each crew member gets a name (sal, vito, vinnie, rocco...) for its
  life, given by the agentdeck in the prompt header (`crew: <name> / ...`)
  or picked by the hook if missing or taken. Anthony refers to crew and
  their items by name (`rocco go`); the agentdeck's own items are `k1`,
  `k2`. Clearing is by name or id.
- "Waiting on you" shows cards grouped by what is needed: Answer
  (questions, with the crew member's own words), Approve (finished build
  task, with the next task it would start), Allow (blocked outside
  action), Fix (failure). Each card shows its age, grey to yellow to red,
  and the reply to type.
- Exit: click the red "exit" in the status bar or press F12 (both ask
  first), or `agentdeck <client> stop`. `agentdeck <client> restart` reopens
  it fresh.

## Update 2026-12-17: dispatch animation

When a crew member starts, the hook opens a tmux pop-up (`kp.py
dispatch`) for about three seconds: a terminal animation of a wiseguy
at a typewriter and another hauling a crate, with the crew member's
name, a line ("It's handled, boss.") and the job. It closes by itself
or on any key, and never blocks the hook.

Scenes rotate one per dispatch: office (typewriter and crate), ride (the
car rolls across), count (counting the take) and espresso (a sit-down).

## Update 2026-12-17: animation moves to a corner pane

The pop-up got in the way (it took the keyboard). The animation now
lives in a fourth pane, bottom right, "The crew at work" (`kp.py stage`):
it loops the running crew's scenes, rotating between crew members every
few seconds, and shows an idle social-club frame when nobody is out.

## Update 2026-12-17: crew can bring in helpers

Crew members may start helpers (Claude Code allows three levels below
the main session) for parallel pieces of their own task or research.
Helpers are named after their crew member (`sal II`, `sal III`, numbered in order across all levels), shown
indented under it in the Crew pane, counted in the corner pane, and
make no cards: they report to their crew member. A helper's blocked
outside action becomes a card under its crew member's name. The guard
applies to helpers exactly as to crew.

## Update 2026-12-17: Italian theme

Black background in every pane. Pane borders green, the pane you are in
red, each pane title led by a small green, white and red flag. Status
bar black with a tricolore AGENTDECK badge; messages red.

## Update 2026-12-17: the cast

Each named crew member has their own look, color, nickname and lines:
sal the Cigar, vito the Gentleman (rose, cane), vinnie Gold Chain, rocco the
Muscle, tony Shades, frankie Toothpick, paulie Silver Wings, nicky
Newsboy, joey the Kid. Others get a plain fedora in a rotating color.
They appear, in their color, in every scene of the corner pane, and
their name is colored to match in the Crew pane. Helpers (sal II, sal III) look
like their boss.

Helpers of helpers (third level) show nested under their helper (sal IV),
and their blocked actions file under the top crew member.

Helper limits follow Claude Code's defaults (3 levels deep, at least 20 at once); profiles set neither.

## Update 2026-12-17: restart safety

Closing the agentdeck window cuts off any crew still out. The exit button
and F12 now ask with their names ("vito and sal are still out and will
be cut off. Exit anyway?"), and so do `agentdeck <c> stop` and `restart`.
When a window starts fresh, anyone still marked out is marked "lost"
(red "!" in the Crew pane) and gets a Fix card: `vito retry`.

## Update 2026-12-17: the head of the family, and talking only to him

The agentdeck is now a character, Don Alessandro "Ristretto" Salvatori
(AGENTDECK.md).
Anthony talks only to him, in plain words; Alessandro matches what he says to
the right job using the board, and asks one short question when it is
ambiguous. Cards carry stable numbers (#1, #2) that never shift when
others clear; replies read `3 go`, and `clear` takes the number. Crew
names stay in the panes as flavor. Banners are prefixed "Alessandro:".

## Update 2026-12-17: fixes from the first real run

- Crew hand their final report back through the SubagentHandback tool,
  so their last message can be empty. The hook now records that report
  and reads the RESULT line from it; before, questions and failures
  showed as "done" and made no card.
- Claude Code's own background helpers (third-person progress summaries)
  fire SubagentStop with no start. A stop with no start and no RESULT
  line is now ignored instead of becoming a phantom crew member.
- Helper failures no longer flash a banner; they report to their crew
  member.

## Update 2026-12-17: stuck detector

A running crew member with no activity (its own or its helpers') for
`quiet_minutes` (agentdeck.json, default 10) gets one Fix card per quiet
stretch, "gone quiet: no activity for 12m", with a banner; replies are
retry, stop or wait. The board pane checks every second. The card clears
itself when the crew member moves again or stops. The Crew pane shows
"(quiet 6m)" in yellow from 5 minutes and red at the limit. Nothing is
stopped automatically.

## Update 2026-12-17: desktop notifications

Every banner (only cards make one: finished build tasks, failures,
questions, blocked actions, quiet crew, Alessandro's own items) is also
posted as a macOS notification via `osascript`, titled "AgentDeck:
<client>", so it reaches the boss in another app. Turn off with
"desktop_notifications": false in agentdeck.json. Routine progress posts
nothing.
Notifications go through terminal-notifier (Homebrew) when installed,
with Ristretto's picture (assets/ristretto.png, drawn with AppKit via
JXA) attached; otherwise plain osascript. macOS no longer lets a tool
change the notification's app icon, so the picture shows as an
attachment.
If terminal-notifier is refused (macOS permission not granted yet), the
same notification is sent through osascript, so no card is missed.

`bin/make-notifier` builds ~/Applications/AgentDeck.app, a copy of
terminal-notifier named "AgentDeck" with Ristretto as its icon (the left side
of a notification). AgentDeck prefers it, then terminal-notifier, then osascript.
The Homebrew terminal-notifier is not kept installed: bin/make-notifier
fetches the latest one when rebuilding and removes it again.

## Update 2026-12-17: agentdeck update

`agentdeck update` (bin/update) upgrades tmux (only while no AgentDeck window
is open, since a newer tmux client can break a running server's
controls), rebuilds AgentDeck.app when terminal-notifier has a new release,
runs the tests and stops if any fail, then reloads the theme and the
right-hand panes of open windows (the chat pane is left alone). The
launcher runs it in the background with --auto once a week (stamp in
.last-update, output in update.log); a problem in an automatic run
becomes a desktop notification. Claude Code is left out: it updates
itself.

## Update 2026-12-17: pull request and build status

Each spec in the board gets a `code:` line: its branch, then "not
pushed", "pushed, no pull request", or "PR #n open/draft/merged/closed"
with its checks (passed green, running yellow, failing red). The branch
is the one tasks.md (then design.md) mentions that shares most words
with the change name; file paths are skipped. Status comes from
read-only calls only (`git rev-parse`, `gh pr list`, `gh pr checks`),
run in the background at most once a minute and cached in
state/prs.json, so the board never waits on the network. AgentDeck never
creates or changes pull requests.

The branch and "PR #n" are terminal hyperlinks (the address stays hidden);
tmux passes them through via terminal-features hyperlinks, which applies
when a client attaches.
Terminal.app ignores terminal hyperlinks, so the board pane turns on mouse
reporting and opens the link under a left click itself (`open <url>`).
Selecting text in that pane needs Option-drag.

## Update 2026-12-17: resumed crew, the head's name pick, tab title

- When the head relays an answer with SendMessage, the same agent starts
  again with no launch. It used to show as a new, unlabeled crew member
  with a different name, and its answered question card stayed up. Now a
  repeat start keeps the crew member's name and job and clears its
  earlier stop cards; each stop gets its own card key.
- The head picks free names with `kp.py names`; that pick is honored
  unless the name is out on a job right now (old cards no longer block it).
- The terminal tab is titled "KingPin: <client>" (tmux set-titles).

## Update 2026-12-17: crew personalities

AGENTDECK.md has a crew table: each named crew member's nickname and
personality (sal the Cigar, vito the Gentleman, vinnie Gold Chain, rocco
the Muscle, tony Shades, frankie Toothpick, paulie Silver Wings, nicky
Newsboy, joey the Kid). The head puts it on the second line of each
brief; crew report in character with facts plain; the head passes
reports on in his own voice with a few words of their flavor. vito's
nickname changed from "the Don" to "the Gentleman" so it does not clash
with the head.

## Update 2026-12-17: questions survive the next start

The next crew member starting in a change used to clear every stop card
of that change; with crew working side by side it swept away an
unanswered question (gino's, 13 seconds after he asked). Now it clears
only finished (done) cards; questions and failures stay until cleared.
A crew member whose question or failure card is gone shows as settled
in the Crew pane ("- answered:" / "- handled:") instead of "?" forever.

## Update 2026-12-17: snitches

The head talks full agentdeck now (AGENTDECK.md "Full agentdeck"). Bugs,
errors and failing tests are "snitches"; a fixed one is "sleeping with
the fishes"; a flaky test is a snitch who keeps changing his story; a
clean run is "nobody's talking". The crew use the same words. Facts stay
exact, and the fishes are for bugs only, never people.

## Update 2026-12-17: continue the last chat

`agentdeck <c>` and `restart` start the head with `claude --continue` when
the client's workspace already has a chat (Claude Code keeps it under
~/.claude/projects/<workspace path with non-alphanumerics as '-'>), so he
keeps the conversation, reports included, while loading the current
role and profile. `agentdeck <c> fresh` starts a brand-new chat. Crew who
were out are still cut off by a restart; the warning covers that.

## Update 2026-12-17: scrolling

The Crew and board panes redraw every second, so terminal scrollback
cannot help. Both panes now turn on mouse reporting and scroll with the
wheel (3 lines a notch). When the content is longer than the pane, a
grey line at the bottom says how many lines are below, and one at the
top says how many are above. Scroll position is kept between redraws.
Clicking a PR link on the board still opens it.

## Update 2026-12-17: specs split

The board's Specs section is two: SPECS IN PROGRESS (changes with
unticked tasks, with next task and code line) first, then SPECS DONE
(every task ticked; one line each plus its code line), so finished work
no longer sits between the changes still moving.

## Update 2026-12-17: teams, crew roles and the beef book

- Crew roles are Claude Code custom agent types, loaded at start with
  `claude --agents "$(kp.py agents-json <client>)"`. Each is
  crew/<role>.md (frontmatter: description, disallowedTools) plus the
  shared crew/RULES.md and the team table. Roles: spec (Bookkeepers:
  vito, nicky), builder (Muscle: rocco, frankie, sal, gino, benny, dom,
  luca), reviewer (Eyes: tony, paulie; no edit tools), scout (Runners:
  vinnie, joey; no edit tools). Extras (carmine, sonny, mikey, fredo,
  santino) are borrowed by any team. `kp.py names <client> <role>`
  lists free names, team first. Briefs no longer repeat the crew rules
  (they were about 3,400 characters each, rules pasted 26 of 27 times).
  The Crew pane shows the role before the repo. Superpowers skills stay
  the method; the role files only name which one to use. Note: a
  reviewer or scout still has Bash, so "read-only" there is a rule, not
  a lock.
- The beef book: crew record beefs about another's work with
  `kp.py beef <client> <from> <against> "<text>"`, answer with
  `beef-reply`, Ristretto settles with `settle`. Stored in
  state/beefs.jsonl. The fun corner (pane 4, now 19 lines) shows a
  stare-down for 45 seconds after a new beef, and the open beefs under
  the animation. Flavor only: movie-level heat, never changes the work.

## Update 2026-12-17: speed

- Helper cap: a crew member (or helper) gets at most 3 helpers for the
  whole job; the hook refuses a fourth (no card, the crew member just
  does the rest). Today 3 jobs brought in 15 helpers.
- brief.md: the spec crew writes builders' working notes in the change
  folder (test commands and baseline, house style, key files, gotchas);
  builders read it first and may add a Gotchas line. OpenSpec's design
  covers what and why, not these.
- `kp.py setup <client> <project> <repo> <branch> [<base>]`: Ristretto
  makes the branch and worktree himself instead of sending crew.
- Scouts run on sonnet (`model:` in crew/scout.md); everyone else on
  Claude's default.
- Go mode (AGENTDECK.md): after approval, a change's build tasks run back
  to back. Ristretto stops and asks on failure, questions, blocks, red
  tests, anything outside the machine or hard to undo (push, deploy,
  merge, migrations, deleting data, real external systems, a task that
  asks for a go-ahead), and at the end. "one at a time" turns it off for
  a change; "stop" or "pause" any time.

## Update 2026-12-17: the ledger

Per-client state/ledger.jsonl (gitignored, it holds client decisions):
notes of kind decision, open or fact, numbered L1.., closed by number.
`kp.py note <c> <kind> "<line>"`, `kp.py close <c> L4`, `kp.py ledger
<c>`. A SessionStart hook (new in profile_hooks, added to the Ooma
profile) returns the open notes as additionalContext on startup, resume
and compact, so the head keeps decisions across restarts, `fresh` chats
and condensing. Checked that --settings SessionStart context reaches
the chat.

## Update 2026-12-17: ledger is open threads; decisions go to Recall

Decisions and facts go to Recall (shared team memory, searched at the
start of work). The ledger keeps only open threads (paused, waiting,
promised): `kp.py note <c> "<line>"`, `kp.py close <c> L4`. The board
shows an OPEN THREADS section between Waiting on you and the specs:
"[ ]" per open thread with its age, "[✓]" for one closed in the last day.
The SessionStart hook still hands the open threads to the head.

## Update 2026-12-17: crew must go out as a role; the beef round

After the restart the head (continuing his long chat) still sent 7 of 8
crew as general-purpose, so they never got the role rules or the beef
book. The hook now refuses a head launch whose first line is a crew
header unless subagent_type is a role, and names the role to use.
Helpers and non-crew agents are unaffected. crew/RULES.md replaces "keep
it occasional" with a beef round before every RESULT line: read the
book, answer what is aimed at you, file one new beef about someone
else's work (style counts), pass only if you saw none.

Update: the beef round now files a new beef only when something really bugged the crew member (about one job in four), not every job; answering beefs aimed at you is still every job.

## Update 2026-12-17: first review after the roles restart

Checked Ristretto's chat and the records from 15:56 on.
- Working: every crew launch used a role (reviewer, builder, scout);
  briefs 2.3 to 2.6k characters (down from about 3.4k); helper cap held
  (the 4 and 5 helper jobs were before it); the scout ran on
  claude-sonnet-5-5, everyone else on the default; the SessionStart
  handoff reached him.
- Not yet: no beefs, no ledger notes, no Recall saves, no change briefs
  (no new spec since), and only 1 of 10 messages in the voice.
- Fixed: the handoff now opens with a voice reminder and, when the
  ledger is empty, tells him to fill it and save decisions to Recall
  now (a continued chat follows its own plain history over AGENTDECK.md).
- Ristretto edited the guard himself at the boss's request to allow
  read-only `gh api`. It had two holes (a chained `gh pr merge` after a
  `gh api` read passed; `-ftitle=x` without a space passed). Replaced by
  gh_write(), which checks every gh call in the command line on its
  own. He also made the reviewer role invoke the code review skill
  first; kept.

Update: five role crew ran the beef round after the restart, found the book empty and all passed. The round now names the jobs that always count (fixing or reviewing another crew member's work, a spec or brief that misled, working around their style), allows a beef at a whole team, and says someone has to go first.

Update: the first beef (sal vs nicky, 16:34) was settled by Ristretto 5 minutes later and vanished. Settled beefs now stay in the book for a day, greyed and marked settled; the header counts both.

Update: the beef book is a running tally: every beef stays (open first, then settled, newest first), a line counts who filed and who was aimed at, and the book scrolls with the mouse wheel in the fun corner while the animation stays put.

Update: the beef book has its own pane (pane 5, "The beef book"), split from the fun corner with 60% of its width; it redraws every second and scrolls with the wheel like the board. The corner (pane 4) is the animation and the fresh-beef stare-down only.

## Update 2026-12-17: the beef book teaches

- Crew write a beef as the real issue first (file, task, line or
  commit, what it should have been), then one funny line in character.
- `kp.py settle <c> <n> <recall|brief|rule|nothing> "<lesson>"` records
  what the beef taught; the book shows "taught <where>: <lesson>" under
  a settled beef. Recall and brief lessons Ristretto applies himself;
  rule lessons go to the boss as a card and are applied only on go.
- Sit-downs: when a week has passed since the last (`kp.py sitdown`
  marks it) and 3 or more beefs were settled since, the start-of-chat
  note tells Ristretto one is due: read the whole book, find repeats,
  propose fixes.
- The hook answers "ask" (the boss confirms) when the head edits any
  file in the AgentDeck folder, by edit tool or by a shell command that
  names the folder for anything but running kp.py.

## Update 2026-12-17: the boss confirms the head's outward actions

Ristretto runs in auto mode, where Claude Code's classifier can approve
a push or a connector write without the boss. The hook now answers
"ask" for the head (never the crew, who stay blocked) on: anything the
crew guard would block (git push in any form, GitHub writes, connector
writes, AWS changes, HTTP writes, installs, migrations, infrastructure),
deleting branches or worktrees, hard resets, git clean -f, and edits to
repo code or worktrees outside openspec changes. Checked: a hook "ask"
prompts in auto mode (docs) and beats a matching allow rule (tested
with claude -p: the write was refused, not allowed).
Also fixed: the push block only matched "git push"; "git -C <repo>
push" and other forms slipped past for crew too.
