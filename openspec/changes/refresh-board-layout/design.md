# Design

## Current behavior

`render_board()` builds one long stream:

1. A plain `WAITING ON YOU` heading followed by boxed cards.
2. `OPEN THREADS` as heading-plus-lines without a surrounding box.
3. `SPECS IN PROGRESS` as heading-plus-summary lines.
4. `SPECS DONE` as a second heading-plus-summary list.

The renderer already wraps cards and enforces the requested width, but the
sections do not share a visual container or a common naming rule. The current
uppercase labels also make the board read like internal implementation state
instead of a decision-oriented work queue.

## Layout model

Introduce a small board-section rendering primitive that owns:

- a user-facing title and count;
- a one-line purpose/empty-state message;
- top and bottom borders plus one blank line of interior padding;
- wrapped child rows that never exceed the requested pane width.

Use the primitive for four top-level sections in this order:

1. **NEEDS YOUR ATTENTION** — waiting cards that require an answer, approval,
   permission, or recovery action. Keep cards grouped in the existing
   answer/approve/allow/fix order and preserve every existing reply command.
2. **OPEN THREADS** — unresolved ledger notes carried between chats. Keep open
   notes first and recently closed notes as settled checks, with the current
   age text.
3. **ACTIVE CHANGES** — changes with unchecked tasks. Keep the existing
   repository/change identity, progress bar, next-task text, and PR status.
4. **COMPLETED CHANGES** — changes with every task checked. Keep the existing
   repository/change identity and PR status, and retain the explanatory
   "review, push or archive" guidance in the section subtitle or empty-state
   text.

The section names follow one strategy: plain action or lifecycle language,
plural nouns, and a count in every heading. "Specs" remains an internal
source concept but is not exposed as the primary board heading.

## Grouping and density

Each top-level section gets a distinct frame, while waiting cards remain
individually framed inside the attention section. Change summaries become
compact framed rows/groups rather than loose lines; a change's progress,
next task, and PR line stay together. Open-thread entries share one frame and
retain one entry per line, wrapping long text.

Use one blank line between top-level sections, no extra blank lines between
items in a group, and consistent left/right interior padding. Empty sections
still render their heading and a concise muted state so the board remains
structurally stable when work moves between sections.

At narrow widths, truncate only where the current renderer already truncates
semantic summaries, wrap prose and PR lines, and preserve the existing
`fit(..., width)` guarantee. Do not rely on Unicode box characters beyond the
symbols already used by the board's cards and thread markers.

## Compatibility

The renderer continues to consume `waiting_items()`, `load_ledger()`,
`find_specs()`, and `load_pr_cache()` unchanged. Counts, ordering, click
spans, scroll offsets, and command output remain compatible; only the board's
presentation and user-facing section labels change.

## Verification

Add focused tests for:

- all four sections appearing in the documented order and using the new
  labels;
- boxed grouping and stable empty states;
- waiting cards preserving their existing action text;
- active/completed change details and PR lines staying inside their group;
- long content fitting narrow widths without horizontal overflow;
- archived changes continuing to be absent.

Run the focused renderer tests and `python3 -m unittest tests.test_agentdeck`.
