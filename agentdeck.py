#!/usr/bin/env python3
"""AgentDeck: hook handler, pane renderers and status bar for one client.

Usage:
  agentdeck.py hook <client>            Claude Code hook (reads JSON on stdin)
  agentdeck.py sub_agents <client> [--once]   Sub-agent pane
  agentdeck.py board <client> [--once]  Waiting on you / Specs pane
  agentdeck.py status <client>          tmux status bar text
  agentdeck.py refresh-mcp <client>     Refresh connector status cache
  agentdeck.py wait <client> <text>     Add a "Waiting on you" item
  agentdeck.py clear <client> <id|all>. Clear items by subagent name or agentdeck id (k1)
  agentdeck.py names <client>           Sub-agent names free to use
  agentdeck.py summary <client>         Finished work grouped by repo and change
  agentdeck.py launch-head <client> <prompt-file> [--fresh]
                                      Start the configured AI harness
  agentdeck.py install-hooks           Install the global Copilot hook
  agentdeck.py init <client>            Create a default profile for a client
  agentdeck.py clients                  List clients
  agentdeck.py profile-home             Print the configured profile directory
  agentdeck.py workspace-home           Print the configured workspace directory
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# ---------- paths and config ----------


def root():
    return Path(os.environ.get("AGENTDECK_ROOT") or Path(__file__).resolve().parent)


def config_path():
    """Find the optional global or checkout-local AgentDeck config."""
    explicit = os.environ.get("AGENTDECK_CONFIG")
    if explicit:
        return Path(os.path.expanduser(explicit))
    for candidate in (Path.home() / ".agentdeck" / "config.json",
                      root() / ".agentdeck" / "config.json"):
        if candidate.exists():
            return candidate
    return None


def settings():
    """Read path settings, raising a useful error for invalid configuration."""
    f = config_path()
    if not f:
        return {}
    try:
        data = json.loads(f.read_text())
    except (OSError, ValueError) as exc:
        raise RuntimeError("invalid AgentDeck config %s: %s" % (f, exc)) from exc
    if not isinstance(data, dict):
        raise RuntimeError("AgentDeck config must contain a JSON object: %s" % f)
    return data


BUILTIN_PERSONALITIES = Path(__file__).resolve().parent / "personalities"
USER_PERSONALITIES = Path.home() / ".agentdeck" / "personalities"


def personality_name():
    return os.environ.get("AGENTDECK_PERSONALITY") or settings().get("personality") or "default"


def personality_path(name=None):
    name = name or personality_name()
    candidate = Path(os.path.expanduser(name))
    if candidate.is_file():
        return candidate
    if candidate.suffix != ".md":
        name += ".md"
    for directory in (USER_PERSONALITIES, BUILTIN_PERSONALITIES):
        candidate = directory / name
        if candidate.is_file():
            return candidate
    raise RuntimeError("personality not found: %s (use `agentdeck.py personality list`)" % name)


def personality_text():
    path = personality_path()
    try:
        text = path.read_text()
    except OSError as exc:
        raise RuntimeError("could not read personality %s: %s" % (path, exc)) from exc
    if not text.strip():
        raise RuntimeError("personality is empty: %s" % path)
    return text.strip()


def available_personalities():
    names = set()
    for directory in (BUILTIN_PERSONALITIES, USER_PERSONALITIES):
        if directory.exists():
            names |= {p.stem for p in directory.glob("*.md") if p.is_file()}
    return sorted(names)


def personality_config_path():
    return config_path() or (Path.home() / ".agentdeck" / "config.json")


def save_personality(name):
    path = personality_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    data = settings() if path.exists() else {}
    data["personality"] = name
    path.write_text(json.dumps(data, indent=2) + "\n")


def create_personality(name):
    if not name or Path(name).name != name or Path(name).suffix not in ("", ".md"):
        raise SystemExit("personality names must be a simple name")
    if Path(name).suffix == ".md":
        name = Path(name).stem
    destination = USER_PERSONALITIES / (name + ".md")
    if destination.exists():
        raise SystemExit("personality already exists: %s" % destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("""# Custom AgentDeck personality

Describe the head agent's tone, conversational habits, and boundaries here.
Keep exact facts, approvals, blockers, and verification results plain.
""")
    return destination


def install_personality(source):
    source = Path(os.path.expanduser(source))
    if not source.is_file() or source.suffix.lower() != ".md":
        raise SystemExit("personality source must be an existing .md file")
    if source.stat().st_size > 100_000:
        raise SystemExit("personality source is too large (maximum 100 KB)")
    destination = USER_PERSONALITIES / source.name
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(source.read_text())
    return destination


def profiles_home():
    """Directory containing client profiles, state, and connector settings."""
    return Path(os.path.expanduser(os.environ.get("AGENTDECK_HOME") or
                                   settings().get("home") or str(root() / "clients")))


def client_dir(client):
    return profiles_home() / client


def state_dir(client):
    d = client_dir(client) / "state"
    d.mkdir(parents=True, exist_ok=True)
    return d


def config(client):
    f = client_dir(client) / "agentdeck.json"
    return json.loads(f.read_text()) if f.exists() else {}


def workspaces_home():
    return expand(os.environ.get("AGENTDECK_WORKSPACES") or
                  settings().get("workspaces") or settings().get("workspaces_dir") or
                  "~/da_lab/clients")


def expand(p):
    return str(Path(os.path.expanduser(p)))


def workspace(client):
    """The client's work folder: <workspace>/projects/<project>/{repos,worktrees}/."""
    return expand(config(client).get("workspace") or os.path.join(workspaces_home(), client))


def clients():
    """Clients with a profile, plus any folder in the workspaces home."""
    names = set()
    d = profiles_home()
    if d.exists():
        names |= {p.name for p in d.iterdir() if (p / "agentdeck.json").exists()}
    w = Path(workspaces_home())
    if w.exists():
        names |= {p.name for p in w.iterdir() if p.is_dir() and not p.name.startswith(".")}
    return sorted(names)


def installed_plugins():
    """Every plugin key this machine knows about, as name@marketplace."""
    home = Path(os.path.expanduser("~/.claude/plugins"))
    keys = set()
    try:
        data = json.loads((home / "installed_plugins.json").read_text())
        keys |= set(data.get("plugins", data))
    except (OSError, ValueError):
        pass
    for d in home.glob("cache/*/*"):
        if d.is_dir():
            keys.add("%s@%s" % (d.name, d.parent.name))
    for m in home.glob("synced/*/manifest.json"):
        try:
            keys |= {p["name"] + "@synced" for p in json.loads(m.read_text()).get("plugins", [])}
        except (OSError, ValueError, KeyError):
            pass
    return keys


NEW_CLIENT_MD = """# AgentDeck: {client}

You are **AgentDeck**, the orchestration assistant for the client {client}. The user talks to you in
the left pane of the agentdeck tmux window and you send out **subagent**
(background subagents) to do the work. His global rules in
the configured harness and AgentDeck profile apply in full, to you and to
every subagent member.

Starting `agentdeck {client}` counts as Anthony naming the client: do not
ask which client he is working for.

## At the start of a session

Say in two or three lines what the panes show: subagent out, items waiting,
specs in progress. Then ask what he wants to work on.

## {client} specifics

- Workspace: `{workspace}/`.
- Connectors: none yet. Add them to this folder's
  `.mcp.json` and `agentdeck.json`.
- Ticket keys, branch and commit formats: not set yet; ask Anthony.

@{agentdeck}/AGENTDECK.md
"""


def role_prompt(client):
    """The client's profile prompt with its @imports inlined."""
    profile = client_dir(client) / "AGENT.md"
    if not profile.exists():
        profile = client_dir(client) / "CLAUDE.md"
    out = []
    for line in profile.read_text().splitlines():
        if line.startswith("@") and Path(os.path.expanduser(line[1:].strip())).is_file():
            out.append(Path(os.path.expanduser(line[1:].strip())).read_text())
        else:
            out.append(line)
    return "\n".join(out) + "\n\n## Active personality\n\n" + personality_text() + "\n"


def harness_name(client):
    """Return the configured AI harness name for this client."""
    return config(client).get("harness") or settings().get("harness") or "claude"


def harness_command(client, prompt_file, fresh=False):
    """Build a harness command without assuming every harness is Claude Code."""
    name = harness_name(client)
    if name == "claude":
        args = ["claude"]
        if not fresh and has_chat(client):
            args.append("--continue")
        args += ["--agents", agents_json(client),
                 "--settings", str(client_dir(client) / ".claude" / "settings.json"),
                 "--mcp-config", str(client_dir(client) / ".mcp.json"),
                 "--append-system-prompt", Path(prompt_file).read_text()]
        return args
    if name == "copilot" and not (config(client).get("harness_command") or
                                  settings().get("harness_command")):
        return ["copilot", "--add-dir", workspace(client)]
    command = config(client).get("harness_command") or settings().get("harness_command")
    if not command:
        raise RuntimeError("harness %r needs a harness_command in AgentDeck config" % name)
    import shlex
    parts = shlex.split(command) if isinstance(command, str) else list(command)
    prompt_text = Path(prompt_file).read_text()
    values = {"client": client, "workspace": workspace(client), "prompt": str(prompt_file),
              "prompt_text": prompt_text, "personality": personality_name()}
    return [str(part).format(**values) for part in parts]


def launch_head(client, prompt_file, fresh=False):
    command = harness_command(client, prompt_file, fresh=fresh)
    os.chdir(workspace(client))
    os.execvp(command[0], command)


def profile_hooks(client):
    """Return Copilot-compatible repository hooks for this client."""
    command = "python3 %s hook %s" % (Path(__file__).resolve(), client)
    return {
        "PreToolUse": [{"type": "command", "command": command, "matcher": ".*", "timeoutSec": 10}],
        "PostToolUse": [{"type": "command", "command": command, "matcher": "Agent|Task", "timeoutSec": 10}],
        "SubagentStart": [{"type": "command", "command": command, "timeoutSec": 10}],
        "SubagentStop": [{"type": "command", "command": command, "timeoutSec": 10}],
        "SessionStart": [{"type": "command", "command": command, "timeoutSec": 10}],
    }


def copilot_home():
    return Path(os.path.expanduser(os.environ.get("COPILOT_HOME") or "~/.copilot"))


def install_copilot_hooks():
    """Install one global hook that routes events to the matching AgentDeck client."""
    destination = copilot_home() / "hooks" / "agentdeck.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    command = "python3 %s hook-auto" % str(Path(__file__).resolve())
    hooks = {event: [{"type": "command", "command": command,
                      **({"matcher": ".*"} if event == "PreToolUse" else {}),
                      "timeoutSec": 10}]
             for event in ("PreToolUse", "PostToolUse", "SubagentStart",
                           "SubagentStop", "SessionStart")}
    destination.write_text(json.dumps({"version": 1, "hooks": hooks}, indent=2) + "\n")
    return destination


def client_for_path(path):
    """Find the AgentDeck client whose workspace contains path."""
    target = Path(path).expanduser().resolve()
    matches = []
    for name in clients():
        try:
            workspace_path = Path(workspace(name)).expanduser().resolve()
            target.relative_to(workspace_path)
            matches.append((len(workspace_path.parts), name))
        except ValueError:
            continue
    return max(matches)[1] if matches else None


def handle_auto_hook(raw):
    data = json.loads(raw)
    client = os.environ.get("AGENTDECK_CLIENT") or client_for_path(data.get("cwd") or os.getcwd())
    if not client:
        return None
    return handle_hook(client, data)


def init_client(client):
    """Create a default profile for a client. Never overwrites existing files."""
    c = client_dir(client)
    c.mkdir(parents=True, exist_ok=True)
    agentdeck = str(Path(__file__).resolve())
    ws = workspace(client)
    harness = settings().get("harness") or "claude"
    files = {
        "agentdeck.json": {"harness": harness,
                           "quiet_minutes": 10, "desktop_notifications": True,
                           "connectors": [], "allowed_mcp_prefixes": []},
        ".mcp.json": {"mcpServers": {}},
    }
    for name, data in files.items():
        f = c / name
        if not f.exists():
            f.write_text(json.dumps(data, indent=2) + "\n")
    if harness == "copilot":
        Path(ws).mkdir(parents=True, exist_ok=True)
        workspace_mcp = Path(ws) / ".mcp.json"
        if not workspace_mcp.exists():
            workspace_mcp.write_text(json.dumps({"mcpServers": {}}, indent=2) + "\n")
    elif harness == "claude":
        plugins = {k: k.startswith("superpowers@") for k in installed_plugins()}
        plugins.setdefault("superpowers@claude-plugins-official", True)
        claude_settings = c / ".claude" / "settings.json"
        claude_settings.parent.mkdir(parents=True, exist_ok=True)
        if not claude_settings.exists():
            claude_settings.write_text(json.dumps({
                "env": {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "0"},
                "enableAllProjectMcpServers": True,
                "enabledPlugins": dict(sorted(plugins.items())),
                "permissions": {
                    "allow": ["Edit(%s/projects/*/worktrees/**)" % ws, "Write(%s/projects/*/worktrees/**)" % ws,
                              "Edit(%s/projects/*/repos/*/openspec/**)" % ws,
                              "Write(%s/projects/*/repos/*/openspec/**)" % ws,
                              "Bash(git status*)", "Bash(git diff*)", "Bash(git log*)", "Bash(git add *)",
                              "Bash(git commit *)", "Bash(git -C *)", "Bash(openspec *)",
                              "Bash(python3 %s *)" % agentdeck],
                    "additionalDirectories": [ws]},
                "hooks": profile_hooks(client)
            }, indent=2) + "\n")
    md = c / "AGENT.md"
    if not md.exists():
        md.write_text(NEW_CLIENT_MD.format(client=client, workspace=ws, agentdeck=Path(agentdeck).parent))
    if harness == "copilot":
        instructions = Path(ws) / "AGENTS.md"
        if not instructions.exists():
            instructions.write_text(role_prompt(client))
    return c


# ---------- events ----------


def events_file(client):
    return state_dir(client) / "events.jsonl"


def append(client, ev):
    ev.setdefault("ts", time.time())
    with open(events_file(client), "a") as f:
        f.write(json.dumps(ev) + "\n")


def read_events(client):
    f = events_file(client)
    if not f.exists():
        return []
    out = []
    for line in f.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def norm_id(a):
    a = str(a or "")
    return a[len("agent-"):] if a.startswith("agent-") else a


# ---------- labels ----------

HEADER = re.compile(r"repo:\s*(?P<repo>[^/\n]+?)\s*/\s*change:\s*(?P<change>[^/\n]+?)\s*/\s*(?P<task>task[^\n]*)", re.I)


SUBAGENT_NAMES = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india",
              "juliet", "kilo", "lima", "mike", "november", "oscar", "papa", "quebec", "romeo",
              "quinn", "riley", "casey", "jordan", "alex", "taylor", "morgan", "sam",
              "devon", "harper", "reese", "skyler"]
SUBAGENT_TAG = re.compile(r"subagent:\s*([A-Za-z]+)", re.I)


def parse_label(description, prompt):
    first = (prompt or "").strip().splitlines()[0] if (prompt or "").strip() else ""
    tag = SUBAGENT_TAG.search(first)
    subagent = tag.group(1).lower() if tag else ""
    m = HEADER.search(first)
    if m:
        clean = lambda v: "" if v.strip() in ("-", "none", "n/a") else v.strip()
        task = re.sub(r"^task\s*:\s*", "", m["task"].strip(), flags=re.I)
        return {"repo": clean(m["repo"]), "change": clean(m["change"]), "task": task, "subagent": subagent}
    return {"repo": "", "change": "", "task": (description or first or "").strip(), "subagent": subagent}


# ---------- guard ----------

WRITE_VERBS = {"create", "update", "edit", "save", "send", "post", "transition", "comment", "reply",
               "delete", "merge", "add", "remove", "upload", "publish", "write", "destructive",
               "approve", "complete", "skip", "share", "trash", "label", "unlabel", "mark", "unmark",
               "schedule", "move", "copy", "submit", "restore", "upsert", "set", "forward", "respond",
               "bulk", "apply", "rename", "stop", "run", "enrich", "score", "feedback", "switch",
               "authenticate", "begin", "disconnect", "connect", "purchase", "import", "export",
               "generate", "request", "retire", "unshare", "resolve", "recover", "declare", "pin",
               "unpin", "watch", "unwatch", "release"}
READ_VERBS = {"get", "list", "search", "read", "query", "fetch", "describe", "lookup", "discover",
              "whoami", "analyze", "aggregate", "find", "show", "view", "info", "validate", "guide",
              "check", "status"}

BASH_BLOCKS = [
    (r"\bgit(\s+(-C|-c)\s+\S+|\s+--[\w-]+(=\S+)?)*\s+push\b", "git push"),
    (r"\b(npm|pnpm|yarn|bun)\s+(i|install|add|ci|publish)\b", "package install or publish"),
    (r"\bpip3?\s+install\b|\buv\s+(add|pip\s+install)\b|\bpoetry\s+add\b", "package install"),
    (r"\bbrew\s+(install|upgrade|reinstall|uninstall)\b|\bgem\s+install\b|\bcargo\s+(install|add)\b"
     r"|\bgo\s+(get|install)\b", "tool install"),
    (r"\b(migrate|flyway|liquibase)\b|\balembic\s+upgrade\b", "database migration"),
    (r"\bcurl\b.*(-X\s*(POST|PUT|PATCH|DELETE)|--request\s+(POST|PUT|PATCH|DELETE)|--data\b|\s-d\s|\s-F\s|--form\b)",
     "HTTP write"),
    (r"\b(kubectl\s+(apply|delete|create|edit|patch|scale|rollout)|terraform\s+(apply|destroy|import)"
     r"|docker\s+push)\b", "infrastructure change"),
    (r"(--profile[ =]|AWS_PROFILE=)(?!fsprod-read\b)\S*(fsprod|dev-fs-prod)", "AWS write-capable profile"),
    (r"\bfcli\s+sudo\b(?!.*-r\s+ReadOnlySafe)", "AWS role other than ReadOnlySafe"),
]
GH_READ = re.compile(r"\bgh\s+(\w+\s+(view|list|status|diff|checks)\b|auth\s+status\b)")
# gh api is a read only with no method other than GET and no fields or input (which make it a POST).
GH_API_WRITE = re.compile(r"(^|\s)(-X|--method)(\s+|=)?(?!GET\b)[A-Za-z]|(^|\s)(-f|-F|--field|--raw-field|--input)")


def gh_write(cmd):
    """Is any gh call in this command line a write? Each call is checked on its own."""
    for part in re.split(r"&&|\|\||[;|\n]|\$\(|`", cmd):
        m = re.search(r"\bgh\s+(.*)", part)
        if not m:
            continue
        rest = m.group(1)
        if re.match(r"api\b", rest):
            if GH_API_WRITE.search(rest[3:]):
                return True
        elif not GH_READ.search("gh " + rest):
            return True
    return False
AWS_OP = re.compile(r"\baws\s+(?:--\S+\s+\S+\s+)*([\w-]+)\s+([\w-]+)")
AWS_READ = re.compile(r"^(describe|list|get|ls|head|filter|lookup|batch-get|scan|query|search|wait|tail)")
TEMP_DIRS = ("/tmp/", "/private/tmp/", "/var/folders/", "/private/var/folders/")
WORKTREE = re.compile(r"^/projects/[^/]+/worktrees/")
OPENSPEC_CHANGE = re.compile(r"/openspec/changes/[^/]+/")


def tokens(name):
    return [t.lower() for t in re.split(r"[_\-\s]+|(?<=[a-z])(?=[A-Z])", name) if t]


def under(path, base):
    """True if path is inside base, following links (the workspace may be a link)."""
    real = os.path.realpath(path)
    for b in {base.rstrip("/"), os.path.realpath(base)}:
        for p in {path, real}:
            if p.startswith(b + "/"):
                return p[len(b):]
    return None


def guard(tool, inp, is_subagent, allowed_prefixes, ws):
    """Return a reason string to block, or None to allow."""
    if tool.startswith("mcp__"):
        if not any(tool.startswith(p) for p in allowed_prefixes):
            return PROFILE_BLOCK
        if not is_subagent:
            return None
        toks = tokens(tool.split("__")[-1])
        if any(t in WRITE_VERBS for t in toks):
            return "it changes something outside the machine"
        if any(t in READ_VERBS for t in toks):
            return None
        return "it may change something outside the machine"
    if not is_subagent:
        return None
    if tool == "Bash":
        cmd = inp.get("command", "")
        for pat, why in BASH_BLOCKS:
            if re.search(pat, cmd):
                return why
        if gh_write(cmd):
            return "GitHub write"
        for svc, op in AWS_OP.findall(cmd):
            if not (AWS_READ.match(op) or (svc == "sts" and op == "get-caller-identity")):
                return "AWS change"
        return None
    if tool in ("Edit", "Write", "NotebookEdit", "MultiEdit"):
        path = inp.get("file_path") or inp.get("notebook_path") or ""
        rel = under(path, ws)
        if path.startswith(TEMP_DIRS):
            return None
        if rel and (WORKTREE.match(rel) or OPENSPEC_CHANGE.search(rel)):
            return None
        return "writing outside the subagent member's worktree"
    return None


# ---------- hook ----------


def describe_now(tool, inp):
    if tool == "Bash":
        return "running " + " ".join(inp.get("command", "").split())
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return "editing " + Path(inp.get("file_path") or inp.get("notebook_path") or "?").name
    if tool == "Read":
        return "reading " + Path(inp.get("file_path", "?")).name
    if tool in ("Grep", "Glob"):
        return "searching " + str(inp.get("pattern", ""))
    if tool.startswith("mcp__"):
        parts = tool.split("__")
        return "using " + parts[-1] + (" (" + parts[1].replace("claude_ai_", "") + ")" if len(parts) > 2 else "")
    if tool in ("Agent", "Task"):
        return "sending a helper: " + str(inp.get("description", ""))
    if tool == "Skill":
        return "using skill " + str(inp.get("skill", ""))
    return "using " + tool


RESULT_LINE = re.compile(r"RESULT:\s*(done|failed|questions)\s*[-:]?\s*(.*)", re.I)


def applescript_str(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def desktop(client, text):
    """A macOS notification, so a card reaches the user even in another app. Off with
    "desktop_notifications": false in agentdeck.json."""
    if config(client).get("desktop_notifications", True) is False:
        return
    title = "AgentDeck: " + client
    log = os.environ.get("AGENTDECK_DESKTOP_LOG")
    if log:
        with open(log, "a") as f:
            f.write("%s | %s\n" % (title, text))
        return
    try:
        subprocess.Popen(desktop_cmd(client, text, find_notifier()),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        pass


def find_notifier():
    """AgentDeck.app first, then plain terminal-notifier."""
    app = Path(os.environ.get("AGENTDECK_NOTIFIER_APP") or "~/Applications/AgentDeck.app").expanduser()
    exe = app / "Contents" / "MacOS" / "terminal-notifier"
    return str(exe) if exe.exists() else shutil.which("terminal-notifier")


def desktop_cmd(client, text, notifier):
    """Use terminal-notifier when available, with an osascript fallback."""
    import shlex
    title = "AgentDeck: " + client
    plain = ["osascript", "-e", "display notification %s with title %s" % (applescript_str(text), applescript_str(title))]
    if not notifier:
        return plain
    fancy = [notifier, "-title", title, "-message", text]
    return ["sh", "-c", " ".join(map(shlex.quote, fancy)) + " >/dev/null 2>&1 || "
            + " ".join(map(shlex.quote, plain))]


def chat_dir_name(path):
    """How Claude Code names a folder's chat history: every non-alphanumeric becomes '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def has_chat(client):
    """Is there an earlier agentdeck conversation to continue for this client?"""
    root = Path(os.environ.get("AGENTDECK_CLAUDE_PROJECTS") or "~/.claude/projects").expanduser()
    return any((root / chat_dir_name(workspace(client))).glob("*.jsonl"))


def update_stamp():
    return Path(os.environ.get("AGENTDECK_UPDATE_STAMP") or Path(__file__).resolve().parent / ".last-update")


def update_due(days=7):
    f = update_stamp()
    return not f.exists() or time.time() - f.stat().st_mtime > days * 86400


def mark_updated():
    update_stamp().write_text(time.ctime() + "\n")


def notify(client, text):
    """Flash a banner from AgentDeck in the client's window (or log it in tests),
    and post the same line as a desktop notification. Only cards call this."""
    text = "AgentDeck: " + text
    desktop(client, text)
    log = os.environ.get("AGENTDECK_NOTIFY_LOG")
    if log:
        with open(log, "a") as f:
            f.write(text + "\n")
        return
    try:
        subprocess.run(["tmux", "-L", "agentdeck", "display-message", "-d", "6000", "-t", "=%s:" % client,
                        "#[bold] " + text.replace("#", "##")],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, subprocess.SubprocessError):
        pass


AGENT_ID = re.compile(r"agentId[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9_-]+)")


HEAD_ASKS = [
    (r"\bgit\b.*\bbranch\s+(-D|-d|--delete)\b", "deleting a branch"),
    (r"\bgit\b.*\bworktree\s+remove\b", "removing a worktree"),
    (r"\bgit\b.*\breset\s+--hard\b", "throwing away local commits or changes"),
    (r"\bgit\b.*\bclean\s+-\w*f", "deleting untracked files"),
]


def head_needs_yes(tool, inp, allowed_prefixes, ws):
    """Outward or hard-to-undo actions by the user require confirmation, whatever the
    permission mode. The subagent rules decide what they would be; the head may do them, with a yes."""
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        rel = (under(inp.get("file_path") or inp.get("notebook_path") or "", ws) or "").lstrip("/")
        if re.match(r"projects/[^/]+/(repos|worktrees)/", rel) and not OPENSPEC_CHANGE.search(rel):
            return "editing repo code yourself (that is subagent work)"
        return None
    if tool == "Bash":
        for pat, why in HEAD_ASKS:
            if re.search(pat, inp.get("command", "")):
                return why
    if tool == "Bash" or tool.startswith("mcp__"):
        return guard(tool, inp, True, allowed_prefixes, ws)
    return None


def edits_agentdeck(tool, inp):
    """Is the head about to change AgentDeck's own files (anything beyond running agentdeck.py)?"""
    root = str(Path(__file__).resolve().parent)
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return (inp.get("file_path") or inp.get("notebook_path") or "").startswith(root + "/")
    if tool == "Bash":
        cmd = re.sub(r"python3\s+" + re.escape(root) + r"/agentdeck\.py\b", "", inp.get("command", ""))
        return root in cmd
    return False


MAX_HELPERS = 3   # per subagent member (or helper), for the whole job


def handle_hook(client, d):
    ev = d.get("hook_event_name")
    tool = d.get("tool_name", "")
    inp = d.get("tool_input") or {}
    aid = norm_id(d.get("agent_id"))
    if ev == "SessionStart":
        return {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                       "additionalContext": ledger_context(client)}}
    if ev == "PreToolUse":
        if not aid and edits_agentdeck(tool, inp):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                    "permissionDecisionReason": "AgentDeck's own files (rules, roles, code) change only with "
                    "the user's confirmation."}}
        if not aid and tool in ("Agent", "Task") and HEADER.search((inp.get("prompt") or "").strip().split("\n")[0]) \
                and inp.get("subagent_type", "general-purpose") not in TEAMS:
            role = team_of(parse_label(inp.get("description"), inp.get("prompt")).get("subagent") or "") or "build"
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": "AgentDeck rule: subagent go out as a role. Send this again with "
                    "subagent_type set to one of %s (for this subagent member: %s), and drop the pasted subagent rules "
                    "from the brief; the role carries them." % (", ".join(TEAMS), role)}}
        if aid and tool in ("Agent", "Task"):
            used = sum(1 for e in read_events(client) if e["type"] == "sublaunch" and e.get("parent") == aid)
            if used >= MAX_HELPERS:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                        "permissionDecisionReason": "AgentDeck rule: at most %d helpers a job, and you have had "
                        "%d. Do the rest yourself." % (MAX_HELPERS, used)}}
        cfg = config(client)
        reason = guard(tool, inp, bool(aid), cfg.get("allowed_mcp_prefixes", []), workspace(client))
        if not aid and not reason:
            why = head_needs_yes(tool, inp, cfg.get("allowed_mcp_prefixes", []), workspace(client))
            if why:
                return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                        "permissionDecisionReason": "AgentDeck: %s needs the user's confirmation." % why}}
        if reason:
            if aid:
                append(client, {"type": "blocked", "agent": aid, "tool": tool,
                                "what": describe_now(tool, inp), "why": reason})
            if needs_you(tool, reason):
                who = {c["id"]: c["name"] for c in fold(client)[0]}.get(aid, "sub-agent")
                notify(client, "%s wants to %s. your decision is required" % (who, describe_now(tool, inp)))
            msg = ("Blocked by agentdeck: " + reason + ". Do not retry or work around this. "
                   "Put the exact action you wanted in your final report so the agentdeck can ask the user.")
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": msg}}
        if aid:
            append(client, {"type": "tool", "agent": aid, "now": describe_now(tool, inp)})
            if tool == "SubagentHandback":
                # Sub-agent hand their final report back through this tool, not as their last message.
                text = "\n".join(v for v in inp.values() if isinstance(v, str))
                append(client, {"type": "report", "agent": aid, "text": text})
            if tool in ("Agent", "Task"):
                lab = parse_label(inp.get("description"), inp.get("prompt"))
                if not HEADER.search((inp.get("prompt") or "").strip().split("\n")[0]):
                    first = (inp.get("prompt") or "").strip().split("\n")[0][:80]
                    lab["task"] = first or inp.get("description", "")
                append(client, {"type": "sublaunch", "parent": aid, "description": inp.get("description", ""), **lab})
        elif tool in ("Agent", "Task"):
            append(client, {"type": "launch", "description": inp.get("description", ""),
                            **parse_label(inp.get("description"), inp.get("prompt"))})
    elif ev == "PostToolUse" and tool in ("Agent", "Task"):
        m = AGENT_ID.search(json.dumps(d.get("tool_response")).replace('\\"', '"'))
        if m:
            append(client, {"type": "bind", "agent": norm_id(m.group(1)), "parent": aid,
                            "description": inp.get("description", ""),
                            **parse_label(inp.get("description"), inp.get("prompt"))})
    elif ev == "SubagentStart":
        append(client, {"type": "start", "agent": aid, "agent_type": d.get("agent_type", "")})
    elif ev == "SubagentStop":
        msg = d.get("last_assistant_message") or ""
        if not RESULT_LINE.search(msg):
            reports = [e["text"] for e in read_events(client) if e.get("type") == "report" and e.get("agent") == aid]
            if reports:
                msg = reports[-1]
        m = RESULT_LINE.search(msg)
        lines = [ln.rstrip() for ln in (msg[:m.start()] if m else msg).splitlines() if ln.strip()]
        if m:
            kind, result = m.group(1).lower(), m.group(2).strip()
        else:
            kind, result = "done", (lines[-1].strip() if lines else "finished")
        detail = [ln.strip()[:200] for ln in lines[-6:]]
        append(client, {"type": "stop", "agent": aid, "ok": kind == "done", "kind": kind, "inferred": not m,
                        "result": result, "detail": detail})
        subagent = {c["id"]: c for c in fold(client)[0]}
        c = subagent.get(aid, {})
        if c.get("parent") or (kind == "done" and not (c.get("repo") and c.get("change"))):
            return None  # helpers report to their subagent member; finished lookups need no banner
        line = {"done": "%s says it's handled: %s", "failed": "%s hit a problem: %s",
                "questions": "%s's got questions on %s"}[kind]
        notify(client, line % (c.get("name") or "sub-agent", c.get("task", "")))
    return None


# ---------- state folding ----------


GROUP_OF = {"questions": "answer", "done": "approve", "failed": "fix", "lost": "fix"}


def roman(n):
    out = ""
    for v, r in ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + r, n - v
    return out


def helper_name(subagent, boss):
    """alpha's full helper chain, at any level, numbered in order: alpha II, alpha III, alpha IV."""
    top = boss
    while top.get("parent") in subagent:
        top = subagent[top["parent"]]

    def in_chain(c):
        while c.get("parent") in subagent:
            c = subagent[c["parent"]]
            if c is top:
                return True
        return False

    return "%s %s" % (top["name"], roman(sum(1 for x in subagent.values() if in_chain(x)) + 2))


def fold(client):
    subagent, order, launches, items, cleared, early = {}, [], [], [], set(), {}
    sublaunches = []
    waits = 0

    def taken():
        live = {c["name"] for c in subagent.values() if c["status"] == "running"}
        return live | {it["id"] for it in items if it["key"] not in cleared}

    for e in read_events(client):
        t = e.get("type")
        if t == "launch":
            launches.append(e)
        elif t == "sublaunch":
            sublaunches.append(e)
        elif t == "start" and e["agent"] in subagent:
            # Resumed: the head sent this subagent member an answer (SendMessage). Same name and job;
            # its earlier cards were answered.
            c = subagent[e["agent"]]
            c.update(status="running", end=None, now="back on the job")
            touch(subagent, c, e["ts"])
            order.remove(c["id"])
            order.append(c["id"])
            cleared.update(it["key"] for it in items if it.get("agent") == c["id"] and it["kind"] == "stop")
        elif t == "start":
            lab = early.pop(e["agent"], None)
            if lab is None:
                # The start belongs to whichever kind of launch happened last (boss or subagent).
                queues = [q for q in (launches, sublaunches) if q]
                q = max(queues, key=lambda q: q[-1]["ts"]) if queues else None
                lab = q.pop(0) if q else {}
            boss = subagent.get(lab.get("parent") or "")
            if boss:
                name = helper_name(subagent, boss)
            else:
                used = taken()
                want = lab.get("subagent", "")
                out_now = {x["name"] for x in subagent.values() if x["status"] == "running"}
                name = want if want and want not in out_now else next(
                    (n for n in SUBAGENT_NAMES if n not in used), "subagent%d" % (len(order) + 1))
            c = {"id": e["agent"], "name": name, "agent_type": e.get("agent_type", ""), "start": e["ts"],
                 "end": None, "status": "running", "now": "starting", "feed": [], "repo": lab.get("repo", ""),
                 "change": lab.get("change", ""), "task": lab.get("task", "") or e.get("agent_type", ""),
                 "parent": boss["id"] if boss else "", "last": e["ts"]}
            subagent[e["agent"]] = c
            touch(subagent, c, e["ts"])
            order.append(e["agent"])
            if c["repo"] and not boss:
                for it in items:
                    # The next task starting means the finished one got its go. Questions and
                    # failures stay up until they are actually answered.
                    if (it.get("repo") == c["repo"] and it.get("change") == c["change"]
                            and it["kind"] == "stop" and it.get("status") == "done"):
                        cleared.add(it["key"])
        elif t == "bind":
            c = subagent.get(e["agent"])
            if e.get("parent"):
                sublaunches = [x for x in sublaunches if not (x.get("parent") == e["parent"]
                                                              and x.get("description") == e.get("description"))]
            else:
                launches = [x for x in launches if x.get("description") != e.get("description")]
            if not c:
                early[e["agent"]] = e  # the launch result can arrive before SubagentStart
            else:
                c.update(repo=e.get("repo", ""), change=e.get("change", ""), task=e.get("task", "") or c["task"])
                for it in items:
                    if it.get("agent") == c["id"]:
                        it.update(repo=c["repo"], change=c["change"], text=item_text(c, it))
        elif t == "tool" and e.get("agent") in subagent:
            c = subagent[e["agent"]]
            touch(subagent, c, e["ts"])
            c["now"] = e["now"]
            c["feed"] = ([{"now": e["now"], "ts": e["ts"]}] + c["feed"])[:3]
        elif t == "stop":
            c = subagent.get(e["agent"])
            if not c and (e.get("inferred") or not e.get("kind")):
                continue  # not one of ours: no start seen and no RESULT line (Claude Code's own helpers)
            if not c:
                used = taken()
                c = {"id": e["agent"], "name": next((n for n in SUBAGENT_NAMES if n not in used), "sub-agent"),
                     "agent_type": "", "start": e["ts"], "repo": "", "change": "", "task": "subagent member", "feed": []}
                subagent[e["agent"]] = c
                order.append(e["agent"])
            status = e.get("kind") or ("done" if e.get("ok") else "failed")
            c.update(end=e["ts"], status=status, now=e.get("result", ""))
            if c.get("parent"):
                continue  # helpers report to their subagent member, not to the boss
            it = {"key": "stop:%s:%s" % (e["agent"], e["ts"]), "kind": "stop", "agent": c["id"], "id": c["name"], "task": c["task"],
                  "group": GROUP_OF[status], "repo": c["repo"], "change": c["change"], "ok": e.get("ok"),
                  "status": status, "ts": e["ts"], "result": e.get("result", ""), "detail": e.get("detail", [])}
            it["text"] = item_text(c, it)
            # Only things that need a decision wait: a finished build task (needs a go-ahead),
            # a failure, or questions. A finished lookup or research job just shows in the Sub-agent pane.
            if status != "done" or (c["repo"] and c["change"]):
                items.append(it)
        elif t == "blocked":
            if not needs_you(e.get("tool", ""), e.get("why", "")):
                continue
            c = subagent.get(e["agent"], {})
            who = ""
            if c.get("parent") in subagent:
                who = c["name"] + " "
                while c.get("parent") in subagent:
                    c = subagent[c["parent"]]
            what = e.get("what", e.get("tool"))
            items.append({"key": "blk:%s" % e["ts"], "kind": "blocked", "agent": e["agent"],
                          "id": c.get("name", "sub-agent"), "group": "allow", "ts": e["ts"],
                          "repo": c.get("repo", ""), "change": c.get("change", ""), "task": c.get("task", ""),
                          "detail": ["%swants to %s (%s)" % (who, re.sub(r"^running ", "run: ", what or ""), e.get("why"))],
                          "text": "%s was blocked from %s (%s)" % (c.get("repo") or "sub-agent", what, e.get("why"))})
        elif t == "wait":
            waits += 1
            items.append({"key": "w:%s" % e["ts"], "kind": "wait", "id": "k%d" % waits, "group": "approve",
                          "ts": e["ts"], "detail": [], "text": e["text"]})
        elif t == "clear":
            cleared.update(e.get("keys", []))
        elif t == "quiet" and e.get("agent") in subagent:
            c = subagent[e["agent"]]
            it = {"key": "quiet:%s:%s" % (c["id"], e["since"]), "kind": "quiet", "agent": c["id"],
                  "id": c["name"], "task": c["task"], "group": "fix", "repo": c["repo"], "change": c["change"],
                  "ts": e["ts"], "since": e["since"], "detail": [],
                  "result": "gone quiet: no activity for %s" % ago(e["ts"] - e["since"])}
            it["text"] = "%s %s has gone quiet" % (c["repo"] or "sub-agent", c["task"])
            items.append(it)
        elif t == "lost":
            # The agentdeck window was closed while these subagent were out: they stopped with it.
            for c in subagent.values():
                if c["status"] != "running":
                    continue
                c.update(end=e["ts"], status="lost", now="cut off when the agentdeck window closed")
                if not c.get("parent"):
                    it = {"key": "lost:" + c["id"], "kind": "stop", "agent": c["id"], "id": c["name"],
                          "task": c["task"], "group": "fix", "repo": c["repo"], "change": c["change"],
                          "ok": False, "status": "lost", "ts": e["ts"], "detail": [],
                          "result": "cut off: the agentdeck window closed while this was running"}
                    it["text"] = item_text(c, it)
                    items.append(it)
    for k, it in enumerate(items, 1):
        it["num"] = k  # stable: a card keeps its number until it is cleared
    for it in items:
        # A quiet card goes away by itself once that subagent member moves again or stops.
        c = subagent.get(it.get("agent"), {})
        if it["kind"] == "quiet" and (c.get("status") != "running" or c.get("last", 0) > it["since"]):
            cleared.add(it["key"])
    pending = [it for it in items if it["key"] not in cleared]
    open_for = {it.get("agent") for it in pending}
    for c in subagent.values():
        # A question or failure whose card is gone has been dealt with.
        c["settled"] = c["status"] in ("questions", "failed") and c["id"] not in open_for
    return [subagent[i] for i in order], pending


def touch(subagent, c, ts):
    """Activity by a sub-agent or any of its helpers counts for the whole helper chain."""
    while c:
        c["last"] = max(c.get("last", 0), ts)
        c = subagent.get(c.get("parent") or "")


def quiet_limit(client):
    return float(config(client).get("quiet_minutes", 10)) * 60


def quiet_color(seconds, limit):
    if seconds >= limit:
        return RED
    if seconds >= min(300, limit / 2):
        return YELLOW
    return ""


def check_quiet(client, now=None):
    """Put up a Fix card, once per quiet stretch, for subagent with no activity past the limit."""
    now = now or time.time()
    limit = quiet_limit(client)
    seen = {(e.get("agent"), e.get("since")) for e in read_events(client) if e.get("type") == "quiet"}
    for c in fold(client)[0]:
        if c["status"] != "running" or c.get("parent") or now - c["last"] < limit:
            continue
        if (c["id"], c["last"]) in seen:
            continue
        append(client, {"type": "quiet", "agent": c["id"], "since": c["last"], "ts": now})
        notify(client, "%s's gone quiet, %s on %s. say retry or stop" % (c["name"], ago(now - c["last"]), c["task"]))


def subagent_out(client):
    """Who a restart would cut off: running subagent, plus running helpers whose subagent member is not."""
    subagent = fold(client)[0]
    by_id = {c["id"]: c for c in subagent}

    def boss_running(c):
        while c.get("parent") in by_id:
            c = by_id[c["parent"]]
            if c["status"] == "running":
                return True
        return False

    return [c["name"] for c in subagent if c["status"] == "running" and not boss_running(c)]


def exit_prompt(client):
    out = subagent_out(client)
    if not out:
        return "Exit agentdeck? (y/n)"
    who = out[0] if len(out) == 1 else ", ".join(out[:-1]) + " and " + out[-1]
    return "%s %s still out and will be cut off. Exit anyway? (y/n)" % (who, "is" if len(out) == 1 else "are")


def mark_lost(client):
    """Called when a agentdeck window starts fresh: anyone still marked running was cut off."""
    if subagent_out(client) or any(c["status"] == "running" for c in fold(client)[0]):
        append(client, {"type": "lost"})


# The sub-agent groups (sub_agents/<group>/AGENT.md plus GUIDE.md).
TEAMS = {
    "design": ("Design", ["bravo", "hotel"],
             "Turn goals into a clear plan, acceptance criteria, and implementation notes."),
    "build": ("Build", ["delta", "foxtrot", "alpha", "november", "oscar", "mike", "lima"],
                "Implement the assigned work and report verification results."),
    "review": ("Review", ["echo", "golf"],
                 "Check correctness, safety, maintainability, and edge cases."),
    "research": ("Research", ["charlie", "india"],
              "Gather relevant evidence and communicate findings clearly."),
    "qa": ("QA", ["quinn", "riley"],
           "Validate behavior, regressions, and edge cases."),
    "security": ("Security", ["casey", "jordan"],
                 "Find exploitable risks and practical mitigations."),
    "documentation": ("Documentation", ["alex", "taylor"],
                      "Explain behavior accurately for users and developers."),
    "release": ("Release", ["morgan", "sam"],
                "Prepare packaging, rollout, and rollback safely."),
    "integrations": ("Integrations", ["devon", "harper"],
                     "Handle APIs, connectors, schemas, and external boundaries."),
    "triage": ("Triage", ["reese", "skyler"],
               "Reproduce, classify, and prioritize incoming work."),
}
EXTRAS = ["juliet", "kilo", "papa", "quebec", "romeo"]   # borrowed by any team when busy


def team_of(name):
    base = name.lower().split(" ")[0]
    return next((role for role, (_, names, _) in TEAMS.items() if base in names), None)


def free_names(client, role=None):
    subagent, items = fold(client)
    used = {c["name"] for c in subagent if c["status"] == "running"} | {it["id"] for it in items}
    order = TEAMS[role][1] + EXTRAS if role in TEAMS else SUBAGENT_NAMES
    return [n for n in order if n not in used]


# ---------- subagent roles (custom agent types) ----------


def agents_json(client):
    """Build one Claude agent definition per group from its AGENT.md and GUIDE.md."""
    d = Path(__file__).resolve().parent / "sub_agents"
    rules = (d / "RULES.md").read_text()
    personality = personality_text()
    teams = "\n".join("- %s (%s): %s. %s" % (t, role, ", ".join(names), att)
                      for role, (t, names, att) in TEAMS.items())
    out = {}
    for role in TEAMS:
        group = d / role
        text = (group / "AGENT.md").read_text()
        guide = (group / "GUIDE.md").read_text()
        meta, body = {}, text
        if text.startswith("---\n"):
            head, body = text[4:].split("\n---\n", 1)
            for ln in head.splitlines():
                k, _, v = ln.partition(":")
                meta[k.strip()] = v.strip()
        agent = {"description": meta["description"],
                 "prompt": body.strip() + "\n\n" + guide.strip() + "\n\n"
                 + rules.strip() + "\n\n## The groups\n\n" + teams
                 + "\n\n## Active personality\n\n" + personality + "\n"}
        if meta.get("model"):
            agent["model"] = meta["model"]
        if meta.get("disallowedTools"):
            agent["disallowedTools"] = [t.strip() for t in meta["disallowedTools"].split(",")]
        agent["prompt"] = agent["prompt"].replace("{client}", client).replace("{agentdeck}", str(Path(__file__).resolve()))
        out[role] = agent
    return json.dumps(out)


def setup_worktree(client, project, repo, branch, base="HEAD"):
    """Create the branch and its worktree at the standard path. Safe to repeat."""
    main = Path(workspace(client)) / "projects" / project / "repos" / repo
    wt = Path(workspace(client)) / "projects" / project / "worktrees" / repo / branch
    if (wt / ".git").exists():
        return str(wt)
    wt.parent.mkdir(parents=True, exist_ok=True)
    have = subprocess.run(["git", "-C", str(main), "rev-parse", "--verify", "-q", "refs/heads/" + branch],
                          capture_output=True).returncode == 0
    args = ["git", "-C", str(main), "worktree", "add", str(wt)] + ([branch] if have else ["-b", branch, base])
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(p.stderr.strip())
    return str(wt)


# ---------- the ledger ----------

# Open threads only: what is paused, waiting or promised.


def ledger_file(client):
    return state_dir(client) / "ledger.jsonl"


def load_ledger(client):
    f = ledger_file(client)
    notes, closed = [], {}
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e["type"] == "note":
            notes.append(dict(e, id="L%d" % (len(notes) + 1)))
        elif e["type"] == "close":
            closed[e["id"]] = e["ts"]
    for n in notes:
        n["closed"] = closed.get(n["id"])
    return notes


def add_note(client, text):
    with open(ledger_file(client), "a") as f:
        f.write(json.dumps({"type": "note", "text": text, "ts": time.time()}) + "\n")
    return "L%d" % len(load_ledger(client))


def close_note(client, *ids):
    want = {i.upper() if i.upper().startswith("L") else "L" + i for i in ids}
    hit = [n["id"] for n in load_ledger(client) if n["id"] in want and not n["closed"]]
    with open(ledger_file(client), "a") as f:
        for i in hit:
            f.write(json.dumps({"type": "close", "id": i, "ts": time.time()}) + "\n")
    return len(hit)


def render_ledger(client):
    rows = ["- %s (%s) %s" % (n["id"], time.strftime("%m-%d", time.localtime(n["ts"])), n["text"])
            for n in load_ledger(client) if not n["closed"]]
    return "\n".join(["# Open threads: %s" % client, ""] + (rows or ["- none"]))


def ledger_lines(client, width, now=None):
    """The board's OPEN THREADS section: open ones boxed, ones closed in the last day ticked."""
    now = now or time.time()
    notes = load_ledger(client)
    open_ = [n for n in notes if not n["closed"]]
    done = [n for n in notes if n["closed"] and now - n["closed"] < 86400]
    out = [header("OPEN THREADS  %d" % len(open_), width)]
    for n in open_:
        out.append(fit(YELLOW + " [ ] " + RESET + BOLD + n["id"] + RESET + " " + n["text"]
                       + GREY + "  " + ago(now - n["ts"]) + RESET, width))
    for n in done:
        out.append(fit(GREEN + " [\u2713] " + RESET + GREY + n["id"] + " " + n["text"] + RESET, width))
    if not (open_ or done):
        out.append(GREY + "  nothing pending" + RESET)
    return out


VOICE_REMINDER = ("Use a clear, calm, concise, and professional voice in every message. Follow the communication "
                  "guidance in AGENTDECK.md: distinguish facts from assumptions, identify blockers explicitly, "
                  "and report verification results accurately. Keep the tone helpful and focused; do not use "
                  "roleplay, slang, or metaphors in place of exact facts.")


def ledger_context(client, now=None):
    agentdeck = Path(__file__).resolve()
    empty = not any(not n["closed"] for n in load_ledger(client))
    fill = (" The ledger is empty: if this chat holds anything paused, waiting or promised, note it now." if empty else "")
    if review_session_due(client, now):
        fill += (" A review session is due: read the full feedback log (`python3 %s feedback_items %s --all`), look for recurring "
                 "issues, propose fixes to the user, then `python3 %s review-session %s`." % (agentdeck, client, agentdeck, client))
    return (VOICE_REMINDER + "\n\n" + render_ledger(client) + "\n\nThese are your open threads: what is paused, waiting or "
            "promised, carried across chats. "
            "Keep the threads current: `python3 %s note %s \"<one line>\"` and `python3 %s close %s <L number>`. "
            "Check the board too (`python3 %s board %s --once`)." % (agentdeck, client, agentdeck, client, agentdeck, client) + fill)


# ---------- the feedback book ----------


def feedback_file(client):
    return state_dir(client) / "feedback_items.jsonl"


def feedback_event(client, ev):
    ev.setdefault("ts", time.time())
    with open(feedback_file(client), "a") as f:
        f.write(json.dumps(ev) + "\n")


def load_feedback_items(client):
    f = feedback_file(client)
    feedback_items = []
    for line in (f.read_text().splitlines() if f.exists() else []):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e["type"] == "feedback":
            feedback_items.append({"num": len(feedback_items) + 1, "from": e["from"], "against": e["against"], "text": e["text"],
                          "ts": e["ts"], "replies": [], "settled": False, "taught": None, "lesson": ""})
        elif 0 < e.get("num", 0) <= len(feedback_items):
            b = feedback_items[e["num"] - 1]
            if e["type"] == "reply":
                b["replies"].append((e["who"], e["text"]))
            elif e["type"] == "settle":
                b["settled"] = e["ts"]
                b["taught"], b["lesson"] = e.get("taught"), e.get("lesson", "")
    return feedback_items


def add_feedback(client, who, against, text):
    feedback_event(client, {"type": "feedback", "from": who.lower(), "against": against.lower().replace("the ", ""), "text": text})
    return len(load_feedback_items(client))


def reply_feedback(client, num, who, text):
    feedback_event(client, {"type": "reply", "num": int(num), "who": who.lower(), "text": text})


LESSONS = ("note", "brief", "rule", "nothing")   # where a settled feedback's lesson went


def settle_feedback(client, which, taught=None, lesson=""):
    if taught and taught not in LESSONS:
        raise SystemExit("taught must be one of: " + ", ".join(LESSONS))
    nums = [b["num"] for b in load_feedback_items(client) if not b["settled"]
            and (which == "all" or str(b["num"]) == str(which).lstrip("#"))]
    for n in nums:
        feedback_event(client, {"type": "settle", "num": n, "taught": taught, "lesson": lesson})
    return len(nums)


def review_session_file(client):
    return state_dir(client) / "review_session"


def mark_review_session(client):
    review_session_file(client).write_text(str(time.time()))


def review_session_due(client, now=None):
    """A week since the last review session, and at least 3 feedback_items settled since then."""
    now = now or time.time()
    f = review_session_file(client)
    last = float(f.read_text()) if f.exists() else 0.0
    since = [b for b in load_feedback_items(client) if b["settled"] and b["settled"] > last]
    return now - last >= 7 * 86400 and len(since) >= 3


def render_book(client, width, now=None):
    """The feedback book pane, a running tally: open feedback_items first, then settled ones, newest first,
    wrapped to the pane. The pane's loop scrolls it."""
    import textwrap
    from collections import Counter
    feedback_items = load_feedback_items(client)[::-1]
    open_ = [b for b in feedback_items if not b["settled"]]
    sat = [b for b in feedback_items if b["settled"]]
    out = [RED + BOLD + " FEEDBACK BOOK  %d open" % len(open_) + (", %d settled" % len(sat) if sat else "") + RESET]
    if not feedback_items:
        return "\n".join(out + [fit(GREY + " no feedback recorded. the team is ready.", width)])
    filed = Counter(b["from"] for b in feedback_items).most_common()
    aimed = Counter(b["against"] for b in feedback_items).most_common()
    out.append(fit(GREY + " filed: " + ", ".join("%s %d" % x for x in filed) + "  |  aimed at: "
                   + ", ".join("%s %d" % x for x in aimed) + RESET, width))
    wrap = lambda text, lead: textwrap.wrap(text, max(width - len(lead), 10)) or [""]
    for b in open_ + sat:
        who = "#%d %s vs %s" % (b["num"], b["from"], b["against"])
        lines = wrap(("settled " if b["settled"] else "") + who + ": " + b["text"], " ")
        rest = wrap(" ".join(lines[1:]), "   ") if len(lines) > 1 else []
        if b["settled"]:
            chunk = [GREY + " " + lines[0] + RESET] + [GREY + "   " + ln + RESET for ln in rest]
        else:
            head = (" #%d " % b["num"] + figure(b["from"])["color"] + b["from"] + RESET + " vs "
                    + figure(b["against"])["color"] + b["against"] + RESET + lines[0][len(who):])
            chunk = [head] + ["   " + ln for ln in rest]
        for name, text in b["replies"][-1:]:
            chunk += [GREY + "    " + ln + RESET for ln in wrap(name + ": " + text, "    ")]
        if b.get("taught") and b["taught"] != "nothing":
            chunk += [GREEN + "    " + ln + RESET for ln in
                      wrap("taught %s: %s" % (b["taught"], b["lesson"]) if b["lesson"] else "taught " + b["taught"], "    ")]
        out += [fit(ln, width) for ln in chunk]
    return "\n".join(out)


def feedback_frame(feedback, width, tick):
    """A fresh feedback highlight showing both sides."""
    a, b = figure(feedback["from"]), figure(feedback["against"])
    sparks = ["!!", "#$", "%!", "@!"][tick % 4]
    title = " FEEDBACK: %s VS %s" % (feedback["from"].upper(), feedback["against"].upper())
    lines = [RED + BOLD + title[:width] + RESET, GREY + ' "%s"' % feedback["text"][:width - 4] + RESET, ""]
    for ra, rb in zip(a["rows"], b["rows"]):
        lines.append("  " + a["color"] + ra + RESET + "  " + RED + (sparks if ra.strip().startswith("(") else "  ")
                     + RESET + "  " + b["color"] + rb + RESET)
    return lines


PROFILE_BLOCK = "this connector is not in this client's profile"


def needs_you(tool, why):
    """A blocked call is worth asking about unless it is a profile rule."""
    return why != PROFILE_BLOCK


def item_text(c, it):
    who = c.get("repo") or c.get("agent_type") or "sub-agent"
    task = c.get("task", "")
    if it.get("status") == "questions":
        return "%s %s has questions for you" % (who, task)
    if it.get("ok") is False:
        return "%s %s failed, see report" % (who, task)
    return "%s %s done, ok to continue?" % (who, task)


def subagent_state(client):
    subagent, items = fold(client)
    pending_agents = {it.get("agent") for it in items}
    top = [c for c in subagent if not c.get("parent")]
    running = [c for c in top if c["status"] == "running"]
    waiting = [c for c in top if c["status"] != "running" and c["id"] in pending_agents]
    rest = [c for c in top if c["status"] != "running" and c["id"] not in pending_agents]
    for c in rest:
        c["dim"] = True
    out = []
    def add(c, depth):
        c["depth"] = depth
        out.append(c)
        for h in subagent:
            if h.get("parent") == c["id"]:
                h["dim"] = h["status"] != "running"
                add(h, depth + 1)

    for c in running + list(reversed(waiting)) + list(reversed(rest))[:3]:
        add(c, 0)
    return out


def waiting_items(client):
    return fold(client)[1]


def add_wait(client, text):
    append(client, {"type": "wait", "text": text})


def clear_items(client, which):
    """Clear items by card number (2 or #2), subagent name, agentdeck id (k1), or "all"."""
    items = waiting_items(client)
    want = {w.lower() for w in which}
    keys = [it["key"] for it in items if "all" in want or it["id"].lower() in want
            or str(it.get("num")) in want or "#%s" % it.get("num") in want]
    append(client, {"type": "clear", "keys": keys})
    return len(keys)


def summary(client):
    """Finished subagent work grouped by repo and change, in the order it ran."""
    groups = {}
    for c in fold(client)[0]:
        if c["status"] == "running" or c.get("parent"):
            continue
        key = "%s / %s" % (c["repo"], c["change"]) if c["repo"] else "other"
        groups.setdefault(key, []).append(c)
    if not groups:
        return "Nothing finished yet."
    out = []
    for key, cs in groups.items():
        out.append(key)
        for c in cs:
            mark = {"done": "v", "failed": "x", "questions": "?"}.get(c["status"], "-")
            out.append("  %s %s: %s" % (mark, c["task"], c["now"]))
    return "\n".join(out)


# ---------- specs ----------

BOX = re.compile(r"^\s*[-*]\s+\[([ xX])\]\s+(.*)$")


def find_specs(client):
    out = []
    bases = [Path(b) for b in sorted(glob.glob(os.path.join(workspace(client), "projects", "*", "repos")))]
    for base in bases:
        for tasks in sorted(base.glob("*/openspec/changes/*/tasks.md")):
            change = tasks.parent
            if change.parent.name != "changes":
                continue
            done = total = 0
            nxt = None
            for line in tasks.read_text(errors="replace").splitlines():
                m = BOX.match(line)
                if m:
                    total += 1
                    if m.group(1) != " ":
                        done += 1
                    elif nxt is None:
                        nxt = m.group(2).strip()
            out.append({"repo": change.parents[2].name, "change": change.name, "done": done,
                        "total": total, "next": nxt, "path": str(change.parents[2]), "dir": str(change)})
    return out


# ---------- pull requests (read-only) ----------

BRANCH_REF = re.compile(r"`((?:feat|fix|refactor|chore|docs|style|test|perf|build|ci|revert)/[A-Za-z0-9._/-]+)`")


def git_out(args, cwd):
    try:
        return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def branch_for(repo, change_dir):
    """The change's branch: of the branch names its tasks.md (then design.md) mentions,
    the one sharing most words with the change name; real branches win ties."""
    words = set(Path(change_dir).name.split("-"))
    local = set(git_out(["git", "branch", "--format=%(refname:short)"], repo).split())
    for doc in ("tasks.md", "design.md"):
        f = Path(change_dir) / doc
        if not f.exists():
            continue
        names = [n for n in dict.fromkeys(BRANCH_REF.findall(f.read_text(errors="replace")))
                 if not re.search(r"\.[a-z]+$", n)]  # file paths like docs/api.md are not branches
        if names:
            return max(names, key=lambda n: (len(words & set(re.split(r"[-/]", n))), n in local,
                                             -names.index(n)))
    return None


def pr_status(repo, branch, run=None):
    """Read-only: is the branch pushed, its pull request, and how its checks stand."""
    run = run or (lambda args, cwd: git_out(args, cwd))
    pushed = bool(run(["git", "rev-parse", "--verify", "--quiet", "refs/remotes/origin/" + branch], repo).strip())
    st = {"branch": branch, "pushed": pushed, "pr": None, "checks": None,
          "web": web_url(run(["git", "remote", "get-url", "origin"], repo))}
    try:
        prs = json.loads(run(["gh", "pr", "list", "--head", branch, "--state", "all", "--limit", "1",
                              "--json", "number,state,isDraft,url"], repo) or "[]")
    except ValueError:
        prs = []
    if prs:
        st["pr"] = prs[0]
        st["pushed"] = True
        try:
            checks = json.loads(run(["gh", "pr", "checks", str(prs[0]["number"]), "--json", "bucket"], repo) or "[]")
        except ValueError:
            checks = []
        st["checks"] = {"pass": 0, "fail": 0, "pending": 0}
        for c in checks:
            b = c.get("bucket")
            key = "fail" if b in ("fail", "cancel") else "pass" if b in ("pass", "skipping") else "pending"
            st["checks"][key] += 1
    return st


OSC_LINK = re.compile(r"\033\]8;[^;\033\a]*;([^\033\a]*)(?:\033\\|\a)")
MOUSE = re.compile(r"\033\[<(\d+);(\d+);(\d+)([Mm])")


def link_spans(line):
    """(start column, end column, url) for each link in a rendered line."""
    spans, vis, i, open_at, url = [], 0, 0, None, None
    while i < len(line):
        m = OSC_LINK.match(line, i)
        if m:
            if url and open_at is not None:
                spans.append((open_at, vis, url))
            url, open_at = (m.group(1), vis) if m.group(1) else (None, None)
            i = m.end()
            continue
        m = ANSI.match(line, i)
        if m:
            i = m.end()
            continue
        vis += 1
        i += 1
    return spans


def url_at(spans, x, y):
    if 0 <= y < len(spans):
        for a, b, url in spans[y]:
            if a <= x < b:
                return url
    return None


def mouse_wheel(data, step=3):
    """Lines to scroll from wheel reports: down is positive."""
    return sum(step if m.group(1) == "65" else -step for m in MOUSE.finditer(data)
               if m.group(1) in ("64", "65") and m.group(4) == "M")


def scroll_view(lines, off, height):
    """The part of a long pane that fits, from line `off`, with a grey note above and below
    when there is more. Returns (lines to show, the offset actually used)."""
    if len(lines) <= height:
        return lines, 0
    note = lambda text: GREY + "  -- %s --" % text + RESET
    off = max(0, min(off, len(lines) - (height - 1)))
    top = [note("%d above, scroll up for the top" % off)] if off else []
    room = height - len(top)
    if off + room < len(lines):
        room -= 1
        return top + lines[off:off + room] + [note("%d more below, scroll down" % (len(lines) - off - room))], off
    return top + lines[off:off + room], off


def mouse_clicks(data):
    """Left-button presses as zero-based (column, row), from SGR mouse reports."""
    return [(int(m.group(2)) - 1, int(m.group(3)) - 1) for m in MOUSE.finditer(data)
            if m.group(1) == "0" and m.group(4) == "M"]


def web_url(remote):
    m = re.match(r"(?:git@|ssh://git@|https://)([^:/]+)[:/](.+?)(?:\.git)?/?$", remote.strip())
    return "https://%s/%s" % (m.group(1), m.group(2)) if m else None


def pr_line(st):
    web = st.get("web")
    br = link(web + "/tree/" + st["branch"] if web and st.get("pushed") else None, GREY + st["branch"] + RESET)
    pr = st.get("pr")
    if not pr:
        return br + "  " + (YELLOW + "pushed, no pull request" if st.get("pushed") else GREY + "not pushed") + RESET
    state = {"OPEN": "draft" if pr.get("isDraft") else "open", "MERGED": "merged", "CLOSED": "closed"}.get(
        pr.get("state"), pr.get("state", "").lower())
    out = br + "  " + BOLD + link(pr.get("url"), "PR #%s" % pr["number"]) + " " + state + RESET
    ch = st.get("checks") or {}
    if ch.get("fail"):
        out += "  " + RED + "%d failing" % ch["fail"] + RESET
    elif ch.get("pending"):
        out += "  " + YELLOW + "%d running" % ch["pending"] + RESET
    elif ch.get("pass"):
        out += "  " + GREEN + "%d passed" % ch["pass"] + RESET
    return out


def pr_cache_file(client):
    return state_dir(client) / "prs.json"


def load_pr_cache(client):
    try:
        return json.loads(pr_cache_file(client).read_text())
    except (OSError, ValueError):
        return {}


def save_pr_cache(client, data):
    tmp = pr_cache_file(client).with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(pr_cache_file(client))


def refresh_prs(client):
    data = {}
    for sp in find_specs(client):
        br = branch_for(sp["path"], sp["dir"])
        if br:
            data["%s/%s" % (sp["repo"], sp["change"])] = pr_status(sp["path"], br)
    save_pr_cache(client, data)


def refresh_prs_soon(client, every=60):
    """Refresh the cache in the background at most once a minute, so the board never waits."""
    f = pr_cache_file(client)
    stamp = state_dir(client) / "prs.started"
    newest = max([p.stat().st_mtime for p in (f, stamp) if p.exists()] or [0])
    if time.time() - newest < every:
        return
    stamp.write_text("")
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "refresh-prs", client],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


# ---------- rendering ----------

RESET, BOLD, DIM = "\033[0m", "\033[1m", "\033[2m"
GREEN, YELLOW, RED, CYAN, GREY = "\033[32m", "\033[33m", "\033[31m", "\033[36m", "\033[90m"
ANSI = re.compile(r"\033\[[0-9;]*[A-Za-z]|\033\]8;[^\033\a]*(?:\033\\|\a)")
LINK_END = "\033]8;;\033\\"


def link(url, text):
    """A clickable link that shows only its text (terminal hyperlink, passed through by tmux)."""
    return "\033]8;;%s\033\\%s%s" % (url, text, LINK_END) if url else text


def strip_ansi(s):
    return ANSI.sub("", s)


def strip_tmux(s):
    return re.sub(r"#\[[^\]]*\]", "", s)


def fit(s, width):
    """Cut a line with ANSI codes to a visible width."""
    out, vis, i = [], 0, 0
    while i < len(s):
        m = ANSI.match(s, i)
        if m:
            out.append(m.group())
            i = m.end()
            continue
        if vis >= width:
            break
        out.append(s[i])
        vis += 1
        i += 1
    return "".join(out) + RESET + (LINK_END if "\033]8;" in s else "")


def ago(seconds):
    s = int(max(seconds, 0))
    return "%dm%02ds" % (s // 60, s % 60) if s < 3600 else "%dh%02dm" % (s // 3600, s % 3600 // 60)


def header(title, width):
    return BOLD + CYAN + title + RESET + " " + GREY + "-" * max(width - len(title) - 1, 0) + RESET


def render_subagent(client, width):
    now = time.time()
    limit = quiet_limit(client)
    subagent = subagent_state(client)
    running = sum(1 for c in subagent if c["status"] == "running")
    lines = [header("SUBAGENT  %d running" % running, width)]
    if not subagent:
        lines.append(GREY + "  no subagent out" + RESET)
    # Name columns fit the longest name shown, always with a space before the task.
    top_w = max([8] + [len(c["name"]) + 1 for c in subagent if not c.get("parent")])
    help_w = max([10] + [len(c["name"]) + 1 for c in subagent if c.get("parent")])
    for c in subagent:
        sym = {"running": YELLOW + ("*" if int(now) % 2 else "o"), "done": GREEN + "v", "failed": RED + "x",
               "questions": YELLOW + "?", "lost": RED + "!"}[c["status"]]
        if c.get("settled"):
            sym = GREY + "-"
        dim = DIM if c.get("dim") else ""
        if c.get("parent"):
            name = "   " * (c.get("depth", 1) - 1) + "+- " + c.get("name", "").ljust(help_w) + (c["task"] or c["agent_type"])
        else:
            role = c.get("agent_type") if c.get("agent_type") in TEAMS else ""
            name = (figure(c.get("name", ""))["color"] + c.get("name", "").ljust(top_w) + RESET + dim
                    + (GREY + role + " . " + RESET + dim if role else "") + BOLD
                    + (c["repo"] + " . " if c["repo"] else "") + (c["task"] or c["agent_type"]))
        t = ago((c["end"] or now) - c["start"])
        left = fit(dim + sym + RESET + dim + " " + BOLD + name, max(width - len(t) - 1, 1))
        pad = max(width - len(strip_ansi(left)) - len(t), 1)
        lines.append(left + " " * pad + GREY + t + RESET)
        if c["status"] == "running" and c.get("feed"):
            for i, f in enumerate(c["feed"][:1] if c.get("parent") else c["feed"]):
                quiet = now - c.get("last", f["ts"])
                age = (" " + quiet_color(quiet, limit) + "(quiet %s)" % ago(quiet)
                       if i == 0 and quiet >= 60 else (" (%ds)" % int(now - f["ts"]) if i == 0 else ""))
                color = "" if i == 0 else GREY
                lines.append(fit(color + "    " + f["now"] + GREY + age, width))
            continue
        label = {"running": "now: ", "done": "done: ", "failed": "failed: ", "questions": "asks: ", "lost": "lost: "}[c["status"]]
        if c.get("settled"):
            label = "answered: " if c["status"] == "questions" else "handled: "
        lines.append(fit(dim + GREY + "  " + label + RESET + dim + (c["now"] or ""), width))
    return "\n".join(fit(ln, width) for ln in lines)


def bar(done, total, n=10):
    k = round(n * done / total) if total else 0
    return GREEN + "#" * k + GREY + "." * (n - k) + RESET


GROUPS = [("answer", "ANSWER"), ("approve", "APPROVE"), ("allow", "ALLOW"), ("fix", "FIX")]


def age_color(seconds):
    return GREY if seconds < 300 else (YELLOW if seconds < 900 else RED)


def card_sections(it, nxt):
    """(label, text) rows for a card: what happened, what is next, what to reply."""
    i, g = str(it.get("num", it["id"])), it["group"]
    detail = [d for d in it.get("detail", []) if d]
    if it["kind"] == "wait":
        return [("Needs", it["text"]), ("Reply", "%s yes  |  %s no" % (i, i))]
    rows = []
    if it["kind"] == "quiet":
        return [("Problem", it["result"]), ("Reply", "%s retry  |  %s stop  |  %s wait" % (i, i, i))]
    if g == "answer":
        rows += [("Asks", d) for d in (detail[-4:] or [it.get("result", "")])]
        rows.append(("Reply", "%s <your answers>, or provide them to AgentDeck" % i))
    elif g == "approve":
        rows.append(("Done", it.get("result") or "finished"))
        rows.append(("Next", nxt or "nothing left in this change: review, then push"))
        rows.append(("Reply", "%s go  |  %s stop" % (i, i)))
    elif g == "allow":
        rows.append(("Wants", detail[0] if detail else it["text"]))
        rows.append(("Reply", "%s yes  (AgentDeck does it)  |  %s no" % (i, i)))
    else:
        rows.append(("Problem", it.get("result") or "failed"))
        rows += [("", d) for d in detail[-2:] if d != it.get("result")]
        rows.append(("Reply", "%s retry  |  %s <what to change>" % (i, i)))
    return rows


def render_card(it, width, nxt, now):
    import textwrap
    color = {"answer": YELLOW, "approve": GREEN, "allow": YELLOW, "fix": RED}[it["group"]]
    width = max(width, 24)
    inner = width - 4
    age = ago(now - it["ts"])
    title = " #%s %s . %s " % (it.get("num", "?"), it["group"].upper(), it["id"])
    fill = max(width - 2 - len(title) - len(age) - 2, 1)
    out = [color + "\u250c" + BOLD + title + RESET + color + "\u2500" * fill + " "
           + age_color(now - it["ts"]) + age + color + " \u2510" + RESET]

    def row(text, style=""):
        text = text[:inner]
        out.append(color + "\u2502 " + RESET + style + text + RESET + " " * (inner - len(text)) + color + " \u2502" + RESET)

    if it["kind"] != "wait":
        where = (it.get("repo") + " . " if it.get("repo") else "") + (it.get("task") or "")
        for k, ln in enumerate(textwrap.wrap(where, inner)[:2]):
            row(ln, BOLD)
    labw = 8
    for label, text in card_sections(it, nxt):
        lines = textwrap.wrap(text, inner - labw) or [""]
        if len(lines) > 3:
            lines = lines[:3]
            lines[-1] = lines[-1][: inner - labw - 3] + "..."
        for k, ln in enumerate(lines):
            lab = (label + ":").ljust(labw) if (k == 0 and label) else " " * labw
            style = GREY if label == "Reply" else ""
            out.append(color + "\u2502 " + RESET + GREY + lab + RESET + style + ln + RESET
                       + " " * (inner - labw - len(ln)) + color + " \u2502" + RESET)
    out.append(color + "\u2514" + "\u2500" * (width - 2) + "\u2518" + RESET)
    return out


def spec_title(s, width):
    count = "%d/%d" % (s["done"], s["total"])
    name = "%s / %s" % (s["repo"], s["change"])
    room = max(width - len(count) - 13, 4)
    return fit(BOLD + name[:room].ljust(room) + RESET + " " + bar(s["done"], s["total"]) + " " + count, width)


def render_board(client, width):
    now = time.time()
    lines = []
    items = waiting_items(client)
    oldest = ago(now - min(it["ts"] for it in items)) if items else ""
    title = "WAITING ON YOU  %d" % len(items)
    pad = max(width - len(title) - len(oldest) - 8, 1)
    lines.append(BOLD + CYAN + title + RESET + " " * pad + (GREY + "oldest " + oldest + RESET if items else ""))
    if not items:
        lines.append(GREY + "  nothing, all clear" + RESET)
    nexts = {(s["repo"], s["change"]): s["next"] for s in find_specs(client)}
    colors = {"answer": YELLOW, "approve": GREEN, "allow": YELLOW, "fix": RED}
    for group, label in GROUPS:
        for it in [it for it in items if it["group"] == group]:
            lines += render_card(it, width, nexts.get((it.get("repo"), it.get("change"))), now)
    lines.append("")
    lines += ledger_lines(client, width, now)
    lines.append("")
    specs = find_specs(client)
    prs = load_pr_cache(client)
    going = [x for x in specs if x["done"] < x["total"] or not x["total"]]
    done = [x for x in specs if x not in going]
    lines.append(header("SPECS IN PROGRESS  %d" % len(going), width))
    if not going:
        lines.append(GREY + "  nothing in progress" + RESET)
    import textwrap
    for s in going:
        lines.append(spec_title(s, width))
        wrapped = textwrap.wrap(s["next"] or "", max(width - 8, 10))
        if len(wrapped) > 2:
            wrapped = wrapped[:2]
            wrapped[-1] = wrapped[-1][: max(width - 11, 1)] + "..."
        for k, ln in enumerate(wrapped):
            lines.append(fit(GREY + ("  next: " if k == 0 else "        ") + RESET + ln, width))
        st = prs.get("%s/%s" % (s["repo"], s["change"]))
        if st:
            lines.append(fit(GREY + "  code: " + RESET + pr_line(st), width))
    if done:
        lines.append("")
        lines.append(header("SPECS DONE  %d  (all ticked: review, push or archive)" % len(done), width))
        for s in done:
            lines.append(spec_title(s, width))
            st = prs.get("%s/%s" % (s["repo"], s["change"]))
            if st:
                lines.append(fit(GREY + "  code: " + RESET + pr_line(st), width))
    return "\n".join(fit(ln, width) for ln in lines)


def short_name(server):
    if server.startswith("plugin:"):
        return server.split(":")[1]
    return server.replace("claude.ai ", "").lower().replace(" ", "-")


def render_status(client):
    cfg = config(client)
    cache = state_dir(client) / "mcp.json"
    data = json.loads(cache.read_text()) if cache.exists() else {}
    if time.time() - data.get("ts", 0) > 60:
        spawn_refresh(client)
    servers = data.get("servers", {})
    parts = []
    for name in cfg.get("connectors", []):
        st = servers.get(name, "?")
        color = {"ok": "green", "auth": "yellow", "pending": "yellow"}.get(st, "red" if st != "?" else "colour244")
        word = {"ok": "ok", "auth": "login", "pending": "approve", "off": "off"}.get(st, "down" if st != "?" else "...")
        parts.append("%s #[fg=%s]%s#[fg=default]" % (short_name(name), color, word))
    settings = {}
    settings_file = (client_dir(client) / ".claude" / "settings.json"
                     if harness_name(client) == "claude"
                     else Path(workspace(client)) / ".github" / "copilot" / "settings.json")
    try:
        settings = json.loads(settings_file.read_text())
    except (OSError, ValueError):
        pass
    plugins = [k.split("@")[0] for k, v in settings.get("enabledPlugins", {}).items() if v]
    n = len(waiting_items(client))
    wait = "#[fg=colour214,bold]%d waiting#[default]" % n if n else "#[fg=colour244]0 waiting#[default]"
    sep = " #[fg=colour240]|#[default] "
    return sep.join(["  ".join(parts) or "no connectors", "#[fg=colour110]" + " ".join(plugins) + "#[default]", wait])


def parse_mcp_list(out):
    res = {}
    for line in out.splitlines():
        if ": " not in line or " - " not in line:
            continue
        name = line.split(": ", 1)[0].strip()
        status = line.rsplit(" - ", 1)[1]
        if "Connected" in status:
            res[name] = "ok"
        elif "authentication" in status:
            res[name] = "auth"
        elif "Pending" in status:
            res[name] = "pending"
        elif "Disabled" in status:
            res[name] = "off"
        else:
            res[name] = "down"
    return res


def spawn_refresh(client):
    lock = state_dir(client) / "mcp.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < 120:
        return
    lock.touch()
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "refresh-mcp", client],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                     start_new_session=True)


def refresh_mcp(client):
    lock = state_dir(client) / "mcp.lock"
    try:
        p = subprocess.run(["claude", "mcp", "list"], cwd=client_dir(client), capture_output=True,
                           text=True, timeout=90)
        data = {"ts": time.time(), "servers": parse_mcp_list(p.stdout)}
        (state_dir(client) / "mcp.json").write_text(json.dumps(data))
    finally:
        if lock.exists():
            lock.unlink()


# ---------- dispatch animation ----------

def c256(n):
    return "\033[38;5;%dm" % n


# Each subagent member's look: rows are hat, hat, face, body, legs (7 wide each).
CAST = {
    "alpha":     ("Builder",      34,  ["  ___  ", " _|_|_ ", " (o_o) ", " /|_|\\ ", "  / \\  "],
                ["Implementation in progress.", "I will report when verified."]),
    "bravo":    ("Designer",     160, [" _____ ", " |___| ", " (-_-) ", " /|_|\\ ", "  / \\| "],
                ["The plan is clear.", "I will check the requirements."]),
    "charlie":  ("Coordinator",  220, ["       ", "  ___  ", " (^_^) ", " /|_|\\ ", "  / \\  "],
                ["I will coordinate the next step.", "The dependency is identified."]),
    "delta":   ("Implementer",  33,  ["       ", "  ,-,  ", " (=_=) ", " /|_|\\ ", "  | |  "],
                ["Working through the implementation.", "I will keep the scope focused."]),
    "echo":    ("Reviewer",     170, ["  ___  ", " _|_|_ ", " (B_B) ", " /|||\\ ", "  / \\  "],
                ["I am checking the edge cases.", "The evidence will guide the review."]),
    "foxtrot": ("Tester",       44,  ["       ", "  ///  ", " (o_o)-", " /|_|\\ ", "  / \\  "],
                ["Running the checks.", "I will report exact failures."]),
    "golf":  ("Maintainer",   250, ["       ", " ,___, ", "~(o_o)~", " /|_|\\ ", "  / \\  "],
                ["Reviewing the broader impact.", "The existing pattern is documented."]),
    "hotel":   ("Analyst",      208, ["       ", "  ,=.  ", " (o_O) ", " /|_|\\ ", "  / \\  "],
                ["Reading the details.", "I found one more consideration."]),
    "india":    ("Researcher",   213, ["       ", "  .-.  ", " (*_*) ", " /|_|\\ ", "  / \\  "],
                ["Starting the investigation.", "I will verify the assumption."]),
}
EXTRA_COLORS = [77, 167, 179, 75, 140, 80, 245, 173, 211]
GENERIC = ["  ___  ", " _|_|_ ", " (o_o) ", " /|_|\\ ", "  / \\  "]
QUOTES = ["Understood.", "I will investigate.", "I will handle the next step.", "The result is verified."]


def figure(name):
    """A subagent member's look, nickname, color and lines. Helpers (alpha II, alpha III) look like their boss."""
    base = name.lower().split(" ")[0]
    if base in CAST:
        nick, color, rows, quotes = CAST[base]
    else:
        k = sum(map(ord, base))
        nick, color, rows, quotes = "", EXTRA_COLORS[k % len(EXTRA_COLORS)], GENERIC, QUOTES
    return {"nick": nick, "color": c256(color), "rows": rows, "quotes": quotes}


def arms(body, f):
    """Swap the arms every other frame (typing, counting, talking)."""
    if f % 2 and len(body) == 7 and body[1] == "/" and body[5] == "\\":
        return body[0] + "\\" + body[2:5] + "/" + body[6]
    return body


def scene_office(f, inner, put, fig):
    """The subagent member at a workstation while another moves a work item across."""
    put(0, 6 + (f % 3), "~")
    rows = fig["rows"]
    for r, part in enumerate(rows):
        put(r + 1, 0, arms(part, f) if r == 3 else part, fig["color"])
    put(4, 7, "[]")
    put(5, 7, "|_|")
    x = 14 + (f * 2) % max(inner - 21, 1)
    for r, part in enumerate(["  ___  ", " _|_|_ ", " (o_o) ", " [###] ", "  / \\  " if f % 2 else "  | |  "]):
        put(r + 1, x, part)


def scene_ride(f, inner, put, fig):
    """The subagent member drives the car across, wheels turning."""
    x = -18 + f * 5
    wheel = "(o)" if f % 2 else "(_)"
    face = fig["rows"][2].strip()
    put(0, x + 6, fig["rows"][1].strip(), fig["color"])
    put(1, x, "     .---------.    ")
    put(2, x, "  __/ ")
    put(2, x + 6, face.ljust(7), fig["color"])
    put(2, x + 13, " \\___ ")
    put(3, x, " |  _    AGENTDECK    _  ) ")
    put(4, x, " '-%s--------%s-' " % (wheel, wheel))
    put(4, x - 2 - (f % 2), "~" if f % 2 else "~~")
    put(5, 0, "".join("=" if (k + f) % 4 else " " for k in range(inner)))


def scene_count(f, inner, put, fig):
    """Tracking work items as they move between stages."""
    put(0, 1, "items: %s" % (f + 1))
    for r, part in enumerate(fig["rows"]):
        if r == 2 and f % 2 and "o_o" in part:
            part = part.replace("o_o", "o_o")
        put(r + 1, 0, arms(part, f) if r == 3 else part, fig["color"])
    left, right = max(4 - f // 3, 0), min(f // 3 + 1, 4)
    for k in range(4):
        put(4 - k, 10, "[##]" if k < left else "    ")
        put(4 - k, 24, "[##]" if k < right else "    ")
    hop = f % 3
    put(3 - (1 if hop == 1 else 0), 15 + hop * 3, "#")
    put(5, 8, "=" * min(22, inner - 8))


def scene_espresso(f, inner, put, fig):
    """A focused review conversation."""
    for r, part in enumerate(fig["rows"]):
        put(r + 1, 1, arms(part, f) if r == 3 else part, fig["color"])
    for r, part in enumerate(GENERIC):
        put(r + 1, 22, part)
    talk = [fig["quotes"][0], "...", "reviewing", "...", fig["quotes"][-1], "..."][f % 6]
    put(0, 1 if f % 2 == 0 else 20, talk[: inner - 1])
    put(3, 11, "~" if f % 2 else " ~")
    put(4, 9, " c[_]  c[_]")
    put(5, 8, "_" * 13)


SCENES = {"office": scene_office, "ride": scene_ride, "count": scene_count, "espresso": scene_espresso}


def dispatch_frames(name, task, width=44, count=12, scene="office", off_duty=False):
    """Frames for a subagent member at work. Plain text plus color, fixed size."""
    import textwrap
    inner = width - 2
    fig = figure(name)
    quote = fig["quotes"][sum(map(ord, name)) % len(fig["quotes"])]
    title = (" %s '%s' IS ON THE JOB" % (name.upper(), fig["nick"].upper()) if fig["nick"]
             else " %s'S ON THE JOB" % name.upper())
    if off_duty:
        title = " %s '%s', OFF DUTY" % (name.upper(), fig["nick"].upper())
    head = [fig["color"] + BOLD + title[:inner] + RESET, GREY + (' "%s"' % quote)[:inner] + RESET, ""]
    lines = textwrap.wrap(task, inner - 2)[:2]
    foot = [""] + [" " + ln for ln in lines] + [""] * (2 - len(lines))
    draw = SCENES.get(scene, scene_office)
    frames = []
    for f in range(count):
        chars = [[" "] * inner for _ in range(6)]
        colors = [[""] * inner for _ in range(6)]

        def put(row, x, text, color=""):
            for k, ch in enumerate(text):
                if 0 <= row < 6 and 0 <= x + k < inner:
                    chars[row][x + k] = ch
                    colors[row][x + k] = color

        draw(f, inner, put, fig)
        scene_lines = []
        for r in range(6):
            out, cur = [], ""
            for ch, col in zip(chars[r], colors[r]):
                if col != cur:
                    out.append(RESET + col if col else RESET)
                    cur = col
                out.append(ch)
            scene_lines.append("".join(out) + (RESET if cur else ""))
        frames.append(head + scene_lines + foot)
    return frames


# ---------- stage (bottom-right animation pane) ----------

def idle_pick(tick):
    """Who is on screen, and in which scene, while nobody is out: the whole cast takes turns."""
    k = tick // 12
    return list(CAST)[k % len(CAST)], list(SCENES)[k % len(SCENES)]


FEEDBACK_HIGHLIGHT_SECONDS = 45


def render_stage(client, width, height, tick, now=None):
    """The subagent at work: running subagent scenes (or the team off duty), with a feedback
    while a feedback is fresh. The feedback book has its own pane."""
    now = now or time.time()
    fresh = [b for b in load_feedback_items(client) if not b["settled"] and now - b["ts"] < FEEDBACK_HIGHLIGHT_SECONDS]
    top = feedback_frame(fresh[-1], width, tick) if fresh else stage_frame(client, width, tick)
    return [fit(ln, width) for ln in top][:height]


def stage_frame(client, width, tick):
    subagent = fold(client)[0]
    running = [(k, c) for k, c in enumerate(subagent) if c["status"] == "running" and not c.get("parent")]
    helpers = sum(1 for c in subagent if c["status"] == "running" and c.get("parent"))
    if not running:
        name, scene = idle_pick(tick)
        return dispatch_frames(name, "No active tasks. The team is ready.", width, scene=scene,
                               off_duty=True)[tick % 12]
    k, c = running[(tick // 12) % len(running)]
    scene = list(SCENES)[k % len(SCENES)]
    what = (c["repo"] + " . " if c["repo"] else "") + (c["task"] or "")
    frame = dispatch_frames(c["name"], what, width, scene=scene)[tick % 12]
    extra = (["%d out" % len(running)] if len(running) > 1 else []) + (
        ["+%d helper%s" % (helpers, "" if helpers == 1 else "s")] if helpers else [])
    if extra:
        frame[0] += GREY + "  (" + ", ".join(extra) + ")" + RESET
    return frame


def stage_loop(client):
    sys.stdout.write("\033[?25l")
    tick = 0
    try:
        while True:
            size = shutil.get_terminal_size((46, 13))
            lines = render_stage(client, size.columns, size.lines, tick)
            sys.stdout.write("\033[H" + "\n".join(ln + "\033[K" for ln in lines) + "\033[J")
            sys.stdout.flush()
            tick += 1
            time.sleep(0.25)
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\033[?25h")


# ---------- loops ----------


def loop(render, client, once, clickable=False):
    """Redraw every second. The mouse wheel scrolls the pane; with clickable, a click
    opens the link under the pointer (Terminal.app does not support terminal hyperlinks)."""
    if once:
        print(render(client, shutil.get_terminal_size((60, 20)).columns))
        return
    import select
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = None
    if os.isatty(fd):
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        sys.stdout.write("\033[?1000h\033[?1006h")  # report clicks and the wheel, SGR coordinates
    sys.stdout.write("\033[?25l")
    off = 0
    try:
        while True:
            size = shutil.get_terminal_size((60, 20))
            lines, off = scroll_view(render(client, size.columns).splitlines(), off, size.lines)
            sys.stdout.write("\033[H" + "\n".join(ln + "\033[K" for ln in lines) + "\033[J")
            sys.stdout.flush()
            if old is None:
                time.sleep(1)
                continue
            spans = [link_spans(ln) for ln in lines]
            if select.select([fd], [], [], 1.0)[0]:
                data = os.read(fd, 4096).decode(errors="replace")
                off += mouse_wheel(data)
                for x, y in mouse_clicks(data) if clickable else []:
                    url = url_at(spans, x, y)
                    if url:
                        subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except KeyboardInterrupt:
        pass
    finally:
        if old is not None:
            sys.stdout.write("\033[?1000l\033[?1006l")
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        sys.stdout.write("\033[?25h")


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    cmd = argv[1]
    if cmd == "clients":
        print("\n".join(clients()))
        return 0
    if cmd == "profile-home":
        print(profiles_home())
        return
    if cmd == "workspace-home":
        print(workspaces_home())
        return 0
    if cmd == "agents-json":
        print(agents_json(argv[2]))
        return 0
    if cmd == "personality":
        action = argv[2] if len(argv) > 2 else "list"
        if action == "list":
            active = personality_name()
            for name in available_personalities():
                print("%s%s" % (name, " *" if name == active else ""))
            return 0
        if action == "use" and len(argv) > 3:
            personality_path(argv[3])
            save_personality(argv[3])
            print("using personality %s" % argv[3])
            return 0
        if action == "create" and len(argv) > 3:
            print(create_personality(argv[3]))
            return 0
        if action == "install" and len(argv) > 3:
            destination = install_personality(argv[3])
            print("installed personality %s" % destination.stem)
            return 0
        print("usage: agentdeck.py personality [list|use <name>|create <name>|install <file.md>]")
        return 1
    if cmd == "launch-head":
        if len(argv) < 4:
            print("usage: agentdeck.py launch-head <client> <prompt-file> [--fresh]")
            return 1
        launch_head(argv[2], argv[3], fresh="--fresh" in argv)
        return 0
    if cmd == "install-hooks":
        print(install_copilot_hooks())
        return 0
    if cmd == "hook-auto":
        raw = sys.stdin.read()
        try:
            out = handle_auto_hook(raw)
            if out:
                print(json.dumps(out))
        except Exception as exc:
            print("agentdeck hook-auto: %s" % exc, file=sys.stderr)
            return 1
        return 0
    client = argv[2]
    if cmd == "hook":
        raw = sys.stdin.read()
        try:
            out = handle_hook(client, json.loads(raw))
            if out:
                print(json.dumps(out))
        except Exception as exc:
            with open(state_dir(client) / "hook-errors.log", "a") as f:
                f.write("%s %r\n" % (time.ctime(), exc))
            # Fail closed for subagent tool calls: never let an error wave an action through.
            if '"PreToolUse"' in raw and '"agent_id"' in raw:
                print(json.dumps({"hookSpecificOutput": {
                    "hookEventName": "PreToolUse", "permissionDecision": "deny",
                    "permissionDecisionReason": "Blocked by agentdeck: the guard hit an error. Report this action instead."}}))
        return 0
    if cmd == "sub_agents":
        loop(render_subagent, client, "--once" in argv)
    elif cmd == "board":
        def board(cl, w):
            check_quiet(cl)
            refresh_prs_soon(cl)
            return render_board(cl, w)
        loop(board, client, "--once" in argv, clickable=True)
    elif cmd == "status":
        print(render_status(client))
    elif cmd == "refresh-mcp":
        refresh_mcp(client)
    elif cmd == "wait":
        add_wait(client, " ".join(argv[3:]))
        notify(client, " ".join(argv[3:]))
    elif cmd == "book":
        loop(render_book, client, "--once" in argv)
    elif cmd == "stage":
        stage_loop(client)
    elif cmd == "out":
        print("\n".join(subagent_out(client)))
    elif cmd == "exit-prompt":
        print(exit_prompt(client))
    elif cmd == "exit-confirm":
        # Exit button / F12: ask with the names of subagent still out, then close the window.
        subprocess.run(["tmux", "-L", "agentdeck", "confirm-before", "-c", argv[3], "-p", exit_prompt(client),
                        "kill-session -t =" + client])
    elif cmd == "mark-lost":
        mark_lost(client)
    elif cmd == "desktop":
        desktop(client, " ".join(argv[3:]))
    elif cmd == "has-chat":
        return 0 if has_chat(client) else 1
    elif cmd == "update-due":
        return 0 if update_due() else 1
    elif cmd == "mark-updated":
        mark_updated()
    elif cmd == "refresh-prs":
        refresh_prs(client)
    elif cmd == "names":
        print(" ".join(free_names(client, argv[3] if len(argv) > 3 else None)))
    elif cmd == "setup":
        print(setup_worktree(client, argv[3], argv[4], argv[5], argv[6] if len(argv) > 6 else "HEAD"))
    elif cmd == "ledger":
        print(render_ledger(client))
    elif cmd == "note":
        print("on the books as %s" % add_note(client, " ".join(argv[3:])))
    elif cmd == "close":
        print("closed %d" % close_note(client, *argv[3:]))
    elif cmd == "feedback":
        n = add_feedback(client, argv[3], argv[4], " ".join(argv[5:]))
        print("feedback #%d is on the books" % n)
    elif cmd == "feedback-reply":
        reply_feedback(client, argv[3].lstrip("#"), argv[4], " ".join(argv[5:]))
        print("said his piece")
    elif cmd == "settle":
        print("settled %d" % settle_feedback(client, argv[3] if len(argv) > 3 else "all",
                                         argv[4] if len(argv) > 4 else None, " ".join(argv[5:])))
    elif cmd == "review-session":
        mark_review_session(client)
        print("the team reviewed the feedback log")
    elif cmd == "feedback_items":
        for b in load_feedback_items(client):
            if not b["settled"] or "--all" in argv:
                print("#%d %s vs %s: %s%s" % (b["num"], b["from"], b["against"], b["text"],
                                              " (settled)" if b["settled"] else ""))
                for who, text in b["replies"]:
                    print("    %s: %s" % (who, text))
    elif cmd == "workspace":
        print(workspace(client))
    elif cmd == "prompt":
        f = state_dir(client) / "role-prompt.md"
        f.write_text(role_prompt(client))
        print(f)
    elif cmd == "init":
        print(init_client(client))
    elif cmd == "summary":
        print(summary(client))
    elif cmd == "clear":
        if not argv[3:]:
            print("Say what to clear: a subagent name, a agentdeck id like k1, or all")
            return 1
        print("cleared %d" % clear_items(client, argv[3:]))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
