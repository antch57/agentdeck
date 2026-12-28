# Design

## Current behavior

Each client already has a durable append-only ledger at `<client>/state/ledger.jsonl`. `add_note()` writes a `note` event and `close_note()` writes `close` events. `load_ledger()` reconstructs numbered entries while tolerating malformed lines. `render_ledger()` displays open entries, `ledger_lines()` feeds the board, and `ledger_context()` injects the ledger into SessionStart, resume, and compact hook contexts.

The gap is discoverability and a coherent user-facing command. The existing commands are handled in the internal command dispatch near the end of `agentdeck.py`, while the top-level help text does not mention them.

## Command model

Add a `thread` command family with an explicit verb:

1. `thread <client> save <text...>` joins the remaining arguments into the same one-line note text used by the current `note` command, writes one `note` event, and prints its assigned `L<n>` identifier.
2. `thread <client> list` calls `render_ledger()` so users see the same open threads and formatting already used by the ledger context.
3. `thread <client> close <id...>` calls `close_note()` and reports the number closed. It accepts the existing `L4` and `4` forms.

Reject an unknown verb or a save with no text using the existing CLI error style; do not write an empty event. Keep the legacy `note`, `ledger`, and `close` dispatch paths unchanged as aliases so scripts and prompts continue to work.

The short command help should document the new workflow and identify `note`/`ledger`/`close` as compatibility aliases. The ledger context should teach the head agent the new `thread ... save/list/close` forms, but may retain the old forms for compatibility.

## Persistence and retrieval

Do not alter existing data. The new save path appends the same JSONL event as `add_note()`, so a new process, a restarted dashboard, and a fresh harness session all read the same entries through `load_ledger()`. Existing malformed lines remain ignored. Existing close events remain authoritative for their IDs.

## Verification

Add focused tests that:

- save a thread through the new command, then invoke a separate list process against the same client state and observe the text and `L1`;
- close through the new command and verify it is absent from the open list;
- verify legacy commands and direct functions continue to behave as before;
- verify a saved thread appears in SessionStart context and the board without changing current ordering or closed-thread checks;
- verify missing save text and unknown verbs fail without adding ledger data.
