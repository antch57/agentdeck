# Design: settings parity

## Precedence

CLI flag > nearest directory file (workspace up to home) > client profile >
global file > built-in default. Plain values: first layer that sets it wins.
Objects (`models`, `plugins`, `skills`): merged key by key in the same order.

## Schema

One `SETTINGS_SCHEMA` table (key, flag, type, default, help, scope) is the
source of truth. It drives:

- flag parsing and validation,
- `agentdeck.py config <client>` rows and sources,
- `--help` text and the README settings tables,
- a test that fails if the schema, `--help` and README disagree.

## Naming

`quiet_minutes` -> `--quiet-minutes N`. Booleans take `--x` and `--no-x`.
Objects take repeatable `--model ROLE=NAME`, `--plugin NAME=on|off`,
`--skill NAME=STATE`. `--harness`, `--claude`, `--copilot` stay.

## Where flags go

`agentdeck.py` accepts settings flags before the subcommand only, because
`wait`, `note` and `feedback` take free text that may contain `--...`.
`bin/agentdeck` accepts them anywhere after the client and learns the flag
names from a new `agentdeck.py flags` command, so the shell script keeps no
copy of the schema.

## Flags to subprocesses without env vars

The active flags are prefixed onto: every tmux pane command, the hook command
written by `profile_hooks`, and the `{agentdeck}` placeholder in sub-agent
prompts (now script plus flags). `is_agentdeck_hook_group`'s regex must match
both the new hook text and the old flag-less text. Copilot's `hook-auto`
carries no flags (cwd lookup, files only); this is the documented limit.

## Environment variables

Settings are flags and config keys only. Variables that are internal
plumbing or test isolation may stay, undocumented and not part of the schema.

| Variable | Verdict | Replacement |
|---|---|---|
| `HARNESS`, `PERSONALITY` | retired | flag + key |
| `HOME`, `WORKSPACES` | retired | flag, or the global file only |
| `CONFIG` | retired | `--config FILE` |
| `NOTIFIER_APP` | retired | flag + key |
| `ROOT`, `CLIENT` | internal, stay | none (undocumented) |
| `DESKTOP_LOG`, `NOTIFY_LOG`, `UPDATE_STAMP`, `CLAUDE_PROJECTS` | internal, stay | none (undocumented, not settings) |
| `RULE` | not an env var (a regex constant) | none |

Tests keep using the internal variables for isolation where that is simpler.
`AGENTDECK_POPUP_LOG` is set by tests but read nowhere; remove it from tests.

## Location keys

`home` and `workspaces`: flag or global file only. `workspace`: flag or client
profile only. A directory or profile file that sets a location key it may not
set is not an error: the value is ignored and AgentDeck prints one stderr
warning, then starts normally. Format:

`warning: <file> sets "<key>", which is ignored there; only the global file or --<flag> sets it`

Today such a value is silently ignored (`profiles_home()` and
`workspaces_home()` read only `settings()`, the global file); the change keeps
that behavior and makes it visible. The warning is printed once per file and
key per process, so repeated `settings_layers()` calls do not repeat it.

## `config` output

Every schema key, including `harness_command`, `notifier_app`, `home`,
`workspaces`, `workspace`. Source column: the flag name, a file path,
`<client> profile`, `global <path>`, or `built-in`. Unset optional values show
`(unset)`.

## Validation

One function validates flags and file values: `invalid <key> <value> from
<source>: expected <what>`. Unknown flags and missing values also error.

## Migration

A retired variable still set prints one stderr line naming its replacement and
is ignored. README "Upgrading" table carries the same mapping; a test checks
every retired name has one.

## Risks

- Hook command and regex change: old installs keep working because the regex
  still matches the flag-less form.
- Tests that set `AGENTDECK_ROOT` keep doing so; only tests of retired
  variables move to flags or files.
