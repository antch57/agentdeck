## Purpose

Give every build a worktree that `agentdeck.py setup` can create and the guard lets sub-agents write to, whether the client workspace holds `projects/<p>/repos/<repo>` clones or is itself the repo checkout.

## ADDED Requirements

### Requirement: Setup uses the standard clone when it exists

`agentdeck.py setup <client> <project> <repo> <branch> [<base>]` SHALL use `<workspace>/projects/<project>/repos/<repo>` as the main checkout when that directory exists, and SHALL create the worktree at `<workspace>/projects/<project>/worktrees/<repo>/<branch>`.

#### Scenario: Standard layout is unchanged
- **GIVEN** a git repo at `<ws>/projects/p1/repos/api`
- **WHEN** `agentdeck.py setup acme p1 api feat/x` runs
- **THEN** it prints `<ws>/projects/p1/worktrees/api/feat/x` and that directory is a worktree on branch `feat/x`

### Requirement: Setup works when the workspace is the repo

When `<workspace>/projects/<project>/repos/<repo>` does not exist and the workspace itself is the top level of a git checkout named `<repo>`, `setup` SHALL use the workspace as the main checkout, create the worktree at `<workspace>/projects/<project>/worktrees/<repo>/<branch>`, and add `/projects/` to that checkout's `.git/info/exclude` once.

#### Scenario: Workspace-is-repo creates the worktree
- **GIVEN** the client workspace `<ws>` is a git checkout whose folder is named `agentdeck`, with no `projects/agentdeck/repos/agentdeck`
- **WHEN** `agentdeck.py setup <client> agentdeck agentdeck fix/x main` runs
- **THEN** it prints `<ws>/projects/agentdeck/worktrees/agentdeck/fix/x` and that directory is a worktree on branch `fix/x`

#### Scenario: Worktree folder does not show as untracked
- **GIVEN** setup has run in a workspace that is the repo
- **WHEN** `git -C <ws> status --porcelain` runs
- **THEN** no line names `projects/`

#### Scenario: Exclude entry is added once
- **GIVEN** setup has run twice in a workspace that is the repo, for two branches
- **WHEN** `<ws>/.git/info/exclude` is read
- **THEN** it contains the line `/projects/` exactly once

#### Scenario: Sub-agent may write in that worktree
- **GIVEN** a worktree created by setup in a workspace that is the repo
- **WHEN** a sub-agent edits a file inside it
- **THEN** the hook does not deny it

### Requirement: Setup fails clearly when no checkout is found

When neither the standard clone nor a workspace-is-repo checkout exists, `setup` SHALL exit non-zero with a message naming both paths it tried and SHALL create no directories.

#### Scenario: No checkout found
- **GIVEN** a workspace with no `projects/p1/repos/api` that is not a git checkout named `api`
- **WHEN** `agentdeck.py setup acme p1 api feat/x` runs
- **THEN** it exits non-zero, its message names `<ws>/projects/p1/repos/api` and `<ws>`, and `<ws>/projects/p1/worktrees` does not exist

### Requirement: Sub-agent writes stay within worktrees, change folders and temp dirs

Sub-agent file writes SHALL be allowed only under `<workspace>/projects/<p>/worktrees/`, under an `openspec/changes/<change>/` folder inside the workspace, or in a temp directory. Other paths, including a repo-level `.worktrees/` folder, SHALL be denied.

#### Scenario: Repo-level .worktrees is denied
- **WHEN** a sub-agent edits `<ws>/.worktrees/fix-x/agentdeck.py`
- **THEN** the hook denies it with reason `writing outside the subagent member's worktree`

#### Scenario: Change folder in the workspace-is-repo checkout is allowed
- **WHEN** a sub-agent writes `<ws>/openspec/changes/c/tasks.md`
- **THEN** the hook does not deny it
