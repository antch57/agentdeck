# AgentDeck: an agent orchestration workspace, design

Date: 2026-12-16. Status: approved 2026-12-16.

Names: the tool and the coordinating session are **AgentDeck**; the helper
agents it starts are the **subagent**.

## Intent

One terminal window where the user works with a coordinating Claude session
for one client at a time. AgentDeck communicates with the user, plans work
across that client's repos, and hands each piece to a subagent member agent
(a Claude Code subagent). He watches the subagent members and approves each step
without leaving the terminal.

The existing global rules in `~/.claude/CLAUDE.md` have worked well and
stay exactly as they are: design first with OpenSpec, one task then stop,
ask before every push, AWS read-only only, no `openspec/` in commits.
This workspace adds parallel subagent members and a live view on top of those
rules. It does not loosen them.

## Goals

- `agentdeck <client>` opens a tmux window with a fixed pane layout and
  starts that client's agentdeck.
- Left half: the agentdeck's Claude session. The only pane he types in.
- Top right: live list of subagent members, two lines each: repo, task and
  status (running, done, failed) with elapsed time, then what it is doing
  now (from the hooks: the command it is running or the file it is
  editing). When it finishes, the second line becomes its one-line
  result.
- Bottom right: a Board pane with decisions needing attention, open threads,
  active changes, and completed changes, read from waiting state, the ledger,
  and each change's `tasks.md` checkboxes.
- One profile per client: which MCP servers (tool connectors) are on,
  client rules, and which repo folders belong to the client. Switching
  client means running `agentdeck <other-client>`, in its own tmux session.
- Looks good: colored pane borders, pane titles, a status bar showing
  the client and how many items are waiting.

## Non-goals

- Running several clients inside one agentdeck.
- Packaging as a plugin (later).
- Letting subagent members run a whole change unattended (rejected: option 2).
- Cloud or remote agents. Everything runs on this Mac.
- Changing the global `~/.claude/CLAUDE.md` or global settings.

## Anti-goals (would make this a failure even if it works)

- A subagent member changes something outside the machine (Jira, Slack, git
  push, AWS) without Anthony saying yes first.
- The panes show something that is not true (a subagent member listed as running
  after it stopped, a task shown done that is not ticked).
- A subagent member for one client can touch another client's repos or tools.
- Client-specific services are not enabled unless they are explicitly
  configured in that client's profile.

## Constraints

- macOS, zsh, Homebrew, Python 3.9 (system), jq available. No extra
  Python packages.
- tmux is not installed yet; install with `brew install tmux`.
- Claude Code 2.1.350. Project settings (`.claude/settings.json`,
  `.mcp.json`, `CLAUDE.md`) are read from the folder a session starts in.
- Claude Code ignores a folder's allow rules until its trust dialog has
  been accepted once interactively. Setup includes one manual trust step
  per client folder.
- Client profiles must contain only explicitly enabled plugins.
- Client repositories are configured per profile and are not hard-coded
  into AgentDeck.

## Approaches considered

How the top-right pane learns what subagent members are doing:

- A. Claude Code hooks write status files (picked). Hooks are scripts
  Claude Code runs itself at set moments (a tool is about to run, a
  subagent member starts, a subagent member stops). Driven by the harness, so it cannot
  drift because the model forgot to report.
- B. The agentdeck writes status itself. Simplest, but depends on the model
  remembering every time, so the pane would drift.
- C. Claude Code "agent teams" split panes. Breaks the fixed layout, is
  experimental, shows raw output not status, subagent members cannot start
  subagent members.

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
- `clients/<client>/`: the default profile and configuration for a client.
  - `CLAUDE.md`: the agentdeck role and client-specific rules.
  - `.claude/settings.json`: enabled plugins, permission rules, hooks.
  - `.mcp.json`: any extra MCP servers for the client (may be empty).
  - `repos.txt` (or a field in settings): the repo roots for the client.
  - `state/`: event log and waiting items. Never committed.

The folder is a local git repo for history. No remote, nothing pushed.

### Roles

- The agentdeck: runs in the left pane, started in `clients/<client>/`. It
  talks with Anthony, runs the OpenSpec clarify and propose steps with
  him (these need the conversation), keeps track of which change and
  task each repo is on, starts subagent members, reads their reports, and checks
  them against the design's acceptance scenarios. It does not write
  product code itself.
- A subagent member: one subagent member per unit of work, started by the agentdeck in the
  background. A unit is one `tasks.md` task, or one research or
  review job, or one read-only lookup (Jira, Datadog, Confluence).
  Build subagent members work in a separate git worktree per change, never in the
  main checkout, at `~/repos/.worktrees/<repo>/<branch>`. A build subagent member
  does its one task with test-driven development, verifies, ticks the
  box in `tasks.md`, and stops with a short report.

### Specs, branches and commits (build's calls, marked for review)

- Call: the OpenSpec change folder lives only in the repo's main
  checkout (`<repo>/openspec/changes/<change>/`), uncommitted where the
  repo does not commit `openspec/`. The agentdeck writes the proposal,
  design, specs and `tasks.md` there itself during clarify and propose.
  Worktrees never get a copy. Build subagent members read and tick `tasks.md` in
  the main checkout by absolute path. The design pane reads main checkouts
  only, so a change is never counted twice.
- Call: the Jira key is captured during clarify. When the proposal is
  approved, the agentdeck creates the branch (`type/ticket-short-name`) and
  its worktree. Each build subagent member commits its own task's code in the
  worktree as one Conventional Commit, staging code files only, never
  `openspec/`. Pushing stays with the agentdeck, after Anthony says yes.
- Call: the agentdeck may edit files under `openspec/` in the client's repo
  checkouts and its own client folder, and nothing else in the repos.

### The stop rule across repos (option 1, picked)

Each repo's change stops after every task, as the global rules say.
Several repos may have a subagent member running at the same time. A finished
task becomes a "Waiting on you" item. Anthony approves in the agentdeck pane
("go on with sms-delivery"), and only then does the agentdeck start the
subagent member for the next task in that change.

### Actions outside the machine

Sub-agent members may read anything their client's tools allow. They may not
change anything outside the machine: no `git push`, no Jira or
Confluence writes, no Slack or email sends, no AWS changes. A
PreToolUse hook enforces this for subagent members: it blocks the call, tells the
subagent member to put the proposed action in its report instead, and logs a
"Waiting on you" item. The agentdeck then asks Anthony and, after a yes,
does it itself, so the normal permission prompt appears in the left
pane. Which MCP tools count as writes is decided by tool name (create,
update, edit, save, send, post, transition, comment, reply, delete,
merge, and similar), with an explicit list in the profile that can
override.

### Status data (hooks)

Hook events append one JSON line each to `clients/<client>/state/`.
Events needed: subagent member started (with its task label), subagent member used a tool
(for the "now:" line), subagent member stopped (done or failed), a write was
blocked. The agentdeck labels each subagent member when it starts one: the Agent
call's description and the first line of its prompt carry
`<repo> / <change> / task <n>: <task name>`, which the hook reads.

Also check whether the stop event carries the subagent member's final
report; if not, the "done:" line shows the task name until the agentdeck
has read the report.

First build step is a short check of what this Claude Code version's
hooks actually provide (which events fire for background subagents,
and whether a subagent member's start and stop can be tied to its label). If a
needed event is missing, stop and bring it back to Anthony before
choosing a fallback.

### "Waiting on you" items

- A subagent member finished a task: waiting for "go on" (cleared when the next
  subagent member for that change starts, or the change is archived).
- A proposal is ready for approval (cleared when its first build subagent member
  starts).
- A blocked outside action from a subagent member (cleared when the agentdeck runs
  that action, or Anthony clears it).
- A subagent member failed.
- `agentdeck clear <n>` (or similar) clears an item by hand. A bare yes/no
  response in the head chat clears the oldest approval card; `yes all` and
  `no all` clear every approval card.

### Spec progress pane

Reads every `openspec/changes/*/tasks.md` (skipping `archive/`) under
the client's repo roots, and in their worktrees, and shows per change:
repo, change name, done/total as a bar, next unchecked task. Nothing is
cached; the files are the source of truth.

### Client profiles

Everything client-specific lives in a profile directory, `clients/<client>/`
by default or the location selected in `.agentdeck/config.json`.

- Plugins: every plugin is off except `superpowers`, which is on in every
  profile. Mech Memory is off.
- Connectors (MCP servers) are selected by each client in its `.mcp.json`.
  Anything not explicitly configured is left off.
- claude.ai connectors are attached to the account. Check during build
  whether they can be hidden per folder. If not, the profile denies
  every claude.ai connector not listed above by permission rule, which
  Claude Code enforces.
- The OpenSpec skills in `~/.claude/skills` stay available (they are
  not plugins).
- Client `CLAUDE.md` holds the agentdeck role and how this client's subagent
  works: the repo roots, project conventions, and the global rules. The agentdeck
  briefs each subagent member from it, and subagent members may read it
  themselves. Running `agentdeck <client>` counts as naming the client.

### What subagent members may do without asking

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
  for running, a check for done, an x for failed, a block bar for design
  progress).
- Two panes on the right, as sketched below. Pane borders carry titles
  ("AgentDeck: acme", "Sub-agent", "Board"); the active pane
  border is colored.
- Mouse on, so panes can be scrolled and clicked.
- Finished subagent members stay listed, dimmed, until their item is
  cleared.

```
+--------------------------+------------------------------+
|                          | SUBAGENT                         |
|                          | * example-api . task 2       |
|                          |   now: running npm test      |
|   AgentDeck: acme         | v sms-delivery . task 3      |
|   (you talk here)        |   done: retry queue + 4 tests|
|                          +------------------------------+
|                          | WAITING ON YOU               |
|                          | ! sms-delivery task 3 ok?    |
|                          | SPECS                        |
|                          | sms-delivery  ###.. 3/5      |
|                          |   next: 4. dead-letter alarm |
+--------------------------+------------------------------+
 acme | atlassian ok  datadog ok  crm ok  slack down | superpowers | 2 waiting | 14:32
```

## Left to the build

- Exact file formats for state, the renderer's colors and spacing,
  refresh rate, how many finished subagent members to keep.
- Whether one hook script handles all events or several.
- Exact write-tool name patterns, as long as the anti-goals hold.
- Where `agentdeck` is put on PATH (for example a link in `~/bin`).

## Later (not now)

- Package as a plugin: pick a client and org, and it knows where to
  look.
- More clients: add a folder under `clients/`.

## Update 2026-12-16: dispatcher mode

After the first live run, Anthony wants the agentdeck to be only his
interface to the subagent, not a worker he watches.

- The agentdeck hands every request to a background subagent member at once,
  replies in one line, and never does or waits on the work itself.
- It speaks only for issues: blocked, failed, questions, or a finished
  task that needs his go-ahead. It relays his answers to the subagent.
- When a change or job wraps up it gives a high-level summary, one line
  per task, built from `agentdeck.py summary <client>`.
- The OpenSpec clarify and propose steps move to a design subagent member,
  which returns its questions (`RESULT: questions - ...`) as items.
  Approval before build is unchanged.
- The Sub-agent pane shows each running subagent member's last three actions.
- A new "Waiting on you" item flashes a tmux banner.

## Update 2026-12-16: client workspaces

`~/repos` is out. Each client's work lives in `~/da_lab/clients/<client>/`:
`projects/<project>/repos/<repo>` (clones), `projects/<project>/worktrees/
<repo>/<branch>` (subagent working copies) and `projects/<project>/docs/`.
AgentDeck finds a client's workspace by name (override with `workspace` in
`agentdeck.json`), reads specs from every project's repos, and lets subagent
write only in that workspace's worktrees and OpenSpec change folders.
Client workspaces are configurable through the `workspaces` setting (now
`--workspaces` or the global settings file, see "Update 2026-12-27"); no
repository or organization paths are built in.

## Update 2026-12-16: agentdeck starts in the client workspace

`agentdeck <client>` starts Claude in `~/da_lab/clients/<client>`, so the
agentdeck's chat history is kept with the client. The profile is passed in
at launch (`--settings`, `--mcp-config`, and the role through
`--append-system-prompt`, built by `agentdeck.py prompt <client>` with
AGENTDECK.md inlined), not placed in the workspace, so ordinary Claude
sessions in the client's repos never pick up the agentdeck role. Hooks
passed with `--settings` were checked to run.

## Update 2026-12-17: subagent names, cards, easy exit

- Each subagent member gets a name (alpha, bravo, charlie, delta...) for its
  life, given by the agentdeck in the prompt header (`subagent: <name> / ...`)
  or picked by the hook if missing or taken. Anthony refers to subagent and
  their items by name (`delta go`); the agentdeck's own items are `k1`,
  `k2`. Clearing is by name or id.
- "Waiting on you" shows cards grouped by what is needed: Answer
  (questions, with the subagent member's own words), Approve (finished build
  task, with the next task it would start), Allow (blocked outside
  action), Fix (failure). Each card shows its age, grey to yellow to red,
  and the reply to type.
- Exit: click the red "exit" in the status bar or press F12 (both ask
  first), or `agentdeck <client> stop`. `agentdeck <client> restart` reopens
  it fresh.

## Update 2026-12-17: subagent can bring in helpers

Sub-agent members may start helpers (Claude Code allows three levels below
the main session) for parallel pieces of their own task or research.
Helpers are named after their subagent member (`alpha II`, `alpha III`, numbered in order across all levels), shown
indented under it in the Sub-agent pane, and make no cards: they report to their subagent member. A helper's blocked
outside action becomes a card under its subagent member's name. The guard
applies to helpers exactly as to subagent.

## Update 2026-12-17: terminal theme

Black background in every pane. Pane borders use contrasting colors, with
the active pane highlighted. Status bar navy with an AGENTDECK badge;
messages use the same high-contrast palette.

## Update 2026-12-17: subagent colors

Named subagent members keep stable colors in the Sub-agent and Lessons & Feedback
panes. Helpers inherit their parent member's color; unknown names use a stable
fallback color.

## Update 2026-12-17: restart safety

Closing the agentdeck window cuts off any subagent still out. The exit button
and F12 now ask with their names ("bravo and alpha are still out and will
be cut off. Exit anyway?"), and so do `agentdeck <c> stop` and `restart`.
When a window starts fresh, anyone still marked out is marked "lost"
(red "!" in the Sub-agent pane) and gets a Fix card: `bravo retry`.

## Update 2026-12-17: the coordinator, and talking only to the coordinator

The agentdeck is now a neutral coordinator (AGENTDECK.md).
The user talks only to AgentDeck, in plain words; AgentDeck matches what is said to
the right job using the board, and asks one short question when it is
ambiguous. Cards carry stable numbers (#1, #2) that never shift when
others clear; replies read `3 go`, and `clear` takes the number. Sub-agent
names stay in the panes as identifiers. Banners are prefixed "AgentDeck:".

## Update 2026-12-17: fixes from the first real run

- Sub-agent hand their final report back through the SubagentHandback tool,
  so their last message can be empty. The hook now records that report
  and reads the RESULT line from it; before, questions and failures
  showed as "done" and made no card.
- Claude Code's own background helpers (third-person progress summaries)
  fire SubagentStop with no start. A stop with no start and no RESULT
  line is now ignored instead of becoming a phantom subagent member.
- Helper failures no longer flash a banner; they report to their subagent
  member.

## Update 2026-12-17: stuck detector

A running subagent member with no activity (its own or its helpers') for
`quiet_minutes` (agentdeck.json, default 10) gets one Fix card per quiet
stretch, "gone quiet: no activity for 12m", without a banner or notification; replies are
retry, stop or wait. The board pane checks every second. The card clears
itself when the subagent member moves again or stops. The Sub-agent pane shows
"(quiet 6m)" in yellow from 5 minutes and red at the limit. Nothing is
stopped automatically.

## Update 2026-12-17: desktop notifications

Every banner (only cards make one: finished build tasks, failures,
questions, blocked actions, and AgentDeck's own items) is also
posted as a macOS notification via `osascript`, titled "AgentDeck:
<client>", so it reaches the user in another app. Turn off with
"desktop_notifications": false in agentdeck.json. Routine progress posts
nothing.
Notifications go through terminal-notifier (Homebrew) when installed,
using `assets/notification-logo.png` as the AgentDeck app icon; otherwise
plain osascript. The notifier build makes a centered 700px crop before
creating the multi-size iconset so the violet mark remains legible at small
notification sizes.
If terminal-notifier is refused (macOS permission not granted yet), the
same notification is sent through osascript, so no card is missed.

`bin/make-notifier` builds ~/Applications/AgentDeck.app, a copy of
terminal-notifier named "AgentDeck" with AgentDeck as its icon (the left side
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

Each design in the board gets a `code:` line: its branch, then "not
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

## Update 2026-12-17: resumed subagent, the head's name pick, tab title

- When the head relays an answer with SendMessage, the same agent starts
  again with no launch. It used to show as a new, unlabeled subagent member
  with a different name, and its answered question card stayed up. Now a
  repeat start keeps the subagent member's name and job and clears its
  earlier stop cards; each stop gets its own card key.
- The head picks free names with `agentdeck.py names`; that pick is honored
  unless the name is out on a job right now (old cards no longer block it).
- The terminal tab is titled "AgentDeck: <client>" (tmux set-titles).

## Update 2026-12-17: subagent personalities

AGENTDECK.md has a subagent table: each named subagent member's role label and
communication style. The head puts it on the second line of each brief;
subagent report in a clear professional style with facts plain; the head passes
reports on in its own voice. bravo's
nickname changed to a neutral default so it does not clash with the head.

## Update 2026-12-17: questions survive the next start

The next subagent member starting in a change used to clear every stop card
of that change; with subagent working side by side it swept away an
unanswered question (november's, 13 seconds after he asked). Now it clears
only finished (done) cards; questions and failures stay until cleared.
A subagent member whose question or failure card is gone shows as settled
in the Sub-agent pane ("- answered:" / "- handled:") instead of "?" forever.

## Update 2026-12-17: issues

The coordinator uses the neutral communication guidance in AGENTDECK.md.
Bugs, errors, and failing tests are "issues"; fixed work is reported as
fixed; flaky tests are identified explicitly; and clean runs are reported
as verified. The subagent use the same clear terminology. Facts stay exact.

## Update 2026-12-17: continue the last chat

`agentdeck <c>` and `restart` start the head with `claude --continue` when
the client's workspace already has a chat (Claude Code keeps it under
~/.claude/projects/<workspace path with non-alphanumerics as '-'>), so he
keeps the conversation, reports included, while loading the current
role and profile. `agentdeck <c> fresh` starts a brand-new chat. Sub-agent who
were out are still cut off by a restart; the warning covers that.

## Update 2026-12-17: scrolling

The Sub-agent and board panes redraw every second, so terminal scrollback
cannot help. Both panes now turn on mouse reporting and scroll with the
wheel (3 lines a notch). When the content is longer than the pane, a
grey line at the bottom says how many lines are below, and one at the
top says how many are above. Scroll position is kept between redraws.
Clicking a PR link on the board still opens it.

## Update 2026-12-17: specs split

The board groups work into four framed sections: NEEDS YOUR ATTENTION,
OPEN THREADS, ACTIVE CHANGES, and COMPLETED CHANGES. Waiting cards remain
individually boxed, while each change keeps its progress, next task, and
code line together.

## Update 2026-12-17: teams, subagent roles and Lessons & Feedback

- Sub-agent roles are Claude Code custom agent types, loaded at start with
  `claude --agents "$(agentdeck.py agents-json <client>)"`. Each is
  sub_agents/<group>/AGENT.md (frontmatter: description, disallowedTools)
  plus sub_agents/<group>/GUIDE.md, the shared sub_agents/RULES.md, and the
  group table. Groups: design (Design:
  bravo, hotel), build (Build: delta, foxtrot, alpha, november, oscar, mike,
  lima), review (Review: echo, golf; no edit tools), research (Research:
  charlie, india; no edit tools). Extras (juliet, kilo, papa, quebec,
  romeo) are borrowed by any team. `agentdeck.py names <client> <role>`
  lists free names, team first. Briefs no longer repeat the subagent rules
  (they were about 3,400 characters each, rules pasted 26 of 27 times).
  The Sub-agent pane shows the role before the repo. Superpowers skills stay
  the method; the role files only name which one to use. Note: a
  review or research still has Bash, so "read-only" there is a rule, not
  a lock.
- Lessons & Feedback: sub-agents record feedback about another's work with
  `agentdeck.py feedback <client> <from> <against> "<text>"`, answer with
  `feedback-reply`, AgentDeck settles with `settle`. Stored in
  state/feedback_items.jsonl. Lessons & Feedback pane shows open and settled items,
  with member colors and replies. It is informational only and never changes the work.

## Update 2026-12-17: speed

- Helper cap: a subagent member (or helper) gets at most 3 helpers for the
  whole job; the hook refuses a fourth (no card, the subagent member just
  does the rest). Today 3 jobs brought in 15 helpers.
- brief.md: the design subagent writes builders' working notes in the change
  folder (test commands and baseline, house style, key files, gotchas);
  builders read it first and may add a Gotchas line. OpenSpec's design
  covers what and why, not these.
- `agentdeck.py setup <client> <project> <repo> <branch> [<base>]`: AgentDeck
  makes the branch and worktree himself instead of sending subagent.
- One file name everywhere: agentdeck.settings.json. Layers, strongest
  first: the client's workspace and each folder above it up to home; the
  client profile folder's own file (workspace, connectors, and any setting);
  the global ~/.agentdeck/agentdeck.settings.json (or `--config FILE`);
  BUILTIN_DEFAULTS in code. No compatibility names: one user, so a rename
  is just a rename. Plain
  values: strongest wins. models/plugins/skills: merged per entry. Merging
  beats "first file wins" because a shared folder or the global file can set
  one role while a workspace overrides another. Files hold only overrides,
  so better built-in defaults reach existing clients. `agentdeck.py config
  <client>` shows each value and its source file.
- Default models: opus for design, review, security; sonnet for the
  orchestrator (`claude --model`), built-in subagents
  (CLAUDE_CODE_SUBAGENT_MODEL), build, research, qa, integrations,
  documentation; haiku for triage and release. Research was haiku; it feeds
  design decisions, so wrong facts cost more than the tokens saved.
  Update 2026-12-28 (token cost): build moved from opus to sonnet on the idea
  that a well-specified task needs no opus (spec and design carry the
  reasoning; revisit for a very large repo). Triage and release moved to
  haiku, where output is cheap to check; documentation stays sonnet.
  Security stays opus on purpose: a missed vulnerability costs more than the
  tokens.
- Plugins default to all off (`"*": false`) in the head agent's session.
  Superpowers is a `subagent_plugins` entry: kept off in the session (its
  SessionStart hook would push the orchestrator to load skills before
  every reply, against "hand work out at once"), while group prompts carry
  `{skill:superpowers:<name>}` refs that render as "read <install>/skills/
  <name>/SKILL.md and follow it". The launch settings allow Read on those
  skill folders, since background groups cannot answer a prompt.
  Harness-agnostic: subagent_plugins name plugins, not marketplace keys;
  plugin_install_path() searches the client harness's home first
  (~/.claude/plugins or ~/.copilot/installed-plugins). Copilot gets
  `--add-dir <plugin>/skills` instead of Read rules.
- Personality vs technical style: personalities/*.md are voice only. Branch,
  commit, trailer, lint and PR conventions live in styles/<name>.md, picked
  per client (`style` in the settings, default conventional) plus the
  client's STYLE.md. Both go into every group prompt and the head prompt,
  style first. The Copilot co-author trailer is added only for Copilot
  clients (HARNESS_TRAILERS).
- At launch the resolved models, plugins and skills, plus AgentDeck's own
  hooks and its `Bash(python3 <agentdeck.py> *)` rule, are layered over the
  client's .claude/settings.json into state/claude-settings.json and passed
  with `--settings`. The stored settings hold no AgentDeck paths, so a moved
  checkout or a Homebrew upgrade cannot leave stale hooks (this replaced the
  old repair-on-launch code). ~/.claude/settings.json is never touched. A
  Copilot launch rewrites its global hook file the same way.
- Copilot agent files (`ensure_copilot_agents()`) don't carry the model yet:
  the Copilot model ids aren't verified.
- Go mode (AGENTDECK.md): after approval, a change's build tasks run back
  to back. AgentDeck stops and asks on failure, questions, blocks, red
  tests, anything outside the machine or hard to undo (push, deploy,
  merge, migrations, deleting data, real external systems, a task that
  asks for a go-ahead), and at the end. "one at a time" turns it off for
  a change; "stop" or "pause" any time.

## Update 2026-12-17: the ledger

Per-client state/ledger.jsonl (gitignored, it holds client decisions):
notes of kind decision, open or fact, numbered L1.., closed by number.
`agentdeck.py note <c> <kind> "<line>"`, `agentdeck.py close <c> L4`, `agentdeck.py ledger
<c>`. a SessionStart hook returns the open notes as additionalContext on startup, resume
and compact, so the head keeps decisions across restarts, `fresh` chats
and condensing. Checked that --settings SessionStart context reaches
the chat.

## Update 2026-12-17: ledger is open threads

The ledger keeps only open threads (paused, waiting, promised):
`agentdeck.py note <c> "<line>"`, `agentdeck.py close <c> L4`. The board shows an OPEN
THREADS section between decisions needing attention and the changes:
"[ ]" per open thread with its age, "[✓]" for one closed in the last day.
The SessionStart hook still hands the open threads to the head.

## Update 2026-12-17: subagent must go out as a role; the feedback round

After the restart the head (continuing his long chat) still sent 7 of 8
subagent as general-purpose, so they never got the role rules or the feedback
book. The hook now refuses a head launch whose first line is a subagent
header unless subagent_type is a role, and names the role to use.
Helpers and non-subagent agents are unaffected. sub_agents/RULES.md replaces "keep
it occasional" with a feedback round before every RESULT line: read the
book, answer what is aimed at you, file one new feedback about someone
else's work (style counts), pass only if you saw none.

Update: the feedback round now files a new feedback only when a job reveals a real issue (about one job in four), not every job; answering feedback aimed at you is still every job.

## Update 2026-12-17: first review after the roles restart

Checked AgentDeck's chat and the records from 15:56 on.
- Working: every subagent launch used a role (review, build, research);
  briefs 2.3 to 2.6k characters (down from about 3.4k); helper cap held
  (the 4 and 5 helper jobs were before it); the research ran on
  claude-sonnet-5-5, everyone else on the default; the SessionStart
  handoff reached him.
- Not yet: no feedback_items, no ledger notes, no change briefs
  (no new design since), and only 1 of 10 messages in the voice.
- Fixed: the handoff now opens with a voice reminder and, when the
  ledger is empty, tells him to fill it
  now (a continued chat follows its own plain history over AGENTDECK.md).
- AgentDeck edited the guard himself at the user's request to allow
  read-only `gh api`. It had two holes (a chained `gh pr merge` after a
  `gh api` read passed; `-ftitle=x` without a space passed). Replaced by
  gh_write(), which checks every gh call in the command line on its
  own. He also made the review role invoke the code review skill
  first; kept.

Update: five role subagent ran the feedback round after the restart, found the book empty and all passed. The round now names the jobs that always count (fixing or reviewing another subagent member's work, a design or brief that misled, working around their style), allows a feedback at a whole team, and says someone has to go first.

Update: the first feedback (alpha vs hotel, 16:34) was settled by AgentDeck 5 minutes later and vanished. Settled feedback items now stay in the book for a day, greyed and marked settled; the header counts both.

Update: Lessons & Feedback is a running tally: every feedback stays (open first, then settled, newest first), a line counts who filed and who was aimed at, and the Lessons & Feedback pane scrolls with the mouse wheel.

## Update 2026-12-17: Lessons & Feedback teaches

- Sub-agent write feedback as the real issue first (file, task, line or commit,
  what it should have been), followed by relevant context.
- `agentdeck.py settle <c> <n> <note|brief|rule|nothing> "<lesson>"` records
  what the feedback taught; the book shows "taught <where>: <lesson>" under
  a settled feedback. Note and brief lessons AgentDeck applies himself;
  rule lessons go to the user as a card and are applied only on go.
- Review sessions: when a week has passed since the last (`agentdeck.py review-session`
  marks it) and 3 or more feedback items were settled since, the start-of-chat
  note tells AgentDeck one is due: read the whole book, find repeats,
  propose fixes.
- The hook answers "ask" (the user confirms) when the head edits any
  file in the AgentDeck folder, by edit tool or by a shell command that
  names the folder for anything but running agentdeck.py.

## Update 2026-12-17: the user confirms the head's outward actions

AgentDeck runs in auto mode, where Claude Code's classifier can approve
a push or a connector write without the user. The hook now answers
"ask" for the head (never the subagent, who stay blocked) on: anything the
subagent guard would block (git push in any form, GitHub writes, connector
writes, AWS changes, HTTP writes, installs, migrations, infrastructure),
deleting branches or worktrees, hard resets, git clean -f, and edits to
repo code or worktrees outside openspec changes. Checked: a hook "ask"
prompts in auto mode (docs) and beats a matching allow rule (tested
with claude -p: the write was refused, not allowed).
Also fixed: the push block only matched "git push"; "git -C <repo>
push" and other forms slipped past for subagent too.

## Update 2026-12-20: Copilot follows the same settings as Claude

- Models: orchestrator via `--model`, groups via `model:` in their agent
  files; aliases map to Copilot ids (COPILOT_MODELS). Live check (CLI
  1.0.128): Copilot lists the group with its model, but a delegated group
  ran on the head's model, also with `subagents.agents.<name>.model` in the
  added folder's settings. Kept, documented as unverified for Copilot.
- Plugins: COPILOT_PLUGIN_DIR_ONLY=true plus `--plugin-dir` for each plugin
  the `plugins` setting turns on, by the same rules as Claude's
  enabledPlugins (subagent plugins stay out). Live: the head reported no
  superpowers instructions.
- `autopilot` setting (default true): Copilot `--autopilot`, Claude
  `--permission-mode auto` (live: accepted).
- Not mapped: `skills` (Copilot only has persistent `copilot skill
  disable`) and the `subagents` model for built-in agent types.

## Update 2026-12-20: Copilot gets AgentDeck through flags

Superseded the runtime home below. Copilot launches with `--agent agentdeck
--add-dir state/copilot`: the head prompt and the groups are agent files in
that folder's `.github/agents/`, and COPILOT_HOME is left alone, so the
user's global instructions (~/.copilot/copilot-instructions.md, a link to
~/AGENTS.md), plugins and login apply, as they do for Claude. Groups are
`agentdeck-<group>` on Copilot because a built-in agent wins over a custom
one of the same name (`research`); hooks map the names back, and the role
guard accepts only prefixed names there. The profile's .mcp.json goes in
with `--additional-mcp-config`. init no longer writes AGENTS.md or .mcp.json
into the workspace. Checked live with Copilot CLI 1.0.128: the head answered
as the agentdeck agent, listed the ten agentdeck-* groups next to the
built-ins, and quoted the global instructions.

## Update 2026-12-18: Copilot role profiles stay out of repositories

Copilot role profiles are generated from the canonical `sub_agents/` rules at
launch time into the client's ignored `state/copilot-home/agents/` directory.
AgentDeck sets `COPILOT_HOME` for that Copilot process and installs the
client-routing hook in the same home. This uses Copilot's supported user-level
custom-agent discovery while keeping generated `.github/agents/*.agent.md`
files out of tracked repositories. The tradeoff is that client-specific roles
are available when launched by AgentDeck, not when Copilot is started manually.

## Update 2026-12-27: settings are flags and files

- One table, `SETTINGS_SCHEMA` in agentdeck.py (key, flag, type, default,
  help, where a file may set it), drives flag parsing, validation, `config
  <client>`, the settings part of `--help` and `agentdeck.py flags` (which
  `bin/agentdeck` reads, so the launcher keeps no copy of the list). A test
  fails when the README settings table or `--help` drifts from it.
- Layers, strongest first: command-line flags (this run), the workspace and
  folders above it, the profile file, the global file (`--config FILE`, else
  ~/.agentdeck/agentdeck.settings.json), BUILTIN_DEFAULTS.
- Flags go before the subcommand in agentdeck.py (free-text commands such as
  `wait` and `note` stay safe) and anywhere after the client in
  bin/agentdeck. They reach panes, the Claude hook command and the
  `{agentdeck}` prompt placeholder through `cli_flags()`; Copilot's global
  `hook-auto` carries none.
- User-facing environment variables are retired (the six names in
  `RETIRED_ENV`): one still set prints a pointer to its replacement and is
  ignored. The README "Upgrading" table carries the same mapping, checked by
  a test. Plumbing and test
  variables stay internal and undocumented.
- `home` and `workspaces` belong to the global file, `workspace` to the
  profile; a nearer file that sets one is ignored with one warning, never an
  error.

## Update 2026-12-28: Claude only

AgentDeck runs on Claude Code only. The Copilot adapter is gone: its launch,
agent files, global hook file, plugin files and `--copilot`, `--claude` and
`--harness-command` flags. The `harness` setting and `--harness` stay and
accept only `claude`. The Copilot entries above describe how things were and
are kept as history; they are not how AgentDeck works now.
