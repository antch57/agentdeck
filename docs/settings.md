# Settings

Every AgentDeck setting is a flag or a key in an `agentdeck.settings.json` file.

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
keys ("file only") have no flag, so a command line can never loosen the guard
([guard](guard.md)). The location keys `home` and `workspaces` belong to the global file,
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
| `blocked_owners` | none | file only | GitHub owners (accounts or orgs, case-insensitive) whose repos are never touched: `gh`, git remote commands and local git writes in their repos are denied for the head and sub-agents alike, with no card and no way to approve it. Only listed names count; the list is the union of every settings file ([details](guard.md#block-work-or-other-accounts)) | `[]` |
| `grant_owners` | none | file only | GitHub owners a scoped grant may name (planned; not read yet) | `[]` |
| `grants` | none | file only | Scoped grants for the head; `false` turns them off (planned; not read yet) | `true` |
| `allow_card_hours` | none | file only | Hours before an ALLOW card expires (planned; not read yet) | `24` |
<!-- settings-table:end -->

Default models: **opus** where judgment is the job (design, review,
security); **sonnet** for the orchestrator, which mostly coordinates, for
built-in subagents, and for build, research, qa, integrations and
documentation; **haiku** for triage and release, where output is cheap to
check. These defaults aim to cut token spend:
spec and design carry the reasoning, so a well-specified build task does not
need opus. For a very large repo, put build back on opus with
`--model build=opus`. A model is an alias (`opus`, `sonnet`, `haiku`) or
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
creates the repo's `openspec/` folder and that tool's OpenSpec skills. Put a
plugin in `plugins` with `true` to load it in the head agent's session after
all.

### Settings flags

A flag wins over every settings file for that run. `agentdeck <client>` takes
flags anywhere after the client, and every pane and hook of that window gets
them; `agentdeck.py` takes them before the subcommand, because commands such
as `wait`, `thread save` and `feedback` take free text. Booleans take `--name` and `--no-name`;
`--model`, `--plugin` and `--skill` repeat and merge entry by entry, like the
files. Paths may use `~`. An open window keeps the flags it was launched with:
`agentdeck update` and its panes reuse them.

```sh
agentdeck acme --model build=opus --no-autopilot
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

## Per-client config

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
  "models": { "build": "opus", "research": "haiku" },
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
