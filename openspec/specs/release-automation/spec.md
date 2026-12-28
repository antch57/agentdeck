# release-automation Specification

## Purpose

How the release workflows build release branches and dispatch the release build safely.

## Requirements

### Requirement: Release branch creation is idempotent and safe for concurrent runs

The semantic version workflow MUST publish `chore/release-v<version>` by rebuilding it from current `origin/main` plus one `chore(release): v<version>` commit and pushing with a force-with-lease that expects the remote tip observed earlier in the same run. It MUST NOT use an unconditional push or an unconditional force push.

#### Scenario: No release branch exists

- **GIVEN** no remote branch `chore/release-v1.2.3` and no open PR for it
- **WHEN** the release branch script runs with `VERSION=1.2.3`
- **THEN** the remote branch exists with `origin/main` as the parent of a single `chore(release): v1.2.3` commit
- **AND** `gh pr create` is called once with base `main` and head `chore/release-v1.2.3`
- **AND** the script exits 0.

#### Scenario: A stale release branch exists without an open PR

- **GIVEN** remote branch `chore/release-v1.2.3` points at an old commit that is not on current `main`, and no open PR uses it
- **WHEN** the release branch script runs with `VERSION=1.2.3`
- **THEN** the remote branch is replaced by a fresh commit on top of current `origin/main`
- **AND** no non-fast-forward error occurs
- **AND** a PR is created and the script exits 0.

#### Scenario: An open release PR already exists

- **GIVEN** an open PR with head `chore/release-v1.2.3`
- **WHEN** the release branch script runs with `VERSION=1.2.3`
- **THEN** the script reports that the release PR already exists and exits 0
- **AND** the remote branch is unchanged and `gh pr create` is not called.

#### Scenario: The version moved since planning

- **GIVEN** the workflow planned `VERSION=1.2.3`, but applying the bump on current `origin/main` writes a different version or no bump at all
- **WHEN** the release branch script checks the manifests against `v1.2.3`
- **THEN** it exits non-zero with an error saying the manifests do not match `v1.2.3` because main moved since planning, and that the next run on main or a manual dispatch with `dry_run=false` will create it
- **AND** nothing is pushed and `gh pr create` is not called.

#### Scenario: Another writer moves the branch during the run

- **GIVEN** the remote branch tip changes after the script records it and before its push
- **WHEN** the lease push is rejected
- **THEN** the remote branch keeps the other writer's commit
- **AND** the script exits 0 if an open release PR now exists, otherwise exits non-zero with an error naming the branch.

#### Scenario: PR creation races with another run

- **GIVEN** the push succeeds but `gh pr create` fails because an open PR for the branch now exists
- **WHEN** the script re-checks open PRs
- **THEN** it exits 0 without creating a second PR.

#### Scenario: GitHub queries fail

- **GIVEN** `gh pr list` or `git ls-remote` fails
- **WHEN** the script runs
- **THEN** it exits non-zero with "Failed to query release PR" or "Failed to query remote release branch"
- **AND** nothing is pushed.

### Requirement: Merged release PRs dispatch the release workflow

The tag workflow MUST hold `actions: write` in addition to `contents: write` so that `gh workflow run release.yml` with `GITHUB_TOKEN` succeeds after the release tag is pushed.

#### Scenario: Workflow permissions allow dispatch

- **GIVEN** `.github/workflows/tag-release.yml`
- **WHEN** its top-level `permissions` are read
- **THEN** they include `contents: write` and `actions: write`.

#### Scenario: Dispatch failure explains manual recovery

- **GIVEN** the "Dispatch release workflow" step's `gh workflow run` fails
- **WHEN** the step exits
- **THEN** it exits non-zero and prints the exact `gh workflow run release.yml --ref <tag> -f release_tag=<tag>` command for that tag.
