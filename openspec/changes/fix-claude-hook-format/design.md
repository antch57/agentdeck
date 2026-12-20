# Design: fix-claude-hook-format

## Context

- `profile_hooks(client)` (agentdeck.py ~362) builds the six AgentDeck hook events (`PreToolUse` with matcher `.*`, `PostToolUse` with matcher `Agent|Task`, `SubagentStart`, `SubagentStop`, `SessionStart`, `UserPromptSubmit`), all running `python3 <agentdeck.py> hook <client>`, in Copilot's flat format.
- Its only caller is `init_client()` (~449), Claude branch, which writes `clients/<client>/.claude/settings.json` once and never overwrites.
- `launch_head()` (~354) execs `claude ... --settings <that file>` via `harness_command()`.
- Copilot does not use `profile_hooks()`: `install_copilot_hooks()` (~384) writes `<COPILOT_HOME>/hooks/agentdeck.json` and the plugin ships `hooks.json`, both in Copilot's `{"version": 1, "hooks": {event: [flat entries]}}` format. `render_status()` (~2447) only reads `enabledPlugins` from the Copilot settings path.
- `clients/agentdeck/.claude/settings.json` was hand-patched to the correct format and loads in Claude Code; it is the reference shape.

- `bin/agentdeck` runs under `set -euo pipefail`. Its `restart` and `fresh` branches run `"${TM[@]}" kill-session -t "=$client" 2>/dev/null; shift` with no fallback; with no session or no server, tmux exits 1 and the script ends before reaching `new-session`. (`stop` already has `&& ... || ...`; `confirm_close` returns 0 when there is no session.)
- `bin/agentdeck` resolves its own symlinks with `cd -P`, so under Homebrew `HOME_DIR` and `Path(__file__).resolve()` are both `/opt/homebrew/Cellar/agentdeck/<version>/libexec`. `/opt/homebrew/opt/agentdeck` is Homebrew's stable symlink to the current version (here `-> ../Cellar/agentdeck/0.2.1`).
- That resolved path is written into: Claude hook commands (`profile_hooks`), the Claude `Bash(python3 <path> *)` permission (`init_client`), the Copilot hook file (`install_copilot_hooks`, used for the per-client `state/copilot-home` at each Copilot launch and for the global `~/.copilot` by `install-hooks`), and the prompts (`role_prompt`, `agents_json`, `ledger_context`). `clients/agentdeck/.claude/settings.json` already holds `/opt/homebrew/Cellar/agentdeck/0.2.1/libexec/agentdeck.py`.
- `edits_agentdeck()` decides whether a head Bash/Edit touches AgentDeck's own files by the resolved root; it must keep working when commands use the stable path.

## Goals

- Newly generated Claude settings load in Claude Code with no settings error.
- Existing clients with flat hooks are repaired automatically on their next launch, with no manual step.
- User edits to the settings file survive the repair.
- Copilot hook format stays the same (only the script path inside it may change).
- `agentdeck <client> fresh` and `restart` launch even when nothing is running.
- A `brew upgrade` does not break hooks, permissions or prompt commands.

## Non-goals / anti-goals

- No rewrite of a settings file that is already valid: repair touches the file only when a flat entry exists.
- No regeneration of the whole file from defaults (that would clobber custom permissions, plugins and env).

## Approaches considered

1. **Fix the generator only.** Smallest change, but every existing client stays broken until someone deletes the file by hand; it would lose their edits. Rejected.
2. **Regenerate the settings file when broken.** Simple, but discards user edits to permissions, plugins and env. Rejected.
3. **Fix the generator and convert only flat hook entries in place (chosen).** Targets exactly the broken structure, is idempotent, leaves everything else alone.

Separate Claude and Copilot builders were considered; not needed, because `profile_hooks()` already serves only Claude and Copilot has its own builder. The docstring is corrected instead.

## Decisions

### Claude hook format

`profile_hooks(client)` returns, per event, a list with one matcher group:

- `PreToolUse`: `{"matcher": ".*", "hooks": [{"type": "command", "command": <cmd>, "timeout": 10}]}`
- `PostToolUse`: same with `"matcher": "Agent|Task"`
- the other four: `{"hooks": [{"type": "command", "command": <cmd>, "timeout": 10}]}` (no matcher)

This matches `clients/agentdeck/.claude/settings.json`.

### Conversion helper (pure)

`claude_hooks_from_flat(hooks) -> (new_hooks, changed)`:

- For each event whose value is a list, for each entry that is a dict:
  - an entry that already has a `hooks` list is kept unchanged;
  - an entry with a `command` and no `hooks` list is flat: it becomes `{"matcher": <matcher>, "hooks": [inner]}` (`matcher` only if present), where `inner` holds every other key of the entry, with `timeoutSec` renamed to `timeout` (an existing `timeout` wins), and `type` defaulting to `"command"`;
  - anything else is kept unchanged.
- Event order and entry order are preserved; events whose value is not a list are kept unchanged.
- `changed` is true only if at least one entry was converted. Running it on its own output returns `changed == False`.

### File repair

`repair_claude_settings(client) -> bool` on `client_dir(client)/.claude/settings.json`:

- Missing file: return False.
- Not valid JSON, top level not an object, or `hooks` present but not an object: print one warning line to stderr naming the file, leave it untouched, return False. Never raise (a launch must not fail because of this).
- No `hooks` key, or nothing converted: do not write; return False.
- Otherwise: copy the original bytes to `settings.json.bak` (overwrite allowed; repair runs at most once per file because it is idempotent), replace only the `hooks` value, write via a temp file in the same directory plus `os.replace`, `json.dumps(..., indent=2) + "\n"`, key order preserved; print one line to stderr that the hooks were repaired and where the backup is; return True.

### Where repair runs

- `launch_head()`: when `harness_name(client) == "claude"`, call `repair_claude_settings(client)` before `harness_command()`.
- `init_client()`: in the Claude branch, if the file exists, call `repair_claude_settings(client)` instead of skipping silently.

### Write rules

`init_client()` drops the two `Write(...)` entries from new profiles; the matching `Edit(...)` entries stay. Existing files keep their permissions (stated non-goal; Claude only warns about them).

### Launcher (`bin/agentdeck`)

`restart` and `fresh` become `"${TM[@]}" kill-session -t "=$client" 2>/dev/null || true; shift ...`. `stop` is unchanged. Test: run `bin/agentdeck <client> fresh` (and `restart`) in a subprocess with a stub `tmux` first on `PATH` that logs its arguments and exits 1 for `has-session` and `kill-session`, 0 otherwise; assert the log contains `new-session` and the exit code is 0.

### Stable script path

`agentdeck_script(path=None) -> Path`: take `Path(path or __file__).resolve()`; if its parts contain `Cellar/agentdeck/<version>/<rest...>` and `<prefix>/opt/agentdeck/<rest...>` exists and resolves to the same file, return that `opt` path (not resolved); otherwise return the resolved path. A git checkout or any other install is unchanged.

Use it wherever the path is written for a harness or a person to run later: `profile_hooks()`, `install_copilot_hooks()`, the `Bash(python3 <path> *)` rule in `init_client()`, and the `{agentdeck}` / path text in `role_prompt()`, `agents_json()` and `ledger_context()`. In-process `subprocess.Popen([sys.executable, __file__...])` calls stay as they are. `edits_agentdeck()` treats both the resolved root and `agentdeck_script().parent` as AgentDeck's root (both for the `python3 <root>/agentdeck.py` exemption and for the "touches the root" check).

### Stale-path repair

A pure helper `replace_stale_script(text) -> (text, changed)` replaces every match of `\S*/Cellar/agentdeck/[^/\s]+/libexec/agentdeck\.py` with `str(agentdeck_script())` when they differ.

- `repair_claude_settings()` also applies it to every hook `command` (after the format conversion) and to every `permissions.allow` string. My call: the `Bash(python3 <path> *)` rule is included, because once the hook and prompt paths change, a stale rule would make every AgentDeck command prompt for approval. Only that path text changes; no rule is added or removed. The same write rules apply (backup, atomic, no write when nothing changed).
- `repair_copilot_hook_file(path)` applies it to the commands in a Copilot hook file in the same way (missing or malformed file: leave alone, warn on malformed). `launch_head()` calls it for the global `copilot_home()/hooks/agentdeck.json` before it sets `COPILOT_HOME`; the per-client runtime file needs no repair because `ensure_copilot_agents()` rewrites it at every Copilot launch.

## Follow-ups (not in this change)

- The Copilot workspace `AGENTS.md` is written once by `init_client()` with the script path inside the role prompt and never refreshed, so existing Copilot clients keep a stale path there after an upgrade. Claude prompts are regenerated at every launch (`bin/agentdeck` runs `prompt`), so Claude is not affected.

## Risks

- A user who wrote a deliberately unusual hook entry with `command` but no `hooks` list would get it converted; that shape is invalid for Claude anyway.
- If the user installs a new AgentDeck from a checkout after using Homebrew, stale Cellar paths are rewritten to the checkout path; that is the intended "current install" behavior.
- The stderr lines appear in the tmux pane briefly before Claude starts; acceptable and useful.

## Left to the builder

- Exact helper names, as long as tests target them.
- Wording of the two stderr messages.
