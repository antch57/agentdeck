# Save open threads across sessions

## Problem

AgentDeck has a ledger implementation for open threads, but saving and retrieving a thread is exposed only through internal `note`, `close`, and `ledger` commands. The durable behavior is easy to miss, and the public CLI help does not present a single thread workflow. Users need an explicit, discoverable way to save an open thread and see it again after a restart or session compaction.

## Proposed change

Add a small `thread` CLI workflow backed by the existing per-client ledger:

- `agentdeck.py thread <client> save "<text>"` appends one durable open thread.
- `agentdeck.py thread <client> list` prints the existing ledger view.
- `agentdeck.py thread <client> close <L id>...` closes selected threads using the existing close semantics.
- Keep `note`, `close`, and `ledger` as backward-compatible aliases.
- Include the workflow in command help and session guidance, while continuing to inject the ledger into SessionStart, resume, and compact contexts and show it on the board.

## Scope

- CLI parsing/help and ledger-facing documentation.
- Focused tests proving durable save/retrieval, close behavior, malformed-line tolerance, and compatibility with existing aliases and board/session output.
- Reuse `ledger.jsonl`, `add_note`, `close_note`, `load_ledger`, and `render_ledger`; do not introduce a second storage format.

## Out of scope

- Automatic extraction of threads from arbitrary chat text.
- Changing thread numbering, retention of recently closed checks, board layout, session hooks, or client/profile storage locations.
- Syncing the ledger between machines or external services.
