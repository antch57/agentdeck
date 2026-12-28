# Build brief

## Objective

Make Copilot-launched subagents appear in the sub-agent pane. Do not modify tmux animation/session state.

## Source context

- `agentdeck.py`: `handle_hook`, `AGENT_ID`, `norm_id`, and `fold`.
- `tests/test_agentdeck.py`: `HookFlowTest`, `DispatcherTest`, `StackingTest`, `SubagentNamesTest`, and `HelpersTest`.
- `DESIGN.md`: hook events are the source of truth; panes must not show false state.

## Constraints and gotchas

- This change folder is in the main checkout; implementation waits for approval and uses a worktree.
- Preserve Claude's event contract and FIFO launch behavior; do not alter state logs, tmux, animation, commands, permissions, or integrations.
- `fold()` creates rows on `start` (or explicit stop); queued `launch`/`sublaunch` records alone are invisible.
- Preserve bind-before-start `early` handling and helper exclusion from waiting cards.
- Existing tests cover Claude-shaped `agent_id` and `agentId` forms; add Copilot fixtures alongside them.

## Verification

Run focused lifecycle tests, then `python3 -m unittest tests.test_agentdeck`. Do not install dependencies.
