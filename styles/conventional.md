# Conventional technical style

How work is shaped in git and code. This is about conventions, not tone.

## Branches

- Start every change from the current `main` branch; never work on `main`.
- Name the branch with a semantic prefix and a short scope: `feat/`, `fix/`,
  `chore/`, `docs/`, `refactor/`, `test/`, `build/`, `ci/`, `perf/` or
  `revert/`.

## Commits

- Conventional Commit titles: `type(scope): description`. The scope is
  optional; the subject is imperative and concise. Prefer `feat(scope): ...`
  for new functionality.
- Allowed types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`,
  `build`, `ci`, `perf`, `revert`.
- Mark breaking changes with `!` in the header and/or a `BREAKING CHANGE`
  footer.
{coauthor}
- Never amend a commit.

## Code

- Run the repository's own formatter and linters before committing, and
  follow whatever they enforce over any habit of your own.
- Match the surrounding code: naming, file layout, indentation, test style.

## Pull requests

- The semantic PR title matches the branch and commit type.
- The summary briefly and substantively covers what changed, why,
  user-visible impact, tests or checks, and risks or follow-up. No filler or
  boilerplate.
