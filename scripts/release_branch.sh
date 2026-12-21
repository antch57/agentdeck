#!/usr/bin/env bash
# Create or refresh the release branch chore/release-v$VERSION and open its PR.
#
# The branch is always rebuilt from current origin/main plus one version bump
# commit, then pushed with a force-with-lease that expects the remote tip seen
# earlier in this run. A branch with an open PR is left alone; a branch with no
# open PR is stale and is replaced. Lost races with another writer end in
# success when an open release PR exists, and in a clear error otherwise.
#
# Env: VERSION, BUMP, PREVIOUS_TAG (from the "Plan or apply" step), GH_TOKEN.
# RELEASE_APPLY_CMD overrides the manifest update command (tests only).
set -euo pipefail

: "${VERSION:?VERSION is required}"
BUMP="${BUMP:-}"
PREVIOUS_TAG="${PREVIOUS_TAG:-}"
apply_cmd="${RELEASE_APPLY_CMD:-python3 scripts/release_version.py --apply}"
branch="chore/release-v$VERSION"

open_pr_count() {
  local count
  if ! count=$(gh pr list --head "$branch" --state open --json number --jq length); then
    echo "Failed to query release PR $branch." >&2
    return 1
  fi
  printf '%s\n' "${count:-0}"
}

if ! pr_count=$(open_pr_count); then
  exit 1
fi
if [ "$pr_count" -gt 0 ]; then
  echo "Release PR $branch already exists."
  exit 0
fi

if ! branch_ref=$(git ls-remote --heads origin "refs/heads/$branch"); then
  echo "Failed to query remote release branch $branch." >&2
  exit 1
fi
remote_sha="${branch_ref%%[[:space:]]*}"

if ! git fetch origin main; then
  echo "Failed to fetch origin/main." >&2
  exit 1
fi
git switch -C "$branch" origin/main
bash -c "$apply_cmd"
# The version was planned at the trigger commit; origin/main may have moved
# since, so the apply step can land on another version or find no bump at all.
# Never push that. A GitHub re-run reuses the same commit and fails the same
# way, so point at the next run on main or a manual dispatch instead.
if ! python3 scripts/package.py --check --tag "v$VERSION"; then
  echo "::error::Manifests do not match v$VERSION: main moved since planning. Nothing was pushed; the next run on main, or a manual dispatch with dry_run=false, will create it."
  exit 1
fi
git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add plugin.json .claude-plugin/plugin.json .claude-plugin/marketplace.json .github/plugin/marketplace.json
git commit -m "chore(release): v$VERSION"

if [ -n "$remote_sha" ]; then
  echo "::notice::Replacing stale $branch ($remote_sha)"
fi
if ! git push --force-with-lease="refs/heads/$branch:$remote_sha" origin "HEAD:refs/heads/$branch"; then
  if pr_count=$(open_pr_count) && [ "$pr_count" -gt 0 ]; then
    echo "Release PR $branch already exists; another run already opened it."
    exit 0
  fi
  echo "::error::Push of $branch was rejected: another writer moved it, or see the git error above; re-run the workflow if it was a race."
  exit 1
fi

if ! gh pr create --base main --head "$branch" \
  --title "chore(release): v$VERSION" \
  --body "Prepare v$VERSION ($BUMP bump) from $PREVIOUS_TAG.

Updates all package manifests to v$VERSION. Merge this PR to allow the
controlled tag workflow to create v$VERSION and trigger the release workflow."; then
  if pr_count=$(open_pr_count) && [ "$pr_count" -gt 0 ]; then
    echo "Release PR $branch already exists; another run already opened it."
    exit 0
  fi
  echo "::error::Failed to create release PR for $branch."
  exit 1
fi
