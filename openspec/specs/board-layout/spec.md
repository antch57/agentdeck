# board-layout Specification

## Purpose

How the AgentDeck board lays out waiting decisions, open threads, active changes and completed changes in framed, width-safe sections.

## Requirements

### Requirement: Use action-oriented board sections

The board MUST present waiting decisions, open threads, active changes, and
completed changes as four consistently framed top-level sections in that
order.

#### Scenario: Sections use clear user-facing names

- **GIVEN** the board has waiting items, open threads, active changes, and
  completed changes
- **WHEN** the board is rendered
- **THEN** it shows `NEEDS YOUR ATTENTION`, `OPEN THREADS`, `ACTIVE CHANGES`,
  and `COMPLETED CHANGES`
- **AND** each heading includes its item count
- **AND** the sections appear in that order

#### Scenario: Empty sections remain understandable

- **GIVEN** one or more board sections have no entries
- **WHEN** the board is rendered
- **THEN** the empty section still has its heading and a concise muted
  empty-state line
- **AND** the surrounding section geometry remains consistent with populated
  sections

### Requirement: Group board content in readable boxes

Each top-level section MUST have a visible bounded group with consistent
padding and spacing. Waiting cards MUST remain individually boxed within the
attention group, and each change summary MUST keep its progress and metadata
together.

#### Scenario: Waiting decisions are easy to scan

- **GIVEN** waiting cards exist in more than one group
- **WHEN** the board is rendered
- **THEN** all cards appear inside the attention section
- **AND** their existing answer, approve, allow, or fix title and reply text
  are unchanged
- **AND** the existing group ordering is preserved

#### Scenario: Change metadata stays together

- **GIVEN** an active or completed change has a progress bar, next-task text,
  and optionally a PR status
- **WHEN** the board is rendered
- **THEN** those lines appear in one bounded change group
- **AND** archived changes do not appear

### Requirement: Preserve readable narrow-pane rendering

The board MUST keep every rendered line within the requested width while
refreshing the section layout.

#### Scenario: Long content wraps without overflow

- **GIVEN** a narrow board width and long waiting, thread, task, or PR text
- **WHEN** the board is rendered
- **THEN** prose wraps or applies the existing semantic truncation rules
- **AND** no rendered line exceeds the requested width
- **AND** all existing reply commands remain visible

### Requirement: Preserve board behavior

The layout refresh MUST NOT change board data semantics or interaction
behavior.

#### Scenario: Existing data and links remain usable

- **GIVEN** waiting state, ledger entries, task files, and cached PR metadata
- **WHEN** the board is rendered and a PR line is clicked
- **THEN** the same items, counts, ordering, progress values, and PR targets
  are represented under the new grouping
- **AND** scrollable output continues to work with the existing board loop
