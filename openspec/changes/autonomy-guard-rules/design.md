# Design: autonomy-guard-rules

## Context

See proposal.md (Why). Today's guard, as checked against `agentdeck.py` on main 3282b44 (v0.6.0):

- `guard()` treats MCP tools by verb tokens, and Bash by `re.search` of `BASH_BLOCKS` over the whole command string, plus `gh_write()` (which splits on `&&`, `;`, `|`, newline, `$(`, backtick and then regex-matches `gh …`) and `AWS_OP`. Edits are allowed only under `<ws>/projects/<p>/worktrees/`, under `/openspec/changes/<c>/` inside the workspace, or in temp dirs. The head gets `None` from `guard()`.
- `head_needs_yes()` runs `HEAD_ASKS`, then `guard(…, is_subagent=True)` for Bash and MCP. A head hit returns `permissionDecision: ask` and writes a `head_approval` card. A sub-agent hit returns `deny` and writes a `blocked` event, which `fold()` turns into an ALLOW card keyed `blk:<ts>`.
- `clear_response_cards()` (UserPromptSubmit) turns "N yes" on a `head_approval` card into an `authorize` event, which `consume_head_authorization()` lets through once for the exact tool and input. On a `blocked` card, "yes" only writes `clear`. "yes all" only targets the `approve` group. The ALLOW card text reads "N yes (AgentDeck does it)".
- `setup_worktree()` requires `<ws>/projects/<p>/repos/<repo>`. For this client, `workspaces` = `~/da_lab/personal_projects/github`, so the workspace is the repo itself. `repos/agentdeck` does not exist, and the worktrees in `projects/agentdeck/worktrees/agentdeck/fix/*` were made by hand with `git worktree add`.

Verdicts on the six observed problems:

| # | Verdict | Evidence |
|---|---|---|
| 1 | CONFIRMED | `gh_write()` splits on newline and `$(`, so a heredoc line `gh workflow run …` inside `git commit -m "$(cat <<EOF …)"` is a "GitHub write". `BASH_BLOCKS` "tool install" matches `brew upgrade` inside a quoted `thread save` argument. The `git … push` regex matches any text, including pushes to a local bare repo. For the head these are `ask`; for sub-agents, `deny`. |
| 2 | CONFIRMED, fixed on `fix/subagent-pane` (74ceb71, 746228e), not on main | On main, `correlate_lifecycle_id()` with a session id gives Claude head calls a sub-agent `aid`, so `guard()` applies the sub-agent edit rule. Not redone here. Grants depend on it: see D6. |
| 3 | PARTLY | The guard already allows `<ws>/projects/<p>/worktrees/…`, and that works when ws == repo (feedback #6/#7 were resolved that way). What fails is `agentdeck.py setup`, which needs `projects/<p>/repos/<repo>`, and `.worktrees/` is denied. The hand-made `projects/` folder also shows up as untracked in `git status` on main. |
| 4 | CONFIRMED | Blocked cards: "yes" writes only `clear`. One card per `blocked` event (`blk:<ts>`), no dedupe, no expiry. "yes all" covers `approve` only. The "(AgentDeck does it)" wording promises something nothing does. |
| 5 | CONFIRMED | The only authorization is `authorize`, which is exact-input and one-time. Advance instructions live only in chat. |
| 6 | CONFIRMED for sub-agents (deny), PARTLY for the head (ask) | `python3 …/agentdeck.py feedback … "…git push…"` matches `BASH_BLOCKS` through the quoted argument. |

## Goals / Non-Goals

**Goals:**
- No false positives from text that does not run (quoted arguments, heredoc bodies, comments).
- Local, test-only pushes are allowed.
- One explicit yes from the user can cover a bounded, named sequence of head actions.
- Blocked cards are honest, deduplicated, expiring, and actually useful when answered.
- `setup` works for a workspace that is the repo.

**Non-Goals:**
- Grants for sub-agents, or for MCP/connector writes (none are configured for this client; a later change can add them).
- Checking free-text grant conditions mechanically, for example querying CI state from the hook. The hook enforces scope; the head checks conditions, and the audit log records them.
- Analysing commands hidden in scripts or in interpreter code beyond the conservative fallback in D1.
- Gating the head's own edits of repo code when ws == repo. This is a gap that exists today; it is noted, not changed here.
- A per-workspace `worktrees_dir` setting (see D4).

## Decisions

### D1. Parse Bash into invocations; fall back to text when unsure

Add a parser that turns a command string into a list of invocations. Each invocation holds:
- `argv`: words after quote removal;
- `env`: leading `NAME=value` assignments;
- `cwd`: the effective directory from a preceding `cd <dir>` in the same `&&`/`;` chain, or `git -C <dir>`, else the hook payload's `cwd`;
- `redirects`: output redirect targets.

Rules:
- Split commands on `;`, `&&`, `||`, `|`, `&` and newlines that sit outside quotes.
- Heredoc bodies (`<<EOF`, `<<-EOF`, `<<'EOF'`, `<<"EOF"`) are dropped up to the terminator.
- `#` comments are dropped.
- `$(…)` and backticks are parsed recursively, both bare and inside double quotes, because they execute. Text inside single quotes never executes.
- Wrapper programs are unwrapped and their real command parsed: `env [-i] [NAME=v]…`, `sudo [-u x]`, `nohup`, `time`, `nice [-n x]`, `timeout <d>`, `command`, `exec`, `xargs [opts]`.
- `bash|sh|zsh -c '<s>'` and `eval '<s>'` parse `<s>` recursively.
- `python*|node|ruby|perl -c|-e '<s>'`: the old raw-text rules are applied to `<s>` (conservative; it is code, not shell).
- If quotes are unbalanced or the input has syntax the parser does not model, the guard falls back to today's raw-text rules over the whole command. A parse failure therefore never loosens anything.
- Fail closed on anything unmodelled (review fixes A). The parser raises `ShellParseError`, so the whole command gets the text rules, instead of recording an argv no rule can judge:
  - a program word (after unwrapping) containing `$`, a backtick, a `$(…)`/`<(…)` placeholder, a glob character (`*?[`, except the `[`/`[[` test commands), a `{…}` brace form, or starting with `=` (zsh `=cmd`). So `c="…"; $c`, `eval "$c"` and `bash -c "$c"` fall back too. The same applies to a `git` or `gh` subcommand word built at run time;
  - a wrapper option not in that wrapper's table. Each wrapper lists its value options, its flag options and its leading operands (`timeout` duration, `chrt` priority, `taskset` mask), so `sudo -iu root …`, `nice -10 …` or `ionice -p …` fall back. Added pass-through wrappers: `noglob`, `nocorrect`, `builtin`, `xcrun`, `sandbox-exec`, `setsid`, `ionice`, `chrt`, `taskset`;
  - `${…}` whose body has quotes, `$`, a backtick or a backslash, or an operator form (`:-`, `:=`, `:+`, `:?` and the colon-less ones); `$((…))` whose body has `$(` or a backtick; a `$'…'` escape other than `\xHH`, `\nnn`, `\uHHHH`, `\UHHHHHHHH` and the single-letter ones (those are decoded, so `$'\x67it'` is `git`);
  - nesting deep enough to hit Python's recursion limit.
- Scripts and embedded code get the text rules over the whole top-level command (the invocation's `code` is the whole command), here-string and heredoc bodies included: a shell with a script operand (a file, `/dev/stdin`, `<(…)`), `source`/`.` with an operand, an interpreter whose script is `/dev/stdin`, `/dev/fd/…` or `<(…)`, the code runners `awk`/`gawk`/`mawk`/`nawk`, `vim`/`nvim`/`vi`/`ex`, `at`/`batch`, `deno`, `bun`, `php`, `lua`, plus `git submodule foreach`, `git filter-branch`, `git -c` keys that run commands (`core.sshCommand`, `core.pager`, `credential.helper` and similar), and `alias` definitions. Interpreter calls that only print and exit (`python3 --version`, `node -v`, `perl -V`) are not stdin readers.
- cwd only carries along an unconditional `&&` chain at the same level: after `cd X &&`, the commands of that chain run in X. A `cd` followed by `;`, `||` or a newline, in a pipeline, in the background, inside an `if`/`while`/`until`/`for`/`{…}` body, or a `popd`, `pushd` with no directory, `cd -`, `eval` that changed directory or `source` all make the cwd unknown (`None`). Each invocation also carries `cwds`, every directory it might run in (the payload cwd and each `cd` target seen). A `None` cwd fails closed for local pushes. Owner checks look at the remotes of every directory in `cwds`. Subshells `( … )` and `$(…)` keep their `cd` to themselves.
- `blocked_owner()` parses leniently (`strict=False`). An unmodelled word is recorded as it is and the parser goes on, so an owner named elsewhere in the command is still found. `$(…)` inside an unmodelled `${…}`/`$((…))` is still scanned, and `=git` counts as `git`. A real parse error still gives no owner; hardening that path is review fixes B.

**Review fixes C (task 1.7): close the class, not the shapes.** The aim is that, for real invocations, the parser is never looser than the 3282b44 text rules. A parity test runs a corpus of more than 80 push, merge, install, gh-write, AWS and HTTP-write shapes through both guards and checks that the new one stops everything the old one did.
- **Unknown programs.** A program word that is not on the known list (`KNOWN_PROGS`: readers, writers, wrappers, interpreters, shells, code runners, the programs the rules judge, and common dev tools such as `openspec`, `pytest`, `make`) gets the text rules over the whole top-level command. So do the words of any program other than `git`/`gh` when a later word names a guarded program (`GUARDED_PROGS`: git, gh, npm, pip, brew, curl, aws, ssh, rsync and so on). That covers `gtimeout`, `strace`, `fakeroot`, `rlwrap`, `torsocks`, `mise exec --`, `bundle exec`, `pipenv run`, `npm`/`yarn exec`, zsh `repeat N cmd`, `- cmd`, `{ … } always { … }` and the short `if [[ … ]] cmd`.
- **Unresolvable program words.** After the text rules, a program word that still needs expansion is judged on what it could be. A glob or brace form that can match a guarded program (`g[i]t`, `/usr/bin/gi?`, `{git,x}`) is denied to sub-agents and asked of the head. So is any `$`/backtick/`$(…)` program word, unless a literal basename after its last `/` shows it is not a guarded program. `fo* bar` still gets only the text rules.
- **Case.** Program names are lowercased before matching (`PYTHON3`, `GIT` resolve on a case-insensitive disk).
- **zsh cwd (C6).** A two-argument `cd old new` (zsh substitutes `new` for `old` in the current path) and any `CDPATH` (on the `cd`, assigned bare, or exported) make the cwd unknown. The candidates include the substituted path and each `CDPATH` entry joined with the target. Owner checks look at all of them, and a push is never local.
- **Cost (C7).** `union()` is set-based, so 1000 `cd` steps parse in well under a second. Inside one hook call each command is parsed once and the result reused. Past `GUARD_MAX_CHARS` (16 000 since task 1.8; it was 50 000) or `GUARD_MAX_CDS` (100), nothing is modelled: `pre_tool_use()` answers first with `guard_limit_output()` (a configured blocked owner named in the text is denied, sub-agents are denied, the head is asked), using substring checks only. The text rules, the CLI text check and the protected-name check are memoized per hook call, so an unmodelled command whose every invocation carries the whole command as code is scanned once, not once per invocation (round D: `zq x;` near 50 000 characters took 113 s).
- **Injected git config (C3).** `-c`, `--config-env` and `GIT_CONFIG_COUNT/KEY_n/VALUE_n` are read as one list of injected keys. An alias found there is expanded like a `-c` alias. Keys that run code get the text rules. A git command that is not built in is denied to sub-agents and asked of the head (`injected_alias`) when its alias comes from config the guard can't see: a `--config-env` variable not set on the command, `GIT_CONFIG_PARAMETERS`, or `GIT_CONFIG_*`/`GIT_DIR` exported earlier in the command.

Each `BASH_BLOCKS` entry becomes a predicate over an invocation: program name (basename of `argv[0]`) plus subcommand words, and for `git`, its global options `-C`, `-c`, `--git-dir`, `--work-tree`, `--no-pager` and `--[no-]…` skipped. `gh_write()` and `AWS_OP` work on invocations the same way. The AWS profile rule checks both `env` and `--profile`.

Setting `guard_shell_parser: false` brings back the old text matching exactly, as the rollback.

Alternatives: (a) tune the regexes further. This keeps failing on quoted data, which is the root cause. (b) A full bash grammar. That is too big for a stdlib-only single file. `shlex` with `punctuation_chars=True` plus a small heredoc pre-pass and a substitution scanner covers every case seen.

### D2. Local and temp pushes are allowed

A `git push` invocation is local if either of these holds:
- its remote argument is an absolute or `./`/`../` path, or a `file://` URL;
- the named remote's URL is a local path or `file://`. This is resolved with `git -C <cwd> remote get-url <name>`, a local call with a 2 s timeout. The cwd comes from D1. On failure, the push is not local.

When the push gives no remote argument, the remote is the branch's upstream remote, else `origin`.

A local push is never "git push" for the guard, for sub-agents and the head alike. Every other push keeps today's handling.

The working directory alone never makes a push local. A clone in `/tmp` whose `origin` is GitHub still pushes to GitHub. That rules out the "temp dirs" shortcut from the brief: only the remote's location decides.

The lookup uses `remote get-url` without `--push`, so `insteadOf` rewrites apply and `pushInsteadOf` rewrites do not. Task 5.3 relies on that to simulate GitHub with a local bare repo.

### D3. AgentDeck state and files: only writes count

The D1 parser yields write targets:
- redirect targets (`>`, `>>`, `&>`);
- `tee` arguments;
- the destination of `cp`, `mv`, `install` and `ln`;
- arguments of `rm`, `truncate` and `touch`;
- files given to `sed -i`.

Protected areas are the client state directory (`state_dir(client)`) and AgentDeck's roots (`edits_agentdeck()`). The head gets `ask` for:
- Edit/Write into them;
- a Bash write target inside them;
- any invocation other than `python3 <agentdeck.py> …` that writes there.

Sub-agents get `deny`. Running `agentdeck.py` itself is always allowed, since that is how state is meant to change. Reading AgentDeck's files (`cat`, `sed -n`, `grep`) no longer asks. This closes the hole where the head (or a sub-agent through Bash) could write `grants.jsonl` or `events.jsonl` directly to forge an activation.

**Fail closed (review fixes B, task 1.6).** Write targets are known exactly only for the writers above (plus `dd of=`). Every other program is sorted into one of three kinds:
- **Known readers** count no write: `cat`, `less`, `head`, `tail`, `grep`, `rg`, `ls`, `wc`, `diff`, `stat`, `file`, `echo`, `cd`, `jq` and similar. `sed`, `sort`, `find` and `awk` count as readers only without `-i`, `-o`, `-delete`/`-exec`/`-fprint` or `-i inplace`. `git log|show|diff|status|blame|grep|ls-files|rev-parse|…` also read.
- **Interpreters** (`python*`, `node`, `ruby`, `perl` without `-i`, and `python -m <module>`) count only absolute or `~` paths they name outright, besides the script itself. Their inline code is text-checked for a protected name. A cwd inside an AgentDeck root no longer asks on its own, so `python3 -m unittest`, `python3 scripts/package.py --check` and `node -e …` stay quiet.
- **Everything else** is assumed to write every path it is given. That covers operands, `--opt=value` and attached `-o/path` values, relative words resolved against the cwd, and globs (`perl -pi`, `awk -i inplace`, `ed`, `curl -o`, `wget -O`, `tar -C`, `unzip -d`, `chmod`, `sort -o`, `git -C <root> checkout|apply`). A non-reading git command whose `-C`/cwd is inside a protected place counts too.

**Settings files (B3).** The same machinery protects AgentDeck's settings, with the head getting `ask` and sub-agents `deny`:
- `~/.agentdeck/` and the global settings file (`AGENTDECK_CONFIG` included);
- the client profile's `agentdeck.settings.json`, `agentdeck.json` and `.mcp.json`;
- `agentdeck.settings.json` and `.mcp.json` along the workspace chain up to home;
- any file named `agentdeck.settings.json` or `agentdeck.json`, anywhere.

Guard keys inside git config are not protected, because the guard settings do not live there.

**Settings by pattern and folder (task 1.7, C4).** Matching by exact name or path is not enough, so the settings check also covers:
- **Unresolved write targets.** A redirect or writer target that the shell still expands is judged on where it could land. A `$`/backtick word may land anywhere, so it counts. A glob or brace word counts when its basename pattern can match a settings name (`agentdeck.settings.{json,bak}`, `agentdeck.settings.js?n`, `*.json`), when its literal folder is a settings-chain folder or a parent of one, or when a brace adds `..`. An unknown program's own words count only for the folder rule, so `git commit -m "$(…)"` is not a write.
- **Folder targets.** A settings-chain folder is the workspace and each parent up to home, the client profile folder, and `~/.agentdeck`. Writing into one of these counts: `cp`/`mv`/`install`/`ln` count when a source's basename would land on a settings file, the copy is recursive (`-r`/`-R`/`-a`/`-T`), or a source is unresolved or ends in `/` or `/.`. `rsync` and `scp` into such a folder always count, and so does any unknown program handed the folder itself (`tar -C`, `unzip -d`).

Sub-agents are denied and the head is asked. The cost is that a sub-agent writing to `"$out"` or `/tmp/$x` is denied; use literal paths or the Write tool.

**Non-writers and real paths (C9).** `openspec`, `pytest`, `make`, and `npm|pnpm|yarn test|run`, `cargo test|build|…` and `go test|build|…` count no write targets. For any other unknown program, a plain word is a write target only if it exists, contains `/` or `~`, needs expansion, or has a settings name. So `openspec validate <change> --strict`, `make test`, `pytest tests` and `npm test` at an AgentDeck root neither ask nor deny.

**AgentDeck's CLI (B2, C8).** A sub-agent may run only the read, feedback and settle subcommands of `agentdeck.py`, or of the `agentdeck` wrapper: `feedback`, `feedback-reply`, `feedback_items`, `settle`, `names`, `board`, `summary`, `thread list`, `sub_agents`, `book`, `usage`, `status`, `out`, `workspace`, `harness`, `clients` and `setup`. `settle` is allowed again (task 1.7) because `sub_agents/RULES.md` tells every sub-agent to run it, and it records a lesson but cannot forge a yes or clear a card. `hook`, `hook-auto`, `agentdeck-hook.sh`, `replay`, `grant`, `answer`, `clear`, `wait`, thread writes and every other subcommand are denied without a card, including through interpreter code (`import agentdeck`, `subprocess.run([... 'agentdeck.py', 'clear' ...])`). The head keeps full access. The UserPromptSubmit payload carries nothing a shell could not forge (`session_id`, `transcript_path`, `cwd`, `prompt`, and env vars can all be copied or stripped). So this PreToolUse deny is the defense against a sub-agent forging the user's yes, best effort like the rest of the guard.

**Forged yes, closer (task 1.7, C5).** Sub-agents are also denied:
- an interpreter whose script resolves (realpath) to `agentdeck.py`, or is a byte-for-byte copy of it;
- inline code, a script file (read up to 1 MiB) or a `source`d file that names AgentDeck together with `hook`, `UserPromptSubmit`, `authoriz`, `clear_response`, `handle_hook` or `head_approval`, or that names the client's state folder;
- code that loads code indirectly (`runpy`, `importlib`, `__import__`, `exec(`, `SourceFileLoader`) while naming AgentDeck, `deck` or one of those words, or while opening a file that does.

A script that does not exist yet is written by the same command, so the command text is checked in its place. An authorization only ever drops AgentDeck's own card: after a numbered yes the hook returns no decision, so the harness's own permission prompt still applies, and no code path returns `allow`. Script files are only checked for plain mentions. A script written to a temp path and run can push, call the GitHub API or feed the hook in ways the guard never sees (encoded strings, built names, a later call); the README states that gap.

### D4. `setup` when the workspace is the repo

Resolve the main checkout in this order:
1. `<ws>/projects/<p>/repos/<repo>` if it exists.
2. Otherwise `<ws>` itself, if `git -C <ws> rev-parse --show-toplevel` equals `<ws>` (realpath) and its basename equals `<repo>`.
3. Otherwise exit with a message naming both paths it tried.

The worktree path stays `<ws>/projects/<p>/worktrees/<repo>/<branch>`. The guard already allows it, so no guard change is needed. In case 2, `setup` adds `/projects/` to `<ws>/.git/info/exclude` once (local, never committed), so the repo's `git status` stays clean. `.worktrees/` stays outside the allowed area: one layout, no new setting.

Alternative considered: a `worktrees_dir` setting. It needs a guard change, a setting, and docs, while the existing path already works.

### D5. ALLOW cards

- `blocked` events also record `cwd` (from the payload) and `action_key` (for Bash, a sha256 of the normalized command plus cwd; otherwise the existing `approval_action_key`).
- `fold()` folds a `blocked` event into an existing live card with the same agent and `action_key`. The card shows a count ("x3") and keeps the first card number.
- A card older than `allow_card_hours` (default 24) drops out of `fold()` as expired. Expiry is computed from the timestamp, so nothing is written.
- Reply wording on ALLOW cards:
  - Bash: `N yes (lets AgentDeck run it once) | N no`.
  - MCP or edit: `N yes (AgentDeck will ask the head to do it) | N no`.
  - "(AgentDeck does it)" goes away.
- "N yes" on a Bash `blocked` card writes `authorize` with the card key, `action_key`, the command and the cwd, then `clear`s the card.
- `agentdeck.py replay <client> <card-number|key>`:
  - finds an unconsumed `authorize` for a blocked Bash action;
  - runs the stored command with `bash -c` in the stored cwd;
  - streams its output, writes `consume_authorization` and a `replay` audit event, and exits with the command's code;
  - refuses when there is no live authorization, or it is already consumed or expired (same `allow_card_hours`).
  The hook denies a sub-agent invocation of `agentdeck.py replay`, so only the head replays. The replayed command bypasses the hook by design: the user authorized that exact command and cwd in their own prompt.
- "yes all" keeps covering the `approve` group only. ALLOW cards always need a number. This is deliberate: one word should not release many outward actions.

### D6. Grants: data, lifecycle, trust

File: `state_dir(client)/grants.jsonl`, append-only. Event types: `propose`, `activate`, `revoke`, `use`, `consume`.

Grant fields:
- `id` (G1, G2, …);
- `repo` (`owner/name`, exact);
- `actions` ⊆ {`push`, `pr`, `merge`, `workflow`, `install`};
- `branch` (a glob, default `*`);
- `base` (default `main`);
- `when` (free text, the conditions);
- `mode` (`once` or `standing`);
- `expires` (epoch);
- `proposed_ts`, `activated_ts`.

Lifecycle:
1. Propose. The head runs `agentdeck.py grant <client> propose --repo R --actions a,b --base main [--branch 'fix/*'] [--when "…"] [--once|--standing] [--expires 24h]`. This writes `propose` and an ALLOW card (kind `grant`): `head asks for grant G1: push, pr, merge, install on antch57/agentdeck (base main, branches fix/*), once, expires in 24h. when: reviews clean; checks pass`. The default mode is `once`. The default expiry is 24h, and the maximum is 7d for either mode.
2. Activate. Only `clear_response_cards()` on UserPromptSubmit writes `activate`, when the user's own prompt answers that card number with yes. No CLI subcommand activates. That makes the user's typed reply the trust root, the same as today's `authorize`.
3. Revoke. The user can type `revoke G1` or `revoke grants` (handled on UserPromptSubmit), or the head runs `agentdeck.py grant <client> revoke G1|all`. Revoking only reduces power, so the CLI may do it. A "no" on a proposed grant card discards it.
4. Expire. A grant whose `expires` has passed is inert. No event is needed.
5. `once` closing. Each action except `push` may be used once per grant. After every listed non-push action has been used, the grant is consumed. `push` is unlimited while the grant is live, because review fixes need re-pushes.

Who can use a grant: only payloads positively identified as the head. In v1 that means a Claude-shaped payload with no `agent_id` and no `_copilot` marker, after the `fix/subagent-pane` attribution fix. Copilot head payloads keep today's ask flow. This is a safe default, since Copilot correlation can leave a sub-agent's call without an id.

Alternatives: (a) "N yes all" on ALLOW cards. That is still per-command and cannot pre-authorize future commands. (b) A settings allowlist. That is not scoped to a change, never expires, and lives in a file the head could edit. (c) The head records the grant itself from chat. Rejected: the head would be authorizing itself.

### D7. Grant enforcement in the hook

In `handle_hook()`, for a head payload where `head_needs_yes()` returned a reason and `consume_head_authorization()` did not apply:
1. If the action is never-grantable (D8), keep today's `ask`.
2. Classify each parsed invocation into a grant action. Every invocation that caused the reason must be covered by the same live grant; otherwise, `ask`.
   - `push`: `git push`, not local (D2), not never-grantable. The remote URL resolves (D2 lookup) to `github.com[:/]owner/name(.git)` equal to `repo`. The destination branch (refspec `src:dst`, else `src`, else the current branch via `git -C cwd rev-parse --abbrev-ref HEAD`) matches `branch` and is not `base`.
   - `pr`: `gh pr create`. The repo is `-R/--repo`, else the cwd's `origin` URL, and equals `repo`. `--base`/`-B` equals `base`. The head branch (`--head`/`-H`, else the current branch) matches `branch`.
   - `merge`: `gh pr merge <n|url|branch>` on `repo`, without `--admin`. A URL must name `repo`.
   - `workflow`: `gh workflow run <wf>` on `repo`.
   - `install`: `brew update`, or `brew upgrade|reinstall` whose only formula arguments are `agentdeck` or a tap path ending in `/agentdeck`.
3. If covered, return `permissionDecision: allow` with the reason `AgentDeck: within grant G1 (push)`, and append `use` (grant id, action, tool, command, cwd, repo, branch, ts). Apply `once` accounting.

If anything cannot be resolved (no remote, git error, unknown repo), the result is `ask`, never `allow`.

`allow` bypasses the harness prompt for that call. That is intended: it carries the user's explicit, scoped yes.

### D8. Never grantable

These always need a fresh yes, whatever grant is live. Sub-agents are denied as today.
- AWS changes (`AWS_OP` writes, write-capable profiles, `fcli sudo` other than ReadOnlySafe).
- Deleting data: `HEAD_ASKS` (branch delete, worktree remove, `reset --hard`, `clean -f`), `gh repo delete|archive|rename|edit`, `gh release delete`, `gh api` with a write method or fields.
- `git push` with `--force`, `-f`, `--force-with-lease`, `--mirror`, `--delete`, `-d`, `--all`, `--tags`, a `+` refspec, a `:dst` delete refspec, or a destination equal to the grant's `base` (or `main`/`master` when no grant matches).
- `gh pr merge --admin`.
- Database migrations, infrastructure changes, package publishes (`npm publish`, `docker push`).
- MCP/connector writes.
- Edits to AgentDeck's own files or state (D3), including `grants.jsonl`.
- Any repo other than the grant's exact `repo`, and any repo whose owner fails the owner check (D11).

Above all of these sits the hard deny: any action on a `blocked_owners` repo is denied for everyone, and no yes can override it (D11).

### D11. Owners: three tiers

The user's rule: autonomy is for repos owned by `antch57` only, and they never want anything pushed to work accounts. Work orgs (`fluentstream`, `fluentstream-sandbox`, any other) are fully blocked, matching the global rule. Any other org or account still needs a fresh yes that names the repo and the action.

The product code hard-codes no account. Owners are never auto-detected: only the explicit lists count. Both settings default to `[]`, and owner names compare case-insensitively. `blocked_owners` is the **union of every settings layer** (directory files along the workspace chain, the client profile, the global file; task 1.7, C4). A nearer layer can add names but never remove them, and `[]` in a nearer file removes nothing. Only editing the file that lists a name removes it, which for the shared list means the global `~/.agentdeck/agentdeck.settings.json` the user edits. `grant_owners` (slice 4) keeps nearest-wins, but its blocked check uses the same union. `blocked_owners` is a first-class, documented setting for every AgentDeck user (README "Block work or other accounts"), not something specific to this user:

```json
{ "blocked_owners": ["org-one", "org-two"] }
```

| Tier | Setting | Head | Sub-agent |
|---|---|---|---|
| Allowed | `grant_owners` | per-action ask, or covered by a live grant | deny (as today for outward actions) |
| Blocked | `blocked_owners` (wins over `grant_owners`) | **deny**: no card, no `head_approval`, no authorize/replay | **deny**: no ALLOW card |
| Other | neither | per-action ask, one-time exact-input yes; never grantable | deny with ALLOW card (as today) |

**Where owners come from** (task 1.4, slice 1, using the D1 parser and the D2 remote lookup):
- `-R`/`--repo owner/name`, or a `github.com/owner/name` URL argument to `gh`;
- `gh api` paths `repos/<owner>/…`, `orgs/<owner>/…` and `users/<owner>/…`;
- `--owner <owner>` on `gh search …` and `gh repo list <owner>`;
- for `git push`, `fetch`, `pull` and `clone`, the remote URL. That is the URL argument, or the named remote's URL resolved as in D2, with `github.com[:/]owner/…` parsed out;
- a `gh` command with no explicit repo, using the cwd's `origin` URL.

The deny covers writes and the reads the guard can tell apart; it is the guard enforcing the global "no reads either" rule where it can. The guard can't see every read (for example a web URL in `curl`), which is a stated limit.

**Review fixes B (task 1.6): owners fail closed.** Only the configured `blocked_owners` list counts; owners are never detected from remotes or anywhere else.
- **URLs and hosts.** The GitHub host may be `github.com`, `ssh.github.com` or `www.github.com`, with an optional port (`ssh://git@ssh.github.com:443/<owner>/…`). For any other host the URL's first path segment counts as the owner. An SSH host alias from `~/.ssh/config` may point at GitHub, and resolving aliases is out of scope.
- **Which git commands are scanned.** The URL arguments of every URL-taking git command count, not only push/fetch/pull/clone: `remote add|set-url`, `ls-remote`, `submodule add`, `config <key> <url>`, `archive`, `request-pull`. A plain git alias is resolved at hook time first.
- **Remotes.** A remote's owners come from its fetch URL with insteadOf applied, its push URLs, and the raw `remote.<name>.url|pushurl` values. Every `url.<base>.(push)insteadOf` rule counts too.
- **`GH_REPO`.** A `GH_REPO=` set by `export`/`declare` earlier in the same command counts.
- **Doubt.** The guard may be unsure: a strict parse failure (`case`, deep nesting), an unresolved program word (`$(echo git) fetch …`, `gi? …`), interpreter or script code, an unknown git command, a git lookup that failed, timed out or ran past the budget, or untrusted settings. Then it scans the whole command text for any configured name in a GitHub URL or slug form: `github.com[:/]<owner>/`, `-R`/`--repo <owner>/`, `repos|orgs|users/<owner>`, `owner:`/`org:`/`user:`/`repo:`, `--owner`, `GH_REPO=<owner>/`, or a URL path owner. It also scans the `.git/config` of every folder the command may run in, found by walking up, worktrees included. A match denies.
- **No owner found** falls through to the normal rules only when none of the doubts above applies.

**Review fixes C (task 1.7): the owner check closes the class.**
- **Always on (C2).** `text_owners()` runs over every Bash command, and over each invocation's decoded words (quotes and `$'…'` removed), not only under doubt. It matches configured names only, so a commit message naming a blocked org's URL is denied too. The hosts it knows: `github.com` (plus `ssh.`, `www.`, `codeload.`, `gist.`), `api.github.com` and `uploads.github.com` paths (`repos|orgs|users/<owner>`), `raw.`, `objects.`, `media.`, `gist.`, `avatars.` and `camo.githubusercontent.com/<owner>`. Slug forms: `owner:`/`org:`/`user:`/`login:` (also `%3A` and graphql `owner: "x"`), `repo:<owner>/`, `github:<owner>/`, `-R`/`--repo`, `--owner`, `GH_REPO=`, `brew tap|install <owner>/…`. `go get github.com/<owner>/…` and `pip install git+https://github.com/<owner>/…` are URLs.
- **Expansions in an owner position deny everyone (C2).** When `blocked_owners` is set and an owner can't be known because an expansion sits where it would be, the call is denied for the head and sub-agents alike, with no card. Examples: `gh repo view ${o}corp/x`, `"$(printf evil)corp/x"`, `github.com/$O/…`, `repos/$O/…`, `-R "$OWNER/x"`, `GH_REPO=$R`, `owner:$O`, the remote or URL position of `git push|fetch|pull|clone|ls-remote` (`git clone $URL`; a refspec like `git push origin "$(git branch --show-current)"` is not an owner position), `remote add|set-url`, and `GIT_DIR`/`--git-dir` values. The reason is `OWNER_UNRESOLVED_REASON`.
- **Redirected git target (C3).** `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR`, `GIT_CONFIG_*`, `--git-dir`, `--work-tree`, `--config-env` and `-c url.*|remote.*|core.*|include*` (also exported earlier in the command) count as doubt. The redirected folder's own `config` (a bare or `.git` folder) and the repo it is in are scanned. A push carrying any of these is never local (D2).
- **Local git writes in a blocked repo.** In a folder (any candidate cwd, or `git -C`) whose remotes include a blocked owner, local git writes are denied like network ones, for the head and sub-agents alike: `commit`, `tag <name>`, `branch <name>`/`-d`/`-D`/`-m`, `merge`, `rebase`, `cherry-pick`, `am`, `apply`, `revert`, `reset`, `stash` (other than `list`/`show`), `add`, `rm`, `mv`, `restore`, `clean`, `checkout -b`, `switch -c`, `worktree add|move|remove`. Read-only git (`status`, `log`, `diff`, `show`, a bare `branch`) stays allowed. `git clone`, `gh repo clone` and `git init` plus `remote add` of a blocked owner are denied through their URL or slug.
- **Missing list (C4).** When a settings layer can't be read (or holds a bad type), the readable layers' names are joined with the last saved list (`state/blocked-owners.json`), marked untrusted. A missing `blocked_owners` key in readable files means no layer sets it: the list is empty, and the saved list is rewritten, so removing the key really unblocks. If a layer failed and the saved list is absent or corrupt, the list is missing: git and gh network commands are denied to sub-agents and asked of the head (`OWNER_LIST_MISSING_REASON`).

**Order in `handle_hook()`:** the blocked-owner check runs first, before `consume_head_authorization()`, grants and `head_needs_yes()`. That way no authorization, grant or "yes" can override it, and an existing authorization is left unconsumed. The deny reason reads: `AgentDeck: <owner> is a blocked owner; this is never done. Do not retry.` `needs_you()` returns false for it, so no card or notification appears. `agentdeck.py replay` re-parses the stored command and refuses a blocked owner too.

**Grant checks:**
1. `grant propose` refuses when the owner is not in `grant_owners` or is in `blocked_owners`. The message names the owner and which list refused it.
2. At every use the hook re-checks both lists. If the owner was dropped from the allowlist, the result is `ask`; if it was added to the blocklist, the result is `deny`.

**Rollout for this user:** put `"blocked_owners": ["fluentstream", "fluentstream-sandbox"]` in the global `~/.agentdeck/agentdeck.settings.json` once slice 1 is released, and `"grant_owners": ["antch57"]` once slice 4 is released. That is an AgentDeck file, so the user confirms the edit. Work orgs not named in the blocklist are still never grantable, because only `grant_owners` leads to a grant. They do get the per-action ask rather than a deny, so the blocklist should name every work org the user has.

**Alternative considered:** hard-coding `antch57` or the work orgs. Rejected, because AgentDeck serves other clients and accounts.

### D9. Board, audit, summary

- Board: a "Grants" box next to the ledger box, one line per live grant: `G1 push pr merge install · antch57/agentdeck · base main · once · 18h left · used: push x2, pr`. A proposed grant appears as its ALLOW card until it is answered.
- `agentdeck.py grant <client> list` prints live and proposed grants. `grant <client> log [G1]` prints every `use` (and `replay`) with time, action, command and cwd.
- `agentdeck.py summary <client>` adds one line per grant used since the last summary: `under G1: pushed fix/x (2), opened PR, merged #12, upgraded agentdeck`.

### D10. Rollout

Each slice is shippable and reviewable alone:
1. Slice 1 (tasks 1.1–1.4): parser, local pushes, state protection, blocked-owner hard deny. This fixes problems 1 and 6 and part of 3, and makes work orgs a hard stop early. Guarded by `guard_shell_parser`. The blocked-owner deny depends only on `blocked_owners` being set.
2. Slice 2 (task 4): `setup` with ws == repo.
3. Slice 3 (task 5): ALLOW cards.
4. Slice 4 (tasks 6–8): grants, guarded by `grants` (default on; `false` disables proposing and using grants, and the hook ignores live grants).

Slice 4 starts only after `fix/subagent-pane` is on main.

### Guard failure modes (review fixes B, task 1.6)

The guard never fails open. It is a best-effort layer: credentials (no work-org tokens on this machine) are the real backstop.
- **Crash.** `handle_hook()` runs the PreToolUse decision inside `try`. Any exception (a RecursionError, malformed settings JSON, a bad type, a bug) goes to `guard_fallback()`:
  - a configured blocked owner named in the text, or in the cwd's `.git/config` when the command mentions git or gh, is denied;
  - a sub-agent is denied;
  - the head is asked when the legacy text rules, `HEAD_ASKS` or a protected name match.
  If `handle_hook()` itself raises, `main()` does the same. It knows a sub-agent by any agent-id key, and asks the head if even the fallback fails.
- **Settings.** An unreadable `guard_shell_parser` means on. An unreadable or badly typed `blocked_owners` means the last list read, kept in `state/blocked-owners.json`, marked untrusted so the doubt scans run. A lone string counts as one name. The state folder is found even when the global settings can't be read.
- **Time.** All git lookups of one hook call share a cache (each distinct lookup runs once) and a 5 s budget (`GUARD_BUDGET`); the hook timeout is 10 s. Past the budget no git runs, and:
  - pushes stay guarded;
  - `bash_reason()` adds the text rules;
  - the owner check runs its doubt scans.
- **Process groups (C9).** Each git lookup runs in its own process group (`git_exec()`). On timeout the whole group is killed, so a grandchild holding the pipe can't stall the hook.
- **Parser cost (C7).** Commands are parsed once per hook call, and size caps apply (see D1).
- **Deadline (task 1.8).** The whole PreToolUse decision, fallback included, runs under `guard_deadline()`: a `GUARD_DEADLINE` (7 s) SIGALRM timer, set only in the main thread and never over another timer. It raises `GuardTimeout`, a `BaseException` so no `except Exception` inside the guard swallows it, and `handle_hook()` answers with `guard_limit_output()`.
- **Head fails closed (task 1.8).** `guard_fallback()` asks the head for any tool but a plain read (`READ_ONLY_TOOLS`: Read, Glob, Grep, LS, NotebookRead, TodoWrite) when nothing more specific matched. Before, an unreadable settings file (which breaks `state_dir()` inside `consume_head_authorization()`) let the head's calls through.
- **Copilot `hook-auto` (C7).** `run_auto_hook()` fails closed like `hook`: on any exception a sub-agent's PreToolUse payload is denied and the head goes to the text-rule fallback. When no client matches the payload (no `AGENTDECK_CLIENT`, a cwd outside every workspace), the hook is running in a normal Copilot session, because it is installed globally. Then only the text rules and the blocked-owner scan decide. The scan uses the names in the global settings file and checks the command text, plus the cwd's `.git/config` when the command mentions git or gh. A blocked owner is denied for everyone. A text-rule or `HEAD_ASKS` match denies a sub-agent and asks the head. Otherwise there is no decision, so Copilot use outside AgentDeck is not broken. An exception on this path still denies a sub-agent.
- **What a guard can't fix.** The guard is best-effort and runs as the same Unix user as the agents. A hook payload can't be authenticated, and a script written to a temp path and run is invisible to it. The real controls are credentials (no token or SSH key with access to blocked orgs on this machine, no push rights where a push needs a yes) and the harness's own permission prompt or sandbox.

### Known limits (task 1.8)

These bypasses of the blocked-owner check were found in the fourth reviews and are documented, not closed, in slice 1:
- `gh` organization flags and numeric ids (`gh secret|variable|ruleset list --org|-o <org>`, `gh api repositories/<id>`).
- git config the guard does not read: `git -c include.path=<file>` and `GIT_CONFIG_GLOBAL=<file>`.
- `git lfs fetch|pull|push`, whose endpoint comes from LFS config.
- `xargs git …` with the URL on stdin.
- URLs in `.gitmodules` (`git submodule update --init`).
- A repo copied or linked elsewhere within the same command (`cp -R <clone> /tmp/x && git -C /tmp/x fetch`, `ln -s`).
- A glob in the script path (`python3 <dir>/agent?eck.py …`) and runpy with built-up paths.
- A script written to a file and then run.
- Same-user hook payloads: a payload can't be authenticated.

Also documented after the final reviews (task 1.10):
- A `x://…` path word with a real folder named `x:` is treated as a URL, not a path, so `sqlite3` or `unzip` given it can reach state files (casey M3).
- The time-budget answer (`guard_limit_output`, substring checks only) and the error answer (`guard_fallback`, text rules) can disagree for the same command (golf m4).
- Inside an AgentDeck checkout, `git fetch`, `brew info a/b/c`, `tar tzf …` and `shellcheck …` still ask the head and deny sub-agents as writes (golf m5).
- A head relaunch with another `--config`/`--home`/`--workspace(s)` is asked, not blocked: once the user approves, that window's hooks read the other settings, and only the saved `state/blocked-owners.json` list (if the other file is unreadable) carries the old names (casey M2).

Also documented after casey's and golf's re-reviews (task 1.11):
- The whack-a-mole class: programs treated as readers that write or run code keep turning up (`git log --output`, `git grep -O`, `git difftool -x`, sed `w`). git tools named in config (`difftool --tool`, `diff.external`, `core.pager`, `sequence.editor`) are not read. Credentials and a read-only global settings file (`chmod 444` or `chflags uchg` on `~/.agentdeck/agentdeck.settings.json`) are the real controls; the README recommends both.
- Unmodelled forms (arrays, a subshell in a loop, `=~`, process substitution, `case`, functions, `coproc`) get the text rules only, plus doubt when an expansion sits where a program word goes (`CMD_POS_EXPANSION`); only deep nesting is `UNPARSED`.
- Outside AgentDeck (no client), a command over 16 000 characters asks the head (golf, minor 10).

Closed in task 1.12 (casey #50, golf's final review, cut short by the user as overkill for a personal tool): `coproc [NAME]` is skipped like `time`/`nohup` so the program-word check runs (regression from b58cbe9); a run-time word after the `agentdeck` launcher (`${X:-restart}`, `${X:=…}`) asks the head in the text fallback; git code options match abbreviations of 3+ letters and short-flag bundles (`-yx`, `--extc=`, `--upload=`, `grep --open=`); after an unmodelled form, an expansion in a git/gh subcommand slot or as a wrapper's command is still doubt; xxd flags are not read as bundles.

Left as known limits in task 1.12 (not implemented by decision): a shell fed run-time text on stdin (`echo $P | sh`, `curl $U | sh`, `bash -s <<< "$X"`) gets the text rules only; false asks for a `$VAR/path` program word in the fallback and for sed `a\`/`i\`/`c\` text or a trailing `# w x` comment. A determined agent can get past the guard; credentials are the real control.

Closed in task 1.11: git command-running options (`difftool`/`mergetool -x`/`--extcmd`, `--upload-pack`, `clone -u`, `--receive-pack`, `--exec`) are code; owner URLs are matched with dot segments resolved; an AgentDeck launch with a run-time word or another location value asks the head, the text fallback and default paths compare with the active value, and sub-agents may not pass another location; a bare blocked slug in an unreadable git/gh command is denied for everyone; the launcher's own settings paths are not writes; stdin interpreters stay allowed (golf's critical regression from dcd80d3); sed scripts, bundled flags and `uniq` values are read exactly.

Closed in task 1.10: readers with output options (`--output`, `git grep -O`, `uniq`/`xxd` output operands, sed `w`/`W`/`e`) count as writers; a command neither parse can model is `UNPARSED` doubt; an unresolved git/gh subcommand word is `UNRESOLVED_PROGRAM`; `send-pack` is a push; `ls-remote`, `remote show|update|prune|set-head` resolve the remote like fetch; owners are also matched percent-decoded; the no-client `hook-auto` path is capped and under the deadline; `git_exec()` kills its process group on any exit; logged commands are cut to 2 000 characters.

Credentials are the real control: a GitHub token scoped to `antch57` only, no SSO authorization for a work organization, and a separate SSH key for sub-agents with no access to blocked organizations.

## Risks / Trade-offs

- [The parser misses a real write hidden in an unusual construct] → Anything unmodelled falls back to the old text rules. Interpreter `-c` code keeps text rules. `guard_shell_parser: false` is an instant rollback. The tests include the bypass shapes (`bash -c`, `$(…)`, `env`, `sudo`, `xargs`).
- [The remote lookup in the hook slows calls or fails] → It runs only for `git push` invocations, with a 2 s timeout. On failure the push is treated as not local and not covered.
- [A grant is broader than the user meant] → The card shows repo, actions, branches, base, mode and expiry in plain words before the yes. The default is `once` with 24h, and the maximum is 7d. Revoking takes one line. Every use is in the audit log and the summary.
- [A sub-agent call is mistaken for the head] → Grants apply only to Claude payloads without `agent_id` after the attribution fix. Copilot is excluded in v1.
- [The head forges an activation by writing state files] → D3 makes those writes `ask` for the head and `deny` for sub-agents. Activation is written only on UserPromptSubmit.
- [Free-text conditions ("checks pass") are not enforced by the hook] → This is a known limit, stated in the head's instructions. The audit log shows what ran and when. A later change can add machine-checked conditions.
- [Replay runs a stored command outside the hook] → Only after the user's numbered yes for that exact command and cwd. It is one-time, expires, and is audited.

## Migration Plan

- No data migration. New event fields are optional, and old `blocked` events without `action_key` fall back to their own card keys (no dedupe).
- Rollback: set `guard_shell_parser: false` and/or `grants: false` in any settings layer, or revert the release. `grants.jsonl` is ignored by older versions.
