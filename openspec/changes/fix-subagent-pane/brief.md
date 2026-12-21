# Build brief: fix-subagent-pane

## Objective

Under Claude, stop attributing the head's hook calls to sub-agents (session-ID fallback must be Copilot-only); keep stopped rows' results and the head-given names in the pane. Copilot unchanged.

## Test

- Full suite: `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests`. Base is `main` 3282b44 (v0.6.0); after task 3 the suite was 331 tests, after the review fixes (bb6001e) 336 tests, OK, ~26s.
- One test: `python3 -m unittest tests.test_agentdeck.RowKeepsResultAndNameTest.<test_name>` (fold naming) or `tests.test_agentdeck.ClaudeSessionTest.<test_name>` (Claude/Copilot shape).
- The build branch fix/subagent-pane is based on `main` 3282b44; the old fix/claude-hook-format stack (4cdff4f) is gone.

## House style

- Python 3, four-space indentation, standard library only, single-file app `agentdeck.py`.
- Conventional commits (`fix(subagents): ...`, `test(subagents): ...`); never stage `openspec/`.

## Key files

Line numbers are from feat/save-open-threads (f64005a) and will differ on `origin/main`; find each by function name.

- `agentdeck.py` `normalize_hook_payload()` (~563; session block ~624-637): first place to gate.
- `agentdeck.py` `correlate_lifecycle_id()` (~671; session lookup ~676): second place.
- `agentdeck.py` `handle_hook()` (~1048; correlation guard ~1054): third place; `aid` empty = head.
- `agentdeck.py` `fold()` (~1194): `bind` branch ~1270, `tool` branch ~1288.
- `agentdeck.py` `subagent_state()` (~1849), `render_subagent()` (~2218): read only.
- `tests/test_agentdeck.py`: `run_hook()` ~33 (adds `subagent_type: build` to head launches), `HookFlowTest` ~231 (Copilot fixtures ~291-385), `DispatcherTest` ~488, `StackingTest` ~541.

## Gotchas

- Existing Claude fixtures send no `session_id`; that is why the bug passed. New Claude fixtures must send `session_id` and `transcript_path` on every payload, head and sub-agent alike, with the same `session_id`.
- `main()` normalizes and `handle_hook()` normalizes again; shape detection must give the same answer both times.
- `run_hook()` runs the CLI in a subprocess with `AGENTDECK_ROOT` set to the temp root; use it, not the real `clients/`.
- Head `Bash git push` returns `ask` via `head_needs_yes()` and appends a `head_approval` event; assert on `permissionDecision`, not on an empty log.
- Do not read from or write to `clients/agentdeck/state/` in tests; it is the live log.
- The installed Homebrew 0.3.0 has the same bug and its hooks point at a deleted Cellar path; the manual check must use `python3 <worktree>/agentdeck.py`, not `agentdeck`.
- Claude fixtures live in `ClaudeSessionTest` (tests/test_agentdeck.py); its `claude()` helper adds `session_id` and `transcript_path` to every payload.
- `is_copilot_payload()` keys off Copilot-only camelCase keys (and `_copilot`); normalization adds only snake_case keys, so never add a camelCase key to a Claude payload in `normalize_hook_payload()` or detection flips on the second pass.
- `fold()` bind naming: a bind sets `c["want"]`; `claim()` renames when the name is free, and swaps with a running holder only if that holder's own bind wanted a different name (so out-of-order starts resolve after both binds). Base is now `main` 3282b44; suite after task 3 is 331 tests.
- `fold()` early bind: a row started from an early bind (bind before SubagentStart) must call `claim()` at start, or it stays on a guess when its name's holder wants another name.
- `fold()` `claim()`: a plain rename frees the old name; it re-claims for the running top-level row whose `want` is that name. Never re-check inside `rename()` itself: mid-swap the freed name belongs to the holder.
- `fold()` `rename()`: helper blocked cards carry the top row's name and task plus the helper's name in `detail`; rename and the bind branch update them via `top_of()`.
- `hook-auto` is NOT Copilot-only: the Claude plugin's `hooks/hooks.json` runs it too, through `hooks/agentdeck-hook.sh`. Only `hook-auto --copilot` (repo-root `hooks.json`, `install_copilot_hooks()`; the script passes `"$@"` through) sets `_copilot`; bare `hook-auto` and `hook <client>` keep shape detection. Tests run each hook file's own command line (`ClaudeSessionTest.run_entry`).
- `fold()` `claim()` swap: never hand the claimant's old name to the holder when another running top-level row already has it (a late bind on a stopped row; fuzz seed 58).
- Second review fixes (delta): full suite `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests` = 340 tests OK (5 new: 3 entry-point, 1 fuzz-58, 1 card text; replacing 1 wrong test, net +4); golf2 fuzz.py 2000 seeds: 0 bad.
- Running the suite from inside a live AgentDeck session fails 2 `HarnessAgnosticSkillsTest` tests because `AGENTDECK_HARNESS=claude` leaks in; run it with `env -u AGENTDECK_HARNESS` (pre-existing, not this change).

## Manual check (task 4)

Replay script: `/private/tmp/claude-501/s/655579493475/scratchpad/t4/replay.py <agentdeck.py> <tmpdir>`. It builds a temp `AGENTDECK_ROOT` with client `acme` and pipes 32 Claude-shaped payloads (all with the shared live `session_id` 5355b45e-... and `transcript_path`) through `python3 <worktree>/agentdeck.py hook acme`, modelled on the live log: head Bash calls before/between/after sub-agents; delta+foxtrot task 2 launched together with starts out of launch order (foxtrot's agent first); a design job (bravo) whose bind arrives before its start; stops with RESULT lines; head launching task 3s after task 2s stopped; a helper from delta task 3; a stop whose result comes from SubagentHandback. Then `agentdeck.py sub_agents acme --once`.

Fixed branch (746228e): every head call stayed off the rows (0 `tool` events from the head, every head launch logged as `launch`, every bind `parent: ""`), 0 `copilot-N` ids. Pane names match the `subagent:` tags: foxtrot task 3 (failed: blocked on a guard deny), delta task 3 (done: 746228e, 331 tests OK (5 new)), delta II helper (done: 5 OK), bravo (asks: 1, on the score formula), delta task 2 (done: 74ceb71, 326 tests OK), foxtrot task 2 (done: 13d51b0, full suite 332 OK). Cards: bravo questions, delta done, foxtrot failed.

Swap (task 3 deviation): after both starts afc..=delta, aa06..=foxtrot (wrong). delta's bind for aa06 finds holder afc.. with no bind yet: no swap, so for one event aa06 shows foxtrot with delta's task. foxtrot's bind for afc.. finds holder aa06.. wanting delta: swap, both correct. Separate fold check: two running jobs both tagged delta -> first keeps delta, second keeps its guessed name (alpha), no thrash. Behaves sensibly.

Same replay on base main 3282b44: names charlie/charlie II/charlie III/bravo/bravo II/alpha, all binds parented to the first sub-agent, results overwritten ("running git status", "sending a helper: fix-subagent-pane task 3"), 5 `copilot-N` events. That matches the live-log bug.
