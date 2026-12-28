# Fix Copilot subagent lifecycle correlation

## Problem

With Copilot, AgentDeck records `launch` and `sublaunch` events but the lifecycle payloads do not match the `agentId` shape expected by correlation. `fold()` therefore leaves queued launches unmaterialized and the sub-agent pane stays empty. The stale animation in an existing tmux session is operational state and is outside this change.

## Proposed change

Accept Copilot's actual identifier spelling and payload nesting while preserving the existing Claude path. Normalize identifiers at the hook boundary, extract launch IDs from Copilot response/event shapes, and deterministically correlate a queued launch when a lifecycle event omits a usable ID. Add focused Copilot fixtures and Claude/helper/card regressions.

## Scope

- Update lifecycle identifier extraction/correlation in `agentdeck.py`.
- Add tests for Copilot head launches, nested sublaunches, and lifecycle payloads.
- Preserve event-log semantics, rendering, and helper/card rules.

## Out of scope

- Removing or restarting tmux panes or sessions.
- Changing animation/stage runtime, harness commands, permissions, or integrations.
- Changing existing state logs.
