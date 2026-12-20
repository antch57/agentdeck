# Tasks

## 1. Collect per-subagent usage

- [x] 1.1 Record `agent_transcript_path` on SubagentStop `stop` events; add a transcript locator (recorded path, else glob under `$CLAUDE_CONFIG_DIR` or `~/.claude`) and a transcript reader that totals the four usage fields per model, deduplicated by `message.id`, skipping bad lines, with the `state/usage.json` size+mtime cache. Verify: new tests for the "Record each subagent's transcript location", "Count a subagent's tokens and models" and "Usage cache" scenarios pass with fake transcripts in a temp dir, and `python3 -m unittest tests.test_agentdeck` is green.

## 2. Aggregate usage per group

- [ ] 2.1 Extract the `AGENT.md` frontmatter parsing from `agents_json()` into a shared helper (no behaviour change), and add aggregation that credits top-level runs to their team, helpers to their top-level member's team, the rest to `other`, applies the `--days` window by start time, computes shares and the dominant model family. Verify: tests for the "Attribute usage to groups", "Percentage is each group's share" and "Usage window" scenarios pass, existing `agents_json` tests still pass, full `tests.test_agentdeck` green.

## 3. Render the dashboard command

- [ ] 3.1 Add `agentdeck.py usage <client> [--once] [--days N]` using `loop()`, rendering the header and one group-prefixed row per team in `TEAMS` order (plus `other` when it has runs) with model, `(ran <family>)`, percent, `bar()`, compact tokens or `n/a`, and runs; reject bad `--days`; add the line to the module help text and the README developer/dashboard docs. Verify: tests for every "Group-prefixed dashboard rows" and "Model shown per group" scenario (including the 40-column width check) and the bad-`--days` scenario pass, and `python3 agentdeck.py usage agentdeck --once` prints ten group rows on this machine.

## 4. Add the Usage pane

- [ ] 4.1 In `bin/agentdeck`, split the `Lessons & Feedback` pane to open `agentdeck.py usage <client>` titled `Usage`; in `bin/update`, respawn exactly the panes `bin/agentdeck` creates (1.2 sub_agents, 1.3 board, 1.4 book, 1.5 usage) and drop the `stage` line. Verify: a test reads both scripts, finds the `usage` command and `Usage` title, checks every `respawn-pane` index/command in `bin/update` matches a launcher pane and that `stage` is gone, `bash -n bin/agentdeck bin/update` passes, and the full suite `python3 -m unittest discover -s tests -p 'test_*.py'` is green.
