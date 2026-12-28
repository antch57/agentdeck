# Tasks

- [x] 1. Add `scripts/release_branch.sh` implementing the rebuild-from-main, force-with-lease push, open-PR re-check, and clear error messages from design.md; switch the "Create release branch and pull request" step in `.github/workflows/semantic-version.yml` to call it with the same env; add the script to the `bash -n` lists in `ci.yml` and `release.yml`.
- [x] 2. Add behavioral tests that run `scripts/release_branch.sh` against temporary git repositories with a stubbed `gh` for every scenario in "Release branch creation is idempotent and safe for concurrent runs"; replace the string-assertion tests pinned to the old inline step.
- [x] 3. Add `actions: write` to `.github/workflows/tag-release.yml`, add the manual-recovery error on dispatch failure, and add tests for both.
- [x] 4. Run the full suite and record the result in brief.md; confirm `bash -n` passes on all listed scripts.
