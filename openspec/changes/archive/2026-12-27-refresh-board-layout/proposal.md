# Refresh the board layout and section language

## Problem

The board pane currently mixes a large unboxed "WAITING ON YOU" list, an
unboxed open-thread list, and two spec lists with different visual treatments.
Waiting cards are boxed, but their surrounding context is not, so the pane
feels dense and the relationship between decisions, threads, and change
progress is easy to scan incorrectly. "Specs" also describes an implementation
artifact rather than the work the user needs to understand.

## Proposed change

Refresh the board renderer with a consistent section hierarchy and bounded
content groups:

- Rename user-facing sections around the action they represent: decisions
  needing attention, open threads, active changes, and recently completed
  changes.
- Keep waiting cards as the primary decision units, but place them inside a
  clearly framed attention section with an explicit empty state.
- Render open threads and each change summary as readable boxed groups with
  consistent padding, counts, separators, and wrapped content.
- Preserve existing card actions, task counts, PR links, ordering, scrolling,
  click behavior, colors, and width-fitting guarantees.

## Scope

- Update the board-pane rendering helpers and focused renderer tests.
- Define stable section labels and visual grouping for waiting items, open
  threads, active changes, and completed changes.
- Keep the existing data loaders and command-line behavior.

## Out of scope

- Changing waiting-item semantics, ledger storage, task parsing, or PR lookup.
- Changing the sub-agent pane, status bar, tmux layout, or terminal color
  palette.
- Renaming internal functions or OpenSpec files; the language change is
  user-facing board text only.
