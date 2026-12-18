# Build brief

## Objective

Make the existing durable ledger easy to discover and use through an explicit `thread save/list/close` CLI workflow, without changing storage or board/session semantics.

## Test

- Baseline: `python3 -m unittest tests.test_agentdeck` — 186 tests passed.
- Full suite: `python3 -m unittest tests.test_agentdeck`.
- Focused coverage: run the ledger/CLI tests in `tests/test_agentdeck.py` (the `LedgerTest` and `CliTest` cases, plus new thread workflow tests).

## House style

- Python 3, four-space indentation, standard-library-only implementation.
- CLI output is concise plain text; errors use the existing non-zero `SystemExit`/usage style.
- Persist client state below `clients/<client>/state/`; append JSONL events and tolerate malformed historical lines.
- Conventional commits are required by repository guidance; do not commit or stage the OpenSpec folder.

## Key files

- `agentdeck.py`: top-level help, command dispatch, ledger helpers, and `ledger_context()` own the workflow.
- `AGENTDECK.md`: head-agent ledger instructions and command examples.
- `README.md`: user-facing CLI/workflow documentation if the implementation updates the main quick-start command list.
- `tests/test_agentdeck.py`: CLI subprocess, ledger persistence, board, and SessionStart coverage.

## Gotchas

- Reuse `ledger.jsonl`; do not create a second thread database or alter existing IDs.
- `load_ledger()` intentionally ignores malformed JSONL lines.
- `L<n>` numbering is derived from note order; close accepts both `L4` and `4`.
- Keep recently closed checks on the board and keep session hook injection unchanged.
- Test subprocesses with `AGENTDECK_ROOT`/`AGENTDECK_CONFIG` pointed at a temporary client; never touch real client state.
