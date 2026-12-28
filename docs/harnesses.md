# Harnesses and plugins

Claude Code is the default harness; Copilot CLI and custom commands are also supported.

## Global rules, per-client opinions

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

## Harness adapters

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

## Harness adapter model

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

## Harness plugin installation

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
