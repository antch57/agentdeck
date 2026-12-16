# Kingpin: build steps

One step at a time. Each step is verified, ticked, reported, then we
wait for a go-ahead. Scripts get tests first (Python `unittest`, fake
event and `tasks.md` files), then the code.

- [ ] 1. Install tmux with Homebrew. Make the `kingpin` folder a local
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
- [ ] 5. Guard hook: blocks crew members from anything outside the
      machine or outside their worktree, and logs a "Waiting on you"
      item. Check: tests for each blocked kind, using fake tool calls
      only (nothing real is sent).
- [ ] 6. Crew pane renderer. Check: tests from fake events (running,
      done, failed, narrow pane), then a look at it in tmux.
- [ ] 7. Waiting on you / Specs pane renderer. Check: tests from fake
      `tasks.md` files and waiting items, archived changes skipped.
- [ ] 8. Status bar script: client, connectors up or down, plugins,
      waiting count, time. Check: tests, then a look in tmux.
- [ ] 9. tmux config (no emojis, titles, colors, mouse) and the
      `kingpin` launcher, linked into `~/bin`. Check: `kingpin` lists
      clients with no default; `kingpin ooma` opens the layout and
      reattaches if already open.
- [ ] 10. One-time folder trust, then an end-to-end run with a small,
      harmless real task. Check: every pane tells the truth throughout.
