# Build brief: fix-update-brew-toplevel

## Objective

`bin/update` step 1 must fetch and merge only when git's toplevel is `HOME_DIR` itself. On a Homebrew keg it currently fetches, and can fast-forward, `/opt/homebrew`. Otherwise it skips with one `source:` line naming `brew upgrade antch57/tap/agentdeck`.

Out of scope: making the suite pass from a Homebrew keg (README-less and raw-path tests), dropped by decision.

## Test

- Full suite: `env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests -p 'test_*.py'`. Baseline on `main` 094e904 (v0.8.0): 605 tests, OK, ~77s.
- One class: `python3 -m unittest tests.test_agentdeck.UsagePaneTest` (swap in the class you touch).
- Shell check (from CI): `bash -n install.sh uninstall.sh bin/agentdeck bin/update bin/make-notifier hooks/agentdeck-hook.sh scripts/release_branch.sh`.

## House style

- Branch `fix/update-brew-toplevel` from current `main`. One commit: `fix(update): skip source step when not in AgentDeck's own checkout`. Keep the harness's `Co-Authored-By` trailer. Never amend. Never stage `openspec/`.
- Python 3, four-space indent, standard library only, `unittest`. Tests live in the one file `tests/test_agentdeck.py`, with `HERE`/`AGENTDECK` at the top.
- Bash in `bin/update`: two-space indent, `say` for progress, `fail` to stop, and a `# N. ...` comment heading each step.
- No linter or formatter is configured. CI runs the suite, `bash -n`, a JSON parse and `scripts/package.py --check`.

## Key files

- `bin/update`: header comment lines 2-8. Step 1 runs from `# 1. AgentDeck source` (line 21) to the column-0 `fi` (line 50). The `else` message on line 49 gets replaced.
- `tests/test_agentdeck.py` `UsagePaneTest.test_update_pane_reload_against_fake_tmux`: the pattern for running one `bin/update` block in `bash -c`.
- `tests/test_agentdeck.py` `UsagePaneTest.test_scripts_parse`: `bash -n` on `bin/update`; keep it passing.

## Gotchas

- Git in tests: isolate with `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, author and committer env vars, `GIT_CEILING_DIRECTORIES=<tmp root>`, and `git init -b main` (git here is 2.98). Use `Path(tempdir).resolve()`, because macOS temp paths sit behind `/var -> /private/var`.
- Never run the real `bin/update` in tests. It calls `brew`, `tmux` and `make-notifier`, and it reloads live panes. Run only the step 1 block you took out.
- Do not touch `/opt/homebrew` or the installed keg.
- AgentDeck's guard may block shell lines here. `python3 -m unittest tests.test_agentdeck 2>&1` was refused as "running agentdeck.py 2" (feedback #53). Leaving out the `2>&1` avoids it. Write targets given as `$VAR` words are denied, so use literal absolute paths. If you are blocked, do not work around it: put the exact command in your report.
