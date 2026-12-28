# Proposal: every setting is a flag and a config key, no env vars

## Why

AgentDeck settings come from three uneven places. Only the harness has a
CLI flag (`--harness`, `--claude`, `--copilot`). Several settings are
reachable only through `AGENTDECK_*` environment variables, and most config
keys have no flag. The user wants one cohesive tool for daily use: every
setting is a **CLI flag** and a **config key** (global and local), and
environment variables are dropped as a configuration layer.

## What Changes

- One settings schema (`SETTINGS_SCHEMA`) lists every user setting with its
  config key, flag, type and help text. It drives flag parsing, validation,
  `config` output, `--help` and the README tables.
- Precedence: CLI flag > nearest directory settings file > client profile >
  global file (`~/.agentdeck/agentdeck.settings.json`) > built-in default.
  Objects (`models`, `plugins`, `skills`) merge entry by entry in that order.
- Every existing config key gets a flag: `--personality`, `--style`,
  `--quiet-minutes`, `--[no-]desktop-notifications`, `--[no-]autopilot`,
  `--harness-command`, and repeatable `--model ROLE=NAME`,
  `--plugin NAME=on|off`, `--skill NAME=STATE`.
- User-facing `AGENTDECK_*` variables (`HARNESS`, `PERSONALITY`, `HOME`,
  `WORKSPACES`, `CONFIG`, `NOTIFIER_APP`) are replaced by flags and keys and
  stop being read. Internal variables that make AgentDeck's own plumbing and
  tests simpler (`ROOT`, `CLIENT`, `DESKTOP_LOG`, `NOTIFY_LOG`,
  `UPDATE_STAMP`, `CLAUDE_PROJECTS`) stay, undocumented, and are not settings.
  A retired variable that is still set prints one stderr line naming its
  replacement and is otherwise ignored.
- `agentdeck.py config <client>` lists every schema key with its source (the
  flag, a file path, the client profile, the global file, or built-in).
- `home` and `workspaces` locate the settings files themselves, so they come
  only from a flag or the global file. A directory or profile file that sets
  one is still ignored, but no longer silently: AgentDeck prints one stderr
  warning naming the file and the key, then starts normally.
- `--help`, README and `DESIGN.md` document the flag, key and default for
  each setting, and a test fails if any of them drifts from the schema.

Not changing: `CLAUDE_CONFIG_DIR`, `COPILOT_HOME`, `COPILOT_PLUGIN_DIR_ONLY`
(third-party variables), the meaning of any existing setting, or the
settings-file format.

## Impact

- Code: `agentdeck.py` (settings layer, hook command, pane commands, prompt
  placeholder), `bin/agentdeck`, `bin/update`, `README.md`, `DESIGN.md`,
  `tests/test_agentdeck.py`.
- Users: anyone who set an `AGENTDECK_*` variable moves it to a flag or a
  settings file; the migration line says where.
- Known limit: Copilot's global `hook-auto` carries no flags, so a one-off
  `--harness copilot` does not reach it; it resolves the client by cwd and
  reads files only. The README says so.
