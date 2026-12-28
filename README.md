# AgentDeck

AgentDeck is a macOS workspace for coordinating AI harnesses. You talk
to one head agent; it delegates work to focused sub-agent groups, combines
their reports, and gives you a concise readout. The tmux layout shows the
head agent, active groups, board, waiting items, and feedback log.

## Choose an installation mode

AgentDeck has two supported installation modes:

| Mode | Install with | Includes |
| --- | --- | --- |
| Full package | Clone the repository and run `./install.sh` | `agentdeck` launcher, tmux dashboard, board, waiting cards, Lessons & Feedback, notifications, hooks, and harness integration |
| Harness plugin | Install through Copilot or Claude's plugin system | Head agent, groups, skills, personality, and harness hooks without the tmux dashboard |

### Full package installation

Install the harness you want to use first. Claude Code is the default adapter;
Copilot CLI is also supported.

```sh
git clone https://github.com/antch57/agentdeck.git ~/da_lab/tooling/agentdeck
cd ~/da_lab/tooling/agentdeck
./install.sh
```

The installer:

- checks for Python 3, Git, tmux, and GitHub CLI (`gh`);
- installs missing Homebrew-managed tools;
- links the `agentdeck` command into `~/bin`; and
- never changes client state, workspaces, credentials, or harness state.

It is safe to run again. Check an existing installation without changing
anything:

```sh
./install.sh --check
```

To remove the launcher link without removing the checkout or dependencies:

```sh
bash uninstall.sh
```

To also remove the optional desktop notifier:

```sh
bash uninstall.sh --remove-notifier
```

Show the installed version or the main commands without selecting a client:

```sh
agentdeck --version
agentdeck --help
agentdeck                  # list clients
agentdeck <client>         # open a client's dashboard
agentdeck <client> stop   # stop its dashboard
agentdeck update           # update AgentDeck
```

### Versioned releases

Release metadata is kept in the plugin manifests and must remain at the same
semantic `MAJOR.MINOR.PATCH` version (non-negative integers without leading
zeroes). Increment MAJOR for breaking changes, MINOR for backward-compatible
features, and PATCH for backward-compatible fixes or release-worthy
documentation-only changes. To cut a release, update these files:

- `plugin.json`
- `.claude-plugin/plugin.json`
- `.claude-plugin/marketplace.json`
- `.github/plugin/marketplace.json`

Commit that change, then create and push a matching annotated tag in the exact
`vMAJOR.MINOR.PATCH` form, such as `v0.1.0`. GitHub Actions validates pull
requests and builds reproducible
`.tar.gz` and `.zip` source archives for the tag, then publishes them on the
GitHub release using the repository-provided `GITHUB_TOKEN`. No additional
secret is required. The release workflow needs the `contents: write`
permission; repository settings must allow GitHub Actions to create releases.
No release or tag is created by local scripts.

Run the same packaging checks locally with:

```sh
python3 scripts/package.py --check
python3 scripts/package.py --check --tag v0.1.0
python3 scripts/package.py --output-dir dist
```

The release workflow intentionally uses native tag-triggered GitHub Actions
instead of semantic-release. Version changes are explicit in the manifests,
the tag is checked against them, and the archives are built deterministically;
this avoids adding a Node-based release tool and keeps the existing
`vMAJOR.MINOR.PATCH` contract.

### Conventional Commit release automation

`.github/workflows/semantic-version.yml` provides the semantic-release-style
flow without a Node dependency. After a release tag exists, it reads commits
since that tag and applies these rules:

- `feat` -> MINOR
- `fix`, `perf`, `refactor`, `revert`, and release-worthy `docs` -> PATCH
- `!` or a `BREAKING CHANGE:` footer -> MAJOR
- other types, such as `chore`, `ci`, `test`, and `style`, do not release

The workflow opens a concise `chore/release-vMAJOR.MINOR.PATCH` release PR
with all four manifest updates. A separate merge-controlled workflow creates
and pushes the matching annotated tag only after that PR is merged. The
existing tag workflow then validates the tag and builds the deterministic
Python archives. The first `v0.1.0` tag remains a manual bootstrap;
subsequent releases can be automated. Run
`python3 scripts/release_version.py --dry-run` locally to inspect the next
release without changing files.

After a successful GitHub Release, the release workflow downloads the tarball,
calculates its SHA-256, and opens a pull request in `antch57/homebrew-tap`
updating the root-level `agentdeck.rb` formula (creating it from the local
scaffold on the first release). Configure a fine-grained
`HOMEBREW_TAP_TOKEN` secret with access to that repository and Contents
read/write plus Pull requests read/write permissions. An equivalent GitHub App
token may be used by adapting the checkout and `GH_TOKEN` steps. The
semantic-version workflow needs `contents: write` and
`pull-requests: write` to push its release branch and open the release PR.
The merge-controlled tag workflow and release workflow need `contents: write`;
no token is stored in the repository.

If the GitHub Release is already published but the Homebrew job needs to be
retried, use the workflow's **Run workflow** action and enter the existing
`release_tag` (for example, `v0.1.0`). This dispatch path skips GitHub Release
publication, downloads only that tagged asset, and opens or updates the
corresponding Homebrew formula pull request.

### Homebrew distribution

`agentdeck.rb` is tap scaffolding for a macOS Homebrew formula. The
formula installs the released deterministic source archive under `libexec`
and exposes `bin/agentdeck`; it depends on Homebrew's `gh`, `git`, `python`,
and `tmux` formulas. `terminal-notifier`, Claude, and Copilot remain optional,
matching the installer behavior and the existing `osascript` fallback.

The existing tap is `antch57/homebrew-tap`. Its current convention places
formula files at the tap root, so the expected integration path is
`antch57/homebrew-tap/agentdeck.rb`; the local scaffold mirrors that path.
The workflow seeds this file only when the tap does not already contain it,
then updates the URL and checksum before opening the tap pull request.
For a local dry run, calculate the artifact checksum with
`shasum -a 256 dist/agentdeck-<version>.tar.gz`. This is an expected value
only for an archive built from the same commit; the tap update must verify the
downloaded GitHub release asset independently.

The formula is intentionally excluded from release archives because it belongs
in a tap, not in the application payload. After publishing a tagged release,
download its
`agentdeck-MAJOR.MINOR.PATCH.tar.gz` asset, calculate its SHA-256, update the
URL, version tag, and checksum together, and submit the formula change to the
tap; the
formula's `test` block verifies that the installed launcher is exposed.

If your shell cannot find `agentdeck`, add `~/bin` to your `PATH`:

```sh
export PATH="$HOME/bin:$PATH"
```

Add that line to `~/.zprofile` or `~/.bash_profile` to keep it permanently.

## Choose where data lives

You do not need to keep client profiles inside the AgentDeck checkout.
Put the settings in `~/.agentdeck/agentdeck.settings.json`:

```sh
mkdir -p ~/.agentdeck
cat > ~/.agentdeck/agentdeck.settings.json <<'JSON'
{
  "home": "~/.agentdeck/profiles",
  "workspaces": "~/agentdeck-workspaces",
  "harness": "claude"
}
JSON
```

`home` contains each client's profile, connector settings, and local state.
`workspaces` contains the client workspaces.

## Settings files

Every setting is a command-line flag or a key in an `agentdeck.settings.json`
file; AgentDeck reads no settings from environment variables. The file can sit
in any directory: a client's workspace, a folder above several client
workspaces, your home folder. When AgentDeck starts a client it collects, from
strongest to weakest:

1. Flags on the command line (this run only, see [flags](#settings-flags)).
2. `agentdeck.settings.json` in the client's workspace, then in each folder
   above it up to your home folder (nearest first).
3. The client profile's own `agentdeck.settings.json`.
4. The global file: the one named by `--config FILE`, else
   `~/.agentdeck/agentdeck.settings.json`.
5. Built-in defaults (in the code; there is no defaults file to edit).

They merge. A plain value (`style`, `quiet_minutes`, ...) comes from the
strongest layer that sets it. The objects `models`, `plugins` and `skills`
merge entry by entry, so a workspace file can change only `build` while the
global file sets `qa`. Nothing here ever edits `~/.claude/settings.json`. See
every value and where it came from:

```sh
python3 agentdeck.py config <client>
```

The "Set in" column says where a key may be set besides its flag. The guard's
keys ("file only") have no flag, so a command line can never loosen the guard. The location keys `home` and `workspaces` belong to the global file,
and `workspace` to the client profile: a nearer file that sets one is ignored
for that key, with one warning naming the file and key, and AgentDeck starts
normally. `agentdeck --help` prints the same list.

<!-- settings-table:start -->
| Key | Flag | Set in | Purpose | Built-in default |
| --- | --- | --- | --- | --- |
| `harness` | `--harness` | any file | Harness adapter used to launch the head agent (`claude` or `copilot`) | `claude` |
| `harness_command` | `--harness-command` | any file | Command template for a custom harness | unset |
| `personality` | `--personality` | any file | Voice and tone ([personality](#choose-a-personality)) | `default` |
| `style` | `--style` | any file | Technical style ([technical style](#technical-style)) | `conventional` |
| `quiet_minutes` | `--quiet-minutes` | any file | Minutes before an inactive subagent gets a waiting card | `10` |
| `desktop_notifications` | `--[no-]desktop-notifications` | any file | Desktop notifications for waiting cards | `true` |
| `notifier_app` | `--notifier-app` | any file | App that posts desktop notifications (unset: `~/Applications/AgentDeck.app`, then `terminal-notifier` on `PATH`) | unset |
| `autopilot` | `--[no-]autopilot` | any file | Keep working without stopping to ask: Copilot `--autopilot`, Claude `--permission-mode auto` | `true` |
| `subagent_plugins` | `--subagent-plugins` | any file | Plugins (by name, comma separated on the flag) whose skills the groups read from disk instead of the session loading them | `["superpowers"]` |
| `models` | `--model` | any file | Model per role, `ROLE=NAME` on the flag (repeatable): `orchestrator`, `subagents` (built-in agent types such as general-purpose), or a group name | see Default models |
| `plugins` | `--plugin` | any file | Plugins on or off for the head session (Claude or Copilot), `NAME=on` or `NAME=off` on the flag (repeatable); `"*"` covers every installed plugin not named | `{"*": false}` |
| `skills` | `--skill` | any file | Skills, `NAME=STATE` on the flag (repeatable): `on`, `name-only`, `user-invocable-only` or `off` (Claude only: Copilot has no per-session skill switch) | all on |
| `config` | `--config` | flag only | The global settings file to read instead of `~/.agentdeck/agentdeck.settings.json` | unset |
| `home` | `--home` | flag, global file | Directory containing client profiles and state | `<checkout>/clients` |
| `workspaces` | `--workspaces` | flag, global file | Directory containing client workspaces | `~/da_lab/clients` |
| `workspace` | `--workspace` | flag, profile file | This client's workspace path | `<workspaces>/<client>` |
| `guard_shell_parser` | none | file only | Decide Bash commands from the programs they run; `false` falls back to matching the raw command text | `true` |
| `blocked_owners` | none | file only | GitHub owners (accounts or orgs, case-insensitive) whose repos are never touched: `gh`, git remote commands and local git writes in their repos are denied for the head and sub-agents alike, with no card and no way to approve it. Only listed names count; the list is the union of every settings file ([details](#block-work-or-other-accounts)) | `[]` |
| `grant_owners` | none | file only | GitHub owners a scoped grant may name (planned; not read yet) | `[]` |
| `grants` | none | file only | Scoped grants for the head; `false` turns them off (planned; not read yet) | `true` |
| `allow_card_hours` | none | file only | Hours before an ALLOW card expires (planned; not read yet) | `24` |
<!-- settings-table:end -->

**Guard.** AgentDeck's hook reads each Bash command as the programs it runs,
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
process group that is killed on timeout. The Copilot `hook-auto` path fails
closed the same way on an error. When no client matches the session (a normal
Copilot session, since the hook is installed globally), only the raw-text
rules and the blocked-owner scan (names from the global file) decide: a
blocked owner is denied, a raw-text match denies a sub-agent and asks the
head, a command past the size cap or the time budget denies a sub-agent and
asks the head, and anything else gets no decision. Logged commands (events and
cards) are cut to 2 000 characters.

**What the guard cannot do.** The guard is best-effort. It runs as the same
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

Default models: **opus** where judgment is the job (design, build, review,
security); **sonnet** for the orchestrator, which mostly coordinates, for
built-in subagents, and for research, qa, integrations, triage,
documentation and release. A model is an alias (`opus`, `sonnet`, `haiku`) or
a full model id; `"default"` leaves the choice to the harness. On Copilot the
aliases become Copilot's ids (`sonnet` → `claude-sonnet-5.5`); the
orchestrator goes in with `--model` and each group's model in its agent
file's `model:` line. Checked with Copilot CLI 1.0.128: Copilot reads the
group's model, but on the tested account a delegated group still ran on the
head's model, so per-group models are only certain under Claude.

**Superpowers runs only in the groups.** The head agent's session starts with
superpowers off (no startup hook, no skill listing). Each group's prompt
instead names the exact `SKILL.md` to read and follow (test-driven
development and verification for build, brainstorming for design,
requesting-code-review for review), and the session may read those files
without a permission prompt. This works under either harness: AgentDeck finds
the plugin in the client harness's own plugin folder first
(`~/.claude/plugins` or `~/.copilot/installed-plugins`), and allows the reads
with `Read(...)` rules for Claude or `--add-dir` for Copilot. OpenSpec is a
CLI, installed separately: the design group runs it directly. Run
`openspec init --tools claude` or `--tools github-copilot` in each repo; it
creates the repo's `openspec/` folder and that tool's OpenSpec skills. Put a plugin in `plugins` with `true` to load it
in the head agent's session after all.

### Block work or other accounts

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
accounts off the machine (see [What the guard cannot do](#settings-files)).

### Settings flags

A flag wins over every settings file for that run. `agentdeck <client>` takes
flags anywhere after the client, and every pane and hook of that window gets
them; `agentdeck.py` takes them before the subcommand, because commands such
as `wait` and `note` take free text. Booleans take `--name` and `--no-name`;
`--model`, `--plugin` and `--skill` repeat and merge entry by entry, like the
files. Paths may use `~`.

```sh
agentdeck acme --model build=sonnet --no-autopilot
agentdeck acme --config ~/alt/agentdeck.settings.json --workspaces ~/alt/clients
python3 agentdeck.py --quiet-minutes 5 config acme
```

A bad value stops the run with one line, for example
`invalid quiet_minutes soon from --quiet-minutes: expected a number`; a bad
value in a file names the file instead. Copilot's global hook (`hook-auto`)
is shared by every client and carries no flags, so a one-off flag does not
reach it: put a lasting choice in a settings file.

### Upgrading from environment variables

Older versions read these environment variables. AgentDeck now ignores them:
one still set prints a warning naming its replacement. Move each value to the
flag or the settings key:

<!-- upgrading-table:start -->
| Old variable | Use instead |
| --- | --- |
| `AGENTDECK_HARNESS` | `--harness` (or `--claude`, `--copilot`), or the `harness` key |
| `AGENTDECK_PERSONALITY` | `--personality`, or the `personality` key |
| `AGENTDECK_HOME` | `--home`, or the `home` key in the global file |
| `AGENTDECK_WORKSPACES` | `--workspaces`, or the `workspaces` key in the global file |
| `AGENTDECK_CONFIG` | `--config FILE` |
| `AGENTDECK_NOTIFIER_APP` | `--notifier-app`, or the `notifier_app` key |
<!-- upgrading-table:end -->

Settings files are now checked strictly: a true/false setting must be a JSON
boolean, not a string. `"autopilot": "false"` stops the run with
`invalid autopilot false from global ~/.agentdeck/agentdeck.settings.json:
expected true or false`; write `"autopilot": false`. On the command line a
boolean flag takes no value: use `--autopilot` or `--no-autopilot`, not
`--autopilot=false`.

## Choose a personality

A personality is voice and tone only: how AgentDeck talks, not what it does.
Git, lint and pull-request conventions are the client's
[technical style](#technical-style), kept separate so a personality never bends
them. The default personality is relaxed, sharp, and lightly playful.

Use a built-in preset:

```sh
agentdeck personality list
agentdeck personality use default
agentdeck personality use focused
agentdeck personality use playful
```

Create your own Markdown personality:

```sh
agentdeck personality create my-voice
$EDITOR ~/.agentdeck/personalities/my-voice.md
agentdeck personality use my-voice
```

Install a community or shared preset from a local Markdown file:

```sh
agentdeck personality install ~/Downloads/team-voice.md
agentdeck personality use team-voice
```

Personality files shape the tone of every interaction, including safety
boundaries, approval requests, group handoffs, blockers, and evidence reports.
They can change how those rules are explained, but not whether the rules
apply or whether facts must be verified.

## Technical style

The technical style holds the conventions every build, review and design
follows: branch names, commit titles and trailers, linters and formatters,
pull-request titles and summaries. It is set per client:

- `style` in the client's settings names the base: a built-in
  (`conventional`, in `styles/`), a file in `~/.agentdeck/styles/`, or a path.
- The client's own `STYLE.md` (created with the client) adds its specifics,
  such as ticket keys in branch names or the lint command, and wins over the
  base.

Harness trailers are filled in for you: a Copilot client is told to keep the
`Co-authored-by: Copilot` trailer, other harnesses to keep whatever trailer
they add.

## Start AgentDeck

Create a client workspace, then launch the client:

```sh
mkdir -p "$HOME/agentdeck-workspaces/<client>/projects"
agentdeck                  # list clients
agentdeck <client>         # open or reattach the client
agentdeck <client> fresh   # start a new conversation with the configured harness
agentdeck <client> stop    # stop the client session
```

Pick the harness from the command line with `--harness claude|copilot`, or the
short `--claude` / `--copilot`. It works with any of the commands above and
applies to that launch only; without it, the `harness` setting decides
(default `claude`). A new client is created for the harness you pick.

```sh
agentdeck <client> --copilot                  # open on Copilot
agentdeck <client> restart --harness claude   # switch a running client to Claude
```

A client runs one harness at a time: if it is already open on the other
harness, AgentDeck says so and reattaches; use `restart` with the flag to
switch.

On first launch, AgentDeck creates a default client profile. Add connectors
to the generated profile only when needed. With the settings above, profiles
live under `~/.agentdeck/profiles/<client>/` and workspaces under
`~/agentdeck-workspaces/<client>/`.

## Quick Start

1. **Install the prerequisites.** AgentDeck runs on macOS and needs Python 3,
   Git, tmux, and `gh`, plus the harness you plan to use (Claude Code or
   Copilot CLI). From a checkout, run:

   ```sh
   ./install.sh
   ./install.sh --check
   ```

2. **Launch a client.** Create its workspace and open the dashboard:

   ```sh
   mkdir -p "$HOME/agentdeck-workspaces/acme/projects"
   agentdeck acme
   ```

   The first launch creates the client profile. The tmux dashboard shows the
   head-agent chat on the left, **Sub-agents** at upper right, **Board** below
   it, and **Lessons & Feedback** on the far right.

3. **Run Claude and Copilot concurrently.** Use separate clients and set each
   client's `harness` in its `agentdeck.settings.json`:

   ```json
   { "harness": "claude" }
   ```

   ```json
   { "harness": "copilot" }
   ```

   Then run `agentdeck claude-client` and `agentdeck copilot-client` in
   separate terminals. Their conversations, hooks, and state stay
   client-scoped. Copilot also needs the global hook, installed by
   `./install.sh` or `python3 agentdeck.py install-hooks`.

4. **Resume or start over.** For Copilot, the normal launch and `restart`
   resume the latest conversation in persistent autopilot mode. Use `fresh`
   when you want a new conversation:

   ```sh
   agentdeck acme restart   # close and reopen, resuming the last chat
   agentdeck acme fresh     # close and start a brand-new chat
   ```

   AgentDeck supplies Copilot's `--autopilot --add-dir`; do not replace this
   with Copilot's one-shot `--prompt` launch.

5. **Handle decisions.** **Waiting on You** cards appear in **Board** under
   **Needs Your Attention**. Read the requested action and reply in the head
   agent pane; the card's reply hint shows the expected response. **Open
   Threads** are the ledger directly below that section. Keep them current
   when work is paused, promised, or waiting on a decision:

   ```sh
   python3 agentdeck.py thread acme save "waiting for the API decision"
   python3 agentdeck.py thread acme list
   python3 agentdeck.py thread acme close L1
   ```


6. **Recover safely.** If the dashboard is stale, use `restart`; use `stop`
   to close a client cleanly, then launch it again. If the launcher or
   dependencies need repair, run:

   ```sh
   ./install.sh --check
   agentdeck update
   ```

   If `agentdeck` is not found, add `"$HOME/bin"` to `PATH`. If AgentDeck is
   already inside another tmux session, detach first or run
   `TMUX= agentdeck <client>`.

### Per-client config

Each client has a profile folder inside the configured `home` directory, with
its own `agentdeck.settings.json` for who the client is and where its work
lives:

```json
{
  "workspace": "~/workspaces/special-client",
  "connectors": ["slack"],
  "allowed_mcp_prefixes": [
    "mcp__slack__"
  ]
}
```

Any [settings](#settings-files) key whose "Set in" allows a profile or any
file may also go there, but the usual place for a client's settings is
`agentdeck.settings.json` in its workspace, which new Claude clients get with
empty `models`, `plugins` and `skills`:

```json
{
  "models": { "build": "sonnet", "research": "haiku" },
  "plugins": { "code-review@claude-plugins-official": true },
  "skills": { "pdf": "off" }
}
```

| Key | Purpose | Default |
| --- | --- | --- |
| `connectors` | Connector names shown in the client status | `[]` |
| `allowed_mcp_prefixes` | MCP tool prefixes allowed without an extra approval | `[]` |

At launch AgentDeck writes `state/claude-settings.json`: the client's
`.claude/settings.json` with `plugins`, `skills` and the `subagents` model
layered on top, and passes it with `--settings`. It applies to that session
only. Copilot clients ignore `models`, `plugins` and `skills` for now.

The generated client directory contains the generic `AGENT.md` profile.
For Copilot, the workspace receives `.mcp.json`, and AgentDeck's lifecycle
hooks are installed globally under `~/.copilot/hooks/`. Install or refresh
that hook with:

```sh
python3 agentdeck.py install-hooks
```

The installer runs this registration automatically when Copilot is installed.
The hook is global to Copilot, then routes events to the matching AgentDeck
client by workspace path. This keeps hook behavior out of individual
repositories while still allowing each client to have separate state and
rules.

When AgentDeck launches Copilot, it writes the head agent (`agentdeck`) and
one agent per group (`agentdeck-<group>`, so Copilot's built-in `research`
agent never shadows AgentDeck's) to the client's ignored
`state/copilot/.github/agents/` folder, and passes that folder with
`--add-dir`. Nothing is written into your repositories, and Copilot keeps your
own `~/.copilot` home: your global instructions and login stay in effect,
exactly as they do for Claude. Plugins follow the same `plugins` setting as
Claude: AgentDeck sets `COPILOT_PLUGIN_DIR_ONLY=true` and passes each plugin
the settings turn on with `--plugin-dir`, so superpowers stays out of the
head session there too.

### Global rules, per-client opinions

AgentDeck respects your global setup and layers its opinions on top. Keep your
personal rules in one harness-agnostic file and link each harness to it:

```sh
ln -s ~/AGENTS.md ~/.claude/CLAUDE.md
ln -s ~/AGENTS.md ~/.copilot/copilot-instructions.md
```

Both harnesses then read those rules everywhere, inside AgentDeck or not.
AgentDeck adds its per-client ways of working through launch flags only
(Claude: `--settings`, `--agents`, `--append-system-prompt`; Copilot:
`--agent`, `--add-dir`, `--additional-mcp-config`), never by swapping a
harness's home folder. A project's own `AGENTS.md` or `CLAUDE.md` stays the
project's: AgentDeck never writes one.
Keep credentials in environment variables or the MCP configuration mechanism;
do not commit secrets.

### Harness adapters

Claude Code is the built-in adapter and remains the default. A custom CLI can
be launched without changing the orchestration model by setting a command
template. Templates are executed directly (not through a shell) and support
`{client}`, `{workspace}`, `{prompt}` (the generated prompt file),
`{prompt_text}` (the prompt contents), and `{personality}`:

```json
{
  "harness": "custom",
  "harness_command": [
    "my-agent",
    "--system-prompt-file", "{prompt}",
    "--workspace", "{workspace}"
  ]
}
```

Use `{prompt}` when the harness accepts a prompt file, or `{prompt_text}` when
it accepts the prompt as an argument. Templates are argument lists (or a
shell-like string split with `shlex`); shell operators, pipes, and command
substitution are not evaluated. The executable must be installed and available
on `PATH`.

Each client may select its own harness, so separate tmux sessions can run
Claude and Copilot at the same time. Their state, prompts, hooks, and
conversation history remain client-scoped; use different client profiles when
you want both adapters open concurrently. The harness must provide its own agent/tool capabilities. AgentDeck supplies
the head-agent prompt and workspace context while retaining the same group
structure, personality, approvals, and reporting rules. Claude-specific hooks,
MCP status, and native agent definitions are only active for the Claude
adapter.

For Copilot, omit `harness_command`. AgentDeck starts Copilot in persistent
autopilot mode as the `agentdeck` head agent (`--autopilot --agent agentdeck
--add-dir <agents> --add-dir <workspace>`, plus `--additional-mcp-config
@<profile>/.mcp.json`); a normal launch or `restart` adds `--continue` to
resume the latest conversation, while `fresh` omits it. The head agent file
carries the client's head prompt, rewritten at every launch. Do not use
Copilot's `--prompt` option for the head launcher; that mode is one-shot and
exits after answering.

### Harness adapter model

Harness integration is intentionally split from the orchestration core:

| Adapter responsibility | AgentDeck core responsibility |
| --- | --- |
| Launch command and prompt injection | Client/workspace resolution |
| Global or project hook registration | Safety guards and event state |
| Harness-specific agents and permissions | Groups, personalities, and reporting |
| MCP/status integration | Board, waiting items, and notifications |

Copilot currently uses the global hook at `~/.copilot/hooks/agentdeck.json`.
Future harness adapters can register the same `hook-auto` endpoint through
their own plugin or global configuration mechanism without changing the
orchestration rules.

### Harness plugin installation

The repository contains separate native manifests for Copilot and Claude.
They share the AgentDeck components, but each harness reads its own plugin
format.

#### Copilot CLI

Once this repository is published:

```sh
copilot plugin marketplace add antch57/agentdeck
copilot plugin install agentdeck@agentdeck
```

For local development, load the repository directly:

```sh
copilot --plugin-dir .
```

#### Claude Code

The same repository includes Claude plugin metadata under
`.claude-plugin/`, shared agents and skills, and Claude-compatible hooks.
Install it through Claude's plugin/marketplace flow using this repository as
the plugin source.

Plugin installation is harness-specific: installing it in Copilot does not
install it in Claude, and vice versa. The standalone `install.sh` remains the
recommended full-package installation because it provides the `agentdeck`
launcher and visual dashboard.

## How the agent structure works

```text
You
└── AgentDeck (head agent)
    ├── Research group  → facts, lookups, and read-only investigation
    ├── Design group    → plans, requirements, OpenSpec, and acceptance criteria
    ├── Build group     → implementation, tests, and commits in worktrees
    ├── Review group    → correctness, safety, and maintainability checks
    ├── QA group        → behavior checks, regressions, and edge cases
    ├── Security group  → threat modeling and vulnerability review
    ├── Documentation   → user and developer guidance
    ├── Release group   → packaging, rollout, and rollback planning
    ├── Integrations    → APIs, connectors, schemas, and boundaries
    └── Triage group    → issue reproduction, classification, and prioritization
```

You only need to talk to AgentDeck. It chooses the group, gives each
sub-agent one bounded assignment, tracks the work, and combines the results.
Groups can use their own helpers when useful, but the head agent remains the
single point of coordination and reports blockers or approvals back to you.

## Developer commands

Run these from the checkout:

```sh
python3 -m unittest tests.test_agentdeck   # run the test suite
./install.sh --check                # verify local prerequisites
bash uninstall.sh                   # remove the launcher link
bin/make-notifier                   # build the optional desktop notifier
```

To see how much each group is using, print the usage dashboard once:

```sh
python3 agentdeck.py usage <client> --once            # last 30 days
python3 agentdeck.py usage <client> --once --days 0   # all recorded runs
```

Every row starts with the group name, then its configured model (with
`(ran <family>)` when its runs mostly used another model), its share of the
window's tokens with a bar, the token total (`n/a` when no transcript was
found) and its run count, for example
`build · sonnet · 34% ###....... · 1.2M tokens · 5 runs`. Tokens are read from
Claude Code subagent transcripts and include cache reads and writes. The
window defaults to 30 days, standing in for the monthly token reset; drop
`--once` to keep it refreshing like the board.

The launcher and updater can also be run directly:

```sh
bin/agentdeck <client>
bin/update
```

`agentdeck update` is safe to run regularly. It fast-forwards a clean checkout
from its `origin` branch, skips source updates when local changes are present,
refreshes dependencies and panes, and runs the test suite. The launcher also
starts the updater's quiet weekly check automatically.

## How it is organized

| Path | Purpose |
| --- | --- |
| `agentdeck.py` | Core state, hooks, panes, and command handlers |
| `bin/agentdeck` | Main launcher and tmux layout |
| `bin/update` | Dependency, notifier, and pane updater |
| `clients/` | Default client profiles and local configuration |
| `sub_agents/` | Group directories, each with `AGENT.md` and `GUIDE.md` |
| `tests/` | Python test suite |
| `DESIGN.md` | Architecture and behavior |
| `NEXT.md` | Current handoff and priorities |

## Troubleshooting

**`agentdeck: command not found`**

Add `~/bin` to `PATH`, then start a new shell:

```sh
export PATH="$HOME/bin:$PATH"
```

**A configured harness cannot be started**

Check the command in `harness_command` (or install the selected harness), then
rerun:

```sh
./install.sh --check
```

**A client does not appear**

Create its workspace directory and launch AgentDeck again:

```sh
mkdir -p "$(python3 agentdeck.py workspace-home)/<client>/projects"
agentdeck
```

## Project status

AgentDeck is currently macOS-only. Read `DESIGN.md` before changing the
orchestration model, and `NEXT.md` for the next planned improvements.
