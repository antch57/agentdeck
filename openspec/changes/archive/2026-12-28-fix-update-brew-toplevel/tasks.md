# Tasks

Branch `fix/update-brew-toplevel` from current `main`. One build job, one commit, test first. Only two tracked files change: `bin/update` and `tests/test_agentdeck.py`.

Out of scope: keg test-suite fixes (README-optional doc tests, the two raw-path tests, a fake-keg proof), dropped by decision.

## 1. Source step updates only AgentDeck's own checkout

- [x] 1.1 In `tests/test_agentdeck.py`, add a test class (for example `UpdateSourceStepTest`, next to `UsagePaneTest`). It takes step 1 out of `bin/update` (design decision 3) and covers the four scenarios in specs/self-update/spec.md: keg-like folder inside an outer repo, no git metadata, clean checkout behind origin, checkout with local changes. Verify: run `python3 -m unittest tests.test_agentdeck.UpdateSourceStepTest` and watch two tests fail. The keg test must fail because the outer repo's `HEAD` moved or `FETCH_HEAD` appeared. The no-git test must fail because its `source:` line lacks `brew upgrade antch57/tap/agentdeck`. The two checkout tests pass already, as regression guards.
- [x] 1.2 In `bin/update` step 1, gate on the toplevel being the same directory as `HOME_DIR` (`-ef`, design decision 1). Give the fallback branch the new `source:` line naming `brew upgrade antch57/tap/agentdeck` (decision 2), and update the header comment's step 1 line to match. Verify: `python3 -m unittest tests.test_agentdeck.UpdateSourceStepTest tests.test_agentdeck.UsagePaneTest` passes, and `bash -n bin/update` exits 0.
- [x] 1.3 Commit as `fix(update): skip source step when not in AgentDeck's own checkout`. Verify: `git show --stat HEAD` lists only `bin/update` and `tests/test_agentdeck.py`. The full suite (`env -u AGENTDECK_HARNESS python3 -m unittest discover -s tests -p 'test_*.py'`) reports 605 plus the new tests, OK. The CI `bash -n` line from `.github/workflows/ci.yml` exits 0.

## Workflow follow-up

- Run `superpowers:requesting-code-review` and fix Critical and Important findings before the PR; the PR waits for the user's yes.
- After merge and release, archive the change (`openspec archive fix-update-brew-toplevel`), which creates `openspec/specs/self-update/spec.md`.
