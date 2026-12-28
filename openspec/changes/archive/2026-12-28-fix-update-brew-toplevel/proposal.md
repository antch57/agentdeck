# Proposal

## Why

On a Homebrew install, `bin/update` treats Homebrew's own git repository as AgentDeck's checkout. On Apple silicon the keg lives at `/opt/homebrew/Cellar/agentdeck/<version>/libexec`. That folder sits inside `/opt/homebrew`, Homebrew's repo, where `Cellar` is gitignored. `git -C "$HOME_DIR" rev-parse --show-toplevel` succeeds there, so step 1 fetches Homebrew's `main` and can fast-forward it. The launcher starts `bin/update --auto` by itself every week, so every Homebrew user hits this without asking. The installed 0.8.0 keg's `libexec/update.log` (2026-12-28 11:22) shows `source: up to date (main)`, and that `main` was Homebrew's.

## What Changes

- `bin/update` step 1 runs the source update only when git's toplevel is the same directory as `HOME_DIR` (AgentDeck's own checkout). Otherwise, including when there is no git metadata at all, it runs no git command that writes, prints one `source:` line that names `brew upgrade antch57/tap/agentdeck`, and carries on to steps 2 to 5.
- No change to `agentdeck.py`, the formula, packaging or docs. `docs/install.md` already says `agentdeck update` is for source clones.

Out of scope: making the test suite pass from a Homebrew keg. The 3 tests that read `README.md` and the 2 raw-Cellar-path tests are dropped by decision, so on Homebrew the update still stops at its tests step.

## Capabilities

### New Capabilities

- `self-update`: what `agentdeck update` (`bin/update`) may touch, and when, so that it updates only AgentDeck's own checkout.

### Modified Capabilities

None.

## Impact

- `bin/update`: the step 1 condition, its fallback message, and the header comment's step 1 line.
- `tests/test_agentdeck.py`: new tests for step 1.
- Users: on a Homebrew install the weekly update no longer touches `/opt/homebrew`. It prints a `source:` line pointing at `brew upgrade`. On a source clone nothing changes.
- Risk: low. Updating a source clone takes the same path as before. The only new outcome is a skip when the toplevel is not `HOME_DIR`.
