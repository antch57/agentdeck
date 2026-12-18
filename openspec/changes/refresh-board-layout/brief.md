# Build brief

## Objective

Make the Waiting on You / Specs board easier to scan by using action-oriented
section names and consistent boxed grouping. This is a presentation-only
change.

## Test

- Baseline: `python3 -m unittest tests.test_agentdeck` — 158 tests passed.
- Full suite: `python3 -m unittest tests.test_agentdeck`.
- Focused coverage: run the renderer/board tests in `tests/test_agentdeck.py`
  (the `SpecsTest`, `LedgerTest`, and `RenderTest` cases).

## House style

- Python 3, four-space indentation, standard-library-only implementation.
- Keep terminal strings width-safe through the existing `fit()` and wrapping
  helpers; do not add emoji.
- Do not commit or stage the OpenSpec folder; no commit is needed for design.

## Key files

- `agentdeck.py`: `header`, `render_card`, `ledger_lines`, `spec_title`, and
  `render_board` own the board presentation.
- `tests/test_agentdeck.py`: `SpecsTest`, `LedgerTest`, and `RenderTest`
  cover board ordering, ledger output, and width guarantees.

## Gotchas

- `find_specs()` already skips `openspec/changes/archive`; preserve that.
- PR link spans are derived from rendered lines, so keep link-bearing text
  intact when adding frames.
- Existing waiting-card reply commands are user-facing and must not change.
- Do not alter state files, task parsing, tmux configuration, or the
  sub-agent pane.
