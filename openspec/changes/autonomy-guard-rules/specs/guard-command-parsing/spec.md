## Purpose

Decide what a Bash command does from the programs it actually runs, not from any text it contains, so AgentDeck guards real outside-the-machine actions without blocking local work.

## ADDED Requirements

### Requirement: Guard matches executed invocations only

The guard SHALL decide whether a Bash command is guarded from the programs it runs and their arguments, after quote removal. Text in quoted arguments, heredoc bodies and comments SHALL NOT trigger a guard rule.

#### Scenario: Commit message mentioning a gh write is allowed
- **WHEN** a sub-agent runs `git commit -m "$(cat <<'EOF'` / `fix: x` / `run gh workflow run release.yml after merge` / `EOF` / `)"` (one command, newlines as shown)
- **THEN** the hook does not deny it

#### Scenario: Ledger note mentioning brew upgrade is allowed
- **WHEN** the head runs `python3 /opt/homebrew/opt/agentdeck/libexec/agentdeck.py thread agentdeck save "after merge: brew upgrade agentdeck"`
- **THEN** the hook returns no decision, and the guard rules do not read the quoted text as a tool install (ledger writes are the head's; see "Sub-agents cannot run AgentDeck's state-changing commands")

#### Scenario: Feedback text mentioning git push is allowed
- **WHEN** a sub-agent runs `python3 agentdeck.py feedback agentdeck delta bravo "task 2 needs git push to a bare repo"`
- **THEN** the hook does not deny it

#### Scenario: Heredoc written to a file is allowed
- **WHEN** a sub-agent runs `cat > /tmp/notes.md <<EOF` / `gh pr merge 3` / `EOF`
- **THEN** the hook does not deny it

#### Scenario: Echoed command text is allowed
- **WHEN** a sub-agent runs `echo "git push origin main"`
- **THEN** the hook does not deny it

#### Scenario: Head is not asked for quoted text
- **WHEN** the head runs `git commit -m "note: gh pr create later"`
- **THEN** the hook returns no decision and writes no `head_approval` card

### Requirement: Guard still catches real invocations in any position

The guard SHALL catch a guarded program anywhere it runs: after `cd … &&`, `;`, `||`, `|`, inside `$(…)` or backticks (bare or in double quotes), behind `env`, `sudo`, `nohup`, `time`, `nice`, `timeout`, `command`, `exec` or `xargs`, inside `bash|sh|zsh -c` or `eval` strings, and with git global options before the subcommand.

#### Scenario: Push behind a cd chain is denied
- **WHEN** a sub-agent runs `cd /ws/projects/p/worktrees/r/b && git push origin feat/x`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Push with git global options is denied
- **WHEN** a sub-agent runs `git -C repo -c user.name=x --no-pager push origin x`
- **THEN** the hook denies it with reason `git push`

#### Scenario: gh write inside a command substitution is denied
- **WHEN** a sub-agent runs `x=$(gh pr merge 3)`
- **THEN** the hook denies it with reason `GitHub write`

#### Scenario: Push inside bash -c is denied
- **WHEN** a sub-agent runs `bash -c "git push origin x"`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Install behind sudo and env is denied
- **WHEN** a sub-agent runs `sudo env FOO=1 brew install jq`
- **THEN** the hook denies it with reason `tool install`

#### Scenario: gh write after a semicolon is denied
- **WHEN** a sub-agent runs `echo ok; gh pr create -t x -b y`
- **THEN** the hook denies it with reason `GitHub write`

#### Scenario: AWS write profile in an env assignment is denied
- **WHEN** a sub-agent runs `AWS_PROFILE=fsprod-admin aws s3 ls`
- **THEN** the hook denies it with reason `AWS write-capable profile`

### Requirement: Unparseable commands fall back to text matching

When a Bash command cannot be parsed (for example unbalanced quotes), the guard SHALL apply the raw-text rules to the whole command. Code strings given to `python`, `node`, `ruby` or `perl` with `-c` or `-e` SHALL be checked with the raw-text rules.

#### Scenario: Unbalanced quote falls back and denies
- **WHEN** a sub-agent runs `git push origin "x`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Interpreter code is checked as text
- **WHEN** a sub-agent runs `python3 -c "import os; os.system('git push origin x')"`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Program word built from a variable falls back
- **WHEN** a sub-agent runs `c="git push origin main"; $c` (or `eval "$c"`, or `bash -c "$c"`)
- **THEN** the parser does not model it and the hook denies it with reason `git push` from the text rules

#### Scenario: Substituted, globbed or zsh =cmd program words fall back
- **WHEN** the program word is `$(echo git)`, `` `echo git` ``, `/usr/bin/gi?`, `${CMD}` or `=git`
- **THEN** the parser raises and the whole command gets the text rules, never an allow from parsed rules

#### Scenario: Unknown wrapper option falls back
- **WHEN** a sub-agent runs `sudo -iu root git push origin main`
- **THEN** the parser raises on the unknown `-iu` option and the hook denies it with reason `git push`

#### Scenario: Pass-through wrappers are unwrapped
- **WHEN** a sub-agent runs `noglob git push origin main`, `xcrun git push origin main`, `setsid git push` or `chrt -f 10 git push`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Expansion forms that could run code fall back
- **WHEN** a sub-agent runs `echo ${x:-$(git push origin main)}` or `echo $(( $(git push) + 1 ))`
- **THEN** the parser raises and the hook denies it with reason `git push`

#### Scenario: ANSI-C quoting is decoded
- **WHEN** a sub-agent runs `$'\x67it' push origin main`
- **THEN** the program word decodes to `git` and the hook denies it with reason `git push`; an escape the parser does not model (`\cA`, `\e`) makes it fall back

#### Scenario: Very deep nesting falls back
- **WHEN** a command nests 600 parentheses or 300 `$(`
- **THEN** the parser raises a parse error (never a crash) and the text rules decide

#### Scenario: Scripts and embedded code get the text rules over the whole command
- **WHEN** a sub-agent runs `bash <(echo git push origin main)`, `bash -x /dev/stdin <<< 'git push origin main'`, `source <(echo git push)`, `awk 'BEGIN{system("git push")}'`, `vim -c ':!git push'`, `at now <<< 'git push'`, `php -r 'system("git push");'`, `git submodule foreach 'git push'`, `git filter-branch --tree-filter 'gh pr merge 1'` or `git -c core.sshCommand='gh pr merge 1' fetch`
- **THEN** the hook denies it with the reason the text rules give (`git push` or `GitHub write`)

#### Scenario: Flag-only interpreter calls are not stdin readers
- **WHEN** a sub-agent runs `python3 --version`, `node -v` or `perl -v`
- **THEN** the command parses and is allowed

### Requirement: Parser can be switched off

Setting `guard_shell_parser` to `false` in any settings layer SHALL restore the raw-text matching for every Bash rule. The default SHALL be `true`.

#### Scenario: Switched off, quoted text is matched again
- **GIVEN** `guard_shell_parser` is `false` in the client profile
- **WHEN** a sub-agent runs `echo "git push origin main"`
- **THEN** the hook denies it with reason `git push`

### Requirement: Local pushes are not guarded

A `git push` SHALL NOT be guarded when its remote argument is an absolute or relative path or a `file://` URL, or when the named remote's URL, looked up in its effective working directory (from `git -C`, a preceding `cd`, or the hook payload's `cwd`), is a local path or `file://` URL. The working directory alone SHALL NOT make a push local; any other push SHALL stay guarded.

#### Scenario: Push to a local bare repo path is allowed
- **WHEN** a sub-agent runs `cd /private/tmp/x && git init --bare remote.git && git push ./remote.git HEAD:main`
- **THEN** the hook does not deny it

#### Scenario: Push to a file URL is allowed
- **WHEN** a sub-agent runs `git push file:///tmp/r.git main`
- **THEN** the hook does not deny it

#### Scenario: Named remote with a local URL is allowed
- **GIVEN** a repo whose `origin` URL is the path of a local bare repo
- **WHEN** a sub-agent runs `git push origin main` with that repo as the payload `cwd`
- **THEN** the hook does not deny it

#### Scenario: Push to a GitHub remote stays guarded
- **GIVEN** a repo whose `origin` URL is `git@github.com:antch57/agentdeck.git`
- **WHEN** a sub-agent runs `git push origin feat/x` with that repo as the payload `cwd`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Temp working directory alone does not exempt a push
- **GIVEN** a repo under `/tmp` whose `origin` URL is `git@github.com:antch57/agentdeck.git`
- **WHEN** a sub-agent runs `git -C <that repo> push origin main`
- **THEN** the hook denies it with reason `git push`

#### Scenario: Head local push is not asked
- **WHEN** the head runs `git push file:///tmp/r.git main`
- **THEN** the hook returns no decision

#### Scenario: A conditional cd does not make a push local
- **GIVEN** the payload `cwd` is a repo whose `origin` is `git@github.com:antch57/agentdeck.git`, and `<loc>` is a repo whose `origin` is a local bare repo
- **WHEN** a sub-agent runs `false && cd <loc>; git push origin main`, `cd <loc> | cat; git push origin main`, `cd <loc> & git push origin main`, `if false; then cd <loc>; fi; git push origin main` or `pushd <loc>; popd; git push origin main`
- **THEN** the push's cwd is unknown and the hook denies it with reason `git push`
- **AND** `cd <loc> && git push origin main` is still allowed

#### Scenario: cd only carries along an && chain
- **WHEN** the parser reads `cd /L && foo`, `false && cd /L && foo` or `(cd /L); foo` with payload cwd `/G`
- **THEN** `foo` runs in `/L`, `/L` and `/G`
- **AND** after `cd /L; foo`, `cd /L || exit; foo`, `cd /A && cd /L && cd - && foo` or a `cd` inside a loop body, `foo`'s cwd is unknown and its candidate directories include `/G` and every `cd` target

### Requirement: AgentDeck state and files are protected against direct writes

A write into the client's AgentDeck state directory or AgentDeck's own install directory, whether by Edit/Write or by a Bash write target (redirect, `tee`, `cp`/`mv`/`install`/`ln` destination, `rm`, `truncate`, `touch`, `sed -i`), SHALL be denied for sub-agents and SHALL ask the head. Running `agentdeck.py` itself SHALL NOT count as such a write.

#### Scenario: Head redirect into the state directory asks
- **WHEN** the head runs `echo '{}' >> <client state dir>/grants.jsonl`
- **THEN** the hook returns `ask`

#### Scenario: Sub-agent redirect into the state directory is denied
- **WHEN** a sub-agent runs `echo '{}' >> <client state dir>/events.jsonl`
- **THEN** the hook returns `deny`

#### Scenario: Running agentdeck.py is not a state write
- **WHEN** the head runs `python3 <agentdeck dir>/agentdeck.py thread acme save "x"`
- **THEN** the hook returns no decision

#### Scenario: Reading AgentDeck files does not ask
- **WHEN** the head runs `sed -n 1,20p <agentdeck dir>/agentdeck.py`
- **THEN** the hook returns no decision

#### Scenario: Head copying over an AgentDeck file asks
- **WHEN** the head runs `cp /tmp/x.py <agentdeck dir>/agentdeck.py`
- **THEN** the hook returns `ask`

#### Scenario: Unknown writers fail closed
- **WHEN** the head runs `perl -pi -e s/a/b/ <agentdeck dir>/AGENTDECK.md`, `ed <agentdeck dir>/AGENTDECK.md`, `curl -o <agentdeck dir>/x <url>`, `tar -C <agentdeck dir> -xf /tmp/x.tar`, `git -C <agentdeck dir> checkout .`, `chmod 000 <agentdeck dir>/*.py` or `cd <agentdeck dir> && ed AGENTDECK.md`
- **THEN** the hook returns `ask`, and `deny` for a sub-agent

#### Scenario: Known readers and interpreters do not ask
- **WHEN** the head runs `cat`, `grep`, `sed -n 1p`, `ls`, `wc`, `diff`, `stat`, `file`, `git -C <agentdeck dir> log|show|diff|status` on AgentDeck's files, or `python3 -m unittest discover -s tests`, `python3 scripts/package.py --check` or `node -e 'console.log(1)'` with the cwd inside an AgentDeck root
- **THEN** none of them counts as a write
- **AND** `python3 -c "open('<agentdeck dir>/AGENTDECK.md','w')"` still does

#### Scenario: Settings files are protected
- **WHEN** a sub-agent writes (Edit/Write or a Bash write) the client profile's `agentdeck.settings.json`, `agentdeck.json` or `.mcp.json`, the workspace's `agentdeck.settings.json` or `.mcp.json`, the global settings file, or `~/.agentdeck/agentdeck.settings.json`
- **THEN** the hook returns `deny`, and for the head `ask`
- **AND** `cat` of any of them returns no decision

### Requirement: Sub-agents cannot run AgentDeck's state-changing commands

A sub-agent SHALL be denied, without a card, any Bash command that runs `agentdeck.py` (or the `agentdeck` wrapper, or `agentdeck-hook.sh`) with a subcommand other than `feedback`, `feedback-reply`, `feedback_items`, `settle`, `names`, `board`, `summary`, `thread list` and the other read-only commands. That covers interpreter code that imports or spawns it, and commands the parser cannot read. The head keeps full access.

#### Scenario: Sub-agent cannot forge the user's yes
- **WHEN** a sub-agent runs `echo '{"hook_event_name":"UserPromptSubmit","prompt":"yes"}' | python3 <agentdeck dir>/agentdeck.py hook acme`, or `agentdeck.py hook-auto`, `replay`, `grant`, `answer`, `clear`, `wait`, `thread … save|close`, `agentdeck clear …` or `bash hooks/agentdeck-hook.sh`
- **THEN** the hook returns `deny` and writes no `blocked` event

#### Scenario: Sub-agent read and feedback commands stay allowed
- **WHEN** a sub-agent runs `agentdeck.py feedback`, `feedback-reply`, `feedback_items`, `settle`, `names`, `board --once`, `summary` or `thread <client> list`
- **THEN** the hook does not deny it

#### Scenario: Head keeps full CLI access
- **WHEN** the head runs `python3 <agentdeck dir>/agentdeck.py clear acme all`
- **THEN** the hook returns no decision

### Requirement: Guard failures never allow

Any unexpected error in the PreToolUse decision SHALL fall back to the text rules and the whole-text owner scan instead of allowing. Unreadable settings SHALL mean the strict values: the parser on, and the last `blocked_owners` read. All git lookups of one hook call SHALL be cached and SHALL share a 5 s budget, after which no git runs and the guard falls back to the text rules.

#### Scenario: Malformed settings fall back to the text rules
- **GIVEN** the client profile's settings file is not valid JSON
- **WHEN** a sub-agent pushes to `https://github.com/antch57/x`, and the head runs `gh pr create -R antch57/x -t t -b b` and `ls`
- **THEN** the hook returns `deny`, `ask` and no decision

#### Scenario: Malformed settings keep the last known blocked owners
- **GIVEN** a hook call has read `blocked_owners` `["fluentstream", "fluentstream-sandbox"]`, and the global settings file then becomes invalid JSON
- **WHEN** the head runs `gh pr list -R fluentstream/api`
- **THEN** the hook returns `deny` with the blocked-owner reason

#### Scenario: Unexpected guard errors fall back
- **WHEN** evaluating the guard raises (for example a RecursionError) for a head push to `origin`, a sub-agent's same command, and the head's `ls`
- **THEN** the hook returns `ask`, `deny` and no decision

#### Scenario: Slow git hits the budget
- **GIVEN** a repo whose `origin` is a blocked owner, and a stubbed git that takes 3 s a call
- **WHEN** a sub-agent pushes to `origin` there
- **THEN** at most two git calls run and the hook returns `deny`

### Requirement: Blocked owners are denied outright

When a parsed command touches a GitHub repo whose owner is in the `blocked_owners` setting (default empty; case-insensitive), the hook SHALL deny it for the head and sub-agents alike, with no card, no head approval and no replay. Owners come from `-R/--repo`, `gh api repos/<owner>/…` paths, `gh search|repo list --owner`, and remote URLs of `git push|fetch|pull|clone`; covers writes and the reads it can tell.

#### Scenario: Sub-agent push to a blocked owner is denied without a card
- **GIVEN** `blocked_owners` is `["fluentstream", "fluentstream-sandbox"]` and a repo whose `origin` URL is `git@github.com:fluentstream/api.git`
- **WHEN** a sub-agent runs `git push origin feat/x` with that repo as the payload `cwd`
- **THEN** the hook returns `deny` with a reason naming the blocked owner, and the board shows no ALLOW card for it

#### Scenario: Head push to a blocked owner is denied without asking
- **GIVEN** `blocked_owners` is `["fluentstream"]` and a repo whose `origin` URL is `https://github.com/FluentStream/api.git`
- **WHEN** the head runs `git push origin feat/x` with that repo as the payload `cwd`
- **THEN** the hook returns `deny`, not `ask`, and writes no `head_approval` event

#### Scenario: Head PR on a blocked owner is denied
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** the head runs `gh pr create -R fluentstream/api --base main -t t -b b`
- **THEN** the hook returns `deny`

#### Scenario: gh api write on a blocked owner is denied
- **GIVEN** `blocked_owners` is `["fluentstream-sandbox"]`
- **WHEN** the head runs `gh api repos/fluentstream-sandbox/x/issues -f title=t`
- **THEN** the hook returns `deny`

#### Scenario: Read naming a blocked owner is denied
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** the head runs `gh pr list -R fluentstream/api`
- **THEN** the hook returns `deny`

#### Scenario: Owner search for a blocked owner is denied
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** a sub-agent runs `gh search repos --owner fluentstream agent`
- **THEN** the hook returns `deny`

#### Scenario: A yes cannot override a blocked owner
- **GIVEN** `blocked_owners` is `["fluentstream"]` and an `authorize` event already recorded for the exact head action `gh pr merge 3 -R fluentstream/api`
- **WHEN** the head runs `gh pr merge 3 -R fluentstream/api`
- **THEN** the hook returns `deny` and the authorization is not consumed

#### Scenario: Replay refuses a blocked owner
- **GIVEN** `blocked_owners` is `["fluentstream"]`, and a recorded `blocked` Bash event for `gh pr merge 3 -R fluentstream/api` with an `authorize` event for it (written by the test, as an older version or a later blocklist change could leave)
- **WHEN** `agentdeck.py replay acme <that event's key>` runs
- **THEN** it exits non-zero without running anything

#### Scenario: Owner on no list keeps the per-action prompt
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** the head runs `gh pr create -R someone-else/tool --base main -t t -b b`
- **THEN** the hook returns `ask`

#### Scenario: Empty blocklist changes nothing
- **GIVEN** `blocked_owners` is not set in any settings layer
- **WHEN** the head runs `gh pr list -R fluentstream/api`
- **THEN** the hook returns no decision

#### Scenario: Owner check looks at every folder a command may run in
- **GIVEN** `blocked_owners` is `["fluentstream"]`, `<fs>` has `origin` `git@github.com:fluentstream/api.git` and `<an>` has `origin` `git@github.com:antch57/agentdeck.git`
- **WHEN** the head runs `false && cd <an>; git fetch origin` from `<fs>`, or `cd <fs>; git fetch origin` from `<an>`
- **THEN** the hook denies it with the blocked-owner reason

#### Scenario: Unmodelled words do not hide an owner
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** the head runs `c=x; $c; git -C <fs> fetch origin`, `echo ${x:-$(git fetch git@github.com:fluentstream/api.git)}` or `=git fetch git@github.com:fluentstream/api.git`
- **THEN** the hook denies it with the blocked-owner reason

#### Scenario: Unparseable commands and unresolved program words get a whole-text scan
- **GIVEN** `blocked_owners` is `["fluentstream", "fluentstream-sandbox"]`
- **WHEN** the head runs `case x in a) gh pr list -R fluentstream/api;; esac`, `$(echo git) fetch git@github.com:fluentstream/api.git`, `gi? fetch https://github.com/fluentstream/api` or `$G -R fluentstream/api pr list`
- **THEN** the hook denies it with the blocked-owner reason
- **AND** the scan matches only names in the configured list; since task 1.7 it is always on, so `echo github.com/fluentstream/api` is denied too

#### Scenario: A failed git lookup scans the folder's git config
- **GIVEN** `blocked_owners` is `["fluentstream"]` and a repo whose `origin` is `git@github.com:fluentstream/api.git`
- **WHEN** every git lookup times out or fails and the head runs `git fetch origin` or `gh pr view 1` from that repo or a folder below it
- **THEN** the hook denies it with the blocked-owner reason

#### Scenario: Every URL-taking git command and every remote rewrite counts
- **GIVEN** `blocked_owners` is `["fluentstream"]`
- **WHEN** the head runs `git remote add fs <fs url>`, `git remote set-url origin <fs url>`, `git ls-remote <fs url>`, `git submodule add <fs url> x`, `git config remote.origin.url <fs url>` or `export GH_REPO=fluentstream/api; gh pr list`, or fetches from a repo whose `remote.<name>.pushurl` or `url.<base>.insteadOf` names `fluentstream`
- **THEN** the hook denies it with the blocked-owner reason
- **AND** the host may be `ssh.github.com`, `www.github.com` or carry a port; for any other host (an SSH alias) the URL's path owner decides

#### Scenario: Git aliases and code-running git config are resolved
- **GIVEN** a repo with `alias.p` set to the git push command and `alias.x` set to a `!` shell alias that pushes
- **WHEN** a sub-agent runs `git p origin main`, `git x` or `git -c alias.q=<push> q origin`
- **THEN** the hook denies it as a push
- **AND** `git config alias.*`, `core.hooksPath`, `core.sshCommand` and `remote.<name>.receivepack|uploadpack` writes are guarded, while `git config --get …` and `git config user.name x` are not

### Requirement: The guard closes each class of gap (review fixes C)

For real invocations the guard SHALL never be looser than the 3282b44 text rules, and it SHALL fail closed on each class of gap the scenarios below name.

#### Scenario: Parity with the old text rules
- **WHEN** a corpus of more than 80 real push, install, migration, HTTP-write, infrastructure, AWS and gh-write invocations runs through the 3282b44 guard and the new guard
- **THEN** every invocation the old guard denied is also denied (sub-agent) and asked (head) by the new one

#### Scenario: Programs that run other commands get the text rules
- **WHEN** a sub-agent runs `gtimeout 5 <push>`, `strace gh pr merge 1`, `fakeroot <push>`, `rlwrap …`, `torsocks …`, `mise exec -- …`, `bundle exec …`, `pipenv run …`, `npm exec -- gh …`, `yarn exec gh …`, `repeat 1 <push>`, `- <push>`, `{ true } always { <push> }`, `if [[ -n x ]] <push>`, `PYTHON3 -c "…<push>…"` or `GIT push origin main`
- **THEN** the hook denies it
- **AND** `gtimeout 5 ls`, `repeat 3 echo hi` and `git log --grep git` stay allowed

#### Scenario: Unresolvable program words that may be guarded
- **WHEN** a command's program word is `g[i]t`, `/usr/bin/gi?`, `{git,foo}`, `$c`, `"$(echo gi)t"`, `${G}` or `$(which gh)`
- **THEN** a sub-agent is denied and the head is asked
- **AND** `fo* bar` gets only the text rules

#### Scenario: The owner scan is always on
- **GIVEN** `blocked_owners` is `["evilcorp"]`
- **WHEN** a command names `github.com/evilcorp`, `api.github.com/repos/evilcorp`, `codeload.github.com/evilcorp`, `raw.githubusercontent.com/evilcorp`, graphql `owner: "evilcorp"` or `login: "evilcorp"`, `org:evilcorp`, `q=user%3Aevilcorp`, `-R evilcorp/x`, `go get github.com/evilcorp/…`, `brew tap evilcorp/…`, `pip install git+https://github.com/evilcorp/…`, `npm install github:evilcorp/x`, or a quoted or `$'…'` spelling of one, in any position
- **THEN** the hook denies it with the blocked-owner reason

#### Scenario: An expansion in an owner position denies everyone
- **GIVEN** `blocked_owners` is not empty
- **WHEN** the head or a sub-agent runs `gh repo view ${o}corp/x`, `gh repo view "$(printf evil)corp/x"`, `git fetch https://github.com/$O/x`, `gh pr list -R "$OWNER/x"`, `gh api repos/$O/x/pulls`, `git clone $URL`, `GH_REPO=$R gh pr list` or `gh search repos owner:$O`
- **THEN** the hook denies it, writes no card and no `head_approval`
- **AND** `git log -1 "$(git rev-parse HEAD)"` and `gh pr view $N` are not owner doubt

#### Scenario: A redirected git target is doubt and never local
- **WHEN** a command carries `GIT_DIR`, `GIT_WORK_TREE`, `GIT_CONFIG_*`, `--git-dir`, `--work-tree`, `--config-env` or `-c url.*`, set here or exported earlier
- **THEN** the redirected folder's config is scanned for blocked owners, and a push carrying it is never local
- **AND** an alias injected through `GIT_CONFIG_KEY_n/VALUE_n` is resolved (`git p` with `alias.p=push` is a push), while one from `--config-env` with an unset variable, `GIT_CONFIG_PARAMETERS` or exported config is denied to sub-agents

#### Scenario: Local git writes in a blocked owner's repo are denied
- **GIVEN** `blocked_owners` is `["evilcorp", "fluentstream", "fluentstream-sandbox"]` and a repo whose remote belongs to one of them
- **WHEN** the head or a sub-agent runs `git commit`, `tag v1`, `branch new`, `branch -D old`, `merge`, `rebase`, `cherry-pick`, `am`, `stash`, `add`, `rm`, `mv`, `checkout -b`, `switch -c`, `worktree add` or `reset --hard` in it (directly, through `git -C`, or after a `cd` the parser can't rule out)
- **THEN** the hook denies it without a card
- **AND** `git status`, `log`, `diff`, `show` and a bare `git branch` stay allowed
- **AND** `git clone <blocked url>`, `gh repo clone <blocked>/x` and `git init && git remote add origin <blocked url>` are denied

#### Scenario: blocked_owners is the union of every layer
- **GIVEN** the global file lists `evilcorp`, the client profile and the workspace file set `[]`
- **THEN** `evilcorp` is still blocked, and a name added in the workspace file is blocked too
- **AND** removing the key from a readable global file unblocks the name, while an unreadable layer keeps the last saved list

#### Scenario: A missing owner list asks before git network commands
- **GIVEN** a settings layer can't be read and `state/blocked-owners.json` is absent or corrupt
- **WHEN** a sub-agent runs `git fetch origin`, `git pull`, `git clone …` or `gh pr list`
- **THEN** the hook denies it, and asks the head for the same commands
- **AND** `ls` and `git status` are not denied

#### Scenario: Settings files are protected by pattern and folder
- **WHEN** a sub-agent runs `tee <ws>/agentdeck.settings.{json,bak}`, `cp x <profile>/agentdeck.settings.js?n`, `cp /tmp/agentdeck.settings.json <ws>/`, `cp -r /tmp/d/. <ws>`, `rsync -a /tmp/d/ <ws>/`, `tar -C <ws> -xf x.tar`, `unzip -d <profile> x.zip`, `echo '{}' > <ws>/*.json` or `echo '{}' > $D/x`
- **THEN** the hook denies it, and asks the head
- **AND** `cp /tmp/x <ws>/` and `tee /tmp/{a,b}.txt` are not denied

#### Scenario: A forged yes through a link, copy or loader is denied
- **WHEN** a sub-agent runs a symlink to or a copy of `agentdeck.py` with `hook` or `clear`, `runpy.run_path('<dir>/agentdeck'+'.py')`, `importlib.import_module('agent'+'deck')`, `exec(open(<script>).read())`, `bash <script>`, `source <script>` or `python3 <script>` where the script names AgentDeck with `hook`, or names the state folder
- **THEN** the hook denies it
- **AND** after the user's numbered yes the head's hook returns no decision (never `allow`), so the harness's own prompt still applies

#### Scenario: zsh cwd forms make the cwd uncertain
- **WHEN** a command runs `cd old new` or uses `CDPATH` (on the `cd`, assigned bare, or exported) before `git fetch origin`
- **THEN** the git invocation's cwd is unknown, its candidates include the substituted path and the `CDPATH` targets, and a push from there is never local

#### Scenario: hook-auto fails closed on errors
- **WHEN** `hook-auto` raises on a PreToolUse payload
- **THEN** a sub-agent is denied, the head is asked when the text rules match, and the head gets no decision otherwise

#### Scenario: hook-auto with no client decides only on a match
- **GIVEN** no client matches the payload (a normal Copilot session) and the global file blocks `evilcorp`
- **WHEN** the head or a sub-agent runs `ls` or `git status`
- **THEN** there is no decision
- **AND** a push denies a sub-agent and asks the head, and `gh pr list -R evilcorp/x` is denied for both

#### Scenario: Parser cost is bounded
- **WHEN** a command has 1000 `cd` steps
- **THEN** the parser takes well under 1 s, each command is parsed once per hook call, and a command over `GUARD_MAX_CHARS` or `GUARD_MAX_CDS` is denied to sub-agents and asked of the head unless the text rules already name a reason
- **AND** git lookups run in their own process group, killed as a group on timeout

#### Scenario: Dev commands at an AgentDeck root are not writes
- **WHEN** a sub-agent or the head runs `openspec validate <change> --strict`, `openspec list`, `make test`, `pytest tests`, `npm test`, `npm run lint`, `cargo test` or `go test ./...` with the cwd at an AgentDeck root
- **THEN** the hook neither asks nor denies
- **AND** `settle` is allowed for sub-agents, while `hook`, `answer` and `clear` stay denied
