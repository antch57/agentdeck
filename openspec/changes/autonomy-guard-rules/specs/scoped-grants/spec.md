## Purpose

Let the user give AgentDeck's head one explicit, scoped and revocable go-ahead for a named sequence of outward actions on one repo, so the head can finish that work without asking per command, while every use is audited and the hard boundaries stay closed.

## ADDED Requirements

### Requirement: The head proposes a grant as a card

`agentdeck.py grant <client> propose` SHALL record a proposed grant with an id (G1, G2, …), one `owner/name` repo, actions from `push`, `pr`, `merge`, `workflow`, `install`, a branch glob (default `*`), a base (default `main`), free-text conditions, a mode (`once`, the default, or `standing`) and an expiry (default 24h, at most 7d). It SHALL add an ALLOW card that states every field in plain words.

#### Scenario: Proposal makes a card with every field
- **GIVEN** `grant_owners` is `["antch57"]` (as in every scenario of this capability unless stated)
- **WHEN** `agentdeck.py grant acme propose --repo antch57/agentdeck --actions push,pr,merge,install --branch 'fix/*' --when "reviews clean; checks pass"` runs
- **THEN** it prints `G1`, and an ALLOW card shows `antch57/agentdeck`, `push, pr, merge, install`, `fix/*`, `base main`, `once`, an expiry of 24h and `reviews clean; checks pass`

#### Scenario: Expiry above the cap is refused
- **WHEN** `agentdeck.py grant acme propose --repo antch57/agentdeck --actions push --expires 8d` runs
- **THEN** it exits non-zero and records no grant

#### Scenario: Unknown action is refused
- **WHEN** `agentdeck.py grant acme propose --repo antch57/agentdeck --actions push,deploy-prod` runs
- **THEN** it exits non-zero and records no grant

### Requirement: Grants name only repos of allowed owners

A grant SHALL name only a repo whose owner is listed in the `grant_owners` setting (built-in default: empty) and not listed in `blocked_owners` (blocked always wins; owners compare case-insensitively). `grant propose` SHALL refuse any other repo, and the hook SHALL re-check the owner at each use. Actions on an owner on neither list SHALL keep asking; blocked owners are denied (see `guard-command-parsing`).

#### Scenario: Allowed owner can be proposed
- **GIVEN** `grant_owners` is `["antch57"]`
- **WHEN** `agentdeck.py grant acme propose --repo antch57/agentdeck --actions push` runs
- **THEN** it prints `G1` and a grant card appears

#### Scenario: Work org is refused even if allowed
- **GIVEN** `grant_owners` is `["antch57", "fluentstream"]` and `blocked_owners` is `["fluentstream", "fluentstream-sandbox"]`
- **WHEN** `agentdeck.py grant acme propose --repo FluentStream/api --actions pr` runs
- **THEN** it exits non-zero naming the blocked owner and records no grant

#### Scenario: Unlisted owner is refused
- **GIVEN** `grant_owners` is `["antch57"]`
- **WHEN** `agentdeck.py grant acme propose --repo someone-else/tool --actions pr` runs
- **THEN** it exits non-zero and records no grant

#### Scenario: Empty allowlist refuses every grant
- **GIVEN** `grant_owners` is not set in any settings layer
- **WHEN** `agentdeck.py grant acme propose --repo antch57/agentdeck --actions push` runs
- **THEN** it exits non-zero and records no grant

#### Scenario: Owner dropped from the allowlist is re-checked at use
- **GIVEN** active grant G1 for `antch57/agentdeck` with actions `merge`, and `grant_owners` is then changed to `[]`
- **WHEN** the head runs `gh pr merge 12 -R antch57/agentdeck`
- **THEN** the hook returns `ask`

#### Scenario: Owner blocked after activation is denied at use
- **GIVEN** active grant G1 for `antch57/agentdeck` with actions `merge`, and `antch57` is then added to `blocked_owners`
- **WHEN** the head runs `gh pr merge 12 -R antch57/agentdeck`
- **THEN** the hook returns `deny`

#### Scenario: Unlisted owner's repo asks under a grant
- **GIVEN** active grant G1 for `antch57/agentdeck` with actions `pr`, and `blocked_owners` empty
- **WHEN** the head runs `gh pr create -R someone-else/tool --base main -H fix/x -t t -b b`
- **THEN** the hook returns `ask`

### Requirement: Only the user's own reply activates a grant

A proposed grant SHALL become active only when a UserPromptSubmit prompt answers its card number with yes. No `agentdeck.py` subcommand SHALL activate a grant. A no SHALL discard the proposal.

#### Scenario: Numbered yes activates
- **GIVEN** grant G1 proposed with card number 1
- **WHEN** the user prompt is `1 yes`
- **THEN** `agentdeck.py grant acme list` shows G1 as active

#### Scenario: Unanswered proposal grants nothing
- **GIVEN** grant G1 proposed and not answered
- **WHEN** the head runs a `gh pr create` that G1 would cover
- **THEN** the hook returns `ask`

#### Scenario: No discards the proposal
- **GIVEN** grant G1 proposed with card number 1
- **WHEN** the user prompt is `1 no`
- **THEN** G1 is not active and its card is gone

### Requirement: Head actions inside a live grant go through without asking

For a payload positively identified as the head, an action that would ask SHALL be allowed without asking when every guarded invocation in it is covered by one live grant: same repo, a listed action, a branch matching the glob, and the grant's base where it applies. Anything not resolvable SHALL ask.

#### Scenario: Push to a matching branch is allowed
- **GIVEN** active grant G1 for `antch57/agentdeck`, actions `push`, branch `fix/*`, and a repo whose `origin` is `git@github.com:antch57/agentdeck.git` on branch `fix/x`
- **WHEN** the head runs `git push -u origin fix/x` in that repo
- **THEN** the hook returns `allow` with a reason naming G1

#### Scenario: Branch outside the glob asks
- **GIVEN** active grant G1 with branch `fix/*`
- **WHEN** the head runs `git push origin feat/y` in that repo
- **THEN** the hook returns `ask`

#### Scenario: PR to the grant's base is allowed
- **GIVEN** active grant G1 for `antch57/agentdeck`, actions `pr`, base `main`, branch `fix/*`
- **WHEN** the head runs `gh pr create -R antch57/agentdeck --base main --head fix/x -t t -b b`
- **THEN** the hook returns `allow`

#### Scenario: PR to another base asks
- **GIVEN** active grant G1 with base `main`
- **WHEN** the head runs `gh pr create -R antch57/agentdeck --base release -H fix/x -t t -b b`
- **THEN** the hook returns `ask`

#### Scenario: Merge on the repo is allowed
- **GIVEN** active grant G1 for `antch57/agentdeck`, actions `merge`
- **WHEN** the head runs `gh pr merge 12 -R antch57/agentdeck --squash`
- **THEN** the hook returns `allow`

#### Scenario: Local install upgrade is allowed
- **GIVEN** active grant G1 with actions `install`
- **WHEN** the head runs `brew update && brew upgrade agentdeck`
- **THEN** the hook returns `allow`

#### Scenario: Other formula asks
- **GIVEN** active grant G1 with actions `install`
- **WHEN** the head runs `brew upgrade agentdeck jq`
- **THEN** the hook returns `ask`

#### Scenario: Another repo asks
- **GIVEN** active grant G1 for `antch57/agentdeck`, actions `pr`
- **WHEN** the head runs `gh pr create -R antch57/other --base main -H fix/x -t t -b b`
- **THEN** the hook returns `ask`

#### Scenario: Unresolvable remote asks
- **GIVEN** active grant G1 with actions `push`
- **WHEN** the head runs `git push origin fix/x` in a directory that is not a git repo
- **THEN** the hook returns `ask`

#### Scenario: Mixed command with an uncovered part asks
- **GIVEN** active grant G1 with actions `push` only
- **WHEN** the head runs `git push origin fix/x && gh pr create -R antch57/agentdeck --base main -t t -b b`
- **THEN** the hook returns `ask`

### Requirement: Sub-agents never use grants

A live grant SHALL NOT change any decision for a sub-agent payload or for a payload not positively identified as the head; in this version, Copilot head payloads keep asking.

#### Scenario: Sub-agent push stays denied under a grant
- **GIVEN** active grant G1 covering `git push origin fix/x`
- **WHEN** a sub-agent runs that command
- **THEN** the hook returns `deny`

#### Scenario: Copilot head is not covered
- **GIVEN** active grant G1 covering `gh pr merge 12 -R antch57/agentdeck`
- **WHEN** a Copilot-shaped head payload runs that command
- **THEN** the hook returns `ask`

### Requirement: Some actions are never grantable

These SHALL ask the head every time, live grant or not: AWS changes; branch or worktree deletion, `reset --hard`, `clean -f`; `gh repo delete|archive|rename|edit`, `gh release delete`, `gh api` writes; `git push` with force, mirror, delete, `--all`, `--tags`, a `+` or `:dst` refspec, or to the grant's base; `gh pr merge --admin`; migrations, infrastructure changes, package publishes; MCP writes; writes to AgentDeck's files or state.

#### Scenario: Force push asks under a grant
- **GIVEN** active grant G1 covering pushes to `fix/*`
- **WHEN** the head runs `git push --force-with-lease origin fix/x`
- **THEN** the hook returns `ask`

#### Scenario: Push to the base asks under a grant
- **GIVEN** active grant G1 for actions `push`, branch `*`, base `main`
- **WHEN** the head runs `git push origin main`
- **THEN** the hook returns `ask`

#### Scenario: Admin merge asks under a grant
- **GIVEN** active grant G1 for actions `merge`
- **WHEN** the head runs `gh pr merge 12 -R antch57/agentdeck --admin`
- **THEN** the hook returns `ask`

#### Scenario: AWS change asks under a grant
- **GIVEN** any active grant
- **WHEN** the head runs `aws s3 rm s3://b/k`
- **THEN** the hook returns `ask`

#### Scenario: Branch delete asks under a grant
- **GIVEN** any active grant
- **WHEN** the head runs `git -C repo branch -D fix/x`
- **THEN** the hook returns `ask`

#### Scenario: Grants file write asks under a grant
- **GIVEN** any active grant
- **WHEN** the head runs `echo x >> <client state dir>/grants.jsonl`
- **THEN** the hook returns `ask`

### Requirement: Once grants close after their actions are used

In `once` mode each listed action other than `push` SHALL be usable once; after every listed non-push action has been used the grant SHALL be consumed. `push` SHALL stay usable while the grant is live. A `standing` grant SHALL stay usable until it expires or is revoked.

#### Scenario: Second merge under a once grant asks
- **GIVEN** active `once` grant G1 for actions `pr, merge` whose `merge` was used once
- **WHEN** the head runs another `gh pr merge 13 -R antch57/agentdeck`
- **THEN** the hook returns `ask`

#### Scenario: Re-push under a once grant is allowed
- **GIVEN** active `once` grant G1 for actions `push, pr` whose `push` was used once
- **WHEN** the head runs a second matching `git push origin fix/x`
- **THEN** the hook returns `allow`

#### Scenario: Once grant is consumed
- **GIVEN** active `once` grant G1 for actions `push, merge`, whose `merge` was just used
- **WHEN** `agentdeck.py grant acme list` runs
- **THEN** G1 is not listed as active

#### Scenario: Standing grant allows repeat merges
- **GIVEN** active `standing` grant G1 for actions `merge`, whose `merge` was used once
- **WHEN** the head runs another `gh pr merge 13 -R antch57/agentdeck`
- **THEN** the hook returns `allow`

### Requirement: Grants expire and can be revoked

A grant past its expiry SHALL cover nothing. The user SHALL be able to revoke with the prompt `revoke G<n>` or `revoke grants`, and the head SHALL be able to revoke with `agentdeck.py grant <client> revoke G<n>|all`. A revoked grant SHALL cover nothing.

#### Scenario: Expired grant asks
- **GIVEN** grant G1 activated with expiry 1h, 2 hours ago
- **WHEN** the head runs a command G1 listed
- **THEN** the hook returns `ask`

#### Scenario: User revokes by prompt
- **GIVEN** active grant G1
- **WHEN** the user prompt is `revoke G1` and the head then runs a command G1 covered
- **THEN** the hook returns `ask`

#### Scenario: Head revokes by command
- **GIVEN** active grants G1 and G2
- **WHEN** `agentdeck.py grant acme revoke all` runs
- **THEN** `agentdeck.py grant acme list` shows no active grant

### Requirement: Grants can be switched off

Setting `grants` to `false` SHALL make `grant propose` refuse and SHALL make the hook ignore live grants. The default SHALL be `true`.

#### Scenario: Switched off, a live grant is ignored
- **GIVEN** active grant G1 covering `gh pr merge 12 -R antch57/agentdeck` and `grants` set to `false`
- **WHEN** the head runs that command
- **THEN** the hook returns `ask`

### Requirement: Every grant use is audited and shown

Each action allowed under a grant SHALL be logged with time, grant id, action, command and working directory. `agentdeck.py grant <client> log` SHALL print them, the board SHALL show each live grant with its uses and time left, and `agentdeck.py summary <client>` SHALL list grant uses.

#### Scenario: Use is logged
- **GIVEN** active grant G1 and the head's `gh pr merge 12 -R antch57/agentdeck` was allowed under it
- **WHEN** `agentdeck.py grant acme log G1` runs
- **THEN** it prints a line with the time, `G1`, `merge` and that command

#### Scenario: Board shows the live grant
- **GIVEN** active grant G1 for `antch57/agentdeck` with one push used
- **WHEN** the board is drawn
- **THEN** a Grants box shows `G1`, `antch57/agentdeck`, the time left and `push x1`

#### Scenario: Summary lists grant uses
- **GIVEN** the head merged PR 12 under grant G1
- **WHEN** `agentdeck.py summary acme` runs
- **THEN** its output includes a line naming G1 and the merge
