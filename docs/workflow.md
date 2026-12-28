# How work flows

How the head agent, the groups and OpenSpec fit together.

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

## How a change moves

Every change is planned with [OpenSpec](https://github.com/Fission-AI/OpenSpec)
before anything is built. Install the `openspec` CLI separately, then:

1. **Plan.** The design group brainstorms, then in the repo's main checkout
   runs `openspec new change <change>`, writes the proposal, specs, design and
   `tasks.md` from `openspec instructions <artifact> --change <change>`, and
   checks them with `openspec validate <change>`. It ends asking for approval.
2. **Approve.** Nothing is built until you approve the proposal.
3. **Build in go mode.** After approval the build group takes one `tasks.md`
   task at a time in a worktree and the next task starts as soon as the last
   finished with passing tests. The head agent stops and asks you when a task
   fails, is blocked, or does anything outside the machine or hard to undo
   (push, deploy, merge, migrations, real external systems). Say "stop" or
   "pause <change>" at any time, or "one at a time" to approve every task.
4. **Review.** The review group runs the `superpowers:requesting-code-review` skill
   (the `/code-review` command is not a substitute). Pushes, pull
   requests and merges wait for your yes.
5. **Archive (you or the head agent, after the merge; not a sub-agent
   step).** Once the pull request is merged and every task is ticked,
   `openspec archive <change>` folds the change's spec deltas into the living
   specs in `openspec/specs/` and moves the change to the archive.

The **Board** reads each repo's `openspec/changes/*/tasks.md`: **Active
Changes** show task progress, the next task, and the change's branch, pull
request and check results (read-only, refreshed about once a minute);
**Completed Changes** are fully ticked changes waiting to be reviewed, pushed
or archived. Above them sit **Needs Your Attention** (waiting cards) and
**Open Threads**.

## Lessons & Feedback

Sub-agents record feedback about each other's work and the workflow in a
per-client log, shown in the **Lessons & Feedback** pane. The log is also
yours to write to:

```sh
python3 agentdeck.py feedback acme build design "tasks.md left out the test command"
python3 agentdeck.py feedback_items acme              # open items (--all adds settled ones)
python3 agentdeck.py feedback-reply acme 1 design "fixed in the template"
python3 agentdeck.py settle acme 1 note "list the test command in every tasks.md"
python3 agentdeck.py review-session acme              # mark the log as reviewed
```

`feedback <client> <from> <against> <text...>` files an item.
`settle <client> <number|all> <note|brief|rule|nothing> <lesson...>` closes it
and records where the lesson went. About a week after the last
`review-session`, once at least three items have been settled, the head agent
is told a review session is due: it reads the whole log, looks for recurring
issues, proposes fixes to you, and runs `review-session`.
