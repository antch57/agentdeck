# Design

## Current flow

1. A head `Agent`/`Task` call appends `launch`; a subagent call appends `sublaunch`.
2. `PostToolUse` appends `bind` only after finding `agentId` in the response.
3. `SubagentStart` appends `start` using `agent_id`.
4. `fold()` creates rows from `start`, using bind or queued launch records for labels and parentage.

The Copilot path fails between steps 2 and 3 because its identifier field or nesting is not recognized. The launch queue remains non-empty, so no row is created.

## Correlation design

Use one identifier extractor for `PostToolUse`, `SubagentStart`, and `SubagentStop` that accepts Claude's `agent_id`/`agentId` forms and Copilot's equivalent field/nesting, then applies the existing `agent-` canonicalization. Only known agent-ID fields may be used; unrelated response IDs must not bind a launch.

If a lifecycle event has no usable ID, match the oldest compatible queued launch/sublaunch for the same parent context and description. Preserve the existing `early` path for bind-before-start and FIFO behavior for compatible launches. A usable harness ID remains authoritative. If the harness supplies no ID, use a stable synthetic ID for that correlated sequence so later tool/stop events reach the same row.

Preserve Claude rows, labels, names, helpers, waiting cards, result handling, unknown-stop behavior, and renderer/tmux code.

## Verification

Feed actual Copilot-shaped lifecycle JSON to the hook and inspect folded/rendered state. Cover a head launch, nested helper, alternate/nested ID, identifier-less callback, FIFO matching, and existing Claude/helper/card fixtures.
