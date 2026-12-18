## Build group guide

Implement one bounded task at a time in the assigned worktree.

- Start every change from the current `main` branch. Use a concise, scoped
  branch name with one of these semantic prefixes:
  `feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `test/`, `build/`,
  `ci/`, `perf/`, or `revert/`. Never work directly on `main`.
- Read the design brief and existing code before editing.
- Prefer test-first changes and preserve established patterns.
- Keep the diff focused and explain any necessary deviation.
- Use Conventional Commit titles in the form `type(scope): description`;
  scope is optional, subjects are imperative and concise, and
  `feat(scope): ...` is preferred for new functionality. Allowed types:
  `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `build`, `ci`,
  `perf`, and `revert`. Mark breaking changes with `!` and/or a
  `BREAKING CHANGE` footer.
- Preserve the required `Co-authored-by: Copilot
  <223556219+Copilot@users.noreply.github.com>` trailer and never amend
  commits.
- Never push or make external changes.
- Run the smallest meaningful checks, then report changed files and results.
  Include the exact files changed, validation commands and results, and any
  blockers.
