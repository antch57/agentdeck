# AgentDeck: build steps

One step at a time. Each step is verified, ticked, reported, then we
wait for a go-ahead. Scripts get tests first (Python `unittest`, fake
event and `tasks.md` files), then the code.

- [x] 1. Install tmux with Homebrew. Make the `agentdeck` folder a local
      git repo (no remote) and commit `DESIGN.md` and `TASKS.md`.
      Check: `tmux -V` works, `git log` shows the commit.
- [ ] 2. Hook check. Confirm which hook events fire for background crew
      members in Claude Code 2.1.350, what each carries (the task
      label, an id tying start to stop, the final report), and whether
      claude.ai connectors can be hidden per folder. Report findings.
      If something needed is missing, stop and decide with Anthony.
- [ ] 3. Ooma profile: `clients/ooma/CLAUDE.md`, `.claude/settings.json`
      (only recall and superpowers on, deny rules) and `.mcp.json`
      (Atlassian, Datadog, Ooma MCP, Slack). Check: a session started
      there lists only those tools and plugins, and Recall is on the
      FluentStream org.
- [ ] 4. Event hook: records crew started, now-doing, stopped and
      result into `clients/ooma/state/`. Check: tests pass, and one
      real harmless crew member shows up correctly in the state file.
- [x] 5. Guard hook: blocks crew members from anything outside the
      machine or outside their worktree, and logs a "Waiting on you"
      item. Check: tests for each blocked kind, using fake tool calls
      only (nothing real is sent).
- [x] 6. Crew pane renderer. Check: tests from fake events (running,
      done, failed, narrow pane), then a look at it in tmux.
- [x] 7. Waiting on you / Specs pane renderer. Check: tests from fake
      `tasks.md` files and waiting items, archived changes skipped.
- [x] 8. Status bar script: client, connectors up or down, plugins,
      waiting count, time. Check: tests, then a look in tmux.
- [ ] 9. tmux config (no emojis, titles, colors, mouse) and the
      `agentdeck` launcher, linked into `~/bin`. Check: `agentdeck` lists
      clients with no default; `agentdeck ooma` opens the layout and
      reattaches if already open.
- [ ] 10. One-time folder trust, then an end-to-end run with a small,
      harmless real task. Check: every pane tells the truth throughout.

## Notes from the build (2026-12-16)

- Step 2 was answered from the Claude Code docs: tool hooks inside a crew
  member carry `agent_id`; SubagentStop carries `last_assistant_message`;
  SubagentStart has no task label, so the label comes from the agentdeck's
  own Agent call. A live test run was not possible from the build
  session, so step 10 is also the live check of step 2.
- Step 3: files written and connector status checked (`claude mcp list`).
  Atlassian and Datadog show "approve" until the folder is trusted and
  they are approved once in `/mcp`. Not yet checked live: that a session
  there lists only these tools and plugins.
- Ooma MCP and Slack stay as claude.ai connectors (their addresses are
  account-managed). Every other connector is blocked by the guard hook,
  for the agentdeck and the crew alike.
- Steps 3, 4 and 9 are built but left unticked: their live checks run in
  step 10.
- Open risk: background crew cannot answer permission prompts. The
  profile allows git add/commit/status/diff/log and common test, lint
  and build commands; anything else a crew member needs will stall or
  be denied. Step 10 checks this with one real crew task.
- `claude mcp list` showed Recall as down; it is now in the status bar
  so it cannot fail silently. Step 10 checks it connects on the
  FluentStream org.
