# Design: fix-release-workflow

## Intent

A merge to `main` with release-worthy Conventional Commits should produce exactly one
open `chore(release): vX.Y.Z` PR, whatever state the remote branch is in and however
many runs overlap; merging that PR should tag and publish the release with no manual
step.

## Current behavior (evidence)

- `semantic-version.yml` job `version` runs under `concurrency: semantic-version-main`
  (`cancel-in-progress: false`). That serializes runs of this workflow, but does not
  protect against a branch left behind by an earlier run, a closed PR, or a human push.
- Step "Create release branch and pull request": open PR exists -> exit 0; remote branch
  exists -> track it and only validate (`package.py --tag`); otherwise branch from
  `origin/main`, `release_version.py --apply`, commit, `git push --set-upstream`, then
  `gh pr create` unconditionally.
- Run 50263660772 failed on `git push`: `[rejected] chore/release-v0.2.0 (non-fast-forward)`.
- `tag-release.yml` had `permissions: contents: write` only when run 50582649575 failed at
  "Dispatch release workflow": `could not create workflow dispatch event: HTTP 403`.
  That 403 is fixed on `main` by bb70131, which added `actions: write`; this change only
  pins it with a test and adds the manual-recovery error for any other dispatch failure.
- GitHub does not start new runs for events caused by `GITHUB_TOKEN`, except
  `workflow_dispatch` and `repository_dispatch`; the dispatch needs `actions: write`.

## Approaches considered

1. **Rebuild from main and push with an explicit lease (chosen).** Always create the
   branch fresh from `origin/main`, then `git push --force-with-lease=<ref>:<sha seen>`.
   Stale branches are replaced deterministically, a concurrent writer is detected by the
   lease instead of clobbered, and the PR always reflects current `main`. Trade-off:
   commits someone pushed by hand to a release branch *with no open PR* are discarded.
2. **Reuse the existing branch, rebase it onto main.** Keeps manual commits but needs
   conflict handling on manifest files and still needs a lease for the race. More code,
   more failure modes, no current need for manual commits on release branches.
3. **Unique branch per run (`chore/release-vX.Y.Z-<run_id>`).** No collisions, but it
   breaks `tag-release.yml`'s `chore/release-v` -> tag mapping and piles up duplicate
   PRs and branches.

Approach 1 fits how release branches are used today (bot-owned, one commit).

## Design

### `scripts/release_branch.sh`

Bash, `set -euo pipefail`. Inputs from env: `VERSION`, `BUMP`, `PREVIOUS_TAG`
(same names the step uses today). Run from the repo root on the Actions runner.

1. `branch="chore/release-v$VERSION"`.
2. `open_pr_count` helper: `gh pr list --head "$branch" --state open --json number --jq length`;
   a failing query exits non-zero with "Failed to query release PR".
   If > 0: print "Release PR $branch already exists." and exit 0.
3. Record the remote tip: `git ls-remote --heads origin "refs/heads/$branch"`, take the
   SHA or empty; a failing query exits non-zero ("Failed to query remote release branch").
4. `git fetch origin main` (fail: "Failed to fetch origin/main"),
   `git switch -C "$branch" origin/main`, run the apply command
   (default `python3 scripts/release_version.py --apply`, overridable by
   `RELEASE_APPLY_CMD` for tests only), then check
   `python3 scripts/package.py --check --tag "v$VERSION"`. The version was planned at
   the trigger commit and `origin/main` may have moved since, so the apply step can
   land on another version or find no bump at all. On a mismatch print
   `::error::Manifests do not match v$VERSION: main moved since planning. Nothing was
   pushed; the next run on main, or a manual dispatch with dry_run=false, will create
   it.` and exit 1 without committing or pushing (a GitHub re-run reuses the same
   `github.sha` and would fail the same way). Otherwise configure the bot identity,
   `git add` the four manifests, `git commit -m "chore(release): v$VERSION"`.
5. If the remote tip was non-empty, log `::notice::Replacing stale $branch (<sha>)`, then
   `git push --force-with-lease="refs/heads/$branch:$remote_sha" origin "HEAD:refs/heads/$branch"`.
6. If the push fails: re-run the open-PR check; if a PR now exists exit 0
   ("Release PR $branch already exists; another run already opened it."); else
   `::error::Push of $branch was rejected: another writer moved it, or see the git
   error above; re-run the workflow if it was a race.` and exit 1.
7. `gh pr create` with the existing title and body. If it fails: re-run the open-PR
   check; exit 0 if a PR exists, else `::error::Failed to create release PR for
   $branch.` and exit 1, with the `gh` error shown above it.

`semantic-version.yml` keeps its triggers, `if:` guards, permissions and concurrency;
the step body becomes `bash scripts/release_branch.sh` with the same env.

### `tag-release.yml`

- `permissions: contents: write` + `actions: write`.
- "Dispatch release workflow": on failure print
  `gh workflow run release.yml --repo "$GITHUB_REPOSITORY" --ref "$RELEASE_TAG" -f release_tag="$RELEASE_TAG"`;
  on failure print
  `::error::Could not dispatch release.yml for $RELEASE_TAG. The tag exists but the release did not start. Start it manually: gh workflow run release.yml --repo $GITHUB_REPOSITORY --ref $RELEASE_TAG -f release_tag=$RELEASE_TAG`
  and exit 1. Re-running the failed job stays safe: the tag step exits 0 when the tag
  exists and the dispatch runs again (`release.yml` is retry-safe since 5c9b8ac).

### Tests

- Behavioral (`tests/test_package.py` or a new `tests/test_release_branch.py`): build a
  temporary bare `origin` and a clone with a `main` commit, put a stub `gh` first on
  `PATH` that reads its answers from files/env and logs calls, set
  `RELEASE_APPLY_CMD` to a command that edits a manifest, then run the script for:
  branch absent; stale branch present with no PR; open PR present; lease rejected
  (branch moved after the ls-remote, simulated by the stub or a pre-push hook);
  `gh pr create` failing with a PR that now exists; `gh pr list` failing.
- String assertions: replace the three tests pinned to the old inline step
  (`reuses_existing_release_branch`, `fails_remote_branch_query`,
  `fails_release_pr_query`) with ones that check the workflow calls the script; add an
  assertion that `tag-release.yml` grants `actions: write`.

## Left to the builder

Exact stub mechanics for `gh`, message wording beyond the strings above, and whether
the behavioral tests live in `test_package.py` or a new file.
