# Design

## Context

See proposal.md (Why) for the problem. Facts that shape the approach:

- `bin/update` sets `HOME_DIR="$(cd -P "$(dirname "$0")/.." && pwd)"`, which follows symlinks. Run as `/opt/homebrew/bin/agentdeck update`, it resolves to `/opt/homebrew/Cellar/agentdeck/<version>/libexec`.
- On Apple silicon, `/opt/homebrew` is Homebrew's git repo, and `Cellar` is ignored there by `.gitignore:2:/*`. `git -C <keg>/libexec rev-parse --show-toplevel` prints `/opt/homebrew` (checked on the installed 0.8.0 keg).
- Step 1's `else` branch (`source: checkout metadata unavailable; ...`) only runs when there is no git repo at all. No test or doc refers to that string (grep of `docs/`, `README.md`, `bin/`, `tests/`).
- Precedent: `UsagePaneTest.test_update_pane_reload_against_fake_tmux` in `tests/test_agentdeck.py` takes one block out of `bin/update` by regex and runs it in `bash -c`.

## Goals / Non-Goals

**Goals:**
- Step 1 never writes to a repository other than AgentDeck's own checkout.

**Non-Goals:**
- Making the test suite pass from a Homebrew keg (out of scope by decision; on Homebrew the update still stops at step 4).
- Making `agentdeck update` upgrade a Homebrew install (it does not run `brew upgrade agentdeck`).
- Stopping the weekly `--auto` run on Homebrew installs.
- Changing the formula, packaging, docs, or anything in `/opt/homebrew`.

## Decisions

1. **Gate on "toplevel is the same directory as `HOME_DIR`", tested with `-ef`.** Capture `git -C "$HOME_DIR" rev-parse --show-toplevel` into a variable, require it to be non-empty, and require `[ "$top" -ef "$HOME_DIR" ]`. `-ef` compares device and inode, so it holds across `/tmp` and `/private/tmp`, symlinked parents, and case differences on APFS, where string equality could wrongly skip a real checkout.
   - Rejected: "toplevel contains `agentdeck.py`". When the toplevel is `HOME_DIR`, that adds nothing. Otherwise it would accept an outer repo that happens to be another AgentDeck clone.
   - Rejected: "skip when `HOME_DIR` contains `/Cellar/`". It is Homebrew-specific and misses AgentDeck living inside any other repo.
2. **One skip line for both "no git" and "someone else's repo".** The existing `else` branch gets the new message, for example `source: not an AgentDeck git checkout; kept the current source (Homebrew: brew upgrade antch57/tap/agentdeck)`. It stays a `say`, not a `fail`, and `--auto` sends no desktop notification for it. The build picks the exact wording, but it must start with `source:` and contain `brew upgrade antch57/tap/agentdeck` (spec).
3. **Test step 1 the way the tmux reload is tested.** Take the block from `# 1. AgentDeck source` up to the first column-0 `fi` with a regex such as `\n(# 1\. AgentDeck source.*?\nfi)\n` (the inner `fi`s are indented). Run it in `bash -c` with stub `say` and `fail` and `HOME_DIR=<temp folder>`.
   - Use real `git` on temp repos, with a bare `origin.git` and a second clone to push the newer commit.
   - Isolate git from the machine: set `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, author and committer env vars, and `GIT_CEILING_DIRECTORIES=<temp root>`, and init with `-b main`.
   - Resolve the temp root, because macOS temp paths sit behind a `/var` symlink.
   - The keg scenario must fail on today's `bin/update` (the outer `HEAD` moves).

## Risks / Trade-offs

- [A real checkout reached through a path git reports differently gets skipped by mistake] → `-ef` compares inodes, not strings. The checkout scenario runs under a resolved temp root.
- [The step 1 regex matches the wrong span after a later edit] → The tests assert on step 1's own `source:` output, so a wrong span fails loudly. `test_scripts_parse` still runs `bash -n` on `bin/update`.
- [Homebrew updates still stop at the tests step] → Accepted by decision (see Non-Goals). The user can rely on `brew upgrade` for Homebrew installs.

## Migration Plan

None. The change ships in the next release. To roll back, revert the commit.
