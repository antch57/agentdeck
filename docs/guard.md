# The guard

The guard is a safety net, not a sandbox: AgentDeck's hook decides each Bash command before the harness runs it. Its settings are file-only keys (no flags), listed in [Settings](settings.md).

## What it does

AgentDeck's hook reads each Bash command as the programs it runs,
so a quoted word, a heredoc body or a comment no longer trips a rule, while
`$(…)`, `bash -c`, `eval` and wrappers such as `env` or `sudo` are looked
inside. A command the parser cannot model is matched as raw text, the same
rules AgentDeck used before the parser. That covers a program name built
from a variable, `$(…)`, a glob or zsh `=cmd`, an unknown wrapper option,
`${x:-…}` forms, `$'…'` escapes it cannot decode, and very deep nesting.
Scripts and embedded code (`bash file`, `source`, `<(…)`, `/dev/stdin`,
`awk`, `vim -c`, `at`, `php`/`lua`/`deno`/`bun`, `git submodule foreach`,
`git filter-branch`, command-running `git -c` keys, `alias`) get the raw-text
rules over the whole command. A `cd` only counts along an unbroken `&&` chain;
after `;`, `||`, a pipe, `&`, `popd`/`cd -` or inside `if`/loops the folder is
unknown, so a push is not treated as local, and owner checks look at every
folder it could be. zsh's `cd old new` and any `CDPATH` also leave the folder
unknown. Pushes to a local path or `file://` remote are not treated as outward.

The parser is never looser than those raw-text rules on a real command. A
program it does not know (`gtimeout`, `strace`, `fakeroot`, `bundle exec`,
`mise exec`, zsh `repeat`, `- cmd`, `always` blocks…), or any command handed
a word such as `git`, `gh`, `npm`, `curl` or `aws`, also gets the raw-text
rules over the whole command. A program word that can only be known at run
time and may be one of those tools (`g[i]t`, `$c`, `"$(echo gi)t"`), or a git or
`gh` subcommand that can only be known at run time (`git $X …`), is denied to
sub-agents and asked of the head, and so is a command nested too deep to
parse. Forms the parser does not model (arrays, a subshell in a loop, `=~`
patterns, process substitution, `case`, functions) are matched by the raw-text
rules only (`coproc` is read like `time` or `nohup`: the command after it is
checked); in those, an expansion where a program name goes, in a git or `gh`
subcommand slot (`git $X status`), or as the command of a wrapper (`eval "$X"`,
`sudo $P`, `bash -c "$X"`) is still denied to sub-agents and asked of the head. A shell or interpreter reading its code from stdin
(`python3 - <<EOF`, `| bash`) gets the raw-text rules over the whole command,
heredoc body included. Program names are matched in lower case.
Commands over 16 000 characters or 100 `cd` steps are not modelled at all: a
blocked owner named in them is denied, otherwise a sub-agent is denied and the
head asked. The whole decision also has a 7 second budget (the hook timeout is
10 s); past it the same answer applies. If the guard itself fails (a bug, a
settings file it can't read), a sub-agent is denied and the head is asked for
anything but a plain read.

The guard is a safety net, not a sandbox: credentials are the real backstop
(keep work-org tokens off the machine). Direct writes into the client's state
directory, AgentDeck's own files or its settings (`~/.agentdeck/`, every
`agentdeck.settings.json` and `agentdeck.json`, the profile's and workspace's
`.mcp.json`) ask the head and are denied for sub-agents. Known readers (`cat`,
`grep`, `sed` with no `-i`, `w`/`W` or `e`, `sort` with no `-o`, `uniq` and `xxd`
with no output file,
`ls`, `diff`, `git log`/`show`/`diff` without `--output`, `git status`, listing forms
such as `git branch -a`, `git stash list`, `git worktree list`, `git remote -v`,
`git config --get`, `git tag -l`, and `gh … view|list|status|diff|checks`) and
running `python3 agentdeck.py …` are fine, and so are `openspec`, `pytest`,
`make` and `npm`/`cargo`/`go` test and run commands. Any other program is
assumed to write every path it is given that exists or contains `/` (`perl
-pi`, `ed`, `curl -o`, `tar -C`, `chmod`, `git -C <root> checkout`…).
Interpreters count only absolute paths they name and paths in their inline
code, so `python3 -m unittest` inside the checkout does not ask. Settings are
also protected by pattern and folder: a write target still to be expanded
(`agentdeck.settings.{json,bak}`, `*.json`, `"$out"`) counts when it could
land on a settings file, and so does copying, `rsync`, `tar -C` or `unzip -d`
into the workspace, a folder above it, the profile folder or `~/.agentdeck`.
So a sub-agent should write to literal paths. A sub-agent may run only
AgentDeck's read, feedback and settle commands (`feedback`,
`feedback-reply`, `feedback_items`, `settle`, `names`, `board`, `summary`,
`thread list`…). `hook`, `clear`, `wait`, `answer`, thread writes and the rest
belong to the head, so a sub-agent cannot answer for the user. The head is
asked before running AgentDeck with a `--config`, `--home`, `--workspace` or
`--workspaces` other than the active one (`agentdeck acme restart --config
other.json`), or with a word only known at run time in its flags
(`agentdeck acme restart $FLAGS`), since that window's hooks would read other
settings; sub-agents may not pass another one at all. Values of git options
that run a command (`difftool -x`/`--extcmd`, `--upload-pack`, `clone -u`,
`--receive-pack`, `--exec`) are checked like code. Sub-agents are
also denied code that reaches AgentDeck's hook through a link, a copy,
`runpy`/`importlib`/`exec`, or a script that names AgentDeck with `hook`,
`UserPromptSubmit` or an authorization. A yes only ever drops AgentDeck's own
card; it never turns into an allow, so the harness's own prompt still applies.

Before any of that, a command touching a `blocked_owners` repo is denied
outright ([Block work or other accounts](#block-work-or-other-accounts)). If
the guard itself fails (a bug, malformed settings), it falls back to the
raw-text rules and the owner scan, never to allowing. All git lookups in one
hook call share a cache and a 5 second budget, and each runs in its own
process group that is killed on timeout. `hook-auto`, the Claude plugin's
entry, fails closed the same way on an error. When no client matches the
session (a Claude session outside AgentDeck, since the plugin is global), only the raw-text
rules and the blocked-owner scan (names from the global file) decide: a
blocked owner is denied, a raw-text match denies a sub-agent and asks the
head, a command past the size cap or the time budget denies a sub-agent and
asks the head, and anything else gets no decision. Logged commands (events and
cards) are cut to 2 000 characters.

## What the guard cannot do

The guard is best-effort. It runs as the same
Unix user as the agents, so:
- A script written to a temp path and then run is invisible to it. The guard
  reads a script for plain mentions of AgentDeck's hook, but a script can
  push, call the GitHub API, rewrite settings or feed the hook through
  encoded or built-up names.
- A hook payload can't be authenticated: the harness's UserPromptSubmit
  payload carries nothing a shell can't copy.
- It does not see what a `make` target or an interpreter script does, or
  what `curl` reads.
- An SSH host alias (`git@work:owner/repo`) is judged by its path owner only,
  without reading `~/.ssh/config`.
- The `blocked_owners` check covers Bash `gh`/`git` (and GitHub URLs in any
  command), not MCP GitHub tools.
- Known ways past the `blocked_owners` check: `gh` organization flags and
  numeric ids (`gh secret list -o org`, `gh api repositories/<id>`), git
  config pulled in through `git -c include.path=…` or `GIT_CONFIG_GLOBAL`,
  `git lfs`, `xargs git …`, URLs in `.gitmodules`, a repo copied or linked
  elsewhere within the same command, a glob in a script path, a script
  written to a file and then run, and an `agentdeck` launch with another
  settings file that the head is asked about and the user approves.
- A path word like `x://…` with a real folder named `x:` is read as a URL, so
  a program such as `sqlite3` or `unzip` given it can reach state files.
- The time-budget answer and the error answer can differ for the same command
  (the budget answer only checks blocked names as substrings).
- Inside an AgentDeck checkout, some read-only commands still ask the head
  (`git fetch`, `brew info a/b/c`, `tar tzf …`, `shellcheck …`).
- Programs treated as readers that can write or run code keep turning up (the
  last rounds found `git log --output`, `git grep -O`, `git difftool -x`, sed
  `w`). git tools set by name in config (`difftool --tool`,
  `diff.external`, `core.pager`) are not read. Expect more of this class.
- Outside AgentDeck (no client matched), any command over 16 000 characters
  asks the head.
- A shell fed run-time text on stdin (`echo $P | sh`, `curl $U | sh`,
  `bash -s <<< "$X"`) gets the raw-text rules only, with no extra doubt.
- Some false asks remain: a `$VAR/path` program word in a command the parser
  can't read, and sed `a\`/`i\`/`c\` text or a trailing `# w x` comment read
  as a write.
- In short: a determined agent can get past the guard. It is a seatbelt for
  honest mistakes; credentials and a read-only settings file are the real
  control.

The real controls are credentials and the harness's permission prompt. The
GitHub tokens and SSH keys on the machine must have no access to the accounts
you block, and no push rights where a push needs your yes: a GitHub token
scoped to your own account only, no SSO authorization for a work organization,
and a separate SSH key for sub-agents. Also make the global settings file that
holds `blocked_owners` read-only, so no command can empty it:
`chmod 444 ~/.agentdeck/agentdeck.settings.json`, or on macOS
`chflags uchg ~/.agentdeck/agentdeck.settings.json` (undo with
`chflags nouchg` before you edit it). Keep the harness's
own permission prompt or sandbox as the last gate for anything outward.

## Block work or other accounts

If you work for an employer or a client, or share a machine with other
GitHub accounts, list the GitHub owners (organizations or users) AgentDeck
must never touch. AgentDeck can't tell which accounts are yours, so nothing
is detected: only the names you list count. Put them in your global settings
file, `~/.agentdeck/agentdeck.settings.json` (or the file `--config`
names):

```json
{
  "blocked_owners": ["org-one", "org-two"]
}
```

The default is an empty list, which blocks nothing. Names compare
case-insensitively. For a listed owner, the head and every sub-agent are
denied, with no card and no way to approve:
- `gh` commands on its repos (`-R`, `--repo`, `--owner`, `GH_REPO`, `gh api`
  paths, search qualifiers such as `org:` and `user:`, graphql `owner:` and
  `login:`);
- git remote commands: `push`, `send-pack`, `fetch`, `pull`, `clone`,
  `ls-remote`, `remote add`/`set-url`/`show`/`update`/`prune`,
  `submodule add`, through the URL or the folder's remotes, `insteadOf` rules
  included, owners written percent-encoded (`evil%63orp`) and URLs with dot
  segments (`github.com/you/../org-one`);
- `git init` plus `remote add`, and `gh repo clone`;
- local git writes in a folder whose remotes belong to a listed owner:
  `commit`, `tag`, `branch` create or delete, `merge`, `rebase`,
  `cherry-pick`, `am`, `stash`, `add`, `rm`, `mv`, `checkout -b`,
  `switch -c`, `worktree add`, `reset`. Read-only git (`status`, `log`,
  `diff`, `show`) still works;
- any command that names a listed owner in a GitHub URL or slug form,
  anywhere: `curl https://api.github.com/repos/org-one/…`,
  `raw.githubusercontent.com/org-one/…`, `go get github.com/org-one/…`,
  `brew tap org-one/…`, `pip install git+https://github.com/org-one/…`, even a
  commit message.

When the guard can't be sure (a command it can't parse, an unknown program,
embedded code, `GIT_DIR`/`--git-dir` or injected git config, a failed git
lookup), it also scans the `.git/config` of every folder the command may run
in. When an owner is hidden behind an expansion (`gh repo view
"$OWNER/x"`, `git clone $URL`) and the list is not empty, the command is
denied: write the owner out.

**Layers.** `blocked_owners` is the union of every settings file: workspace
files, the client profile and the global file. A nearer file can add names
but never remove one, and `[]` in a nearer file changes nothing. To remove a
name, edit the file that lists it (normally the global file). AgentDeck keeps
the last list it read in the client's `state/blocked-owners.json`. If a
settings file can't be read, that saved list is used. If neither can be read,
git and gh network commands are denied to sub-agents and asked of the head.

This is a safety net, not a guarantee. Keep tokens and SSH keys for blocked
accounts off the machine (see [What the guard cannot do](#what-the-guard-cannot-do)).

## Rollback switch

If the parser misjudges a command you trust, set `"guard_shell_parser": false`
in a settings file. The guard then matches the raw command text, as AgentDeck
did before the parser existed. It is a file-only key; see
[Settings](settings.md).
