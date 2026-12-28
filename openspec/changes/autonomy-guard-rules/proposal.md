# Proposal: autonomy-guard-rules

## Why

AgentDeck's PreToolUse guard matches raw command text, so harmless work gets blocked or asked about: local commits whose message mentions `gh workflow run`, ledger notes and feedback that mention `brew upgrade` or `git push`, and pushes to a local bare repo in a test. When the user wants to say yes in advance ("if reviews are clean: push, open the PR to main, merge if checks pass, then upgrade the local install"), there is nowhere to record it. AgentDeck asks again for every command, and a "yes" on a blocked card only clears the card. The user wants more autonomy, and the real outside-the-machine boundaries must stay in place.

## What Changes

- The guard reads Bash commands as shell. It matches the programs that actually run (argv), including `git -C`, `env`, `sudo`, `cd … &&` chains, pipes, `$(…)`, backticks and `bash -c`. It ignores quoted data, heredoc bodies and commit-message text. A command that cannot be parsed falls back to today's text match, so the guard still fails closed.
- `git push` to a local path or `file://` URL, or to a named remote whose URL is local, is allowed for sub-agents and the head alike. Pushes to network remotes stay guarded, even from a temp working directory.
- Writes into the client's AgentDeck state (events, grants, ledger) are protected: the head is asked and sub-agents are denied, unless the write goes through `agentdeck.py` itself. Reading AgentDeck's own files no longer asks; only writing to them does.
- `agentdeck.py setup` works when the client workspace is the repo checkout itself, which is how this client is laid out.
- ALLOW cards for blocked sub-agent actions: identical blocks share one card, cards expire, the wording says what a reply really does, and "N yes" on a Bash block authorizes one replay by the head (`agentdeck.py replay`).
- **New: scoped grants.** The head proposes a grant: repo, actions, branch pattern, base, conditions, expiry, one-time or standing. The grant becomes active only when the user replies yes in their own prompt. While it is live, the head's matching actions go through without asking, and each use is written to an audit log. The board shows live grants. The user can revoke any grant at any time. Grants never apply to sub-agents.
- A fixed list of actions is never grantable and always needs a fresh yes: AWS changes, deleting data (branches, worktrees, hard resets, clean, repo or release deletes), force-push, deleting a remote branch, pushing straight to the base branch, `gh pr merge --admin`, raw `gh api` writes, migrations and infrastructure changes, connector (MCP) writes, editing AgentDeck's own files or state, and any repo the grant does not name.
- **Blocked owners are a hard deny (slice 1).** Any action on a repo whose owner is in `blocked_owners` is denied for the head and sub-agents alike: pushes, PRs, merges, issues and comments, releases, `gh api` writes, and the reads the guard can tell apart. There is no card, no prompt and no replay, and no yes or grant overrides it. For this user that means work orgs (`fluentstream`, `fluentstream-sandbox`); this matches the global rule that work orgs are fully blocked.
- **Grants are for allowed owners only.** A grant may name only a repo whose owner is in `grant_owners` and not in `blocked_owners`. That list defaults to empty, so no grants are possible until it is set; for this user it will hold `antch57`. Owners on neither list (other personal orgs or accounts) keep the one-time per-action prompt and are never grantable. The hook re-checks owners at every use.
- New settings: `guard_shell_parser` (default on; off brings back the text match), `grants` (default on), `grant_owners` (default `[]`), `blocked_owners` (default `[]`), `allow_card_hours` (default 24).

## Capabilities

### New Capabilities

- `guard-command-parsing`: how the guard decides what a Bash command does, from parsed invocations rather than raw text, including the local-push exemption and protection of AgentDeck state.
- `subagent-worktrees`: where `agentdeck.py setup` puts build worktrees and which paths sub-agents may write, including a workspace that is itself the repo.
- `allow-cards`: how blocked sub-agent actions appear as cards, how they are deduplicated and expired, and what a reply does.
- `scoped-grants`: the user's durable, scoped go-ahead for head actions. Covers proposing, activating, using, auditing, expiring and revoking a grant, plus the actions no grant can cover.

### Modified Capabilities

- `settings`: the guard's keys (`guard_shell_parser`, `blocked_owners`, `grant_owners`, `grants`, `allow_card_hours`) are schema keys set in files only, with no flag; `config` shows the `blocked_owners` union (task 1.8).

## Impact

- Code: `agentdeck.py`. The guard section (`BASH_BLOCKS`, `gh_write()`, `AWS_OP`, `guard()`, `HEAD_ASKS`, `head_needs_yes()`, `edits_agentdeck()`), the hook (`handle_hook()`), cards (`fold()` blocked branch, `card_sections()`, `clear_response_cards()`), `setup_worktree()`, the board (`render_board()`), `summary`, and new `grant` and `replay` subcommands.
- State: a new `clients/<client>/state/grants.jsonl`. `blocked` events gain `cwd` and `action_key` fields. Existing logs keep working.
- Docs: `AGENTDECK.md` (how the head proposes and uses grants, card replies) and `README.md` (settings table, guard section).
- Depends on `fix/subagent-pane` (head calls under Claude no longer attributed to sub-agents) being merged first. Grants key off positive head identification.
- No new dependencies (standard library `shlex` only).
