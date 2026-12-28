# Fix the semantic release workflow

## Problem

Two failures keep the release pipeline from running end to end without a human:

1. **Release branch creation is not safe for concurrent or repeated runs (ledger L2).**
   `semantic-version.yml` checks `git ls-remote` for `chore/release-v$VERSION` and then
   either reuses the remote branch as-is or builds a new one and runs a plain
   `git push --set-upstream`. A branch that already exists (left by a failed run, a
   closed release PR such as #3 `chore/release-v0.2.2`, or a concurrent writer between
   the check and the push) makes the push fail with `! [rejected] ... (non-fast-forward)`
   (run 50263660772, 2026-12-18). The reuse path added in 5c9b8ac also reopens a PR from
   whatever stale commit the old branch holds, and a concurrent `gh pr create` can fail
   because the PR already exists.
2. **A failed release dispatch leaves no recovery path (ledger L10).**
   `tag-release.yml` used to grant only `contents: write`, so the dispatch of
   `release.yml` failed with `HTTP 403: Resource not accessible by integration` (run
   50582649575, 2026-12-20) and v0.3.0 had to be released manually. That 403 is already
   fixed on `main` by bb70131 (`actions: write` is present). What remains is that any
   future dispatch failure leaves a pushed tag with no release and no hint how to start
   it. The dispatch is required because a tag pushed with `GITHUB_TOKEN` does not trigger
   the tag `push` event in `release.yml`.

## Proposed change

- Move the "Create release branch and pull request" logic out of inline YAML into a
  small, testable script, `scripts/release_branch.sh`, called by `semantic-version.yml`.
- The script always rebuilds the release branch from current `origin/main` plus the
  version bump commit, and publishes it with
  `git push --force-with-lease=refs/heads/<branch>:<observed-sha>` (empty expected value
  when the branch did not exist). A branch with no open PR is treated as stale and is
  replaced; a branch with an open PR is left untouched.
- When the lease push is rejected (another writer got there first) or `gh pr create`
  reports an existing PR, the script re-checks for an open release PR and exits 0 if one
  exists; otherwise it fails with a clear `::error::` message.
- Keep `actions: write` in `tag-release.yml` (already on `main` via bb70131; now covered
  by a test) and, on a dispatch failure, print the exact manual recovery command.
- Update the string-assertion tests in `tests/test_package.py` and add behavioral tests
  that run the script against temporary git repositories with a stubbed `gh`.

## Scope

- `.github/workflows/semantic-version.yml`, `.github/workflows/tag-release.yml`,
  new `scripts/release_branch.sh`, `tests/test_package.py`, and the `bash -n` list in
  `ci.yml`/`release.yml` for the new script.

## Out of scope

- Closing or superseding release PRs for older versions (for example an open
  `chore/release-v0.2.2` PR when v0.3.0 is planned).
- Deleting old `chore/release-v*` branches (`v0.1.1`, `v0.2.2`, `v0.3.0` exist today).
- The duplicated `--dry-run` branches in the "Plan or apply" step, the Homebrew job,
  and whether dispatched releases run the test suite (2362ff7).
- Switching to a PAT or GitHub App token.
