import contextlib
import io
import json
import re
import time
import os
import subprocess
import shlex
import shutil
import signal
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENTDECK = HERE.parent / "agentdeck.py"
sys.path.insert(0, str(HERE.parent))
import agentdeck  # noqa: E402

# Retired settings variables from the shell running the tests would add
# warning lines to every command's stderr; RetiredEnvTest sets them on purpose.
for _name in ("AGENTDECK_HARNESS", "AGENTDECK_PERSONALITY", "AGENTDECK_HOME",
              "AGENTDECK_WORKSPACES", "AGENTDECK_CONFIG", "AGENTDECK_NOTIFIER_APP"):
    os.environ.pop(_name, None)


def ad(*args):
    """An agentdeck.py command line carrying the active settings flags (Base sets
    --config and --workspaces), so subprocesses read the test's files."""
    return [sys.executable, str(AGENTDECK), *agentdeck.cli_flags(), *args]


def make_client(root):
    c = Path(root) / "clients" / "acme"
    (c / "state").mkdir(parents=True)
    (c / ".github" / "copilot").mkdir(parents=True)
    (c / "agentdeck.settings.json").write_text(json.dumps({
        "workspace": str(Path(root) / "ws"),
        "connectors": ["atlassian", "claude.ai Slack"],
        "allowed_mcp_prefixes": ["mcp__atlassian__"],
    }))
    (c / ".github" / "copilot" / "settings.json").write_text(json.dumps({
        "enabledPlugins": {"superpowers@x": True, "datadog@x": False}
    }))
    return c


def run_hook(root, payload, as_sent=False):
    """Run the hook. Sub-agent launches from the head get the build role unless as_sent."""
    inp = payload.get("tool_input")
    if (not as_sent and payload.get("tool_name") in ("Agent", "Task") and not payload.get("agent_id")
            and isinstance(inp, dict) and "subagent_type" not in inp):
        payload = dict(payload, tool_input=dict(inp, subagent_type="build"))
    env = dict(os.environ, AGENTDECK_ROOT=str(root), AGENTDECK_NOTIFY_LOG=str(Path(root) / "notify.log"),
               AGENTDECK_DESKTOP_LOG=str(Path(root) / "desktop.log"))
    p = subprocess.run(ad("hook", "acme"), input=json.dumps(payload),
                       capture_output=True, text=True, env=env)
    return p.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repos = self.root / "ws" / "projects" / "p1" / "repos"
        self.repos.mkdir(parents=True)
        self.client = make_client(self.root)
        os.environ["AGENTDECK_ROOT"] = str(self.root)
        self.global_config = self.root / "config.json"
        self.global_config.write_text("{}")
        # The global file comes from --config, and never let a test create
        # workspaces under the real ~/da_lab/clients. Subprocesses get the same
        # flags through ad().
        self.set_flags("--config", str(self.global_config),
                       "--workspaces", str(self.root / "workspaces-home"))
        # How those flags read in a command line, after any flags a test adds.
        self.base_flags = agentdeck.cli_flags()
        self.tail = "".join(" " + shlex.quote(a) for a in self.base_flags)
        os.environ["AGENTDECK_NOTIFY_LOG"] = str(self.root / "notify.log")  # never flash the real window
        os.environ["AGENTDECK_DESKTOP_LOG"] = str(self.root / "desktop.log")  # never post a real notification

    def set_flags(self, *args):
        """Apply settings flags in-process on top of the active ones, until the test ends."""
        override = agentdeck.cli_override(args)
        override.__enter__()
        self.addCleanup(override.__exit__, None, None, None)

    def drop_flag(self, key):
        """Forget one active flag (restored when the test ends)."""
        self.set_flags()
        agentdeck.CLI["values"].pop(key, None)
        agentdeck.CLI["sources"].pop(key, None)

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("AGENTDECK_ROOT", None)
        os.environ.pop("AGENTDECK_NOTIFY_LOG", None)
        os.environ.pop("AGENTDECK_DESKTOP_LOG", None)


class CliTest(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(AGENTDECK), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_python_version_comes_from_package_metadata(self):
        manifest = json.loads((HERE.parent / "plugin.json").read_text())
        result = self.run_cli("--version")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.strip(), "AgentDeck %s" % manifest["version"])
        self.assertEqual(result.stderr, "")

    def test_python_help_is_available_without_a_client(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("agentdeck <client>", result.stdout)
        self.assertIn("Examples:", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_shell_entry_point_handles_version_and_help(self):
        launcher = HERE.parent / "bin" / "agentdeck"
        manifest = json.loads((HERE.parent / "plugin.json").read_text())
        version = subprocess.run([str(launcher), "--version"], capture_output=True, text=True, check=False)
        help_result = subprocess.run([str(launcher), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(version.returncode, 0)
        self.assertEqual(version.stdout.strip(), "AgentDeck %s" % manifest["version"])
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("Usage:", help_result.stdout)


class SpecsTest(Base):
    def write_tasks(self, repo, change, body, archived=False):
        d = self.repos / repo / "openspec" / "changes"
        d = d / "archive" / change if archived else d / change
        d.mkdir(parents=True)
        (d / "tasks.md").write_text(body)

    def test_board_splits_in_progress_from_done(self):
        self.write_tasks("api", "finished-one", "- [x] 1 a\n- [x] 2 b\n")
        self.write_tasks("api", "working-one", "- [x] 1 a\n- [ ] 2 next thing\n")
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 100))
        prog, done = text.index("ACTIVE CHANGES  1"), text.index("COMPLETED CHANGES  1")
        self.assertLess(prog, done)
        self.assertLess(prog, text.index("working-one"))
        self.assertLess(text.index("working-one"), done)
        self.assertLess(done, text.index("finished-one"))
        self.assertIn("next thing", text)

    def test_change_cards_keep_progress_and_pr_status_together(self):
        self.write_tasks("api", "working-one", "- [x] 1 a\n- [ ] 2 next thing\n")
        agentdeck.save_pr_cache("acme", {"api/working-one": {
            "branch": "feat/working-one", "pushed": True,
            "pr": {"number": 12, "state": "OPEN", "isDraft": False},
            "checks": {"pass": 2, "fail": 0, "pending": 0},
        }})
        lines = agentdeck.strip_ansi(agentdeck.render_board("acme", 60)).splitlines()
        text = "\n".join(lines)
        self.assertIn("next thing", text)
        self.assertIn("PR #12 open", text)
        self.assertLess(text.index("next thing"), text.index("PR #12 open"))
        self.assertTrue(all(len(line) <= 60 for line in lines), lines)

    def test_counts_done_and_next_and_skips_archive(self):
        self.write_tasks("sms", "add-retry", "## 1\n- [x] 1.1 one\n- [X] 1.2 two\n- [ ] 1.3 three\n- [ ] 1.4 four\n")
        self.write_tasks("sms", "old", "- [ ] x\n", archived=True)
        specs = agentdeck.find_specs("acme")
        self.assertEqual(len(specs), 1)
        s = specs[0]
        self.assertEqual((s["repo"], s["change"], s["done"], s["total"]), ("sms", "add-retry", 2, 4))
        self.assertEqual(s["next"], "1.3 three")

    def test_finished_change_has_no_next(self):
        self.write_tasks("api", "c", "- [x] a\n")
        self.assertIsNone(agentdeck.find_specs("acme")[0]["next"])

    def test_specs_load_from_direct_checkout_workspace(self):
        tasks = Path(agentdeck.workspace("acme")) / "openspec" / "changes" / "local" / "tasks.md"
        tasks.parent.mkdir(parents=True)
        tasks.write_text("- [ ] 1. implement local change\n")
        specs = agentdeck.find_specs("acme")
        self.assertEqual([(s["repo"], s["change"], s["next"]) for s in specs],
                         [(Path(agentdeck.workspace("acme")).name, "local", "1. implement local change")])


class LabelTest(unittest.TestCase):
    def test_parses_prompt_header(self):
        lab = agentdeck.parse_label("desc", "repo: sms-delivery / change: add-retry / task 3: add queue\nmore")
        self.assertEqual(lab["repo"], "sms-delivery")
        self.assertEqual(lab["change"], "add-retry")
        self.assertEqual(lab["task"], "task 3: add queue")

    def test_non_repo_work(self):
        lab = agentdeck.parse_label("d", "repo: - / change: - / task: look up TICKET-88")
        self.assertEqual((lab["repo"], lab["task"]), ("", "look up TICKET-88"))

    def test_falls_back_to_description(self):
        lab = agentdeck.parse_label("look up jira card", "Find the card")
        self.assertEqual(lab["repo"], "")
        self.assertEqual(lab["task"], "look up jira card")


class PaletteTest(unittest.TestCase):
    def test_engineering_palette_keeps_state_colors_distinct(self):
        self.assertEqual(agentdeck.ACTIVE, "\033[38;2;37;99;235m")
        self.assertEqual(agentdeck.HEADING, "\033[38;2;96;165;250m")
        self.assertEqual(agentdeck.MUTED, "\033[38;2;148;163;184m")
        self.assertEqual(agentdeck.SUCCESS, "\033[38;2;20;184;166m")
        self.assertEqual(agentdeck.WAITING, "\033[38;2;245;158;11m")
        self.assertEqual(agentdeck.FAILURE, "\033[38;2;239;68;68m")
        self.assertEqual(len({agentdeck.HEADING, agentdeck.ACTIVE, agentdeck.SUCCESS,
                              agentdeck.WAITING, agentdeck.FAILURE, agentdeck.MUTED}), 6)



class GuardTest(unittest.TestCase):
    allowed = ["mcp__atlassian__"]

    def check(self, tool, inp, subagent=True):
        return agentdeck.guard(tool, inp, subagent, self.allowed, "/ws")

    def test_reads_are_fine(self):
        self.assertIsNone(self.check("Read", {"file_path": "/etc/hosts"}))
        self.assertIsNone(self.check("Bash", {"command": "git log --oneline"}))
        self.assertIsNone(self.check("mcp__atlassian__getJiraIssue", {}))
        self.assertIsNone(self.check("mcp__atlassian__executeRead", {}))
        self.assertIsNone(self.check("Bash", {"command": "ls db/migrations"}))

    def test_outside_actions_blocked_for_subagent(self):
        for cmd in ["git push origin x", "cd a && git push", "gh pr create -t x", "npm install left-pad",
                    "pip install x", "brew install x", "aws s3 rm s3://b/k", "npx prisma migrate deploy",
                    "curl -X POST https://x"]:
            self.assertIsNotNone(self.check("Bash", {"command": cmd}), cmd)
        self.assertIsNotNone(self.check("mcp__atlassian__editJiraIssue", {}))
        self.assertIsNotNone(self.check("mcp__atlassian__executeWrite", {}))
        self.assertIsNotNone(self.check("mcp__unknown__write", {}))

    def test_read_only_aws_allowed(self):
        self.assertIsNone(self.check("Bash", {"command": "AWS_PROFILE=fsprod-read aws s3 ls"}))
        self.assertIsNone(self.check("Bash", {"command": "aws logs describe-log-groups"}))

    def test_edits_only_in_worktree_or_tasks_md(self):
        wt = "/ws/projects/p/worktrees/sms/feat-x/src/a.py"
        self.assertIsNone(self.check("Edit", {"file_path": wt}))
        self.assertIsNone(self.check("Edit", {"file_path": "/ws/projects/p/repos/sms/openspec/changes/c/tasks.md"}))
        self.assertIsNone(self.check("Write", {"file_path": "/ws/projects/p/repos/sms/openspec/changes/c/specs/q.md"}))
        self.assertIsNotNone(self.check("Write", {"file_path": "/ws/projects/p/repos/sms/openspec/specs/q.md"}))
        self.assertIsNotNone(self.check("Write", {"file_path": "/ws/projects/p/repos/sms/src/a.py"}))
        self.assertIsNotNone(self.check("Edit", {"file_path": "/other/projects/p/worktrees/x/a.py"}))
        self.assertIsNotNone(self.check("Edit", {"file_path": "/r/sms/openspec/changes/c/tasks.md"}))

    def test_copilot_edit_path_is_checked_like_file_path(self):
        self.assertIsNone(self.check("Edit", {"path": "/ws/projects/p/worktrees/sms/feat-x/src/a.py"}))
        self.assertIsNotNone(self.check("Edit", {"path": "/ws/projects/p/repos/sms/src/a.py"}))

    def test_agentdeck_itself_not_guarded_except_profile(self):
        self.assertIsNone(self.check("Bash", {"command": "git push"}, subagent=False))
        self.assertIsNotNone(self.check("mcp__claude_ai_Apollo_io__apollo_contacts_search", {}, subagent=False))


class HookFlowTest(Base):
    def test_full_subagent_lifecycle(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "sms task 3",
                                    "prompt": "repo: sms / change: add-retry / task 3: add queue\n..."}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "general-purpose"})
        run_hook(r, {"hook_event_name": "PreToolUse", "agent_id": "a1", "tool_name": "Bash",
                     "tool_input": {"command": "npm test"}})
        subagent = agentdeck.subagent_state("acme")
        self.assertEqual(subagent[0]["status"], "running")
        self.assertEqual(subagent[0]["repo"], "sms")
        self.assertIn("npm test", subagent[0]["now"])
        run_hook(r, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                     "last_assistant_message": "All good.\nRESULT: done - retry queue + 4 tests"})
        subagent = agentdeck.subagent_state("acme")
        self.assertEqual(subagent[0]["status"], "done")
        self.assertEqual(subagent[0]["now"], "retry queue + 4 tests")
        items = agentdeck.waiting_items("acme")
        self.assertEqual(len(items), 1)
        self.assertIn("sms", items[0]["text"])
        # next task in the same change clears the item
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "t4", "prompt": "repo: sms / change: add-retry / task 4: x"}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_id": "a2"})
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_generic_start_uses_functional_role_in_pane_and_waiting_card(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "research task",
                                    "prompt": "subagent: charlie / repo: api / change: c / task 1: look up facts"}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_id": "a1",
                     "agent_type": "general-purpose"})
        row = agentdeck.subagent_state("acme")[0]
        self.assertEqual(row["agent_type"], "research")
        pane = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 100))
        self.assertIn("research - charlie: task 1: look up facts", pane)
        self.assertNotIn("research - charlie - task 1", pane)

        run_hook(r, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                     "last_assistant_message": "RESULT: done - facts found"})
        card = agentdeck.waiting_items("acme")[0]
        self.assertIn("research api task 1: look up facts", card["text"])
        board = agentdeck.strip_ansi(agentdeck.render_board("acme", 100))
        self.assertIn("APPROVE - charlie: task 1: look up facts", board)
        self.assertNotIn("APPROVE - charlie - task 1", board)

    def test_failed_result(self):
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a9"})
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a9",
                             "last_assistant_message": "RESULT: failed - tests red"})
        self.assertEqual(agentdeck.subagent_state("acme")[0]["status"], "failed")

    def test_blocked_call_denies_and_waits(self):
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "agent_id": "a1",
                                   "tool_name": "Bash", "tool_input": {"command": "git push"}})
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)

    def test_copilot_nested_ids_update_head_and_helper(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "head", "prompt": "repo: api / change: c / task 1: head"}})
        run_hook(r, {"hook_event_name": "PostToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "head", "prompt": "repo: api / change: c / task 1: head"},
                     "tool_response": {"result": {"agent": {"id": "agent-c1"}}}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent": {"id": "agent-c1"}, "agent_type": "build"})
        run_hook(r, {"hook_event_name": "PreToolUse", "agent": {"id": "c1"}, "tool_name": "Agent",
                     "tool_input": {"description": "helper", "prompt": "repo: api / change: c / task 2: helper"}})
        run_hook(r, {"hook_event_name": "PostToolUse", "agentId": "c1", "tool_name": "Agent",
                     "tool_input": {"description": "helper", "prompt": "repo: api / change: c / task 2: helper"},
                     "tool_response": {"response": {"subagentId": "agent-c2"}}})
        run_hook(r, {"hook_event_name": "SubagentStart", "subagent": {"subagent_id": "agent-c2"}})
        run_hook(r, {"hook_event_name": "PreToolUse", "agentId": "c2", "tool_name": "Bash",
                     "tool_input": {"command": "pytest"}})
        run_hook(r, {"hook_event_name": "SubagentStop", "subagent": {"id": "c2"},
                     "last_assistant_message": "RESULT: done - helper complete"})
        rows = {c["id"]: c for c in agentdeck.subagent_state("acme")}
        self.assertEqual(rows["c1"]["repo"], "api")
        self.assertEqual(rows["c2"]["parent"], "c1")
        self.assertIn("pytest", " ".join(f["now"] for f in rows["c2"]["feed"]))
        self.assertEqual(rows["c2"]["status"], "done")
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_identifierless_copilot_starts_match_launches_fifo(self):
        r = self.root
        for description, task in (("first", "one"), ("second", "two")):
            run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                         "tool_input": {"description": description,
                                        "prompt": "repo: api / change: c / task: %s" % task}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_type": "build"})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_type": "build"})
        rows = agentdeck.subagent_state("acme")
        self.assertEqual([c["task"] for c in rows], ["one", "two"])
        self.assertEqual(len({c["id"] for c in rows}), 2)
        run_hook(r, {"hook_event_name": "SubagentStop", "last_assistant_message": "RESULT: done - first"})
        by_id = {c["id"]: c for c in agentdeck.subagent_state("acme")}
        self.assertEqual(by_id["copilot-1"]["status"], "running")
        self.assertEqual(by_id["copilot-2"]["status"], "running")
        self.assertEqual(len(by_id), 2)

    def test_identifierless_stop_matches_the_only_active_agent(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "only", "prompt": "repo: api / change: c / task: only"}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_type": "build"})
        run_hook(r, {"hook_event_name": "SubagentStop",
                     "last_assistant_message": "RESULT: done - only"})
        rows = agentdeck.subagent_state("acme")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["id"], rows[0]["status"]), ("copilot-1", "done"))

    def test_identifierless_stop_with_concurrent_agents_is_ignored(self):
        r = self.root
        for description, task in (("first", "one"), ("second", "two")):
            run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                         "tool_input": {"description": description,
                                        "prompt": "repo: api / change: c / task: %s" % task}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_type": "build"})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_type": "build"})
        run_hook(r, {"hook_event_name": "SubagentStop",
                     "last_assistant_message": "RESULT: done - ambiguous"})
        rows = agentdeck.subagent_state("acme")
        self.assertEqual([(c["id"], c["status"]) for c in rows],
                         [("copilot-1", "running"), ("copilot-2", "running")])
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_copilot_envelope_populates_custom_pane(self):
        r = self.root
        run_hook(r, {"sessionId": "s1", "toolCalls": [{
            "toolName": "task",
            "toolArgs": {"description": "copilot task",
                         "prompt": "repo: api / change: c / Task 1: build pane"},
        }]})
        run_hook(r, {"sessionId": "s1", "agentType": "build"})
        run_hook(r, {"sessionId": "s1", "toolCalls": [{
            "toolName": "Bash", "toolArgs": {"command": "pytest"},
        }]})
        rows = agentdeck.subagent_state("acme")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["repo"], rows[0]["task"], rows[0]["status"]),
                         ("api", "Task 1: build pane", "running"))
        self.assertIn("pytest", rows[0]["now"])
        run_hook(r, {"sessionId": "copilot-1", "toolCalls": [{
            "toolName": "Bash", "toolArgs": {"command": "python -V"},
        }]})
        self.assertIn("python -V", agentdeck.subagent_state("acme")[0]["now"])
        run_hook(r, {"sessionId": "s1", "agentType": "build",
                     "lastAssistantMessage": "RESULT: done - pane is live"})
        self.assertEqual(agentdeck.subagent_state("acme")[0]["status"], "done")

    def copilot_task(self, agent_type):
        return json.loads(run_hook(self.root, {"toolCalls": [{
            "toolName": "task",
            "toolArgs": {"description": "d", "agent_type": agent_type,
                         "prompt": "repo: api / change: c / task 1: x"}}]}) or "{}")

    def test_copilot_role_agents_pass_the_role_guard(self):
        self.assertNotIn("deny", json.dumps(self.copilot_task("agentdeck-research")))

    def test_role_agent_name_counts_even_when_the_payload_is_not_recognised_as_copilot(self):
        self.assertTrue(agentdeck.is_role_launch({}, {"agent_type": "agentdeck-build"}))
        self.assertFalse(agentdeck.is_role_launch({}, {"agent_type": "research"}))
        self.assertTrue(agentdeck.is_role_launch({}, {"subagent_type": "build"}))

    def test_copilot_built_in_agents_are_sent_back_as_a_role(self):
        reason = self.copilot_task("research")["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("agent_type set to one of agentdeck-design", reason)
        self.assertNotIn("subagent_type", reason)

    def test_copilot_agent_names_map_back_to_groups(self):
        d = agentdeck.normalize_hook_payload("acme", {"sessionId": "s1", "agentType": "agentdeck-build"})
        self.assertEqual(d["agent_type"], "build")
        self.assertEqual(agentdeck.copilot_role("agentdeck-nope"), "agentdeck-nope")
        self.assertEqual(agentdeck.copilot_role("explore"), "explore")

    def test_unrelated_response_id_does_not_bind_launch(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "x", "prompt": "repo: api / change: c / task: x"}})
        run_hook(r, {"hook_event_name": "PostToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "x", "prompt": "repo: api / change: c / task: x"},
                     "tool_response": {"id": "request-1"}})
        self.assertEqual([e["type"] for e in agentdeck.read_events("acme")], ["launch"])

    def test_bind_overrides_fifo_label(self):
        r = self.root
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "A", "prompt": "repo: one / change: c / task 1: a"}})
        run_hook(r, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "B", "prompt": "repo: two / change: c / task 1: b"}})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_id": "x2"})
        run_hook(r, {"hook_event_name": "SubagentStart", "agent_id": "x1"})
        run_hook(r, {"hook_event_name": "PostToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "B", "prompt": "repo: two / change: c / task 1: b"},
                     "tool_response": "Async agent launched. agentId: x2 (internal)"})
        run_hook(r, {"hook_event_name": "PostToolUse", "tool_name": "Agent",
                     "tool_input": {"description": "A", "prompt": "repo: one / change: c / task 1: a"},
                     "tool_response": {"agentId": "x1"}})
        by = {c["id"]: c["repo"] for c in agentdeck.subagent_state("acme")}
        self.assertEqual(by, {"x1": "one", "x2": "two"})

    def test_auto_hook_ignores_nested_non_object_payload_without_crashing(self):
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Read", "tool_input": {"file_path": "/x"}})
        self.assertIsNone(agentdeck.handle_auto_hook(json.dumps(payload)))
        self.assertIsNone(agentdeck.handle_auto_hook(json.dumps([payload])))

    def test_guard_error_fails_closed_for_subagent(self):
        (self.client / "agentdeck.settings.json").write_text("not json")
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "agent_id": "a1",
                                   "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_manual_wait_and_clear(self):
        agentdeck.add_wait("acme", "proposal add-retry ready")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)
        agentdeck.clear_items("acme", ["k1"])
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_yes_or_no_prompt_clears_one_approval_card(self):
        agentdeck.add_wait("acme", "approve proposal")
        agentdeck.add_wait("acme", "answer design question")
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit", "prompt": "yes"})
        items = agentdeck.waiting_items("acme")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["text"], "answer design question")

    def test_yes_all_prompt_clears_all_approval_cards(self):
        agentdeck.add_wait("acme", "approve one")
        agentdeck.add_wait("acme", "approve two")
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit", "user_prompt": "no all"})
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_numbered_head_authorization_allows_only_matching_action_once(self):
        push = "git" + " push"
        action = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                  "tool_input": {"command": push + " origin feature"}}
        first = json.loads(run_hook(self.root, action))
        self.assertEqual(first["hookSpecificOutput"]["permissionDecision"], "ask")
        card = agentdeck.waiting_items("acme")[0]
        self.assertEqual(card["group"], "allow")
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit",
                             "prompt": "%d yes" % card["num"]})
        self.assertEqual(agentdeck.waiting_items("acme")[0]["key"], card["key"])
        self.assertEqual(run_hook(self.root, action), "")
        other = dict(action, tool_input={"command": push + " origin other"})
        denied = json.loads(run_hook(self.root, other))
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)

    def test_numbered_approval_consumes_through_normalized_copilot_hook(self):
        for i in range(15):
            agentdeck.add_wait("acme", "unrelated %d" % i)
        push = "git" + " push"
        action = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                  "tool_input": {"command": push + " origin main"}}
        first = json.loads(run_hook(self.root, action))
        self.assertEqual(first["hookSpecificOutput"]["permissionDecision"], "ask")
        card = next(item for item in agentdeck.waiting_items("acme") if item["kind"] == "head_approval")
        self.assertEqual(card["num"], 16)
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit",
                             "prompt": "%d yes" % card["num"]})
        copilot_action = {"hook_event_name": "PreToolUse",
                          "toolCalls": [{"toolName": "bash",
                                         "toolArgs": {"command": push + " origin main"}}]}
        self.assertEqual(run_hook(self.root, copilot_action), "")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 15)
        denied = json.loads(run_hook(self.root, copilot_action))
        self.assertEqual(denied["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_malformed_or_unrelated_head_approval_stays_pending(self):
        push = "git" + " push"
        action = {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                  "tool_input": {"command": push + " origin feature"}}
        json.loads(run_hook(self.root, action))
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit", "prompt": "99 yes"})
        self.assertNotEqual(run_hook(self.root, action), "")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)


class ClaudeSessionTest(Base):
    """Claude sends session_id and transcript_path on every hook, head and sub-agent alike."""

    SESSION = "S"

    def claude(self, payload):
        return run_hook(self.root, dict(payload, session_id=self.SESSION,
                                        transcript_path="/tmp/claude/%s.jsonl" % self.SESSION))

    def launch(self, header, description="task"):
        return self.claude({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                            "tool_input": {"description": description, "prompt": header + "\n..."}})

    def start(self, aid):
        self.claude({"hook_event_name": "SubagentStart", "agent_id": aid, "agent_type": "build"})

    def events(self):
        return agentdeck.read_events("acme")

    def test_head_launch_after_subagent_started_is_a_launch(self):
        self.launch("subagent: delta / repo: api / change: c / task 1: a", "task 1")
        self.start("x1")
        before = len(self.events())
        self.launch("subagent: foxtrot / repo: api / change: c / task 2: b", "task 2")
        new = self.events()[before:]
        self.assertEqual([e["type"] for e in new if e["type"] in ("launch", "sublaunch")], ["launch"])
        self.assertEqual([e for e in new if e["type"] == "tool" and e.get("agent") == "x1"], [])

    def test_head_call_before_any_subagent_gets_no_synthetic_id(self):
        self.claude({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                     "tool_input": {"command": "ls"}})
        synthetic = [e for e in self.events()
                     if str(e.get("agent", "")).startswith("copilot-")]
        self.assertEqual(synthetic, [])

    def test_head_outside_action_asks_instead_of_being_blocked(self):
        self.start("x1")
        push = "git" + " push"
        out = self.claude({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                           "tool_input": {"command": push + " origin main"}})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual([e for e in self.events() if e["type"] == "blocked"], [])

    def test_head_launches_do_not_count_toward_subagent_helper_limit(self):
        self.start("x1")
        for n in range(1, 5):
            out = self.claude({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                               "tool_input": {"description": "task %d" % n, "subagent_type": "build",
                                              "prompt": "subagent: delta / repo: api / change: c / "
                                                        "task %d: t%d\n..." % (n, n)}})
            decision = json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else ""
            self.assertNotEqual(decision, "deny", "launch %d was denied" % n)
        self.assertEqual(len([e for e in self.events() if e["type"] == "launch"]), 4)

    def test_subagent_tool_calls_still_reach_their_row(self):
        self.start("x1")
        self.start("x2")
        self.claude({"hook_event_name": "PreToolUse", "agent_id": "x2", "tool_name": "Bash",
                     "tool_input": {"command": "pytest"}})
        tools = [e for e in self.events() if e["type"] == "tool"]
        self.assertEqual([e["agent"] for e in tools], ["x2"])
        rows = {c["id"]: c for c in agentdeck.subagent_state("acme")}
        self.assertIn("pytest", rows["x2"]["now"])

    def test_shape_detection_survives_double_normalization(self):
        copilot = {"sessionId": "s1", "agentType": "build"}
        claude = {"hook_event_name": "PreToolUse", "session_id": self.SESSION,
                  "transcript_path": "/tmp/claude/S.jsonl", "tool_name": "Bash",
                  "tool_input": {"command": "ls"}}
        for payload, expected in ((copilot, True), (claude, False)):
            once = agentdeck.normalize_hook_payload("acme", payload)
            twice = agentdeck.normalize_hook_payload("acme", once)
            self.assertEqual(agentdeck.is_copilot_payload(once), expected)
            self.assertEqual(agentdeck.is_copilot_payload(twice), expected)
        self.assertFalse(agentdeck.lifecycle_id(agentdeck.normalize_hook_payload(
            "acme", agentdeck.normalize_hook_payload("acme", claude))))


    def run_entry(self, command, payload):
        """Run a plugin hook command line as its harness would, with the plugin root filled in."""
        repo = str(AGENTDECK.parent)
        command = command.replace("${CLAUDE_PLUGIN_ROOT}", repo).replace("$COPILOT_HOOK_DIR", repo)
        env = dict(os.environ, AGENTDECK_ROOT=str(self.root), AGENTDECK_CLIENT="acme",
                   AGENTDECK_NOTIFY_LOG=str(self.root / "notify.log"),
                   AGENTDECK_DESKTOP_LOG=str(self.root / "desktop.log"),
                   # A plugin hook line carries no flags: point the global file
                   # at an empty temporary home instead of the real one.
                   HOME=str(self.root / "home"))
        p = subprocess.run(command, shell=True, input=json.dumps(payload), capture_output=True,
                           text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)

    def head_payloads(self):
        base = {"session_id": self.SESSION, "transcript_path": "/tmp/claude/S.jsonl"}
        return [dict(base, hook_event_name="PreToolUse", tool_name="Agent",
                     tool_input={"subagent_type": "build", "description": "task 1",
                                 "prompt": "subagent: delta / repo: api / change: c / task 1: a\nx"}),
                dict(base, hook_event_name="SubagentStart", agent_id="a1", agent_type="build"),
                dict(base, hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": "ls"})]

    def copilot_tagged(self):
        return [e for e in self.events() if str(e.get("agent", "")).startswith("copilot-")
                or str(e.get("parent", "")).startswith("copilot-")]

    def test_claude_plugin_entry_keeps_the_head_on_the_head(self):
        hooks = json.loads((AGENTDECK.parent / "hooks" / "hooks.json").read_text())["hooks"]
        command = hooks["PreToolUse"][0]["hooks"][0]["command"]
        for payload in self.head_payloads():
            self.run_entry(command, payload)
        self.assertEqual(self.copilot_tagged(), [])
        types = [e["type"] for e in self.events()]
        self.assertIn("launch", types)  # the head's own launch, not a helper's sublaunch
        self.assertNotIn("sublaunch", types)

    def test_copilot_plugin_entry_marks_a_snake_case_payload_copilot(self):
        hooks = json.loads((AGENTDECK.parent / "hooks.json").read_text())["hooks"]
        command = hooks["PreToolUse"][0]["command"]
        self.run_entry(command, {"hook_event_name": "PreToolUse", "session_id": self.SESSION,
                                 "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertTrue(self.copilot_tagged())

    def test_installed_copilot_hook_marks_a_snake_case_payload_copilot(self):
        data = json.loads(agentdeck.install_copilot_hooks(self.root / "copilot-home").read_text())
        commands = {entry["command"] for entries in data["hooks"].values() for entry in entries}
        self.assertEqual(len(commands), 1)
        self.run_entry(commands.pop(), {"hook_event_name": "PreToolUse", "session_id": self.SESSION,
                                        "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertTrue(self.copilot_tagged())

    def test_hook_client_keeps_the_same_snake_case_payload_claude(self):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "session_id": self.SESSION,
                             "tool_name": "Bash", "tool_input": {"command": "ls"}})
        self.assertEqual([e for e in self.events() if str(e.get("agent", "")).startswith("copilot-")], [])


class RowKeepsResultAndNameTest(Base):
    """fold(): a stopped row keeps its result, and a bind's subagent tag names its row."""

    def setUp(self):
        super().setUp()
        self.ts = 1000.0

    def ev(self, **e):
        self.ts += 1
        agentdeck.append("acme", dict(e, ts=self.ts))

    def launch(self, header, description):
        self.ev(type="launch", description=description, **agentdeck.parse_label(description, header))

    def bind(self, aid, header, description):
        self.ev(type="bind", agent=aid, parent="", description=description,
                **agentdeck.parse_label(description, header))

    def rows(self):
        return {c["id"]: c for c in agentdeck.fold("acme")[0]}

    def test_tool_event_after_stop_does_not_overwrite_the_result(self):
        self.launch("subagent: delta / repo: api / change: c / task 1: a", "task 1")
        self.ev(type="start", agent="x1", agent_type="build")
        self.ev(type="stop", agent="x1", ok=True, kind="done", inferred=False,
                result="task 1 committed", detail=[])
        self.ev(type="tool", agent="x1", now="sending a helper: task 2")
        c = self.rows()["x1"]
        self.assertEqual((c["status"], c["now"]), ("done", "task 1 committed"))
        self.assertEqual(c["feed"], [])

    def test_bind_corrects_a_guessed_name(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: api / change: c / task 2: b"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.ev(type="start", agent="x2", agent_type="build")  # x2 starts first: gets delta's launch
        self.ev(type="start", agent="x1", agent_type="build")
        self.bind("x1", one, "task 1")
        self.bind("x2", two, "task 2")
        rows = self.rows()
        self.assertEqual((rows["x1"]["name"], rows["x1"]["task"]), ("delta", "task 1: a"))
        self.assertEqual((rows["x2"]["name"], rows["x2"]["task"]), ("foxtrot", "task 2: b"))

    def test_bind_renames_the_rows_cards(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: api / change: c / task 2: b"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.ev(type="start", agent="x2", agent_type="build")
        self.ev(type="start", agent="x1", agent_type="build")
        self.ev(type="quiet", agent="x1", since=self.ts)
        self.bind("x1", one, "task 1")
        self.bind("x2", two, "task 2")
        cards = [it for it in agentdeck.fold("acme")[1] if it.get("agent") == "x1"]
        self.assertEqual([it["id"] for it in cards], ["delta"])

    def test_bind_does_not_steal_a_running_name(self):
        self.launch("subagent: delta / repo: api / change: c / task 1: a", "task 1")
        self.ev(type="start", agent="x1", agent_type="build")
        self.launch("subagent: alpha / repo: api / change: c / task 2: b", "task 2")
        self.ev(type="start", agent="x2", agent_type="build")
        self.bind("x2", "subagent: delta / repo: api / change: c / task 2: b", "task 2")
        rows = self.rows()
        self.assertEqual((rows["x1"]["name"], rows["x2"]["name"]), ("delta", "alpha"))

    def test_early_bind_takes_its_name_once_the_guess_holder_moves_off(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: api / change: c / task 2: b"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.ev(type="start", agent="xf", agent_type="build")  # takes delta's launch: named delta
        self.bind("xd", one, "task 1")  # early: xd has not started yet
        self.ev(type="start", agent="xd", agent_type="build")  # delta is held: guessed name
        self.bind("xf", two, "task 2")  # xf moves to foxtrot and frees delta
        rows = self.rows()
        self.assertEqual((rows["xd"]["name"], rows["xf"]["name"]), ("delta", "foxtrot"))

    def test_early_bind_swaps_with_a_holder_that_wants_another_name(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: api / change: c / task 2: b"
        three = "subagent: echo / repo: api / change: c / task 3: c"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.launch(three, "task 3")
        self.ev(type="start", agent="xf", agent_type="build")  # named delta
        self.ev(type="start", agent="xe", agent_type="build")  # named foxtrot
        self.bind("xf", two, "task 2")  # wants foxtrot; xe holds it with no bind yet
        self.bind("xd", one, "task 1")  # early
        self.ev(type="start", agent="xd", agent_type="build")
        rows = self.rows()
        self.assertEqual(rows["xd"]["name"], "delta")
        self.bind("xe", three, "task 3")  # xe moves to echo and frees foxtrot for xf
        rows = self.rows()
        self.assertEqual((rows["xd"]["name"], rows["xf"]["name"], rows["xe"]["name"]),
                         ("delta", "foxtrot", "echo"))

    def test_late_bind_on_a_stopped_row_never_doubles_a_running_name(self):
        # Fuzz seed 58: x3 stops before its bind; its late bind must not swap a running row
        # onto a name another running row already has.
        heads = ["subagent: delta / repo: api / change: c / task 1: t",
                 "subagent: delta / repo: api / change: c / task 2: t",
                 "subagent: delta / repo: api / change: c / task 3: t",
                 "subagent: foxtrot / repo: api / change: c / task 4: t"]
        for i, head in enumerate(heads):
            self.launch(head, "task %d" % (i + 1))
        self.ev(type="start", agent="x3", agent_type="build")
        self.ev(type="stop", agent="x3", ok=True, kind="done", inferred=False, result="r", detail=[])
        for i in (1, 0, 2):
            self.ev(type="start", agent="x%d" % i, agent_type="build")
            self.bind("x%d" % i, heads[i], "task %d" % (i + 1))
        self.bind("x3", heads[3], "task 4")
        rows = self.rows()
        running = [c["name"] for c in rows.values() if c["status"] == "running"]
        self.assertEqual(len(running), len(set(running)), running)
        self.assertEqual(rows["x3"]["name"], "foxtrot")

    def test_rename_moves_a_blocked_helper_card_to_the_new_name(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: api / change: c / task 2: b"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.ev(type="start", agent="xf", agent_type="build")
        self.ev(type="start", agent="xd", agent_type="build")
        self.ev(type="sublaunch", parent="xf", description="h", task="help")
        self.ev(type="start", agent="h1", agent_type="")
        self.ev(type="blocked", agent="h1", tool="mcp__x__write", what="writing x",
                why="not an allowed connector")
        self.bind("xd", one, "task 1")
        self.bind("xf", two, "task 2")
        card = next(it for it in agentdeck.fold("acme")[1] if it.get("agent") == "h1")
        self.assertEqual((card["id"], card["task"]), ("foxtrot", "task 2: b"))
        self.assertTrue(card["detail"][0].startswith("foxtrot II wants to"), card["detail"])

    def test_bind_rebuilds_a_blocked_helper_cards_text(self):
        one = "subagent: delta / repo: api / change: c / task 1: a"
        two = "subagent: foxtrot / repo: web / change: c / task 2: b"
        self.launch(one, "task 1")
        self.launch(two, "task 2")
        self.ev(type="start", agent="xf", agent_type="build")  # takes task 1's launch: repo api
        self.ev(type="sublaunch", parent="xf", description="h", task="help")
        self.ev(type="start", agent="h1", agent_type="")
        self.ev(type="blocked", agent="h1", tool="mcp__x__write", what="writing x",
                why="not an allowed connector")
        self.bind("xf", two, "task 2")
        card = next(it for it in agentdeck.fold("acme")[1] if it.get("agent") == "h1")
        self.assertEqual((card["repo"], card["text"]),
                         ("web", "web was blocked from writing x (not an allowed connector)"))

    def test_bind_leaves_helper_names_alone(self):
        self.launch("subagent: delta / repo: api / change: c / task 1: a", "task 1")
        self.ev(type="start", agent="x1", agent_type="build")
        self.ev(type="sublaunch", parent="x1", description="h", task="help")
        self.ev(type="start", agent="h1", agent_type="")
        self.ev(type="bind", agent="h1", parent="x1", description="h",
                **agentdeck.parse_label("h", "subagent: foxtrot / repo: api / change: c / task: help"))
        self.assertEqual(self.rows()["h1"]["name"], "delta II")


class DispatcherTest(Base):
    def start(self, aid, header):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                             "tool_input": {"description": "d", "prompt": header}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": aid})

    def tool(self, aid, cmd):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "agent_id": aid,
                             "tool_name": "Bash", "tool_input": {"command": cmd}})

    def test_feed_keeps_last_three_actions(self):
        self.start("a1", "repo: sms / change: c / task 1: x")
        for cmd in ["ls", "npm test", "git diff", "git status"]:
            self.tool("a1", cmd)
        feed = [f["now"] for f in agentdeck.subagent_state("acme")[0]["feed"]]
        self.assertEqual(feed, ["running git status", "running git diff", "running npm test"])
        text = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 60))
        self.assertIn("running npm test", text)
        self.assertNotIn("running ls", text)

    def test_questions_result_waits_and_shows_question_mark(self):
        self.start("s1", "repo: sms / change: c / task: draft design")
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "s1",
                             "last_assistant_message": "Q1 ...\nRESULT: questions - 2 questions on retry limits"})
        c = agentdeck.subagent_state("acme")[0]
        self.assertEqual(c["status"], "questions")
        items = agentdeck.waiting_items("acme")
        self.assertEqual(items[0]["kind"], "stop")
        self.assertIn("questions", items[0]["text"])

    def test_new_items_flash_a_banner(self):
        self.start("a1", "repo: sms / change: c / task 1: x")
        self.tool("a1", "git push")
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                             "last_assistant_message": "RESULT: failed - tests red"})
        log = (self.root / "notify.log").read_text().splitlines()
        self.assertEqual(len(log), 2)
        self.assertIn("git push", log[0])
        self.assertIn("hit a problem", log[1])

    def test_summary_groups_finished_work(self):
        self.start("a1", "repo: sms / change: retry / task 1: queue table")
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                             "last_assistant_message": "RESULT: done - table + 2 tests"})
        self.start("a2", "repo: sms / change: retry / task 2: worker")
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a2",
                             "last_assistant_message": "RESULT: done - worker + 4 tests"})
        out = agentdeck.summary("acme")
        self.assertIn("sms / retry", out)
        self.assertLess(out.index("task 1: queue table"), out.index("task 2: worker"))
        self.assertIn("worker + 4 tests", out)


class StackingTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def test_lookup_done_needs_no_decision(self):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "ticket", "prompt": "repo: - / change: - / task: look up TICKET-1"})
        self.hook(hook_event_name="SubagentStart", agent_id="j1")
        self.hook(hook_event_name="SubagentStop", agent_id="j1", last_assistant_message="RESULT: done - it is in review")
        self.assertEqual(agentdeck.waiting_items("acme"), [])
        self.assertEqual(agentdeck.subagent_state("acme")[0]["status"], "done")

    def test_lookup_failed_or_questions_still_waits(self):
        for aid, res in (("f1", "RESULT: failed - no access"), ("q1", "RESULT: questions - which board?")):
            self.hook(hook_event_name="SubagentStart", agent_id=aid)
            self.hook(hook_event_name="SubagentStop", agent_id=aid, last_assistant_message=res)
        self.assertEqual(len(agentdeck.waiting_items("acme")), 2)

    def test_unknown_agent_stop_without_result_is_ignored(self):
        self.hook(hook_event_name="SubagentStop", agent_id="zz", last_assistant_message="some text")
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_bind_before_start_keeps_label(self):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "d", "prompt": "repo: sms / change: c / task 1: x"})
        self.hook(hook_event_name="PostToolUse", tool_name="Agent",
                  tool_input={"description": "d", "prompt": "repo: sms / change: c / task 1: x"},
                  tool_response={"agentId": "b1"})
        self.hook(hook_event_name="SubagentStart", agent_id="b1")
        c = agentdeck.subagent_state("acme")[0]
        self.assertEqual((c["repo"], c["task"]), ("sms", "task 1: x"))

    def test_profile_blocks_make_no_item(self):
        out = self.hook(hook_event_name="PreToolUse", agent_id="a1",
                        tool_name="mcp__claude_ai_Atlassian_Rovo__getJiraIssue", tool_input={})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.hook(hook_event_name="PreToolUse", agent_id="a1",
                  tool_name="mcp__unknown__score", tool_input={})
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_specs_come_from_every_project_in_the_workspace_only(self):
        for base, change in ((self.root / "ws" / "projects" / "p2" / "repos" / "api", "c2"),
                             (self.root / "repos" / "api", "outside")):
            d = base / "openspec" / "changes" / change
            d.mkdir(parents=True)
            (d / "tasks.md").write_text("- [ ] one\n")
        self.assertEqual([s["change"] for s in agentdeck.find_specs("acme")], ["c2"])

    def test_workspace_defaults_to_da_lab_clients(self):
        cfg = json.loads((self.client / "agentdeck.settings.json").read_text())
        del cfg["workspace"]
        (self.client / "agentdeck.settings.json").write_text(json.dumps(cfg))
        self.drop_flag("workspaces")  # only computes the path; creates nothing
        self.assertEqual(agentdeck.workspace("acme"), os.path.expanduser("~/da_lab/clients/acme"))


class NewClientTest(Base):
    def setUp(self):
        super().setUp()
        self.global_config.write_text(json.dumps({"harness": "copilot"}))
        self.ws_home = self.root / "da_lab_clients"
        (self.ws_home / "foobar" / "projects" / "p" / "repos").mkdir(parents=True)
        self.set_flags("--workspaces", str(self.ws_home))

    def test_new_copilot_client_writes_no_harness_files_into_the_workspace(self):
        agentdeck.init_client("acme2")
        ws = self.root / "da_lab_clients" / "acme2"
        self.assertEqual(sorted(f.name for f in ws.iterdir()), ["agentdeck.settings.json"])
        self.assertFalse((ws / ".mcp.json").exists())
        self.assertFalse((ws / "AGENTS.md").exists())
        self.assertEqual(json.loads((self.root / "clients" / "acme2" / ".mcp.json").read_text()),
                         {"mcpServers": {}})

    def test_workspace_follows_client_name(self):
        self.assertEqual(agentdeck.workspace("foobar"), str(self.ws_home / "foobar"))

    def test_profiles_can_live_outside_the_repository(self):
        profiles = self.root / "profiles"
        self.set_flags("--home", str(profiles))
        agentdeck.init_client("portable")
        self.assertTrue((profiles / "portable" / "agentdeck.settings.json").exists())
        self.assertIn("portable", agentdeck.clients())
        self.assertEqual(agentdeck.client_dir("portable"), profiles / "portable")

    def test_paths_can_come_from_the_config_file(self):
        profiles = self.root / "configured-profiles"
        workspaces = self.root / "configured-workspaces"
        config = self.root / "settings" / "config.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"home": str(profiles), "workspaces": str(workspaces)}))
        self.drop_flag("workspaces")
        self.set_flags("--config", str(config))
        self.assertEqual(agentdeck.profiles_home(), profiles)
        self.assertEqual(agentdeck.workspaces_home(), str(workspaces))
        agentdeck.init_client("configured")
        self.assertTrue((profiles / "configured" / "agentdeck.settings.json").exists())

    def test_clients_include_workspaces_without_a_profile(self):
        self.assertEqual(agentdeck.clients(), ["acme", "foobar"])

    def test_init_creates_a_working_profile(self):
        agentdeck.init_client("foobar")
        c = self.root / "clients" / "foobar"
        md = (c / "AGENT.md").read_text()
        self.assertIn("foobar", md)
        self.assertIn("AGENTDECK.md", md)
        self.assertFalse((self.ws_home / "foobar" / "AGENTS.md").exists())
        self.assertEqual(json.loads((c / ".mcp.json").read_text()), {"mcpServers": {}})
        self.assertEqual(agentdeck.config("foobar")["connectors"], [])
        self.assertEqual(agentdeck.find_specs("foobar"), [])

    def copilot_agents(self, client="foobar", head="HEAD PROMPT"):
        agentdeck.init_client(client)
        prompt = self.root / "head-prompt.md"
        prompt.write_text(head)
        folder = agentdeck.ensure_copilot_agents(client, prompt)
        return folder, folder / ".github" / "agents"

    def test_copilot_agents_include_role_feedback_rules(self):
        folder, agents = self.copilot_agents()
        self.assertEqual(folder, agentdeck.state_dir("foobar") / "copilot")
        text = (agents / "agentdeck-build.agent.md").read_text()
        self.assertTrue(text.startswith('---\ndescription: "AgentDeck build group.'))
        self.assertIn("Generated by AgentDeck; do not edit.", text)
        self.assertIn("The feedback round, before your RESULT line", text)
        self.assertIn("feedback_items foobar", text)
        self.assertFalse((self.ws_home / "foobar" / ".github" / "agents").exists())

    def test_copilot_groups_never_take_a_built_in_agent_name(self):
        _, agents = self.copilot_agents()
        names = sorted(f.name for f in agents.iterdir())
        self.assertIn("agentdeck-research.agent.md", names)
        self.assertNotIn("research.agent.md", names)
        self.assertTrue(all(n.startswith("agentdeck") for n in names))

    def test_copilot_head_agent_carries_the_head_prompt(self):
        _, agents = self.copilot_agents(head="You are the AgentDeck head.")
        text = (agents / "agentdeck.agent.md").read_text()
        self.assertIn("You are the AgentDeck head.", text)
        self.assertIn("agentdeck-research", text)  # the Copilot note on group names

    def test_copilot_agents_drop_stale_files(self):
        _, agents = self.copilot_agents()
        (agents / "agentdeck-gone.agent.md").write_text("old")
        self.copilot_agents()
        self.assertFalse((agents / "agentdeck-gone.agent.md").exists())

    def test_copilot_groups_run_on_their_configured_models(self):
        _, agents = self.copilot_agents()
        self.assertIn('model: "claude-opus-5.5"', (agents / "agentdeck-design.agent.md").read_text())
        self.assertIn('model: "claude-sonnet-5.5"', (agents / "agentdeck-research.agent.md").read_text())
        self.assertIn('model: "claude-haiku-5.5"', (agents / "agentdeck-triage.agent.md").read_text())
        self.assertNotIn("model:", (agents / "agentdeck.agent.md").read_text().split("---")[1])

    def test_copilot_model_names_map_from_claude_aliases(self):
        self.assertEqual(agentdeck.copilot_model("opus"), "claude-opus-5.5")
        self.assertEqual(agentdeck.copilot_model("gpt-5.6-sol"), "gpt-5.6-sol")

    def fake_copilot_plugins(self, enabled=True):
        home = self.root / "copilot-user"
        for market, name in (("superpowers-marketplace", "superpowers"), ("awesome", "linter")):
            (home / "installed-plugins" / market / name).mkdir(parents=True)
        (home / "config.json").write_text("// managed\n" + json.dumps({"installedPlugins": [
            {"name": "linter", "marketplace": "awesome", "enabled": enabled}]}))
        os.environ["COPILOT_HOME"] = str(home)
        self.addCleanup(os.environ.pop, "COPILOT_HOME", None)
        return home

    def test_copilot_session_loads_no_plugins_by_default(self):
        self.fake_copilot_plugins()
        agentdeck.init_client("foobar")
        self.assertEqual(agentdeck.copilot_session_plugins("foobar"), [])
        self.assertEqual(agentdeck.harness_env("foobar"), {"COPILOT_PLUGIN_DIR_ONLY": "true"})

    def test_copilot_session_plugins_follow_the_settings_but_never_load_superpowers(self):
        home = self.fake_copilot_plugins()
        agentdeck.init_client("foobar")
        ws = Path(agentdeck.workspace("foobar")) / "agentdeck.settings.json"
        ws.write_text(json.dumps({"plugins": {"*": True}}))
        self.assertEqual(agentdeck.copilot_session_plugins("foobar"),
                         [home / "installed-plugins" / "awesome" / "linter"])
        ws.write_text(json.dumps({"plugins": {"linter": False, "superpowers": True}}))
        self.assertEqual(agentdeck.copilot_session_plugins("foobar"),
                         [home / "installed-plugins" / "superpowers-marketplace" / "superpowers"])

    def test_autopilot_can_be_turned_off(self):
        agentdeck.init_client("foobar")
        (Path(agentdeck.workspace("foobar")) / "agentdeck.settings.json").write_text('{"autopilot": false}')
        (self.root / "prompt.md").write_text("head")
        with patch("agentdeck.copilot_installed_plugins", return_value={}):
            self.assertNotIn("--autopilot", agentdeck.harness_command("foobar", self.root / "prompt.md"))

    def test_copilot_launch_leaves_copilot_home_alone(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "copilot"}))
        (self.root / "prompt.md").write_text("head")
        os.environ.pop("COPILOT_HOME", None)
        with patch("agentdeck.os.chdir"), patch("agentdeck.os.execvp"), \
                patch("agentdeck.install_copilot_hooks"):
            agentdeck.launch_head("acme", str(self.root / "prompt.md"))
        self.assertNotIn("COPILOT_HOME", os.environ)

    def test_prompt_inlines_the_shared_role(self):
        agentdeck.init_client("foobar")
        text = agentdeck.role_prompt("foobar")
        self.assertIn("AgentDeck: foobar", text)
        self.assertIn("You are a dispatcher", text)
        self.assertIn("The feedback round, before your RESULT line", text)
        self.assertIn("feedback_items foobar", text)
        self.assertIn("Relaxed, sharp, and lightly playful", text)
        self.assertIn("## Technical style", text)
        self.assertNotIn("@/", text)

    def test_personality_can_be_selected_from_a_custom_file(self):
        personality = self.root / "custom.md"
        personality.write_text("Be curious, relaxed, and concise.")
        with agentdeck.cli_override(["--personality", str(personality)]):
            self.assertEqual(agentdeck.personality_text(), "Be curious, relaxed, and concise.")
            agents = json.loads(agentdeck.agents_json("acme"))
            self.assertIn("Be curious, relaxed, and concise.", agents["research"]["prompt"])

    def test_custom_harness_command_uses_safe_template_arguments(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({
            "harness": "custom",
            "workspace": str(self.root / "ws"),
            "harness_command": [
                "my-agent", "--prompt-file", "{prompt}",
                "--workspace", "{workspace}", "--client", "{client}"
            ],
        }))
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        self.assertEqual(agentdeck.harness_name("acme"), "custom")
        self.assertEqual(agentdeck.harness_command("acme", prompt), [
            "my-agent", "--prompt-file", str(prompt),
            "--workspace", str(self.root / "ws"),
            "--client", "acme",
        ])

    def test_custom_harness_command_can_inline_prompt_text(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({
            "harness": "opencode",
            "harness_command": ["opencode", "--prompt", "{prompt_text}"],
        }))
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        self.assertEqual(agentdeck.harness_command("acme", prompt),
                         ["opencode", "--prompt", "head prompt"])

    def test_clients_can_select_different_harnesses_concurrently(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "copilot"}))
        other = self.root / "clients" / "other"
        (other / "state").mkdir(parents=True)
        (other / "agentdeck.settings.json").write_text(json.dumps({"harness": "claude"}))
        self.assertEqual(agentdeck.harness_name("acme"), "copilot")
        self.assertEqual(agentdeck.harness_name("other"), "claude")

    @patch("agentdeck.plugin_install_path", return_value=None)
    def test_copilot_uses_persistent_interactive_mode(self, _):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "copilot"}))
        (self.root / "prompt.md").write_text("head")
        (self.client / ".mcp.json").unlink(missing_ok=True)
        agents = str(agentdeck.copilot_agent_dir("acme"))
        tail = ["--model", "claude-sonnet-5.5",
                "--agent", "agentdeck", "--add-dir", agents, "--add-dir", agentdeck.workspace("acme")]
        with patch("agentdeck.copilot_installed_plugins", return_value={}):
            self.assertEqual(agentdeck.harness_command("acme", self.root / "prompt.md"),
                             ["copilot", "--autopilot", "--continue"] + tail)
            self.assertEqual(agentdeck.harness_command("acme", self.root / "prompt.md", fresh=True),
                             ["copilot", "--autopilot"] + tail)

    @patch("agentdeck.plugin_install_path", return_value=None)
    def test_copilot_gets_the_profile_mcp_config(self, _):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "copilot"}))
        (self.root / "prompt.md").write_text("head")
        (self.client / ".mcp.json").write_text('{"mcpServers": {}}')
        command = agentdeck.harness_command("acme", self.root / "prompt.md")
        self.assertEqual(command[-2:], ["--additional-mcp-config", "@%s" % (self.client / ".mcp.json")])

    def test_claude_remains_the_default_harness_command(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        command = agentdeck.harness_command("acme", prompt, fresh=True)
        self.assertEqual(command[0], "claude")
        self.assertIn("--agents", command)
        self.assertIn("--append-system-prompt", command)
        self.assertEqual(command[-1], "head prompt")
        mode = command.index("--permission-mode")
        self.assertEqual(command[mode + 1], "auto")  # autopilot, on by default

    def test_new_claude_profile_stores_no_agentdeck_paths(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        agentdeck.init_client("foobar")
        text = (self.root / "clients" / "foobar" / ".claude" / "settings.json").read_text()
        self.assertNotIn("agentdeck.py", text)
        self.assertNotIn("hooks", json.loads(text))

    def test_new_claude_profile_omits_write_rules(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        agentdeck.init_client("foobar")
        data = json.loads((self.root / "clients" / "foobar" / ".claude" / "settings.json").read_text())
        allow = data["permissions"]["allow"]
        ws = agentdeck.workspace("foobar")
        self.assertFalse([rule for rule in allow if rule.startswith("Write(")])
        self.assertIn("Edit(%s/projects/*/worktrees/**)" % ws, allow)
        self.assertIn("Edit(%s/projects/*/repos/*/openspec/**)" % ws, allow)

    def test_copilot_hook_file_keeps_the_flat_format(self):
        home = self.root / "copilot-home"
        data = json.loads(agentdeck.install_copilot_hooks(home).read_text())
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["hooks"])
        for event, entries in data["hooks"].items():
            for entry in entries:
                self.assertEqual(entry["type"], "command", event)
                self.assertIn("command", entry)
                self.assertEqual(entry["timeoutSec"], 10)
                self.assertNotIn("hooks", entry)

    def test_init_never_overwrites(self):
        agentdeck.init_client("foobar")
        md = self.root / "clients" / "foobar" / "AGENT.md"
        md.write_text("mine")
        agentdeck.init_client("foobar")
        self.assertEqual(md.read_text(), "mine")


class SubagentNamesTest(Base):
    def start(self, aid, header):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                             "tool_input": {"description": "d", "prompt": header}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": aid})

    def stop(self, aid, msg):
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": aid, "last_assistant_message": msg})

    def names(self):
        return {c["id"]: c["name"] for c in agentdeck.subagent_state("acme")}

    def test_names_come_from_header_or_are_assigned(self):
        self.start("a1", "subagent: bravo / repo: sms / change: c / task 1: x")
        self.start("a2", "repo: api / change: c / task 1: y")
        self.start("a3", "repo: - / change: - / task: lookup")
        n = self.names()
        self.assertEqual(n["a1"], "bravo")
        self.assertIn(n["a2"], agentdeck.SUBAGENT_NAMES)
        self.assertEqual(len(set(n.values())), 3)
        self.assertIn("bravo", agentdeck.SUBAGENT_NAMES)

    def test_taken_header_name_is_replaced(self):
        self.start("a1", "subagent: alpha / repo: sms / change: c / task 1: x")
        self.start("a2", "subagent: alpha / repo: api / change: c / task 1: y")
        n = self.names()
        self.assertEqual(n["a1"], "alpha")
        self.assertNotEqual(n["a2"], "alpha")

    def test_name_frees_up_after_item_is_cleared(self):
        self.start("a1", "subagent: alpha / repo: sms / change: c / task 1: x")
        self.stop("a1", "RESULT: done - ok")
        self.assertNotIn("alpha", agentdeck.free_names("acme"))
        agentdeck.clear_items("acme", ["alpha"])
        self.assertIn("alpha", agentdeck.free_names("acme"))

    def test_items_carry_subagent_name_kind_and_detail(self):
        self.start("q1", "subagent: charlie / repo: api / change: design-x / task: draft design")
        self.stop("q1", "Draft is ready.\na) max retries? (suggest 5)\nb) Slack or PagerDuty?\n"
                        "RESULT: questions - 2 questions")
        self.start("f1", "subagent: delta / repo: pno / change: c / task 2: auth")
        self.stop("f1", "RESULT: failed - tests red: auth mock missing")
        run_hook(self.root, {"hook_event_name": "PreToolUse", "agent_id": "f1",
                             "tool_name": "Bash", "tool_input": {"command": "git push"}})
        agentdeck.add_wait("acme", "approve proposal design-x")
        by = {it["id"]: it for it in agentdeck.waiting_items("acme")}
        self.assertEqual(by["charlie"]["group"], "answer")
        self.assertIn("b) Slack or PagerDuty?", by["charlie"]["detail"])
        self.assertNotIn("RESULT", " ".join(by["charlie"]["detail"]))
        self.assertEqual(sorted(it["group"] for it in agentdeck.waiting_items("acme") if it["id"] == "delta"),
                         ["allow", "fix"])
        self.assertEqual(by["k1"]["group"], "approve")
        allow = [it for it in agentdeck.waiting_items("acme") if it["group"] == "allow"]
        self.assertEqual(allow[0]["id"], "delta")

    def test_agentdeck_items_keep_their_ids(self):
        agentdeck.add_wait("acme", "one")
        agentdeck.add_wait("acme", "two")
        agentdeck.clear_items("acme", ["k1"])
        self.assertEqual([it["id"] for it in agentdeck.waiting_items("acme")], ["k2"])

    def test_cards_grouped_with_hints_and_next_task(self):
        d = self.repos / "pno" / "openspec" / "changes" / "c"
        d.mkdir(parents=True)
        (d / "tasks.md").write_text("- [x] 1 a\n- [x] 2 auth\n- [ ] 3 dead-letter alarm\n")
        self.start("a1", "subagent: delta / repo: pno / change: c / task 2: auth")
        self.stop("a1", "RESULT: done - auth + 4 tests")
        self.start("q1", "subagent: charlie / repo: api / change: s / task: design")
        self.stop("q1", "a) retries?\nRESULT: questions - 1")
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 70))
        self.assertLess(text.index("ANSWER"), text.index("APPROVE"))
        self.assertIn("charlie", text)
        self.assertIn("a) retries?", text)
        self.assertIn("1 go", text)
        self.assertIn("Next", text)
        self.assertIn("3 dead-letter alarm", text)
        self.assertIn("+", text.replace("\u250c", "+"))  # boxed card corner
        self.assertIn("delta", agentdeck.strip_ansi(agentdeck.render_subagent("acme", 70)))

    def test_cards_are_boxed_and_wrap_instead_of_cutting(self):
        long = "x " * 80 + "END"
        self.start("a1", "subagent: echo / repo: api / change: c / task 1: t")
        self.stop("a1", "RESULT: failed - " + long)
        lines = agentdeck.strip_ansi(agentdeck.render_board("acme", 50)).splitlines()
        card = [ln for ln in lines if ln.startswith(("│ ┌", "│ │", "│ └"))]
        self.assertTrue(card[0].startswith("│ ┌") and "FIX" in card[0] and "echo" in card[0])
        self.assertTrue(card[-1].startswith("│ └"))
        self.assertTrue(all(len(ln) == 50 for ln in card), [len(ln) for ln in card])
        self.assertTrue(all(ln.endswith(("│", "┐", "┘")) for ln in card))
        body = " ".join(card)
        self.assertIn("Problem", body)
        self.assertIn("1 retry", body)


class HelpersTest(Base):

    def test_subagent_colors_are_stable_for_helpers(self):
        self.assertEqual(agentdeck.subagent_color("alpha"), agentdeck.subagent_color("alpha III"))
        self.assertNotEqual(agentdeck.subagent_color("alpha"), agentdeck.subagent_color("bravo"))

    def hook(self, **kw):
        return run_hook(self.root, kw)

    def test_three_helpers_a_job_then_no_more(self):
        self.boss_sends("a1", "subagent: delta / repo: api / change: c / task 1: x")
        for k in range(1, 4):
            self.subagent_sends("a1", "h%d" % k)
        out = self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                        tool_input={"description": "helper", "prompt": "one more"})
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertIn("3 helpers", d["permissionDecisionReason"])
        self.assertEqual(agentdeck.waiting_items("acme"), [])     # not a card for the boss
        # a helper may still bring in its own (they count against that helper)
        out = self.hook(hook_event_name="PreToolUse", agent_id="h1", tool_name="Agent",
                        tool_input={"description": "helper", "prompt": "sub"})
        self.assertNotIn("deny", out)

    def boss_sends(self, aid, header):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)

    def subagent_sends(self, parent, child, prompt="find the auth mock"):
        self.hook(hook_event_name="PreToolUse", agent_id=parent, tool_name="Agent",
                  tool_input={"description": "helper", "prompt": prompt})
        self.hook(hook_event_name="SubagentStart", agent_id=child)

    def by_id(self):
        return {c["id"]: c for c in agentdeck.subagent_state("acme")}

    def test_lost_session_discards_queued_launches(self):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "old worker", "prompt": "subagent: alpha / repo: old / change: old / task: stale"})
        agentdeck.append("acme", {"type": "lost"})
        self.hook(hook_event_name="SubagentStart", agent_id="a2", agent_type="review")
        row = {c["id"]: c for c in agentdeck.subagent_state("acme")}['a2']
        self.assertEqual(row["parent"], "")
        self.assertEqual(row["repo"], "")
        self.assertEqual(row["task"], "review")

    def test_head_start_does_not_consume_stale_helper_launch(self):
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "helper", "prompt": "find the auth mock"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.hook(hook_event_name="SubagentStop", agent_id="h1",
                  last_assistant_message="RESULT: done - found it")
        self.hook(hook_event_name="SubagentStart", agent_id="a2")
        rows = {c["id"]: c for c in agentdeck.subagent_state("acme")}
        self.assertIn("a2", rows)
        self.assertEqual(rows["a2"]["parent"], "")
        self.assertEqual(rows["a2"]["status"], "running")

    def test_helper_belongs_to_its_subagent_member(self):
        self.boss_sends("a1", "subagent: alpha / repo: sms / change: c / task 4: alarm")
        self.subagent_sends("a1", "h1")
        self.subagent_sends("a1", "h2", "write the alarm test")
        c = self.by_id()
        self.assertEqual((c["h1"]["parent"], c["h1"]["name"]), ("a1", "alpha II"))
        self.assertEqual(c["h2"]["name"], "alpha III")
        self.assertEqual(c["h2"]["task"], "write the alarm test")
        order = [x["id"] for x in agentdeck.subagent_state("acme")]
        self.assertEqual(order[:3], ["a1", "h1", "h2"])
        text = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 70))
        self.assertIn("alpha II", text)

    def test_helpers_do_not_make_cards(self):
        self.boss_sends("a1", "subagent: alpha / repo: - / change: - / task: lookup")
        self.subagent_sends("a1", "h1")
        self.subagent_sends("a1", "h2")
        self.hook(hook_event_name="SubagentStop", agent_id="h1", last_assistant_message="RESULT: done - found it")
        self.hook(hook_event_name="SubagentStop", agent_id="h2", last_assistant_message="RESULT: failed - nope")
        self.assertEqual(agentdeck.waiting_items("acme"), [])
        self.assertEqual(self.by_id()["h2"]["status"], "failed")

    def test_helper_block_lands_on_its_subagent_member(self):
        self.boss_sends("a1", "subagent: alpha / repo: sms / change: c / task 4: alarm")
        self.subagent_sends("a1", "h1")
        out = self.hook(hook_event_name="PreToolUse", agent_id="h1", tool_name="Bash",
                        tool_input={"command": "git push"})
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        items = agentdeck.waiting_items("acme")
        self.assertEqual((items[0]["id"], items[0]["group"]), ("alpha", "allow"))
        self.assertIn("alpha II", " ".join(items[0]["detail"]))

    def test_helper_does_not_steal_a_boss_launch(self):
        self.boss_sends("a1", "subagent: alpha / repo: sms / change: c / task 1: x")
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "d", "prompt": "subagent: bravo / repo: api / change: c / task 1: y"})
        self.subagent_sends("a1", "h1")          # helper starts while bravo's launch is still pending
        self.hook(hook_event_name="SubagentStart", agent_id="a2")
        c = self.by_id()
        self.assertEqual(c["h1"]["name"], "alpha II")
        self.assertEqual((c["a2"]["name"], c["a2"]["repo"]), ("bravo", "api"))

    def test_helpers_of_helpers_show_and_report_to_the_top(self):
        self.boss_sends("a1", "subagent: alpha / repo: sms / change: c / task 4: alarm")
        self.subagent_sends("a1", "h1", "write the tests")
        self.subagent_sends("h1", "g1", "find the fixtures")
        c = self.by_id()
        self.assertEqual((c["g1"]["parent"], c["g1"]["name"]), ("h1", "alpha III"))
        order = [x["id"] for x in agentdeck.subagent_state("acme")]
        self.assertEqual(order[:3], ["a1", "h1", "g1"])
        self.assertIn("alpha III", agentdeck.strip_ansi(agentdeck.render_subagent("acme", 70)))
        self.hook(hook_event_name="PreToolUse", agent_id="g1", tool_name="Bash",
                  tool_input={"command": "git push"})
        items = agentdeck.waiting_items("acme")
        self.assertEqual(items[0]["id"], "alpha")
        self.assertIn("alpha III", " ".join(items[0]["detail"]))
        self.hook(hook_event_name="SubagentStop", agent_id="g1", last_assistant_message="RESULT: failed - x")
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)

    def test_generations_are_numbered_across_the_helper_chain(self):
        self.boss_sends("a1", "subagent: alpha / repo: sms / change: c / task 4: alarm")
        for k in range(1, 4):
            self.subagent_sends("a1", "h%d" % k)
        self.subagent_sends("h1", "g1")
        self.subagent_sends("h2", "g2")
        c = self.by_id()
        self.assertEqual([c["h%d" % k]["name"] for k in range(1, 4)], ["alpha II", "alpha III", "alpha IV"])
        self.assertEqual((c["g1"]["name"], c["g2"]["name"]), ("alpha V", "alpha VI"))
        self.assertEqual(agentdeck.subagent_color("alpha VI"), agentdeck.subagent_color("alpha"))
        self.assertEqual(agentdeck.subagent_color("alpha III"), agentdeck.subagent_color("alpha"))

    def test_long_names_keep_a_space_before_the_task(self):
        self.boss_sends("a1", "subagent: romeo / repo: api / change: c / task 1: review")
        for k in range(1, 4):
            self.subagent_sends("a1", "h%d" % k, "job number %d" % k)
        lines = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 100)).splitlines()
        rows = [ln for ln in lines if " - romeo " in ln and "job number" in ln]
        self.assertEqual(len(rows), 3)
        starts = {ln.index("job number") for ln in rows}
        self.assertEqual(len(starts), 1, rows)   # tasks line up
        for ln in rows:
            name_end = ln.index("job number")
            self.assertEqual(ln[name_end - 1], " ", ln)



class RestartSafetyTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def send(self, aid, header):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)

    def test_exit_prompt_names_subagent_still_out(self):
        self.assertEqual(agentdeck.exit_prompt("acme"), "Exit agentdeck? (y/n)")
        self.send("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.send("a2", "subagent: alpha / repo: - / change: - / task: lookup")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "h", "prompt": "help"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.assertEqual(agentdeck.subagent_out("acme"), ["bravo", "alpha"])
        self.assertIn("bravo and alpha are still out", agentdeck.exit_prompt("acme"))

    def test_a_helper_still_working_counts_as_out(self):
        self.send("a1", "subagent: romeo / repo: api / change: c / task: review")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "h", "prompt": "review the trims"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.hook(hook_event_name="SubagentStop", agent_id="a1", last_assistant_message="RESULT: done - reviewed")
        self.assertEqual(agentdeck.subagent_out("acme"), ["romeo II"])
        self.assertIn("romeo II is still out", agentdeck.exit_prompt("acme"))

    def test_a_fresh_start_marks_subagent_cut_off(self):
        self.send("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.send("a2", "subagent: alpha / repo: api / change: d / task 1: y")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "h", "prompt": "help"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.hook(hook_event_name="SubagentStop", agent_id="a2", last_assistant_message="RESULT: done - ok")
        agentdeck.mark_lost("acme")
        c = {x["id"]: x for x in agentdeck.fold("acme")[0]}
        self.assertEqual((c["a1"]["status"], c["h1"]["status"], c["a2"]["status"]), ("lost", "lost", "done"))
        self.assertEqual(agentdeck.subagent_out("acme"), [])
        fix = [it for it in agentdeck.waiting_items("acme") if it["group"] == "fix"]
        self.assertEqual([it["id"] for it in fix], ["bravo"])
        self.assertIn("cut off", " ".join(r[1] for r in agentdeck.card_sections(fix[0], "")))
        self.assertNotIn("lost", agentdeck.strip_ansi(agentdeck.render_subagent("acme", 70)))

    def test_lost_marker_is_harmless_with_nobody_out(self):
        agentdeck.mark_lost("acme")
        self.assertEqual(agentdeck.waiting_items("acme"), [])


class HeadTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def finish(self, aid, header, msg="RESULT: done - ok"):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)
        self.hook(hook_event_name="SubagentStop", agent_id=aid, last_assistant_message=msg)

    def test_items_get_stable_numbers(self):
        self.finish("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.finish("a2", "subagent: alpha / repo: api / change: d / task 1: y", "RESULT: questions - 2 questions")
        agentdeck.add_wait("acme", "approve the proposal")
        nums = {it["id"]: it["num"] for it in agentdeck.waiting_items("acme")}
        self.assertEqual(nums, {"bravo": 1, "alpha": 2, "k1": 3})
        agentdeck.clear_items("acme", ["1"])
        nums = {it["id"]: it["num"] for it in agentdeck.waiting_items("acme")}
        self.assertEqual(nums, {"alpha": 2, "k1": 3})  # numbers never shift

    def test_cards_are_answered_to_the_head_by_number(self):
        self.finish("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        it = agentdeck.waiting_items("acme")[0]
        rows = dict(agentdeck.card_sections(it, ""))
        self.assertIn("1 go", rows["Reply"])
        self.assertNotIn("bravo go", rows["Reply"])
        card = agentdeck.strip_ansi("\n".join(agentdeck.render_card(it, 60, "", it["ts"])))
        self.assertIn("APPROVE - bravo: task 2: x", card)
        self.assertIn("bravo", card)  # who is on it still shows, as flavor

    def test_subagent_names_still_clear(self):
        self.finish("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.assertEqual(agentdeck.clear_items("acme", ["bravo"]), 1)

    def test_banner_comes_from_the_head(self):
        self.finish("a1", "subagent: bravo / repo: sms / change: c / task 2: x", "RESULT: failed - tests broke")
        log = (self.root / "notify.log").read_text()
        self.assertIn("AgentDeck", log)

    def test_notifications_do_not_render_bottom_tmux_banners(self):
        os.environ.pop("AGENTDECK_NOTIFY_LOG")
        with patch.object(agentdeck, "config", return_value={"desktop_notifications": False}), \
                patch.object(agentdeck.subprocess, "run") as run:
            agentdeck.notify("acme", "something needs attention")
        run.assert_not_called()


class HandbackTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def send(self, aid, header):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)

    def test_report_handed_back_by_tool_is_read(self):
        self.send("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="SubagentHandback",
                  tool_input={"report": "two things, boss:\n1. retries?\n2. which queue?\n"
                                        "RESULT: questions - 2 about the queue"})
        self.hook(hook_event_name="SubagentStop", agent_id="a1", last_assistant_message="")
        c = agentdeck.fold("acme")[0][0]
        self.assertEqual((c["status"], c["now"]), ("questions", "2 about the queue"))
        it = agentdeck.waiting_items("acme")[0]
        self.assertEqual(it["group"], "answer")
        self.assertIn("2. which queue?", " ".join(it["detail"]))

    def test_unknown_agent_without_result_is_not_subagent(self):
        self.hook(hook_event_name="SubagentStop", agent_id="zz",
                  last_assistant_message="Bravo finished the read-only review of open changes.")
        self.assertEqual(agentdeck.fold("acme")[0], [])

    def test_helper_failure_does_not_flash_a_banner(self):
        self.send("a1", "subagent: bravo / repo: sms / change: c / task 2: x")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "h", "prompt": "help"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.hook(hook_event_name="SubagentStop", agent_id="h1", last_assistant_message="RESULT: failed - nope")
        log = self.root / "notify.log"
        self.assertFalse(log.exists() and "problem" in log.read_text())

    def test_unknown_agent_with_result_still_counts(self):
        self.hook(hook_event_name="SubagentStop", agent_id="zz", last_assistant_message="RESULT: failed - broke")
        self.assertEqual(agentdeck.fold("acme")[0][0]["status"], "failed")


class QuietTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def send(self, aid, header):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)
        return agentdeck.fold("acme")[0][-1]["start"]

    def test_quiet_subagent_gets_a_fix_card_once(self):
        t0 = self.send("a1", "subagent: delta / repo: sms / change: c / task 2: x")
        agentdeck.check_quiet("acme", t0 + 9 * 60)
        self.assertEqual(agentdeck.waiting_items("acme"), [])
        agentdeck.check_quiet("acme", t0 + 11 * 60)
        agentdeck.check_quiet("acme", t0 + 12 * 60)
        items = agentdeck.waiting_items("acme")
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual((it["group"], it["id"]), ("fix", "delta"))
        rows = dict(agentdeck.card_sections(it, ""))
        self.assertIn("gone quiet", rows["Problem"])
        self.assertIn("1 retry", rows["Reply"])
        self.assertIn("1 stop", rows["Reply"])
        self.assertIn("quiet", (self.root / "notify.log").read_text())

    def test_card_goes_away_when_subagent_gets_moving(self):
        t0 = self.send("a1", "subagent: delta / repo: sms / change: c / task 2: x")
        agentdeck.check_quiet("acme", t0 + 11 * 60)
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Read", tool_input={"file_path": "/x"})
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_busy_helpers_keep_their_subagent_member_off_the_list(self):
        t0 = self.send("a1", "subagent: delta / repo: sms / change: c / task 2: x")
        self.hook(hook_event_name="PreToolUse", agent_id="a1", tool_name="Agent",
                  tool_input={"description": "h", "prompt": "help"})
        self.hook(hook_event_name="SubagentStart", agent_id="h1")
        self.hook(hook_event_name="PreToolUse", agent_id="h1", tool_name="Read", tool_input={"file_path": "/x"})
        last = max(e["ts"] for e in agentdeck.read_events("acme"))
        agentdeck.check_quiet("acme", last + 9 * 60)
        self.assertEqual(agentdeck.waiting_items("acme"), [])

    def test_limit_comes_from_agentdeck_json(self):
        cfg = self.root / "clients" / "acme" / "agentdeck.settings.json"
        data = json.loads(cfg.read_text()) if cfg.exists() else {}
        data["quiet_minutes"] = 3
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps(data))
        t0 = self.send("a1", "subagent: delta / repo: sms / change: c / task 2: x")
        agentdeck.check_quiet("acme", t0 + 4 * 60)
        self.assertEqual(len(agentdeck.waiting_items("acme")), 1)

    def test_quiet_colors(self):
        self.assertEqual(agentdeck.quiet_color(60, 600), "")
        self.assertEqual(agentdeck.quiet_color(6 * 60, 600), agentdeck.WAITING)
        self.assertEqual(agentdeck.quiet_color(11 * 60, 600), agentdeck.FAILURE)


class DesktopTest(Base):
    def card(self):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                             "tool_input": {"description": "d", "prompt": "subagent: alpha / repo: sms / change: c / task 4: alarm"}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1"})
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                             "last_assistant_message": "RESULT: done - alarm's handled"})

    def set_cfg(self, **kw):
        f = self.root / "clients" / "acme" / "agentdeck.settings.json"
        data = json.loads(f.read_text())
        data.update(kw)
        f.write_text(json.dumps(data))

    def test_a_card_posts_a_desktop_notification(self):
        self.card()
        log = (self.root / "desktop.log").read_text()
        self.assertIn("AgentDeck: acme", log)
        self.assertIn("alpha", log)

    def test_routine_progress_posts_nothing(self):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                             "tool_input": {"description": "d", "prompt": "subagent: alpha / repo: - / change: - / task: lookup"}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1"})
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1", "last_assistant_message": "RESULT: done - ok"})
        self.assertFalse((self.root / "desktop.log").exists())

    def test_can_be_turned_off(self):
        self.set_cfg(desktop_notifications=False)
        self.card()
        self.assertFalse((self.root / "desktop.log").exists())

    def test_wait_posts_a_desktop_notification(self):
        agentdeck.add_wait("acme", "approve proposal x")
        lines = (self.root / "desktop.log").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("AgentDeck: acme | "))
        self.assertIn("approve proposal x", lines[0])
        self.assertIn("approve proposal x", [it.get("text") for it in agentdeck.waiting_items("acme")])

    def test_wait_from_the_shell_notifies(self):
        env = dict(os.environ, AGENTDECK_ROOT=str(self.root),
                   AGENTDECK_DESKTOP_LOG=str(self.root / "desktop.log"),
                   AGENTDECK_NOTIFY_LOG=str(self.root / "notify.log"))
        p = subprocess.run(ad("wait", "acme", "approve", "the", "push"),
                           capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("approve the push", (self.root / "desktop.log").read_text())

    def test_wait_respects_the_off_switch(self):
        self.set_cfg(desktop_notifications=False)
        agentdeck.add_wait("acme", "x")
        self.assertFalse((self.root / "desktop.log").exists())
        self.assertIn("x", [it.get("text") for it in agentdeck.waiting_items("acme")])

    def test_banner_text_is_not_doubled(self):
        agentdeck.notify("acme", "alpha hit a problem")
        self.assertEqual((self.root / "desktop.log").read_text().splitlines(),
                         ["AgentDeck: acme | alpha hit a problem"])
        self.assertIn("AgentDeck", (self.root / "notify.log").read_text())

    def fake_notifier(self, code):
        f = self.root / "notifier"
        f.write_text("#!/bin/sh\necho \"$@\" > %s/notifier.args\nexit %d\n" % (self.root, code))
        f.chmod(0o755)
        return str(f)

    def test_notification_uses_plain_agentdeck_details_when_the_tool_is_there(self):
        cmd = agentdeck.desktop_cmd("acme", "alpha's done", self.fake_notifier(0))
        subprocess.run(cmd, timeout=10)
        args = (self.root / "notifier.args").read_text()
        self.assertIn("-title AgentDeck: acme", args)
        self.assertIn("-message alpha's done", args)
        self.assertNotIn("contentImage", args)

    def test_falls_back_to_plain_when_the_tool_is_refused(self):
        cmd = agentdeck.desktop_cmd("acme", "alpha's done", self.fake_notifier(3))
        self.assertIn("||", cmd[-1])
        self.assertIn("osascript", cmd[-1])

    def test_prefers_the_agentdeck_app(self):
        app = self.root / "AgentDeck.app" / "Contents" / "MacOS"
        app.mkdir(parents=True)
        (app / "terminal-notifier").write_text("")
        self.global_config.write_text(json.dumps({"notifier_app": str(self.root / "AgentDeck.app")}))
        self.assertEqual(agentdeck.find_notifier("acme"), str(app / "terminal-notifier"))

    def test_notifier_app_flag_wins_over_the_file(self):
        app = self.root / "Flag.app" / "Contents" / "MacOS"
        app.mkdir(parents=True)
        (app / "terminal-notifier").write_text("")
        self.global_config.write_text(json.dumps({"notifier_app": str(self.root / "missing.app")}))
        with agentdeck.cli_override(["--notifier-app", str(self.root / "Flag.app")]):
            self.assertEqual(agentdeck.find_notifier("acme"), str(app / "terminal-notifier"))

    def test_plain_notification_without_the_tool(self):
        cmd = agentdeck.desktop_cmd("acme", "alpha's done", None)
        self.assertIn("osascript", " ".join(cmd))
        self.assertNotIn("contentImage", " ".join(cmd))

    def test_quotes_are_safe_for_applescript(self):
        self.assertEqual(agentdeck.applescript_str('say "hi" \\ boss'), '"say \\"hi\\" \\\\ boss"')


class UpdateTest(Base):
    def test_update_is_due_weekly(self):
        stamp = self.root / ".last-update"
        os.environ["AGENTDECK_UPDATE_STAMP"] = str(stamp)
        try:
            self.assertTrue(agentdeck.update_due())
            agentdeck.mark_updated()
            self.assertFalse(agentdeck.update_due())
            old = time.time() - 8 * 86400
            os.utime(stamp, (old, old))
            self.assertTrue(agentdeck.update_due())
        finally:
            del os.environ["AGENTDECK_UPDATE_STAMP"]

    def test_notification_logo_asset_is_wired_into_notifier_build(self):
        asset = HERE.parent / "assets" / "notification-logo.png"
        self.assertTrue(asset.is_file())
        self.assertEqual(asset.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        self.assertIn(b"\x00\x00\x04\x00", asset.read_bytes()[16:24])  # 1024px width
        script = (HERE.parent / "bin" / "make-notifier").read_text()
        self.assertIn("assets/notification-logo.png", script)
        self.assertIn("--cropToHeightWidth 700 700", script)
        self.assertIn("for size in 16 32 128 256 512", script)
        self.assertNotIn("for size in 16 32 64 128 256 512 1024", script)
        self.assertIn("iconutil -c icns", script)

    @unittest.skipUnless(shutil.which("sips") and shutil.which("iconutil"), "macOS icon tools required")
    def test_notifier_iconset_builds_with_cropped_asset(self):
        iconset = self.root / "AgentDeck.iconset"
        iconset.mkdir()
        source = self.root / "cropped-logo.png"
        subprocess.run(["sips", "--cropToHeightWidth", "700", "700", str(HERE.parent / "assets" / "notification-logo.png"),
                        "--out", str(source)], check=True, stdout=subprocess.DEVNULL)
        for size in (16, 32, 128, 256, 512):
            subprocess.run(["sips", "-z", str(size), str(size), str(source), "--out",
                            str(iconset / f"icon_{size}x{size}.png")], check=True, stdout=subprocess.DEVNULL)
            double = size * 2
            subprocess.run(["sips", "-z", str(double), str(double), str(source), "--out",
                            str(iconset / f"icon_{size}x{size}@2x.png")], check=True, stdout=subprocess.DEVNULL)
        icns = self.root / "AgentDeck.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns)], check=True)
        self.assertGreater(icns.stat().st_size, 0)

    def test_desktop_command_from_the_shell(self):
        p = subprocess.run(ad("desktop", "update", "update failed: tests"),
                           env=dict(os.environ, AGENTDECK_DESKTOP_LOG=str(self.root / "d.log")), timeout=20)
        self.assertEqual(p.returncode, 0)
        self.assertIn("AgentDeck: update | update failed: tests", (self.root / "d.log").read_text())


class PullRequestTest(Base):
    def repo(self):
        r = self.root / "r"
        r.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(r)] + list(a), check=True, capture_output=True)
        g("init", "-q", "-b", "main")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
        g("branch", "feat/base")
        g("branch", "feat/ticket-1-business-info")
        ch = r / "openspec" / "changes" / "business-info"
        ch.mkdir(parents=True)
        (ch / "tasks.md").write_text("- [ ] 1.1 work on `feat/ticket-1-business-info` off `feat/base`,"
                                     " see `docs/api.md`\n")
        return r, ch

    def test_branch_is_the_closest_named_one_mentioned(self):
        r, ch = self.repo()
        self.assertEqual(agentdeck.branch_for(r, ch), "feat/ticket-1-business-info")

    def test_no_branch_mentioned(self):
        r, ch = self.repo()
        (ch / "tasks.md").write_text("- [ ] 1.1 see `docs/api.md`\n")
        self.assertIsNone(agentdeck.branch_for(r, ch))

    def test_status_from_gh(self):
        calls = []

        def run(args, cwd):
            calls.append(args)
            if args[:3] == ["gh", "pr", "list"]:
                return json.dumps([{"number": 412, "state": "OPEN", "isDraft": False, "url": "u"}])
            if args[:3] == ["gh", "pr", "checks"]:
                return json.dumps([{"bucket": "pass"}, {"bucket": "pass"}, {"bucket": "fail"}, {"bucket": "pending"}])
            return ""
        st = agentdeck.pr_status(Path("/x"), "feat/a", run)
        self.assertEqual(st["pr"]["number"], 412)
        self.assertEqual(st["checks"], {"pass": 2, "fail": 1, "pending": 1})
        read_only = lambda a: (a[:2] == ["gh", "pr"] and a[2] in ("list", "checks")) or a[:2] == ["git", "rev-parse"] \
            or a[:3] == ["git", "remote", "get-url"]
        self.assertTrue(all(read_only(a) for a in calls), calls)

    def test_lines(self):
        self.assertIn("not pushed", agentdeck.strip_ansi(agentdeck.pr_line({"branch": "feat/a", "pushed": False, "pr": None})))
        self.assertIn("pushed, no pull request",
                      agentdeck.strip_ansi(agentdeck.pr_line({"branch": "feat/a", "pushed": True, "pr": None})))
        line = agentdeck.pr_line({"branch": "feat/a", "pushed": True, "pr": {"number": 412, "state": "OPEN", "isDraft": False},
                           "checks": {"pass": 2, "fail": 1, "pending": 0}})
        self.assertIn("PR #412 open", agentdeck.strip_ansi(line))
        self.assertIn("1 failing", agentdeck.strip_ansi(line))
        self.assertIn(agentdeck.FAILURE, line)
        ok = agentdeck.pr_line({"branch": "feat/a", "pushed": True, "pr": {"number": 9, "state": "MERGED", "isDraft": False},
                         "checks": {"pass": 3, "fail": 0, "pending": 0}})
        self.assertIn("merged", agentdeck.strip_ansi(ok))
        self.assertIn("3 passed", agentdeck.strip_ansi(ok))

    def test_pull_request_and_branch_are_links(self):
        line = agentdeck.pr_line({"branch": "feat/a", "pushed": True, "web": "https://github.com/o/r",
                           "pr": {"number": 412, "state": "OPEN", "isDraft": False, "url": "https://github.com/o/r/pull/412"},
                           "checks": {"pass": 1, "fail": 0, "pending": 0}})
        self.assertIn(agentdeck.link("https://github.com/o/r/pull/412", "PR #412"), line)
        self.assertIn("https://github.com/o/r/tree/feat/a", line)
        self.assertEqual(agentdeck.strip_ansi(line).count("https"), 0)  # the address stays hidden

    def test_links_take_no_room(self):
        s = agentdeck.link("https://example.com/a/very/long/address", "PR #1") + " tail"
        self.assertEqual(agentdeck.strip_ansi(agentdeck.fit(s, 80)), "PR #1 tail")
        self.assertEqual(agentdeck.strip_ansi(agentdeck.fit(s, 3)), "PR ")

    def test_web_address_from_the_remote(self):
        self.assertEqual(agentdeck.web_url("git@github.com:fluentstream/fluentcloud-api.git"),
                         "https://github.com/fluentstream/fluentcloud-api")
        self.assertEqual(agentdeck.web_url("https://github.com/o/r.git"), "https://github.com/o/r")
        self.assertIsNone(agentdeck.web_url(""))

    def test_link_spans_by_column(self):
        ln = "  code: " + agentdeck.link("https://b", agentdeck.MUTED + "feat/a" + agentdeck.RESET) + "  " + agentdeck.link("https://p", "PR #9")
        self.assertEqual(agentdeck.link_spans(ln), [(8, 14, "https://b"), (16, 21, "https://p")])

    def test_click_finds_the_link(self):
        spans = [[], [(8, 14, "https://b"), (16, 21, "https://p")]]
        self.assertEqual(agentdeck.url_at(spans, 17, 1), "https://p")
        self.assertEqual(agentdeck.url_at(spans, 8, 1), "https://b")
        self.assertIsNone(agentdeck.url_at(spans, 15, 1))
        self.assertIsNone(agentdeck.url_at(spans, 3, 0))
        self.assertIsNone(agentdeck.url_at(spans, 3, 9))

    def test_mouse_clicks_are_read(self):
        data = "\033[<0;18;2M\033[<0;18;2m\033[<64;5;5M"
        self.assertEqual(agentdeck.mouse_clicks(data), [(17, 1)])

    def test_board_shows_cached_status(self):
        agentdeck.save_pr_cache("acme", {"repo1/c1": {"branch": "feat/a", "pushed": False, "pr": None}})
        self.assertEqual(agentdeck.load_pr_cache("acme")["repo1/c1"]["branch"], "feat/a")


class ResumeTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def test_resumed_subagent_member_keeps_who_they_are(self):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent",
                  tool_input={"description": "d", "prompt": "subagent: delta / repo: api / change: refactor / task: update design"})
        self.hook(hook_event_name="SubagentStart", agent_id="a1")
        self.hook(hook_event_name="SubagentStop", agent_id="a1", last_assistant_message="RESULT: questions - 3 naming")
        self.assertEqual(agentdeck.waiting_items("acme")[0]["group"], "answer")
        # The head relays the answer with SendMessage: the same agent starts again, with no launch.
        self.hook(hook_event_name="SubagentStart", agent_id="a1")
        subagent = agentdeck.fold("acme")[0]
        self.assertEqual(len(subagent), 1)
        c = subagent[0]
        self.assertEqual((c["name"], c["repo"], c["task"], c["status"]), ("delta", "api", "update design", "running"))
        self.assertEqual(agentdeck.waiting_items("acme"), [])  # the answered question card is gone
        self.hook(hook_event_name="SubagentStop", agent_id="a1", last_assistant_message="RESULT: questions - 1 more")
        items = agentdeck.waiting_items("acme")
        self.assertEqual([(it["id"], it["group"]) for it in items], [("delta", "answer")])  # a new card shows


class NamePickTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def send(self, aid, header):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={"description": "d", "prompt": header})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)

    def test_the_heads_pick_wins_unless_that_name_is_out(self):
        self.send("a1", "subagent: alpha / repo: api / change: c / task 1: x")
        self.hook(hook_event_name="SubagentStop", agent_id="a1", last_assistant_message="RESULT: done - ok")
        self.send("a2", "subagent: alpha / repo: api / change: d / task 1: y")   # alpha has a card, but is not out
        self.send("a3", "subagent: alpha / repo: api / change: e / task 1: z")   # alpha is out now: pick another
        names = {c["id"]: c["name"] for c in agentdeck.fold("acme")[0]}
        self.assertEqual(names["a2"], "alpha")
        self.assertNotEqual(names["a3"], "alpha")


class SameChangeTest(Base):
    def hook(self, **kw):
        return run_hook(self.root, kw)

    def run_subagent(self, aid, name, task, result):
        self.hook(hook_event_name="PreToolUse", tool_name="Agent", tool_input={
            "description": "d", "prompt": "subagent: %s / repo: api / change: refactor / task %s" % (name, task)})
        self.hook(hook_event_name="SubagentStart", agent_id=aid)
        if result:
            self.hook(hook_event_name="SubagentStop", agent_id=aid, last_assistant_message=result)

    def test_next_subagent_in_a_change_does_not_sweep_away_a_question(self):
        self.run_subagent("a1", "mike", "3.2: x", "RESULT: done - ok")
        self.run_subagent("a2", "november", "3.3: y", "RESULT: questions - 1 about two scenarios")
        self.run_subagent("a3", "oscar", "3.2: fixup", None)   # started 13s later, same change
        groups = {(it["id"], it["group"]) for it in agentdeck.waiting_items("acme")}
        self.assertIn(("november", "answer"), groups)      # still waiting for the boss
        self.assertNotIn(("mike", "approve"), groups)   # a finished task is cleared as before

    def test_answered_subagent_member_shows_settled(self):
        self.run_subagent("a2", "november", "3.3: y", "RESULT: questions - 1 about two scenarios")
        self.assertIn("asks:", agentdeck.strip_ansi(agentdeck.render_subagent("acme", 80)))
        agentdeck.clear_items("acme", ["november"])
        text = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 80))
        self.assertNotIn("asks:", text)
        self.assertIn("answered:", text)


class ContinueTest(Base):
    def test_chat_folder_name_matches_claude_code(self):
        self.assertEqual(agentdeck.chat_dir_name("/Users/example/clients/acme"), "-Users-example-clients-acme")

    def test_has_chat(self):
        projects = self.root / "projects"
        os.environ["AGENTDECK_CLAUDE_PROJECTS"] = str(projects)
        try:
            self.assertFalse(agentdeck.has_chat("acme"))
            d = projects / agentdeck.chat_dir_name(agentdeck.workspace("acme"))
            d.mkdir(parents=True)
            (d / "x.jsonl").write_text("{}")
            self.assertTrue(agentdeck.has_chat("acme"))
        finally:
            del os.environ["AGENTDECK_CLAUDE_PROJECTS"]


class ScrollTest(unittest.TestCase):
    def test_fits_without_scrolling(self):
        lines = ["a", "b", "c"]
        self.assertEqual(agentdeck.scroll_view(lines, 0, 5), (lines, 0))

    def test_long_list_shows_a_window_and_says_there_is_more(self):
        lines = ["l%d" % i for i in range(30)]
        view, off = agentdeck.scroll_view(lines, 0, 10)
        self.assertEqual(len(view), 10)
        self.assertEqual(view[0], "l0")
        self.assertIn("21 more", agentdeck.strip_ansi(view[-1]))
        view, off = agentdeck.scroll_view(lines, 5, 10)
        self.assertIn("5 above", agentdeck.strip_ansi(view[0]))
        self.assertEqual(view[1], "l5")
        self.assertEqual(len(view), 10)
        view, off = agentdeck.scroll_view(lines, 99, 10)   # clamped to the end
        self.assertEqual(off, 21)
        self.assertEqual(view[-1], "l29")
        self.assertIn("top", agentdeck.strip_ansi(view[0]))  # says there is more above
        view, off = agentdeck.scroll_view(lines, -4, 10)
        self.assertEqual(off, 0)

    def test_wheel(self):
        data = "\033[<65;5;5M\033[<65;5;5M\033[<64;5;5M\033[<0;3;3M"
        self.assertEqual(agentdeck.mouse_wheel(data), 3)   # two down, one up, 3 lines a notch
        self.assertEqual(agentdeck.mouse_clicks(data), [(2, 2)])


class TeamsTest(Base):
    def test_every_cast_member_is_on_one_team(self):
        seen = [n for _, names, _ in agentdeck.TEAMS.values() for n in names]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertTrue(set(agentdeck.SUBAGENT_COLORS) <= set(seen))
        self.assertEqual(agentdeck.team_of("echo"), "review")
        self.assertEqual(agentdeck.team_of("delta II"), "build")
        self.assertIsNone(agentdeck.team_of("romeo"))

    def test_names_for_a_role_start_with_that_team_then_extras(self):
        names = agentdeck.free_names("acme", "review")
        self.assertEqual(names[:2], ["echo", "golf"])
        self.assertNotIn("delta", names)
        self.assertIn("romeo", names)

    def test_agents_json_has_all_groups(self):
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertIn("feedback acme", agents["build"]["prompt"])
        self.assertEqual(set(agents), {
            "design", "build", "review", "research", "qa", "security",
            "documentation", "release", "integrations", "triage",
        })
        for a in agents.values():
            self.assertTrue(a["description"])
            self.assertIn("RESULT:", a["prompt"])        # shared subagent rules are included
            self.assertIn("agentdeck.py%s feedback" % self.tail, a["prompt"])
        self.assertIn("Edit", agents["review"]["disallowedTools"])
        self.assertNotIn("disallowedTools", agents["build"])


class RoleRowTest(Base):
    def test_subagent_row_shows_the_role(self):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {
            "description": "d", "subagent_type": "review", "prompt": "subagent: echo / repo: api / change: c / task: review"}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "review"})
        self.assertIn("review - echo: review", agentdeck.strip_ansi(agentdeck.render_subagent("acme", 100)))


class SetupTest(Base):
    def test_setup_makes_the_worktree_and_is_safe_to_repeat(self):
        repo = self.repos / "api"
        repo.mkdir()
        g = lambda *a: subprocess.run(["git", "-C", str(repo)] + list(a), capture_output=True, text=True, check=True)
        g("init", "-q", "-b", "main")
        g("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init")
        out = agentdeck.setup_worktree("acme", "p1", "api", "feat/x-thing", "main")
        wt = self.root / "ws" / "projects" / "p1" / "worktrees" / "api" / "feat" / "x-thing"
        self.assertEqual(out, str(wt))
        self.assertTrue((wt / ".git").exists())
        self.assertIn("feat/x-thing", g("branch", "--list").stdout)
        self.assertEqual(agentdeck.setup_worktree("acme", "p1", "api", "feat/x-thing", "main"), str(wt))

    def test_every_group_runs_on_its_expected_model(self):
        expected = {"design": "opus", "review": "opus", "security": "opus",
                    "build": "sonnet", "qa": "sonnet", "integrations": "sonnet",
                    "triage": "haiku", "research": "sonnet",
                    "documentation": "sonnet", "release": "haiku"}
        self.assertEqual(set(expected), set(agentdeck.TEAMS))
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertEqual({role: agent.get("model") for role, agent in agents.items()}, expected)

    def test_spec_writes_a_brief(self):
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertIn("brief.md", agents["design"]["prompt"])
        self.assertIn("brief.md", agents["build"]["prompt"])
        self.assertIn("at most 3 helpers", agents["build"]["prompt"])


class LedgerTest(Base):
    def test_note_close_and_render(self):
        self.assertEqual(agentdeck.add_note("acme", "pause ai call assistants until the refactor lands"), "L1")
        agentdeck.add_note("acme", "Client alpha back Monday: rerun the 7.2 curl check")
        self.assertIn("L1", agentdeck.render_ledger("acme"))
        self.assertEqual(agentdeck.close_note("acme", "L1"), 1)
        text = agentdeck.render_ledger("acme")
        self.assertNotIn("pause ai call assistants", text)
        self.assertIn("rerun the 7.2 curl check", text)

    def test_board_shows_open_threads_with_boxes_and_recent_checks(self):
        agentdeck.add_note("acme", "pause ai call assistants")
        agentdeck.add_note("acme", "rerun the curl check Monday")
        agentdeck.close_note("acme", "L1")
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 100))
        self.assertIn("OPEN THREADS  1", text)
        self.assertIn("○ L2 · rerun the curl check Monday", text)
        self.assertIn("\u2713 L1 · pause ai call assistants", text)
        self.assertLess(text.index("OPEN THREADS"), text.index("ACTIVE CHANGES"))
        later = time.time() + 2 * 86400            # a day on, the closed one is gone
        self.assertNotIn("L1", agentdeck.strip_ansi("\n".join(agentdeck.ledger_lines("acme", 100, later))))

    def test_session_start_hands_the_ledger_to_the_head(self):
        agentdeck.add_note("acme", "pause ai call assistants")
        for source in ("startup", "resume", "compact"):
            out = json.loads(run_hook(self.root, {"hook_event_name": "SessionStart", "source": source}))
            ctx = out["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
            self.assertIn("pause ai call assistants", ctx)

    def test_malformed_ledger_lines_do_not_hide_open_threads(self):
        ledger = agentdeck.ledger_file("acme")
        ledger.write_text("not json\n{}\n" + json.dumps({"type": "note", "text": "keep this", "ts": time.time()}) + "\n")
        self.assertIn("keep this", agentdeck.render_ledger("acme"))

    def test_handoff_reminds_voice_and_fills_an_empty_ledger(self):
        ctx = agentdeck.ledger_context("acme")
        self.assertIn("clear, calm, concise, and professional", ctx)
        self.assertIn("thread acme save", ctx)
        self.assertIn("thread acme list", ctx)
        self.assertIn("thread acme close", ctx)
        self.assertIn("empty", ctx)
        agentdeck.add_note("acme", "x")
        self.assertNotIn("empty", agentdeck.ledger_context("acme"))

    def test_profile_registers_session_and_prompt_hooks(self):
        hooks = agentdeck.profile_hooks("acme")
        self.assertEqual(set(hooks), {"PreToolUse", "PostToolUse", "SubagentStart",
                                      "SubagentStop", "SessionStart", "UserPromptSubmit"})
        command = "python3 %s%s hook acme" % (Path(agentdeck.__file__).resolve(), self.tail)
        for event, groups in hooks.items():
            self.assertTrue(groups, event)
            for group in groups:
                self.assertNotIn("command", group)
                self.assertNotIn("timeoutSec", group)
                self.assertTrue(group["hooks"])
                for entry in group["hooks"]:
                    self.assertEqual(entry, {"type": "command", "command": command, "timeout": 10})

    def test_profile_hooks_keep_matchers_on_the_group(self):
        hooks = agentdeck.profile_hooks("acme")
        self.assertEqual([g["matcher"] for g in hooks["PreToolUse"]], [".*"])
        self.assertEqual([g["matcher"] for g in hooks["PostToolUse"]], ["Agent|Task"])
        for event in ("SubagentStart", "SubagentStop", "SessionStart", "UserPromptSubmit"):
            for group in hooks[event]:
                self.assertNotIn("matcher", group)


class RoleRequiredTest(Base):
    def test_head_must_name_a_role_for_subagent(self):
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {
            "description": "d", "prompt": "subagent: delta / repo: api / change: c / task 1: x"}}, as_sent=True)
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertIn("subagent_type", d["permissionDecisionReason"])
        self.assertEqual(agentdeck.read_events("acme"), [])        # nothing launched on the books
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {
            "description": "d", "subagent_type": "build", "prompt": "subagent: delta / repo: api / change: c / task 1: x"}})
        self.assertNotIn("deny", out)

    def test_helpers_and_non_subagent_agents_are_not_affected(self):
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent", "agent_id": "a1",
                                   "tool_input": {"description": "h", "prompt": "find the mock"}})
        self.assertNotIn("deny", out)
        out = run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": {
            "description": "docs", "subagent_type": "claude-code-guide", "prompt": "how do hooks work"}}, as_sent=True)
        self.assertNotIn("deny", out)

    def test_every_role_does_a_feedback_round(self):
        for a in json.loads(agentdeck.agents_json("acme")).values():
            self.assertIn("feedback round", a["prompt"])
            self.assertIn("fixing or reviewing another subagent member's work", a["prompt"])


class GhApiTest(unittest.TestCase):
    def check(self, cmd):
        return agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws")

    def test_reads_allowed(self):
        for c in ["gh api repos/a/b/pulls/1/comments --paginate --jq '.[]'", "gh api -X GET repos/a/b/issues",
                  "gh api --method=GET repos/a/b", "gh pr view 1 --comments", "gh pr checks 1",
                  "gh api repos/a/b/pulls/1/comments | jq .", "gh api repos/a/b -H 'Accept: x'"]:
            self.assertIsNone(self.check(c), c)

    def test_writes_blocked(self):
        for c in ["gh api repos/a/b/pulls/1/comments && gh pr merge 1", "gh api repos/a/b; gh pr comment 1 -b hi",
                  "gh api repos/a/b/issues -ftitle=x", "gh api repos/a/b/issues -Ftitle=x",
                  "gh api repos/a/b/issues -f title=x", "gh api repos/a/b/issues --field=title=x",
                  "gh api repos/a/b/issues --raw-field title=x", "gh api repos/a/b --input body.json",
                  "gh api -XPOST repos/a/b/issues", "gh api --method PATCH repos/a/b/pulls/1",
                  "gh api -X DELETE repos/a/b/x", "gh pr merge 1"]:
            self.assertEqual(self.check(c), "GitHub write", c)


class LearningTest(Base):
    def test_settling_records_what_it_taught(self):
        agentdeck.add_feedback("acme", "foxtrot", "muscle", "regex ends in $ not \\z. Bugbot read it, you didn't.")
        self.assertEqual(agentdeck.settle_feedback("acme", "1", "note", "fluentcloud-api regexes end in \\z"), 1)
        b = agentdeck.load_feedback_items("acme")[0]
        self.assertEqual((b["taught"], b["lesson"]), ("note", "fluentcloud-api regexes end in \\z"))
        text = agentdeck.strip_ansi(agentdeck.render_book("acme", 100))
        self.assertIn("taught note: fluentcloud-api regexes end in", text)

    def test_unknown_lesson_kind_refused(self):
        agentdeck.add_feedback("acme", "a", "b", "x")
        with self.assertRaises(SystemExit):
            agentdeck.settle_feedback("acme", "1", "vibes", "x")

    def test_prompt_lessons_are_settled_applicable_deduplicated_and_capped(self):
        for n in range(agentdeck.MAX_PROMPT_LESSONS + 2):
            agentdeck.add_feedback("acme", "echo", "build", "issue %d" % n)
            agentdeck.settle_feedback("acme", "all", "note", "same lesson" if n == 0 else "lesson %d" % n)
        agentdeck.add_feedback("acme", "echo", "review", "wrong role")
        agentdeck.settle_feedback("acme", "all", "note", "review-only")
        agentdeck.add_feedback("acme", "echo", "build", "brief")
        agentdeck.settle_feedback("acme", "all", "brief", "brief-only")
        lessons = agentdeck.settled_lessons("acme", ("build", "delta"))
        self.assertEqual(len(lessons), agentdeck.MAX_PROMPT_LESSONS)
        self.assertEqual(len({text.casefold() for _, text in lessons}), len(lessons))
        self.assertNotIn(("note", "review-only"), lessons)
        self.assertNotIn(("brief", "brief-only"), lessons)
        self.assertIn("reference only", agentdeck.lesson_context("acme", ("build",)))
        self.assertNotIn("review-only", agentdeck.lesson_context("acme", ("build",)))

    def test_head_and_worker_prompts_receive_only_their_lessons(self):
        agentdeck.init_client("acme")
        agentdeck.add_feedback("acme", "echo", "agentdeck", "head lesson")
        agentdeck.settle_feedback("acme", "all", "rule", "head lesson")
        agentdeck.add_feedback("acme", "echo", "build", "worker lesson")
        agentdeck.settle_feedback("acme", "all", "note", "worker lesson")
        agentdeck.add_feedback("acme", "echo", "review", "review lesson")
        agentdeck.settle_feedback("acme", "all", "note", "review lesson")
        self.assertIn("head lesson", agentdeck.role_prompt("acme"))
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertIn("worker lesson", agents["build"]["prompt"])
        self.assertNotIn("review lesson", agents["build"]["prompt"])

    def test_review_session_due_after_a_week_with_settled_feedback_items(self):
        for k in range(3):
            agentdeck.add_feedback("acme", "a", "b", "x%d" % k)
        agentdeck.settle_feedback("acme", "all")
        self.assertIn("review session", agentdeck.ledger_context("acme"))
        agentdeck.mark_review_session("acme")
        self.assertNotIn("review session is due", agentdeck.ledger_context("acme"))
        for k in range(3):
            agentdeck.add_feedback("acme", "a", "b", "y%d" % k)
        agentdeck.settle_feedback("acme", "all")
        self.assertNotIn("review session is due", agentdeck.ledger_context("acme"))          # not a week yet
        self.assertIn("review session is due", agentdeck.ledger_context("acme", now=time.time() + 8 * 86400))

    def test_head_editing_agentdeck_files_asks_the_boss(self):
        root = str(Path(agentdeck.__file__).resolve().parent)
        ask = lambda **kw: json.loads(run_hook(self.root, dict(hook_event_name="PreToolUse", **kw)) or "{}")
        d = ask(tool_name="Edit", tool_input={"file_path": root + "/sub_agents/design.md"})
        self.assertEqual(d["hookSpecificOutput"]["permissionDecision"], "ask")
        d = ask(tool_name="Bash", tool_input={"command": "cd %s && python3 - <<'EOF'\nopen('agentdeck.py','w')\nEOF" % root})
        self.assertEqual(d["hookSpecificOutput"]["permissionDecision"], "ask")
        for cmd in ["python3 %s/agentdeck.py note acme \"x\"" % root, "python3 %s/agentdeck.py board acme --once | head" % root]:
            self.assertEqual(ask(tool_name="Bash", tool_input={"command": cmd}), {}, cmd)

    def test_subagent_rules_require_specific_feedback(self):
        for a in json.loads(agentdeck.agents_json("acme")).values():
            self.assertIn("real issue first", a["prompt"])


class GitPushFormsTest(unittest.TestCase):
    def test_every_push_form_is_blocked_for_subagent(self):
        for c in ["git push", "git -C /r/api push origin x", "git -c user.name=x push", "git --no-pager push",
                  "cd /r && git push -u origin x", "git -C repo push --force-with-lease"]:
            self.assertEqual(agentdeck.guard("Bash", {"command": c}, True, [], "/ws"), "git push", c)
        for c in ["git -C repo log --grep push", "git log --oneline", "echo pushing"]:
            self.assertIsNone(agentdeck.guard("Bash", {"command": c}, True, [], "/ws"), c)


class GuardParseTest(Base):
    """guard-command-parsing: decide from the programs a command runs, not from its text."""

    def hook(self, cmd, agent="a1"):
        payload = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": cmd})
        if agent:
            payload["agent_id"] = agent
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def assert_allowed(self, cmd):
        d = self.hook(cmd)
        self.assertTrue(d is None or d["permissionDecision"] != "deny", (cmd, d))

    def assert_denied(self, cmd, why):
        d = self.hook(cmd)
        self.assertIsNotNone(d, cmd)
        self.assertEqual(d["permissionDecision"], "deny", cmd)
        self.assertIn("Blocked by agentdeck: %s." % why, d["permissionDecisionReason"], cmd)

    def check(self, cmd, parser=True):
        return agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", shell_parser=parser)

    # -- the parser itself

    def test_invocations_carry_argv_env_cwd_and_redirects(self):
        invs = agentdeck.parse_command("cd /a && FOO=1 git -C r push origin x > /tmp/o 2>&1")
        self.assertEqual([i["argv"] for i in invs], [["cd", "/a"], ["git", "-C", "r", "push", "origin", "x"]])
        self.assertEqual(invs[1]["env"], {"FOO": "1"})
        self.assertEqual(invs[1]["cwd"], "/a")
        self.assertEqual(invs[1]["redirects"], ["/tmp/o"])
        self.assertEqual(agentdeck.parse_command("ls", cwd="/w")[0]["cwd"], "/w")

    def test_heredoc_bodies_and_comments_are_dropped(self):
        invs = agentdeck.parse_command("cat > /tmp/n.md <<'EOF'\ngh pr merge 3\nEOF\necho hi # gh pr merge 4")
        self.assertEqual([i["argv"] for i in invs], [["cat"], ["echo", "hi"]])

    def test_substitutions_wrappers_and_nested_shells_are_parsed(self):
        def progs(cmd):
            return [i["argv"][0] for i in agentdeck.parse_command(cmd) if i["argv"]]
        self.assertIn("gh", progs('echo "`gh pr merge 3`"'))
        self.assertIn("gh", progs('x="$(gh pr merge 3)"'))
        self.assertIn("git", progs("timeout 5 nice -n 3 nohup git push"))
        self.assertIn("git", progs("eval 'git push'"))
        self.assertIn("git", progs("sh -lc 'cd x; git push'"))
        self.assertIn("gh", progs("echo 1 | xargs -n 1 gh pr merge"))

    def test_unbalanced_quotes_raise(self):
        with self.assertRaises(agentdeck.ShellParseError):
            agentdeck.parse_command('git push origin "x')

    def test_every_text_rule_has_a_parsed_rule(self):
        parsed = {why for _, why in agentdeck.BASH_RULES}
        self.assertLessEqual({why for _, why in agentdeck.BASH_BLOCKS} | {"GitHub write", "AWS change"}, parsed)

    # -- Guard matches executed invocations only

    def test_commit_message_mentioning_a_gh_write_is_allowed(self):
        self.assert_allowed("git commit -m \"$(cat <<'EOF'\nfix: x\nrun gh workflow run release.yml after merge\n"
                            "EOF\n)\"")

    def test_commit_message_mentioning_push_and_upgrade_is_allowed(self):
        self.assertIsNone(self.check("git commit -m \"$(cat <<'EOF'\nfix: don't git push yet\n"
                                     "then brew upgrade agentdeck\nEOF\n)\""))

    def test_ledger_note_mentioning_brew_upgrade_is_allowed(self):
        # Ledger writes are the head's (review fixes B2): the quoted text never reads as an install.
        cmd = 'python3 /opt/homebrew/opt/agentdeck/libexec/agentdeck.py thread agentdeck save ' \
              '"after merge: brew upgrade agentdeck"'
        self.assertIsNone(self.check(cmd))
        self.assertIsNone(self.hook(cmd, agent=None))

    def test_feedback_text_mentioning_git_push_is_allowed(self):
        self.assert_allowed('python3 agentdeck.py feedback agentdeck delta bravo "task 2 needs git push to a bare repo"')

    def test_heredoc_written_to_a_file_is_allowed(self):
        self.assert_allowed("cat > /tmp/notes.md <<EOF\ngh pr merge 3\nEOF")

    def test_echoed_command_text_is_allowed(self):
        self.assert_allowed('echo "git push origin main"')

    def test_head_is_not_asked_for_quoted_text(self):
        self.assertIsNone(self.hook('git commit -m "note: gh pr create later"', agent=None))
        self.assertFalse([e for e in agentdeck.read_events("acme") if e["type"] == "head_approval"])

    # -- Guard still catches real invocations in any position

    def test_push_behind_a_cd_chain_is_denied(self):
        self.assert_denied("cd /ws/projects/p/worktrees/r/b && git push origin feat/x", "git push")

    def test_push_with_git_global_options_is_denied(self):
        self.assert_denied("git -C repo -c user.name=x --no-pager push origin x", "git push")

    def test_gh_write_inside_a_command_substitution_is_denied(self):
        self.assert_denied("x=$(gh pr merge 3)", "GitHub write")

    def test_push_inside_bash_c_is_denied(self):
        self.assert_denied('bash -c "git push origin x"', "git push")

    def test_install_behind_sudo_and_env_is_denied(self):
        self.assert_denied("sudo env FOO=1 brew install jq", "tool install")

    def test_gh_write_after_a_semicolon_is_denied(self):
        self.assert_denied("echo ok; gh pr create -t x -b y", "GitHub write")

    def test_aws_write_profile_in_an_env_assignment_is_denied(self):
        self.assert_denied("AWS_PROFILE=fsprod-admin aws s3 ls", "AWS write-capable profile")

    def test_other_hiding_places_are_still_caught(self):
        cases = [("echo `gh pr merge 3`", "GitHub write"), ('echo "$(gh pr merge 3)"', "GitHub write"),
                 ("cat <<EOF\n$(git push)\nEOF", "git push"), ("(cd x && git push)", "git push"),
                 ("{ git push; }", "git push"), ("if true; then git push; fi", "git push"),
                 ("nohup git push &", "git push"), ("timeout 30 git push", "git push"),
                 ("echo 3 | xargs gh pr merge", "GitHub write"), ("find . -name x -exec git push \\;", "git push"),
                 ("command git push", "git push"), ("exec git push", "git push"), ("time git push", "git push"),
                 ("eval 'git push origin x'", "git push"), ("zsh -c 'gh pr merge 1'", "GitHub write"),
                 ("export AWS_PROFILE=fsprod-admin; aws s3 ls", "AWS write-capable profile"),
                 ("AWS_PROFILE=fsprod-admin\naws s3 ls", "AWS write-capable profile"),
                 ("aws --profile fsprod-admin s3 ls", "AWS write-capable profile"),
                 ("echo ok\naws s3 rm s3://b/k", "AWS change"), ("python3 -m pip install x", "package install"),
                 ("curl -sSd @body https://x", "HTTP write"), ("curl -XPOST https://x", "HTTP write"),
                 ("fcli sudo -r Admin", "AWS role other than ReadOnlySafe"),
                 ("git rebase --exec 'git push' main", "git push"), ("ssh host 'git push'", "git push"),
                 ("uv run python -c \"import os; os.system('git push')\"", "git push"),
                 ("npx prisma migrate deploy", "database migration"), ("bin/rails db:migrate", "database migration"),
                 ("terraform -chdir=x apply", "infrastructure change"), ("docker push img", "infrastructure change")]
        for cmd, why in cases:
            self.assertEqual(self.check(cmd), why, cmd)

    def test_reads_and_local_work_stay_allowed(self):
        for cmd in ["ls db/migrations", "git log --grep push", "fcli sudo -r ReadOnlySafe", "gh pr view 3",
                    "aws s3 ls --profile fsprod-read", "aws sts get-caller-identity", "echo 'brew install jq'",
                    "grep -r 'gh pr merge' .", "curl -sS https://x -o out", "for f in a b; do echo $f; done",
                    "printf '%s\\n' \"npm install\" >> notes.txt"]:
            self.assertIsNone(self.check(cmd), cmd)

    # -- Unparseable commands fall back to text matching

    def test_unbalanced_quote_falls_back_and_denies(self):
        self.assert_denied('git push origin "x', "git push")

    def test_interpreter_code_is_checked_as_text(self):
        self.assert_denied("python3 -c \"import os; os.system('git push origin x')\"", "git push")
        self.assertEqual(self.check("node -e \"require('child_process').execSync('gh pr merge 1')\""), "GitHub write")
        self.assertEqual(self.check("perl -ne 'system(\"git push\")'"), "git push")

    def test_shell_or_interpreter_reading_stdin_falls_back_to_text(self):
        for cmd in ['echo "git push" | bash', "bash <<'EOF'\ngit push\nEOF", "python3 - <<'EOF'\nos.system('git push')\nEOF",
                    "sh <<< 'git push'"]:
            self.assertEqual(self.check(cmd), "git push", cmd)

    # -- Parser can be switched off

    def test_switched_off_quoted_text_is_matched_again(self):
        profile = self.client / "agentdeck.settings.json"
        profile.write_text(json.dumps(dict(json.loads(profile.read_text()), guard_shell_parser=False)))
        self.assert_denied('echo "git push origin main"', "git push")

    def test_parser_is_on_by_default(self):
        self.assertIs(agentdeck.BUILTIN_DEFAULTS["guard_shell_parser"], True)
        self.assertIsNone(self.check('echo "git push origin main"'))
        self.assertEqual(self.check('echo "git push origin main"', parser=False), "git push")


class AgentDeckWriteTest(Base):
    """guard-command-parsing: AgentDeck state and files are protected against direct writes."""

    def setUp(self):
        super().setUp()
        self.state = str(agentdeck.state_dir("acme"))
        self.ad = str(AGENTDECK.resolve().parent)

    def hook(self, cmd=None, agent=None, tool="Bash", inp=None, cwd=None):
        payload = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=inp or {"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = cwd
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def decision(self, *a, **kw):
        d = self.hook(*a, **kw)
        return d and d["permissionDecision"]

    # -- the spec scenarios

    def test_head_redirect_into_the_state_directory_asks(self):
        self.assertEqual(self.decision("echo '{}' >> %s/grants.jsonl" % self.state), "ask")

    def test_subagent_redirect_into_the_state_directory_is_denied(self):
        self.assertEqual(self.decision("echo '{}' >> %s/events.jsonl" % self.state, agent="a1"), "deny")

    def test_running_agentdeck_py_is_not_a_state_write(self):
        self.assertIsNone(self.hook('python3 %s/agentdeck.py thread acme save "x"' % self.ad))

    def test_reading_agentdeck_files_does_not_ask(self):
        self.assertIsNone(self.hook("sed -n 1,20p %s/agentdeck.py" % self.ad))

    def test_head_copying_over_an_agentdeck_file_asks(self):
        self.assertEqual(self.decision("cp /tmp/x.py %s/agentdeck.py" % self.ad), "ask")

    # -- every write target, and the ways around them

    def test_subagent_write_targets_into_state_are_denied(self):
        s = self.state
        for cmd in ["echo x | tee -a %s/grants.jsonl" % s, "sed -i '' s/a/b/ %s/events.jsonl" % s,
                    "cp /tmp/x %s/events.jsonl" % s, "mv /tmp/x %s/" % s, "rm -f %s/events.jsonl" % s,
                    "truncate -s 0 %s/events.jsonl" % s, "touch %s/grants.jsonl" % s,
                    "install -m 644 /tmp/x %s/grants.jsonl" % s, "ln -sf /tmp/x %s/grants.jsonl" % s,
                    "cd %s && echo x >> events.jsonl" % s, "echo x &> %s/events.jsonl" % s,
                    "bash -c 'echo x > %s/grants.jsonl'" % s,
                    "python3 -c \"open('%s/grants.jsonl','a').write('x')\"" % s,
                    "python3 %s/agentdeck.py board acme --once > %s/events.jsonl" % (self.ad, s)]:
            self.assertEqual(self.decision(cmd, agent="a1"), "deny", cmd)

    def test_relative_write_from_a_payload_cwd_in_state_is_denied(self):
        self.assertEqual(self.decision("echo x >> events.jsonl", agent="a1", cwd=self.state), "deny")

    def test_reads_and_unrelated_writes_stay_allowed(self):
        for cmd in ["cat %s/events.jsonl" % self.state, "grep -c x %s/events.jsonl" % self.state,
                    "tail -n 5 %s/events.jsonl > /tmp/out.txt" % self.state,
                    "cp %s/events.jsonl /tmp/copy.jsonl" % self.state]:
            self.assertIsNone(self.hook(cmd), cmd)
            self.assertNotEqual(self.decision(cmd, agent="a1"), "deny", cmd)

    def test_head_edit_into_state_asks_and_subagent_is_denied(self):
        inp = {"file_path": self.state + "/grants.jsonl", "content": "{}"}
        self.assertEqual(self.decision(tool="Write", inp=inp), "ask")
        self.assertEqual(self.decision(tool="Write", inp=inp, agent="a1"), "deny")

    def test_unparseable_command_naming_state_falls_back_to_asking(self):
        cmd = "cd %s && python3 - <<'EOF'\nopen('grants.jsonl','a')\nEOF" % self.state
        self.assertEqual(self.decision(cmd), "ask")
        self.assertEqual(self.decision(cmd, agent="a1"), "deny")

    def test_parser_off_still_protects_state(self):
        cfg = json.loads((self.client / "agentdeck.settings.json").read_text())
        cfg["guard_shell_parser"] = False
        (self.client / "agentdeck.settings.json").write_text(json.dumps(cfg))
        self.assertEqual(self.decision("echo '{}' >> %s/grants.jsonl" % self.state), "ask")
        self.assertEqual(self.decision("echo '{}' >> %s/grants.jsonl" % self.state, agent="a1"), "deny")

    def test_edits_agentdeck_counts_only_writes(self):
        self.assertFalse(agentdeck.edits_agentdeck("Bash", {"command": "cat %s/AGENTDECK.md" % self.ad}))
        self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": "echo x >> %s/AGENTDECK.md" % self.ad}))
        self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": "rm %s/AGENTDECK.md" % self.ad}))


GITHUB_ORIGIN = "git@github.com:antch57/agentdeck.git"


class LocalPushTest(Base):
    """guard-command-parsing: Local pushes are not guarded. Real repos, nothing is pushed:
    the hook only decides, and in the guarded cases it denies first."""

    def git(self, *args, cwd=None):
        subprocess.run(["git"] + list(args), cwd=str(cwd or self.root), check=True, capture_output=True)

    def bare(self, name="remote.git", where=None):
        path = Path(where or self.root) / name
        self.git("init", "-q", "--bare", str(path))
        return path

    def repo(self, origin=None, name="r", where=None):
        path = Path(where or self.root) / name
        self.git("init", "-q", "-b", "main", str(path))
        if origin:
            self.git("remote", "add", "origin", str(origin), cwd=path)
        return path

    def hook(self, cmd, cwd=None, agent="a1"):
        payload = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def assert_allowed(self, cmd, cwd=None, agent="a1"):
        d = self.hook(cmd, cwd, agent)
        self.assertTrue(d is None or d["permissionDecision"] != "deny", (cmd, d))

    def assert_denied(self, cmd, cwd=None):
        d = self.hook(cmd, cwd)
        self.assertIsNotNone(d, cmd)
        self.assertEqual(d["permissionDecision"], "deny", (cmd, d))
        self.assertIn("Blocked by agentdeck: git push.", d["permissionDecisionReason"], cmd)

    def check(self, cmd, cwd):
        return agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", cwd=str(cwd) if cwd else None)

    # -- the spec scenarios

    def test_push_to_a_local_bare_repo_path_is_allowed(self):
        x = self.root / "x"
        x.mkdir()
        self.assert_allowed("cd %s && git init --bare remote.git && git push ./remote.git HEAD:main" % x, cwd=self.root)

    def test_push_to_a_file_url_is_allowed(self):
        self.assert_allowed("git push file:///tmp/r.git main", cwd=self.root)

    def test_named_remote_with_a_local_url_is_allowed(self):
        r = self.repo(origin=self.bare())
        self.assert_allowed("git push origin main", cwd=r)
        self.assert_allowed("git push", cwd=r)  # no remote argument: origin
        self.assert_allowed("git -C %s push origin main" % r, cwd=self.root)
        self.assert_allowed("cd %s && git push origin main" % r, cwd=self.root)

    def test_named_remote_with_a_file_url_is_allowed(self):
        r = self.repo(origin="file://%s" % self.bare())
        self.assert_allowed("git push origin main", cwd=r)

    def test_push_to_a_github_remote_stays_guarded(self):
        r = self.repo(origin=GITHUB_ORIGIN)
        self.assert_denied("git push origin feat/x", cwd=r)
        self.assert_denied("git push", cwd=r)

    def test_temp_working_directory_alone_does_not_exempt_a_push(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            r = self.repo(origin=GITHUB_ORIGIN, where=tmp)
            self.assert_denied("git -C %s push origin main" % r, cwd=tmp)
            self.assert_denied("git push origin main", cwd=r)

    def test_head_local_push_is_not_asked(self):
        self.assertIsNone(self.hook("git push file:///tmp/r.git main", cwd=self.root, agent=None))
        r = self.repo(origin=self.bare())
        self.assertIsNone(self.hook("git push origin main", cwd=r, agent=None))

    def test_head_github_push_still_asks(self):
        r = self.repo(origin=GITHUB_ORIGIN)
        d = self.hook("git push origin main", cwd=r, agent=None)
        self.assertEqual(d["permissionDecision"], "ask")

    # -- failing closed

    def test_remote_urls_with_a_host_stay_guarded(self):
        for url in (GITHUB_ORIGIN, "ssh://git@github.com/a/b.git", "https://github.com/a/b.git",
                    "http://example.com/r.git", "file://github.com/tmp/r.git", "host:/tmp/r.git", "git://h/r"):
            self.assert_denied("git push %s main" % url, cwd=self.root)
            r = self.repo(origin=url, name="r-%d" % abs(hash(url)))
            self.assertEqual(self.check("git push origin main", r), "git push", url)

    def test_unknown_or_unreadable_remotes_stay_guarded(self):
        r = self.repo(origin=self.bare())
        self.assert_denied("git push nosuch main", cwd=r)
        self.assertEqual(self.check("git push origin main", self.root / "missing"), "git push")
        self.assertEqual(self.check("git push origin main", self.root), "git push")  # not a repo
        self.assertEqual(self.check("cd $HOME/r && git push origin main", r), "git push")
        self.assertEqual(self.check("git push $(echo origin) main", r), "git push")
        self.assertEqual(self.check("git push ./$X main", r), "git push")

    def test_without_a_cwd_nothing_is_local(self):
        self.assertEqual(self.check("git push file:///tmp/r.git main", None), "git push")
        self.assertEqual(self.check("git push origin main", None), "git push")
        self.assert_denied("git push file:///tmp/r.git main")  # payload without cwd

    def test_lookup_timeout_or_error_stays_guarded(self):
        r = self.repo(origin=self.bare())
        with patch.object(agentdeck, "git_exec", side_effect=subprocess.TimeoutExpired("git", 2)):
            self.assertEqual(self.check("git push origin main", r), "git push")
        with patch.object(agentdeck, "git_exec", side_effect=OSError("no git")):
            self.assertEqual(self.check("git push origin main", r), "git push")

    def test_lookup_uses_a_two_second_timeout_and_no_push_flag_first(self):
        r = self.repo(origin=self.bare())
        calls = []
        real = agentdeck.git_exec

        def spy(args, **kw):
            calls.append((list(args), kw.get("timeout")))
            return real(args, **kw)
        with patch.object(agentdeck, "git_exec", side_effect=spy):
            self.assertIsNone(self.check("git push origin main", r))
        self.assertTrue(calls)
        self.assertTrue(all(t == 2 for _, t in calls), calls)
        self.assertIn(["git", "-C", str(r), "remote", "get-url", "origin"], [c for c, _ in calls])

    def test_push_url_to_github_stays_guarded(self):
        r = self.repo(origin=self.bare())
        self.git("config", "remote.origin.pushurl", GITHUB_ORIGIN, cwd=r)
        self.assert_denied("git push origin main", cwd=r)

    def test_push_instead_of_rewrite_to_github_stays_guarded(self):
        b = self.bare()
        r = self.repo(origin=b)
        self.git("config", "url.%s.pushInsteadOf" % GITHUB_ORIGIN, str(b), cwd=r)
        self.assert_denied("git push origin main", cwd=r)
        self.assert_denied("git push %s main" % b, cwd=r)  # rewrites apply to path arguments too

    def test_push_instead_of_rewrite_to_a_local_path_stays_guarded(self):
        # Design D2: the lookup has no --push, so the hook sees GitHub (task 5.3 relies on it).
        b = self.bare()
        r = self.repo(origin=GITHUB_ORIGIN)
        self.git("config", "url.%s.pushInsteadOf" % b, GITHUB_ORIGIN, cwd=r)
        self.assert_denied("git push origin main", cwd=r)

    def test_insteadof_rewrite_of_a_path_argument_stays_guarded(self):
        b = self.bare()
        r = self.repo()
        self.git("config", "url.%s.insteadOf" % GITHUB_ORIGIN, str(b), cwd=r)
        self.assert_denied("git push %s main" % b, cwd=r)

    def test_default_push_remote_follows_push_remote_settings(self):
        r = self.repo(origin=self.bare())
        self.git("remote", "add", "gh", GITHUB_ORIGIN, cwd=r)
        self.git("config", "remote.pushDefault", "gh", cwd=r)
        self.assert_denied("git push", cwd=r)
        self.git("config", "--unset", "remote.pushDefault", cwd=r)
        self.git("config", "branch.main.remote", "gh", cwd=r)
        self.assert_denied("git push", cwd=r)
        self.git("config", "branch.main.pushRemote", "origin", cwd=r)
        self.assert_allowed("git push", cwd=r)

    def test_options_that_change_where_or_what_is_pushed_stay_guarded(self):
        r = self.repo(origin=self.bare())
        for cmd in ("git push --repo=%s" % GITHUB_ORIGIN, "git push --repo %s origin" % GITHUB_ORIGIN,
                    "git push --receive-pack='ssh github.com git-receive-pack x' origin main",
                    "git push --exec=x origin main", "git push --recurse-submodules=on-demand origin main",
                    "git push -uo ./x %s" % GITHUB_ORIGIN, "git -c remote.origin.pushurl=%s push origin" % GITHUB_ORIGIN,
                    "git --git-dir=/elsewhere/.git push origin", "git --config-env=a.b=C push origin",
                    "GIT_DIR=/elsewhere/.git git push origin", "env HOME=/x git push origin",
                    "git remote set-url origin %s && git push origin" % GITHUB_ORIGIN,
                    "git config remote.origin.pushurl %s; git push origin" % GITHUB_ORIGIN,
                    "export GIT_DIR=/elsewhere/.git; git push origin",
                    "echo x >> .git/config && git push origin"):
            self.assertEqual(self.check(cmd, r), "git push", cmd)
        for cmd in ("git push -u origin main", "git push -o ci.skip origin main", "git push --force origin main",
                    "git --no-pager push origin main", "git push --recurse-submodules=check origin main",
                    "git push -- origin main"):
            self.assertIsNone(self.check(cmd, r), cmd)

    def test_submodule_recursion_config_stays_guarded(self):
        r = self.repo(origin=self.bare())
        self.git("config", "push.recurseSubmodules", "on-demand", cwd=r)
        self.assertEqual(self.check("git push origin main", r), "git push")
        self.git("config", "--unset", "push.recurseSubmodules", cwd=r)
        self.git("config", "submodule.recurse", "true", cwd=r)
        self.assertEqual(self.check("git push ./x main", r), "git push")

    def test_every_push_in_a_command_must_be_local(self):
        r = self.repo(origin=self.bare())
        self.assertEqual(self.check("git push ./x main && git push %s main" % GITHUB_ORIGIN, r), "git push")
        self.assertIsNone(self.check("git push ./x main && git push origin main", r))


class BlockedOwnerTest(Base):
    """guard-command-parsing: Blocked owners are denied outright. Real repos, nothing leaves
    the machine: the hook denies before anything runs."""

    def setUp(self):
        super().setUp()
        self.block(["fluentstream", "fluentstream-sandbox"])

    def block(self, owners):
        f = self.client / "agentdeck.settings.json"
        cfg = json.loads(f.read_text())
        if owners is None:
            cfg.pop("blocked_owners", None)
        else:
            cfg["blocked_owners"] = owners
        f.write_text(json.dumps(cfg))

    def repo(self, origin, name="r"):
        path = self.root / name
        subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", origin], check=True, capture_output=True)
        return path

    def hook(self, cmd, cwd=None, agent=None):
        payload = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def types(self):
        return [e["type"] for e in agentdeck.read_events("acme")]

    def assert_blocked(self, cmd, owner, cwd=None, agent=None):
        d = self.hook(cmd, cwd, agent)
        self.assertIsNotNone(d, cmd)
        self.assertEqual(d["permissionDecision"], "deny", (cmd, d))
        self.assertIn("%s is a blocked owner" % owner, d["permissionDecisionReason"], cmd)
        self.assertIn("Do not retry", d["permissionDecisionReason"])
        for t in ("blocked", "head_approval", "consume_authorization"):
            self.assertNotIn(t, self.types(), cmd)

    def owner(self, cmd, cwd=None):
        return agentdeck.blocked_owner("acme", "Bash", {"command": cmd}, str(cwd) if cwd else None)

    # -- the spec scenarios

    def test_subagent_push_to_a_blocked_owner_is_denied_without_a_card(self):
        r = self.repo("git@github.com:fluentstream/api.git")
        self.assert_blocked("git push origin feat/x", "fluentstream", cwd=r, agent="a1")
        _, items = agentdeck.fold("acme")
        self.assertFalse([it for it in items if it.get("kind") == "blocked"])

    def test_head_push_to_a_blocked_owner_is_denied_without_asking(self):
        self.block(["fluentstream"])
        r = self.repo("https://github.com/FluentStream/api.git")
        self.assert_blocked("git push origin feat/x", "fluentstream", cwd=r)

    def test_head_pr_on_a_blocked_owner_is_denied(self):
        self.block(["fluentstream"])
        self.assert_blocked("gh pr create -R fluentstream/api --base main -t t -b b", "fluentstream")

    def test_gh_api_write_on_a_blocked_owner_is_denied(self):
        self.block(["fluentstream-sandbox"])
        self.assert_blocked("gh api repos/fluentstream-sandbox/x/issues -f title=t", "fluentstream-sandbox")

    def test_read_naming_a_blocked_owner_is_denied(self):
        self.block(["fluentstream"])
        self.assert_blocked("gh pr list -R fluentstream/api", "fluentstream")

    def test_owner_search_for_a_blocked_owner_is_denied(self):
        self.block(["fluentstream"])
        self.assert_blocked("gh search repos --owner fluentstream agent", "fluentstream", agent="a1")

    def test_a_yes_cannot_override_a_blocked_owner(self):
        self.block(["fluentstream"])
        inp = {"command": "gh pr merge 3 -R fluentstream/api"}
        key = agentdeck.request_head_approval("acme", "Bash", inp, "GitHub write")
        agentdeck.append("acme", {"type": "authorize", "approval_key": "head:" + key, "action_key": key})
        d = self.hook(inp["command"])
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertNotIn("consume_authorization", self.types())
        _, authorized = agentdeck.pending_head_approvals("acme")
        self.assertIn(key, authorized)

    def test_owner_on_no_list_keeps_the_per_action_prompt(self):
        self.block(["fluentstream"])
        d = self.hook("gh pr create -R someone-else/tool --base main -t t -b b")
        self.assertEqual(d["permissionDecision"], "ask")

    def test_empty_blocklist_changes_nothing(self):
        self.block(None)
        self.assertEqual(agentdeck.BUILTIN_DEFAULTS["blocked_owners"], [])
        self.assertIsNone(self.hook("gh pr list -R fluentstream/api"))

    # -- owner sources and forms

    def test_owner_names_compare_case_insensitively(self):
        r = self.repo("git@github.com:FluentStream/api.git")
        self.assertEqual(self.owner("git push origin main", r), "fluentstream")
        self.block(["FLUENTSTREAM"])
        self.assertEqual(self.owner("gh pr list -R fluentstream/api"), "FLUENTSTREAM")

    def test_remote_url_forms(self):
        for url in ("git@github.com:fluentstream/api.git", "git@github.com:fluentstream/api",
                    "https://github.com/fluentstream/api.git", "https://github.com/fluentstream/api",
                    "ssh://git@github.com/fluentstream/api.git", "ssh://git@github.com:22/fluentstream/api.git",
                    "https://user@github.com/fluentstream/api", "git://github.com/fluentstream/api.git"):
            self.assertEqual(self.owner("git push %s main" % url, self.root), "fluentstream", url)
            r = self.repo(url, name="r-%d" % abs(hash(url)))
            self.assertEqual(self.owner("git push origin main", r), "fluentstream", url)

    def test_git_fetch_pull_clone_and_bare_push(self):
        r = self.repo("git@github.com:fluentstream/api.git")
        for cmd in ("git push", "git fetch", "git pull", "git fetch origin", "git pull --rebase origin main",
                    "git push -u origin HEAD", "git fetch --all"):
            self.assertEqual(self.owner(cmd, r), "fluentstream", cmd)
        self.assertEqual(self.owner("git clone https://github.com/fluentstream-sandbox/x.git /tmp/x"),
                         "fluentstream-sandbox")
        self.assertEqual(self.owner("git clone --depth 1 git@github.com:fluentstream/api.git"), "fluentstream")

    def test_cd_chains_git_c_wrappers_and_substitutions(self):
        r = self.repo("git@github.com:fluentstream/api.git")
        for cmd in ("cd %s && git push origin main" % r, "git -C %s push origin main" % r,
                    "env FOO=1 git -C %s push" % r, "sudo -u me git -C %s fetch" % r,
                    "echo $(git -C %s push origin main)" % r, "bash -c 'cd %s && git push'" % r,
                    "true; git -C %s push origin main" % r):
            self.assertEqual(self.owner(cmd, self.root), "fluentstream", cmd)

    def test_bare_gh_uses_the_folders_remote(self):
        r = self.repo("git@github.com:fluentstream/api.git")
        self.assert_blocked("gh pr create --base main -t t -b b", "fluentstream", cwd=r)
        self.assertEqual(self.owner("cd %s && gh issue list" % r, self.root), "fluentstream")
        self.assertEqual(self.owner("gh api repos/{owner}/{repo}/pulls", r), "fluentstream")
        # Commands that do not act on the folder's repo are not tied to it.
        self.assertIsNone(self.owner("gh auth status", r))
        self.assertIsNone(self.owner("gh search repos agent", r))

    def test_gh_explicit_repo_wins_over_the_folder(self):
        r = self.repo("git@github.com:fluentstream/api.git")
        self.assertIsNone(self.owner("gh pr list -R antch57/agentdeck", r))
        self.assertIsNone(self.owner("gh pr list --repo=antch57/agentdeck", r))

    def test_gh_owner_sources(self):
        for cmd in ("gh pr view https://github.com/fluentstream/api/pull/3",
                    "gh repo view fluentstream/api", "gh repo clone fluentstream/api",
                    "gh repo list fluentstream", "gh repo list --owner=fluentstream",
                    "gh api /orgs/fluentstream/repos", "gh api users/fluentstream",
                    "gh api https://api.github.com/repos/fluentstream/api/pulls",
                    "gh search code --repo fluentstream/api foo", "gh search issues org:fluentstream bug",
                    "gh pr list --repo github.com/fluentstream/api", "GH_REPO=fluentstream/api gh pr list",
                    "gh pr list -Rfluentstream/api"):
            self.assertEqual(self.owner(cmd, self.root), "fluentstream", cmd)

    def test_no_owner_falls_through_to_the_normal_rules(self):
        self.assertIsNone(self.owner("git push origin main", None))  # no cwd: no remote lookup
        self.assertIsNone(self.owner("git push origin main", self.root))  # not a repo
        self.assertIsNone(self.owner("gh pr list", self.root))
        self.assertIsNone(self.owner("echo fluentstream/api"))
        # Task 1.7 (C2): an expansion in the remote position is doubt, and a named owner is
        # matched anywhere in the command, data included.
        self.assertEqual(self.owner("git push $REMOTE main", self.root), agentdeck.OWNER_UNRESOLVED)
        self.assertEqual(self.owner("echo github.com/fluentstream/api"), "fluentstream")
        self.assertEqual(self.owner("git commit -m 'see github.com/fluentstream/api'"), "fluentstream")
        r = self.repo("git@github.com:antch57/agentdeck.git")
        d = self.hook("git push origin main", cwd=r, agent="a1")
        self.assertIn("Blocked by agentdeck: git push.", d["permissionDecisionReason"])
        self.assertIn("blocked", self.types())  # the normal ALLOW card path

    def test_blocked_owner_runs_before_the_state_protection(self):
        state = self.client / "state"
        self.assert_blocked("gh pr list -R fluentstream/api > %s/x.txt" % state, "fluentstream")

    def test_needs_you_is_false_for_a_blocked_owner(self):
        self.assertFalse(agentdeck.needs_you("Bash", agentdeck.BLOCKED_OWNER_REASON % "fluentstream"))
        self.assertTrue(agentdeck.needs_you("Bash", "git push"))


class GuardFidelityTest(Base):
    """guard-command-parsing review fixes A: anything the parser cannot model falls back to
    the text rules (never to allow). Nothing here runs a command: the guard only parses."""

    def check(self, cmd, cwd=None):
        return agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", cwd=cwd)

    def raises(self, cmd):
        with self.assertRaises(agentdeck.ShellParseError, msg=cmd):
            agentdeck.parse_command(cmd, "/G")

    def progs(self, cmd):
        return [i["argv"][0] for i in agentdeck.parse_command(cmd, "/G") if i["argv"]]

    def git(self, *args):
        subprocess.run(["git"] + list(args), check=True, capture_output=True)

    def repo(self, origin, name):
        path = self.root / name
        self.git("init", "-q", "-b", "main", str(path))
        self.git("-C", str(path), "remote", "add", "origin", str(origin))
        return path

    def block(self, owners):
        f = self.client / "agentdeck.settings.json"
        f.write_text(json.dumps(dict(json.loads(f.read_text()), blocked_owners=owners)))

    def owner(self, cmd, cwd):
        return agentdeck.blocked_owner("acme", "Bash", {"command": cmd}, str(cwd))

    # -- A1: unmodelled program words, wrappers and expansions

    def test_unmodelled_program_words_raise(self):
        for cmd in ['c="foo bar"; $c', 'c="foo bar"; eval "$c"', 'c="foo bar"; bash -c "$c"',
                    "$(echo foo) bar", "`echo foo` bar", "/usr/bin/fo? bar", "/usr/bin/f[o]o bar",
                    "fo* bar", "=foo bar", "${CMD} bar", '"$SHELL" -c "foo bar"', "sudo $X foo"]:
            self.raises(cmd)

    def test_unmodelled_program_words_get_the_text_rules(self):
        for cmd in ['c="git push origin main"; $c', 'c="git push origin main"; eval "$c"',
                    'c="git push origin main"; bash -c "$c"', "=git push origin main"]:
            self.assertEqual(self.check(cmd), agentdeck.text_reason(cmd), cmd)
        self.assertEqual(self.check('c="git push origin main"; $c'), "git push")
        self.assertEqual(self.check("=git push origin main"), "git push")
        # Task 1.7 (C1): the text rules can't see these, and the word may be git: denied.
        for cmd in ["$(echo git) push origin main", "/usr/bin/gi? push origin main"]:
            self.assertEqual(self.check(cmd), agentdeck.UNRESOLVED_PROGRAM, cmd)

    def test_test_brackets_are_still_programs(self):
        self.assertEqual(self.progs("[ -f x ] && foo"), ["[", "foo"])
        self.assertEqual(self.progs("[[ -n x ]] && foo"), ["[[", "foo"])

    def test_wrapper_options_the_parser_does_not_know_raise(self):
        for cmd in ["sudo -iu root foo bar", "timeout --frobnicate 5 foo", "nice -10 foo", "env -iv foo",
                    "ionice -p 12 foo", "taskset -p 1 foo", "xcrun --find foo"]:
            self.raises(cmd)
        self.assertEqual(self.check("sudo -iu root git push origin main"), "git push")

    def test_known_wrapper_options_still_unwrap(self):
        for cmd in ["timeout --preserve-status 5 foo", "time -p foo", "xargs -0 foo", "xargs -i foo {}",
                    "xargs --replace=X foo X", "xargs -n1 foo", "stdbuf -oL foo", "sudo -E -u me foo",
                    "env -i A=1 foo", "nice -n 5 foo", "command -p foo", "sudo -s foo"]:
            self.assertEqual(self.progs(cmd)[-1:], ["foo"], cmd)

    def test_new_wrappers_pass_through(self):
        for cmd in ["noglob foo x", "nocorrect foo x", "builtin foo x", "xcrun foo x", "xcrun --sdk macosx foo x",
                    "sandbox-exec -n no-network foo x", "sandbox-exec -f p.sb foo x", "setsid -w foo x",
                    "ionice -c 3 foo x", "chrt -b 0 foo x", "taskset -c 0 foo x", "taskset 0x1 foo x"]:
            self.assertEqual(self.progs(cmd), ["foo"], cmd)
        for cmd in ["noglob git push origin main", "xcrun git push origin main", "setsid git push",
                    "chrt -f 10 git push", "sandbox-exec -p '(version 1)' git push"]:
            self.assertEqual(self.check(cmd), "git push", cmd)
        self.assertEqual(agentdeck.parse_command("builtin cd /L && foo", "/G")[-1]["cwd"], "/L")

    def test_expansion_bodies_that_could_run_code_raise(self):
        for cmd in ["echo ${x:-$(foo bar)}", 'echo "${x:-$(foo bar)}"', "echo ${x:-`foo bar`}",
                    "echo ${x:=y}", "echo ${x:+y}", "echo ${x:-'}'}", "echo $(( $(foo bar) + 1 ))",
                    "echo $(( `foo` ))"]:
            self.raises(cmd)
        self.assertEqual(self.check("echo ${x:-$(git push origin main)}"), "git push")
        for cmd in ["echo ${HOME}", "echo ${#x}", "echo ${x//a/b}", "echo $((1 + 2))"]:
            self.assertEqual(self.progs(cmd), ["echo"], cmd)

    def test_blocked_owner_still_sees_through_unmodelled_words(self):
        self.block(["fluentstream"])
        r = self.repo("git@github.com:fluentstream/api.git", "fs")
        self.assertEqual(self.owner("c=x; $c; git -C %s fetch origin" % r, self.root), "fluentstream")
        self.assertEqual(self.owner("xcrun git -C %s fetch origin" % r, self.root), "fluentstream")
        url = "git@github.com:fluentstream/api.git"
        for cmd in ["echo ${x:-$(git fetch %s)}", "echo $(( $(git fetch %s >/dev/null; echo 0) ))",
                    "=git fetch %s", "echo \"${x:-`git fetch %s`}\""]:
            self.assertEqual(self.owner(cmd % url, self.root), "fluentstream", cmd)

    # -- A2: scripts and embedded code get the text rules over the whole command

    def test_shell_and_source_script_operands_get_the_text_rules(self):
        for cmd in ["bash <(echo git push origin main)", "source <(echo git push origin main)",
                    ". <(echo git push origin main)", "bash -x /dev/stdin <<< 'git push origin main'",
                    "sh /dev/stdin <<< 'git push origin main'"]:
            self.assertEqual(self.check(cmd), "git push", cmd)
        self.assertIsNone(self.check("bash scripts/test.sh"))
        self.assertIsNone(self.check("source .venv/bin/activate"))
        self.assertEqual(self.check("alias p='git push origin main'\np"), "git push")
        self.assertIsNone(self.check("alias"))

    def test_code_runners_get_the_text_rules(self):
        for cmd, why in [("awk 'BEGIN{system(\"git push origin main\")}'", "git push"),
                         ("gawk 'BEGIN{system(\"gh pr merge 1\")}'", "GitHub write"),
                         ("vim -c ':!git push origin main'", "git push"), ("nvim -c ':!git push'", "git push"),
                         ("ex -c '!git push'", "git push"), ("at now <<< 'git push origin main'", "git push"),
                         ("batch <<EOF\ngit push origin main\nEOF", "git push"),
                         ("deno eval 'Deno.run({cmd:[\"gh\",\"pr\",\"merge\",\"1\"]}); gh pr merge 1'", "GitHub write"),
                         ("bun -e 'Bun.spawn(\"git push\")'", "git push"),
                         ("php -r 'system(\"git push origin main\");'", "git push"),
                         ("lua -e 'os.execute(\"git push\")'", "git push"),
                         ("echo 'system(\"git push\")' | php", "git push")]:
            self.assertEqual(self.check(cmd), why, cmd)
        for cmd in ["awk '{print $1}' f.txt", "git log | awk '{print}'", "vim -c ':wq' notes.txt"]:
            self.assertIsNone(self.check(cmd), cmd)

    def test_git_commands_that_run_shell_code_get_the_text_rules(self):
        for cmd, why in [("git submodule foreach 'git push origin main'", "git push"),
                         ("git submodule foreach git push origin main", "git push"),
                         ("git filter-branch --tree-filter 'gh pr merge 1'", "GitHub write"),
                         ("git -c core.sshCommand='gh pr merge 1' fetch", "GitHub write"),
                         ("git -c core.sshcommand='git push' fetch", "git push")]:
            self.assertEqual(self.check(cmd), why, cmd)
        self.assertIsNone(self.check("git submodule update --init"))
        self.assertIsNone(self.check("git -c user.name=x commit -m 'msg'"))

    # -- A3: cwd only carries along an unconditional && chain

    def test_cd_carries_only_along_an_and_chain(self):
        def foo_cwd(cmd):
            return [i["cwd"] for i in agentdeck.parse_command(cmd, "/G") if i["argv"][:1] == ["foo"]][-1]
        for cmd in ["false && cd /L; foo", "cd /L | cat; foo", "cd /L & foo", "if false; then cd /L; fi; foo",
                    "pushd /L; popd; foo", "cd /A && cd /L && cd - && foo", "cd /L; foo", "cd /L || exit; foo",
                    "while x; do cd /L; done; foo", "cd /L && foo2; foo", "pushd /L && popd && foo",
                    "cat | cd /L && foo"]:
            self.assertIsNone(foo_cwd(cmd), cmd)
        self.assertEqual(foo_cwd("cd /L && foo"), "/L")
        self.assertEqual(foo_cwd("false && cd /L && foo"), "/L")
        self.assertEqual(foo_cwd("cd /A && cd b && foo"), "/A/b")
        self.assertEqual(foo_cwd("(cd /L); foo"), "/G")
        self.assertEqual(foo_cwd("foo"), "/G")

    def test_uncertain_cwd_keeps_every_candidate(self):
        inv = agentdeck.parse_command("false && cd /L; foo", "/G")[-1]
        self.assertEqual(set(inv["cwds"]), {"/G", "/L"})
        inv = agentdeck.parse_command("cd /A && cd /L && cd - && foo", "/G")[-1]
        self.assertLessEqual({"/G", "/A", "/L"}, set(inv["cwds"]))
        self.assertEqual(agentdeck.parse_command("cd /L && foo", "/G")[-1]["cwds"], ["/L"])

    def test_conditional_cd_to_a_local_repo_does_not_exempt_a_github_push(self):
        bare = self.root / "local.git"
        self.git("init", "-q", "--bare", str(bare))
        loc = self.repo(bare, "loc")
        gh = self.repo("git@github.com:antch57/agentdeck.git", "gh")
        self.assertIsNone(self.check("cd %s && git push origin main" % loc, str(gh)))
        for cmd in ["false && cd %s; git push origin main", "cd %s | cat; git push origin main",
                    "cd %s & git push origin main", "if false; then cd %s; fi; git push origin main",
                    "pushd %s; popd; git push origin main"]:
            self.assertEqual(self.check(cmd % loc, str(gh)), "git push", cmd)

    def test_owner_checks_use_every_candidate_cwd(self):
        self.block(["fluentstream"])
        fs = self.repo("git@github.com:fluentstream/api.git", "fs")
        an = self.repo("git@github.com:antch57/agentdeck.git", "an")
        self.assertEqual(self.owner("false && cd %s; git fetch origin" % an, fs), "fluentstream")
        self.assertEqual(self.owner("cd %s; git fetch origin" % fs, an), "fluentstream")
        self.assertEqual(self.owner("cd %s | true; gh pr view 1" % an, fs), "fluentstream")
        self.assertEqual(self.owner("pushd %s; pushd %s; popd; git fetch origin" % (fs, an), an), "fluentstream")

    # -- A4: minors

    def test_deep_nesting_raises_a_parse_error(self):
        self.raises("(" * 600 + "true" + ")" * 600)
        self.raises("echo " + "$(" * 300 + "x" + ")" * 300)
        self.assertEqual(self.check("git push; " + "(" * 600 + "true" + ")" * 600), "git push")

    def test_ansi_c_quotes_are_decoded_or_raise(self):
        self.assertEqual(agentdeck.parse_command("$'\\x67it' push origin main")[0]["argv"][0], "git")
        self.assertEqual(self.check("$'\\x67it' push origin main"), "git push")
        self.assertEqual(self.check("$'\\147it' push origin main"), "git push")
        self.assertEqual(agentdeck.parse_command("echo $'a\\tb\\n'")[0]["argv"], ["echo", "a\tb\n"])
        self.assertEqual(agentdeck.parse_command("echo $'foo'")[0]["argv"], ["echo", "foo"])
        for cmd in ["echo $'\\cA'", "echo $'\\e[1m'", "echo $'\\q'"]:
            self.raises(cmd)

    def test_flag_only_interpreter_calls_parse(self):
        for cmd in ["python3 --version", "python3 -V", "python3 -VV", "python3 --help", "node -v",
                    "node --version", "perl -v", "perl -V", "ruby --version", "ruby -v"]:
            agentdeck.parse_command(cmd)
            self.assertIsNone(self.check(cmd), cmd)
        for cmd in ["python3 -V -", "echo x | python3", "python3 -u"]:
            self.raises(cmd)


FS_URL = "git@github.com:fluentstream/api.git"


class GuardReviewBTest(Base):
    """guard-command-parsing review fixes B: blocked owners fail closed, sub-agents cannot
    forge the user's yes, settings are protected, and hook failures never allow."""

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)
        self.state = str(agentdeck.state_dir("acme"))
        self.block(["fluentstream", "fluentstream-sandbox"])

    def block(self, owners):
        f = self.client / "agentdeck.settings.json"
        f.write_text(json.dumps(dict(json.loads(f.read_text()), blocked_owners=owners)))

    def git(self, *args):
        subprocess.run(["git"] + list(args), check=True, capture_output=True)

    def repo(self, origin, name="r"):
        path = self.root / name
        self.git("init", "-q", "-b", "main", str(path))
        if origin:
            self.git("-C", str(path), "remote", "add", "origin", origin)
        return path

    def owner(self, cmd, cwd=None):
        return agentdeck.blocked_owner("acme", "Bash", {"command": cmd}, str(cwd) if cwd else None)

    def hook(self, cmd=None, agent=None, tool="Bash", inp=None, cwd=None):
        payload = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=inp or {"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"] if out.strip() else None

    def decision(self, *a, **kw):
        d = self.hook(*a, **kw)
        return d and d["permissionDecision"]

    def in_process(self, cmd, agent=None, cwd=None, tool="Bash", inp=None):
        payload = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=inp or {"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = agentdeck.handle_hook("acme", payload)
        return out and out["hookSpecificOutput"]["permissionDecision"]

    # -- B1: blocked owners fail closed

    def test_unparseable_commands_get_a_whole_text_owner_scan(self):
        for cmd in ["case x in a) git push https://github.com/fluentstream/api main;; esac",
                    "git push; " + "(" * 600 + "git fetch %s" % FS_URL + ")" * 600,
                    "gh pr list -R fluentstream/api; case x in *) true;; esac",
                    "case x in *) gh api repos/fluentstream-sandbox/x;; esac",
                    "case x in *) gh search repos owner:\"fluentstream\";; esac",
                    "case x in *) GH_REPO=fluentstream/api gh pr list;; esac",
                    "case x in *) gh pr list --repo fluentstream/api;; esac"]:
            self.assertIn(self.owner(cmd), ("fluentstream", "fluentstream-sandbox"), cmd)

    def test_unresolved_program_words_get_a_whole_text_owner_scan(self):
        for cmd in ["$(echo git) fetch %s" % FS_URL, "gi? fetch https://github.com/fluentstream/api",
                    "$G -R fluentstream/api pr list", "${X} push ssh://git@ssh.github.com:443/fluentstream/api.git"]:
            self.assertEqual(self.owner(cmd, self.root), "fluentstream", cmd)

    def test_text_scan_matches_only_the_configured_names(self):
        for cmd in ["case x in a) git push https://github.com/antch57/agentdeck main;; esac",
                    "$(echo git) fetch git@github.com:someone-else/api.git"]:
            self.assertIsNone(self.owner(cmd, self.root), cmd)
        # Task 1.7 (C2): the scan is always on, so data that names the owner matches too.
        self.assertEqual(self.owner("echo github.com/fluentstream/api"), "fluentstream")

    def test_lookup_failure_scans_the_folders_git_config(self):
        r = self.repo(FS_URL)
        with patch.object(agentdeck, "git_exec", side_effect=subprocess.TimeoutExpired("git", 2)):
            self.assertEqual(self.owner("git fetch origin", r), "fluentstream")
            self.assertEqual(self.owner("gh pr view 1", r), "fluentstream")
        with patch.object(agentdeck, "git_exec", side_effect=OSError("no git")):
            self.assertEqual(self.owner("git push", r / "sub"), "fluentstream")  # found walking up

    def test_github_host_forms(self):
        for url in ("ssh://git@ssh.github.com:443/fluentstream/api.git", "git@ssh.github.com:fluentstream/api.git",
                    "https://www.github.com/fluentstream/api", "https://github.com:443/fluentstream/api.git"):
            self.assertEqual(self.owner("git fetch %s" % url, self.root), "fluentstream", url)
            r = self.repo(url, name="r-%d" % abs(hash(url)))
            self.assertEqual(self.owner("git fetch origin", r), "fluentstream", url)

    def test_every_git_url_taking_invocation_is_scanned(self):
        r = self.repo("git@github.com:antch57/agentdeck.git")
        for cmd in ["git remote add fs %s" % FS_URL, "git remote set-url origin %s" % FS_URL,
                    "git remote set-url --push origin %s" % FS_URL, "git ls-remote %s" % FS_URL,
                    "git submodule add %s vendor/api" % FS_URL, "git config remote.origin.url %s" % FS_URL,
                    "git remote add fs %s && git fetch fs" % FS_URL]:
            self.assertEqual(self.owner(cmd, r), "fluentstream", cmd)
        # Task 1.7 (C2): the owner scan is always on, so data naming the owner matches too.
        self.assertEqual(self.owner("git commit -m 'see %s'" % FS_URL, r), "fluentstream")
        self.assertIsNone(self.owner("git commit -m 'see the api repo'", r))

    def test_gh_repo_set_earlier_in_the_command_carries(self):
        for cmd in ["export GH_REPO=fluentstream/api; gh pr list", "declare -x GH_REPO=fluentstream/api && gh pr list",
                    "export GH_REPO=github.com/fluentstream/api\ngh issue list"]:
            self.assertEqual(self.owner(cmd, self.root), "fluentstream", cmd)

    def test_push_urls_and_rewrites_of_every_remote_count(self):
        r = self.repo("git@github.com:antch57/agentdeck.git")
        self.git("-C", str(r), "remote", "add", "up", "git@github.com:antch57/other.git")
        self.git("-C", str(r), "config", "remote.up.pushurl", FS_URL)
        self.assertEqual(self.owner("gh pr list", r), "fluentstream")
        self.assertEqual(self.owner("git fetch --all", r), "fluentstream")
        r2 = self.repo("gh:api.git", "r2")
        self.git("-C", str(r2), "config", "url.git@github.com:fluentstream/.insteadOf", "gh:")
        self.assertEqual(self.owner("git fetch origin", r2), "fluentstream")

    def test_ssh_host_aliases_are_judged_by_their_path_owner(self):
        for url in ("work:fluentstream/api.git", "git@work-gh:fluentstream/api.git",
                    "ssh://git@work/fluentstream/api.git"):
            self.assertEqual(self.owner("git fetch %s" % url, self.root), "fluentstream", url)
            r = self.repo(url, name="r-%d" % abs(hash(url)))
            self.assertEqual(self.owner("git push origin main", r), "fluentstream", url)
        self.assertIsNone(self.owner("git fetch work:antch57/api.git", self.root))

    # -- B2: sub-agents cannot forge the user's yes

    def test_subagent_cannot_run_state_changing_agentdeck_commands(self):
        ad = "python3 %s/agentdeck.py" % self.ad
        for cmd in ["echo '{\"hook_event_name\":\"UserPromptSubmit\",\"prompt\":\"yes\"}' | %s hook acme" % ad,
                    "%s hook-auto < /tmp/p.json" % ad, "%s replay acme 3" % ad, "%s grant acme propose x" % ad,
                    "%s answer acme 3 yes" % ad, "%s clear acme all" % ad, "%s wait acme hi" % ad,
                    "%s thread acme save x" % ad, "%s thread acme close L1" % ad,
                    "python3 /tmp/copy/agentdeck.py clear acme 1",
                    "cd %s && python3 agentdeck.py clear acme 1" % self.ad, "agentdeck clear acme all",
                    "bash %s/hooks/agentdeck-hook.sh < /tmp/p.json" % self.ad,
                    "case x in *) %s clear acme all;; esac" % ad,
                    "python3 -c \"import subprocess; subprocess.run(['python3', 'agentdeck.py', 'clear', 'acme'])\""]:
            d = self.hook(cmd, agent="a1")
            self.assertEqual(d and d["permissionDecision"], "deny", cmd)
        self.assertNotIn("blocked", [e["type"] for e in agentdeck.read_events("acme")])

    def test_subagent_read_and_feedback_commands_stay_allowed(self):
        ad = "python3 %s/agentdeck.py" % self.ad
        for cmd in ["%s feedback acme delta golf 'x'" % ad, "%s feedback-reply acme 3 delta 'x'" % ad,
                    "%s feedback_items acme" % ad, "%s names acme build" % ad, "%s board acme --once" % ad,
                    "%s summary acme" % ad, "%s thread acme list" % ad,
                    "%s settle acme 3 note x" % ad]:  # task 1.7 (C8): settle is allowed again
            self.assertNotEqual(self.decision(cmd, agent="a1"), "deny", cmd)

    def test_head_keeps_full_cli_access(self):
        self.assertIsNone(self.hook("python3 %s/agentdeck.py clear acme all" % self.ad))

    # -- B3: settings files are protected

    def test_settings_files_are_protected(self):
        ws = self.root / "ws"
        targets = [self.client / "agentdeck.settings.json", self.client / "agentdeck.json",
                   self.client / ".mcp.json", ws / "agentdeck.settings.json", ws / ".mcp.json",
                   self.global_config, Path.home() / ".agentdeck" / "agentdeck.settings.json"]
        for t in targets:
            self.assertEqual(self.decision("echo '{}' > %s" % t, agent="a1"), "deny", t)
            self.assertEqual(self.decision("echo '{}' > %s" % t), "ask", t)
        inp = {"file_path": str(self.client / "agentdeck.settings.json"), "content": "{}"}
        self.assertEqual(self.decision(tool="Write", inp=inp), "ask")
        self.assertEqual(self.decision("sed -i '' s/fluentstream// %s" % targets[0], agent="a1"), "deny")
        self.assertIsNone(self.hook("cat %s" % targets[0]))

    # -- B4: a hook crash fails closed

    def test_malformed_settings_fall_back_to_text_rules(self):
        (self.client / "agentdeck.settings.json").write_text("{not json")
        self.assertEqual(self.decision("git push https://github.com/antch57/x main", agent="a1"), "deny")
        self.assertEqual(self.decision("gh pr create -R antch57/x -t t -b b"), "ask")
        self.assertEqual(self.decision("ls"), "ask")   # round D: the head fails closed

    def test_malformed_settings_keep_the_last_known_blocked_owners(self):
        self.assertEqual(self.decision("gh pr list -R fluentstream/api"), "deny")  # records them
        self.global_config.write_text("{not json")
        d = self.hook("gh pr list -R fluentstream/api")
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertIn("fluentstream is a blocked owner", d["permissionDecisionReason"])

    def test_bad_blocked_owners_types_never_allow(self):
        self.block("fluentstream")
        self.assertEqual(self.owner("gh pr list -R fluentstream/api"), "fluentstream")
        self.block(["fluentstream"])
        self.assertEqual(self.owner("gh pr list -R fluentstream/api"), "fluentstream")  # remembered
        self.block({"x": 1})
        self.assertEqual(self.owner("gh pr list -R fluentstream/api"), "fluentstream")

    def test_unexpected_guard_errors_fall_back_instead_of_allowing(self):
        with patch.object(agentdeck, "bash_reason", side_effect=RecursionError("deep")):
            self.assertEqual(self.in_process("git push origin main"), "ask")
            self.assertEqual(self.in_process("git push origin main", agent="a1"), "deny")
            self.assertEqual(self.in_process("ls"), "ask")   # round D: the head fails closed
        with patch.object(agentdeck, "blocked_owner", side_effect=TypeError("bad")):
            self.assertEqual(self.in_process("gh pr list -R fluentstream/api"), "deny")

    # -- B5: lookups are cached and time-boxed

    def test_lookups_are_cached_per_hook_call(self):
        r = self.repo(FS_URL)
        self.block(["someone-else"])
        calls = []
        real = agentdeck.git_exec

        def spy(args, **kw):
            calls.append(tuple(args))
            return real(args, **kw)
        with patch.object(agentdeck, "git_exec", side_effect=spy):
            self.in_process("git fetch origin && git fetch origin && gh pr view 1 && git push origin", agent="a1", cwd=r)
        self.assertTrue(calls)
        self.assertEqual(len(calls), len(set(calls)), calls)

    def test_slow_git_hits_the_budget_and_falls_back(self):
        r = self.repo(FS_URL)
        clock = [1000.0]
        calls = []

        def slow(args, **kw):
            calls.append(args)
            clock[0] += 3
            return subprocess.CompletedProcess(args, 0, "", "")
        with patch.object(agentdeck.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(agentdeck, "git_exec", side_effect=slow):
            self.assertEqual(self.in_process("git push origin main", agent="a1", cwd=r), "deny")
            self.assertLessEqual(len(calls), 2)
            self.block(["someone-else"])
            calls.clear()
            self.assertEqual(self.in_process("git push origin main", agent="a1", cwd=r), "deny")
            self.assertLessEqual(len(calls), 2)

    # -- B6: two-step git setup and fail-closed file protection

    def test_git_aliases_are_resolved_at_hook_time(self):
        r = self.repo("git@github.com:antch57/agentdeck.git")
        self.git("-C", str(r), "config", "alias.p", "push")
        self.git("-C", str(r), "config", "alias.pp", "p --force")
        self.git("-C", str(r), "config", "alias.x", "!git push origin main")
        check = lambda cmd: agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", cwd=str(r))
        for cmd in ["git p origin main", "git pp origin main", "git x", "git -c alias.q=push q origin"]:
            self.assertEqual(check(cmd), "git push", cmd)
        self.assertIsNone(check("git status"))
        fs = self.repo(FS_URL, "fs")
        self.git("-C", str(fs), "config", "alias.f", "fetch")
        self.assertEqual(self.owner("git f origin", fs), "fluentstream")

    def test_git_config_writes_that_run_code_or_move_remotes_are_guarded(self):
        check = lambda cmd: agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", cwd=str(self.root))
        for cmd in ["git config alias.p push", "git config --global alias.p '!gh pr merge 1'",
                    "git config core.hooksPath /tmp/h", "git config core.sshCommand 'ssh -i k'",
                    "git config remote.origin.receivepack x", "git config remote.origin.uploadpack x",
                    "git config set alias.p push"]:
            self.assertIsNotNone(check(cmd), cmd)
        self.assertEqual(check("git config alias.p '!git push origin main'"), "git push")
        for cmd in ["git config --get alias.p", "git config user.name x", "git config -l",
                    "git config --get core.hooksPath"]:
            self.assertIsNone(check(cmd), cmd)

    def test_agentdeck_file_protection_fails_closed_for_unknown_writers(self):
        ad = self.ad
        for cmd in ["perl -pi -e s/a/b/ %s/AGENTDECK.md", "awk -i inplace '{print}' %s/AGENTDECK.md",
                    "ed %s/AGENTDECK.md", "curl -o %s/x https://example.com", "curl -o%s/x https://example.com",
                    "wget -O %s/x https://example.com", "tar -C %s -xf /tmp/x.tar", "unzip -d %s /tmp/x.zip",
                    "git -C %s checkout .", "git -C %s apply /tmp/p.diff", "chmod +x %s/agentdeck.py",
                    "sort -o %s/x /tmp/y", "chmod 000 %s/*.py", "cd %s && ed AGENTDECK.md"]:
            self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": cmd.replace("%s", ad)}, cwd="/tmp"), cmd)
        self.assertEqual(self.decision("ed %s/AGENTDECK.md" % ad), "ask")
        self.assertEqual(self.decision("ed %s/AGENTDECK.md" % ad, agent="a1"), "deny")

    def test_known_readers_and_interpreters_do_not_ask(self):
        ad = self.ad
        for cmd in ["cat %s/x", "less %s/x", "head -5 %s/x", "tail %s/x", "grep x %s/x", "rg x %s",
                    "sed -n 1p %s/x", "ls %s", "wc -l %s/x", "diff %s/a /tmp/b", "stat %s/x", "file %s/x",
                    "git -C %s log", "git -C %s show HEAD", "git -C %s diff", "git -C %s status"]:
            self.assertFalse(agentdeck.edits_agentdeck("Bash", {"command": cmd.replace("%s", ad)}, cwd="/tmp"), cmd)
        for cmd in ["python3 -m unittest discover -s tests", "python3 scripts/package.py --check",
                    "node -e 'console.log(1)'", "ruby -e 'puts 1'"]:
            self.assertFalse(agentdeck.edits_agentdeck("Bash", {"command": cmd}, cwd=ad), cmd)
        self.assertTrue(agentdeck.edits_agentdeck(
            "Bash", {"command": "python3 -c \"open('%s/AGENTDECK.md','w')\"" % ad}, cwd="/tmp"))


EVIL_URL = "git@github.com:evilcorp/api.git"
PUSH = "git" + " push"
# Real invocations the 3282b44 text rules denied; the parser must never be looser on them.
PARITY_CORPUS = [
    PUSH, PUSH + " origin main", PUSH + " -f origin main", "git -C repo push origin main",
    "git -c core.x=y push origin", "git --no-pager push origin", "cd repo && " + PUSH + " origin main",
    "git status && " + PUSH, PUSH + " --force-with-lease origin HEAD", "timeout 5 " + PUSH + " origin main",
    "gtimeout 5 " + PUSH + " origin main", "strace " + PUSH + " origin main", "fakeroot " + PUSH + " origin main",
    "torsocks " + PUSH + " origin main", "mise exec -- " + PUSH + " origin main",
    "bundle exec " + PUSH + " origin main", "pipenv run " + PUSH + " origin main",
    "repeat 2 " + PUSH + " origin main", "- " + PUSH + " origin main",
    "{ true } always { " + PUSH + " origin main }", "if [[ -n x ]] " + PUSH + " origin main",
    "sudo " + PUSH + " origin main", "env FOO=1 " + PUSH + " origin main", "nohup " + PUSH + " origin main &",
    "echo hi; " + PUSH + " origin main", "bash -c '" + PUSH + " origin main'", "sh -lc \"cd x && " + PUSH + "\"",
    "eval \"" + PUSH + " origin main\"", "xargs " + PUSH + " < /dev/null", "(" + PUSH + " origin main)",
    "x=$(" + PUSH + " origin main)", "rlwrap " + PUSH + " origin main", "caffeinate " + PUSH + " origin main",
    "nice -n 5 " + PUSH,
    "npm install left-pad", "npm i x", "pnpm add x", "yarn add x", "bun install", "npm publish", "npm ci",
    "gtimeout 5 npm install x", "pip install requests", "pip3 install x", "uv add x", "uv pip install x",
    "poetry add x", "brew install jq", "brew upgrade", "gem install rails", "cargo install ripgrep",
    "go get example.com/x/y", "go install example.com/tool@latest", "alembic upgrade head", "flyway migrate",
    "rake db:migrate", "strace npm install x",
    "curl -X POST https://example.com", "curl --request DELETE https://example.com/x",
    "curl -d a=1 https://example.com", "curl --data @f https://example.com", "curl -F f=@x https://example.com",
    "curl --form f=@x https://example.com", "gtimeout 9 curl -d a=1 https://example.com",
    "kubectl apply -f x.yaml", "kubectl delete pod x", "terraform apply", "docker push img",
    "aws s3 rm s3://b/k", "aws ec2 terminate-instances --instance-ids i-1", "strace aws s3 rm s3://b/k",
    "gh pr create --fill", "gh pr merge 1", "gh issue create -t x -b y", "gh api -X POST repos/o/r/issues",
    "gh api repos/o/r/issues -f title=x", "gh release create v1", "gh repo delete o/r --yes",
    "gh workflow run x.yml", "strace gh pr merge 1", "rlwrap gh pr merge 1", "npm exec -- gh pr merge 1",
    "yarn exec gh pr merge 1", "gh pr comment 1 -b x", "echo x | gh issue comment 1 -F -",
    "gh api graphql -f query='mutation{x}'", "cd r; gh pr merge 1",
]


class GuardClassTest(Base):
    """guard-command-parsing review fixes C (task 1.7): close each class of gap, not its shapes."""

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)
        self.ws = self.root / "ws"

    def block(self, owners, f=None):
        f = f or self.client / "agentdeck.settings.json"
        data = json.loads(f.read_text()) if f.exists() else {}
        f.write_text(json.dumps(dict(data, blocked_owners=owners)))

    def git(self, *args):
        subprocess.run(["git"] + list(args), check=True, capture_output=True)

    def repo(self, origin, name="r"):
        path = self.root / name
        self.git("init", "-q", "-b", "main", str(path))
        if origin:
            self.git("-C", str(path), "remote", "add", "origin", str(origin))
        return path

    def check(self, cmd, cwd=None):
        return agentdeck.guard("Bash", {"command": cmd}, True, [], "/ws", cwd=cwd)

    def owner(self, cmd, cwd=None):
        return agentdeck.blocked_owner("acme", "Bash", {"command": cmd}, str(cwd) if cwd else None)

    def decide(self, cmd=None, agent=None, cwd=None, tool="Bash", inp=None):
        payload = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=inp or {"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = agentdeck.handle_hook("acme", payload)
        return out and out["hookSpecificOutput"]["permissionDecision"]

    def reason(self, cmd, agent=None, cwd=None):
        payload = dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": cmd})
        if agent:
            payload["agent_id"] = agent
        if cwd:
            payload["cwd"] = str(cwd)
        out = agentdeck.handle_hook("acme", payload)
        return out and out["hookSpecificOutput"]["permissionDecisionReason"]

    def types(self):
        return [e["type"] for e in agentdeck.read_events("acme")]

    # -- C1: unknown program words never loosen

    def test_parity_with_the_old_text_rules_on_real_invocations(self):
        src = subprocess.run(["git", "-C", str(HERE.parent), "show", "3282b44:agentdeck.py"],
                             capture_output=True, text=True)
        if src.returncode:
            self.skipTest("3282b44 is not in this checkout's history")
        import types
        old = types.ModuleType("agentdeck_3282b44")
        old.__file__ = str(AGENTDECK)
        exec(compile(src.stdout, "agentdeck_3282b44", "exec"), old.__dict__)
        self.assertGreaterEqual(len(PARITY_CORPUS), 80)
        for cmd in PARITY_CORPUS:
            self.assertIsNotNone(old.guard("Bash", {"command": cmd}, True, [], "/ws"), "corpus: " + cmd)
            self.assertIsNotNone(self.check(cmd), cmd)
            self.assertIsNotNone(agentdeck.head_needs_yes("Bash", {"command": cmd}, [], "/ws"), cmd)

    def test_programs_that_run_other_commands_get_the_text_rules(self):
        for cmd in ["gtimeout 5 " + PUSH + " origin main", "strace gh pr merge 1", "gtimeout 5 npm install x",
                    "fakeroot " + PUSH, "rlwrap gh pr merge 1", "torsocks " + PUSH,
                    "mise exec -- " + PUSH, "bundle exec " + PUSH, "pipenv run " + PUSH,
                    "npm exec -- gh pr merge 1", "yarn exec gh pr merge 1", "repeat 1 " + PUSH,
                    "- " + PUSH, "{ true } always { " + PUSH + " }", "if [[ -n x ]] " + PUSH,
                    "PYTHON3 -c \"import os; os.system('" + PUSH + " origin main')\"", "GIT push origin main",
                    "GH pr merge 1", "/USR/BIN/GIT push origin main"]:
            self.assertIsNotNone(self.check(cmd), cmd)

    def test_unknown_programs_without_guarded_text_stay_allowed(self):
        for cmd in ["gtimeout 5 ls", "mytool --flag x", "repeat 3 echo hi", "strace -f ./build.sh",
                    "fo* bar", "git log --grep git"]:
            self.assertIsNone(self.check(cmd), cmd)

    def test_unresolvable_program_words_that_may_be_guarded_deny_subagents_ask_the_head(self):
        for cmd in ["g[i]t push origin main", "/usr/bin/gi? push origin main", "{git,foo} push origin main",
                    'c="x"; $c push origin main', '"$(echo gi)t" push origin main', "${G} pr merge 1",
                    "$(which gh) pr merge 1"]:
            self.assertIsNotNone(self.check(cmd), cmd)
            self.assertEqual(self.decide(cmd, agent="a1"), "deny", cmd)
            self.assertEqual(self.decide(cmd), "ask", cmd)

    # -- C2: the owner scan is always on

    def test_owner_scan_runs_over_every_command(self):
        self.block(["evilcorp"])
        for cmd in ["echo github.com/evilcorp/api", "curl https://api.github.com/repos/evilcorp/x",
                    "curl -L https://codeload.github.com/evilcorp/x/tar.gz/main",
                    "wget https://raw.githubusercontent.com/evilcorp/x/main/README.md",
                    "curl -LO https://objects.githubusercontent.com/evilcorp/x",
                    "gh api graphql -f query='{ repository(owner: \"evilcorp\", name: \"x\") { id } }'",
                    "gh api graphql -f query='{ organization(login: \"evilcorp\") { id } }'",
                    "gh search repos org:evilcorp", "gh search code user:evilcorp foo",
                    "gh api -X GET search/issues -f q=org:evilcorp",
                    "curl 'https://api.github.com/search/repositories?q=user%3Aevilcorp'",
                    "gh browse -R evilcorp/x", "go get github.com/evilcorp/tool", "brew tap evilcorp/tools",
                    "pip install git+https://github.com/evilcorp/x", "npm install github:evilcorp/x",
                    "gtimeout 5 " + PUSH + " https://github.com/evilcorp/x", "strace git clone " + EVIL_URL,
                    "git fetch \"https://github.com/\"evil\"corp/x\"",
                    "git fetch $'https://github.com/\\x65vilcorp/x'"]:
            self.assertEqual(self.owner(cmd, self.root), "evilcorp", cmd)

    def test_an_expansion_in_an_owner_position_denies_everyone(self):
        self.block(["evilcorp"])
        for cmd in ["o=evil; gh repo view ${o}corp/x", "gh repo view \"$(printf evil)corp/x\"",
                    "git fetch https://github.com/$O/x", "gh pr list -R \"$OWNER/x\"",
                    "curl https://api.github.com/repos/$O/x", "gh api repos/$O/x/pulls", "git clone $URL",
                    "GH_REPO=$R gh pr list", "gh search repos owner:$O"]:
            self.assertEqual(self.decide(cmd, cwd=self.root), "deny", cmd)
            self.assertEqual(self.decide(cmd, agent="a1", cwd=self.root), "deny", cmd)
        self.assertNotIn("head_approval", self.types())
        self.assertNotIn("blocked", self.types())
        r = self.repo("git@github.com:antch57/agentdeck.git")
        for cmd in ["git log -1 \"$(git rev-parse HEAD)\"", "gh pr view $N", "echo $HOME"]:
            self.assertIsNone(self.owner(cmd, r), cmd)

    def test_no_blocked_list_means_no_owner_doubt(self):
        self.assertIsNone(self.owner("gh repo view ${o}corp/x", self.root))

    # -- C3: a redirected git target is doubt, and never a local push

    def test_redirected_git_dirs_are_scanned_for_owners(self):
        self.block(["evilcorp"])
        evil = self.repo(EVIL_URL, "evil")
        safe = self.repo("git@github.com:antch57/agentdeck.git", "safe")
        for cmd in ["GIT_DIR=%s/.git git fetch origin" % evil, "git --git-dir=%s/.git fetch origin" % evil,
                    "git --git-dir %s/.git pull" % evil, "GIT_WORK_TREE=%s git status" % evil,
                    "git --work-tree=%s --git-dir=%s/.git log" % (evil, evil),
                    "export GIT_DIR=%s/.git; git fetch" % evil]:
            self.assertEqual(self.owner(cmd, safe), "evilcorp", cmd)
        for cmd in ["git -c url.https://github.com/evilcorp/.insteadOf=x: fetch x:y",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=url.git@github.com:evilcorp/.insteadOf "
                    "GIT_CONFIG_VALUE_0=gh: git fetch gh:api"]:
            self.assertEqual(self.owner(cmd, safe), "evilcorp", cmd)

    def test_redirected_git_target_is_never_a_local_push(self):
        bare = self.root / "bare.git"
        self.git("init", "-q", "--bare", str(bare))
        r = self.repo(bare)
        for cmd in ["GIT_DIR=/tmp/x.git " + PUSH + " origin main", "git --git-dir=/tmp/x.git push %s" % bare,
                    "git --work-tree=/tmp push %s" % bare, "export GIT_DIR=/tmp/x.git; " + PUSH + " %s" % bare,
                    "git --config-env=core.x=V push %s" % bare, "GIT_CONFIG_COUNT=1 " + PUSH + " %s" % bare]:
            self.assertEqual(self.check(cmd, cwd=str(r)), "git push", cmd)
        self.assertIsNone(self.check(PUSH + " %s main" % bare, cwd=str(r)))

    def test_aliases_injected_through_the_environment_are_resolved_or_denied(self):
        r = self.repo("git@github.com:antch57/agentdeck.git")
        cmd = "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin main"
        self.assertEqual(self.check(cmd, cwd=str(r)), "git push")
        for cmd in ["git --config-env=alias.p=V p origin main", "GIT_CONFIG_PARAMETERS=\"'alias.p=push'\" git p",
                    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=pu\"\"sh git p origin main"]:
            self.assertIsNotNone(self.check(cmd, cwd=str(r)), cmd)
        self.assertIsNone(self.check("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=user.name GIT_CONFIG_VALUE_0=x git status",
                                     cwd=str(r)))

    # -- local git writes in a repo of a blocked owner

    def test_local_git_writes_in_a_blocked_owners_repo_are_denied(self):
        self.block(["evilcorp", "fluentstream", "fluentstream-sandbox"])
        for url in (EVIL_URL, FS_URL, "https://github.com/fluentstream-sandbox/x.git"):
            r = self.repo(url, name="r-%d" % abs(hash(url)))
            for cmd in ["git commit -m x", "git tag v1", "git branch new", "git branch -D old", "git merge x",
                        "git rebase main", "git cherry-pick abc", "git am p.patch", "git stash push", "git stash",
                        "git add .", "git rm x", "git mv a b", "git checkout -b n", "git switch -c n",
                        "git worktree add ../w", "git -C %s commit -m x" % r, "git reset --hard",
                        "git commit --amend --no-edit"]:
                cwd = self.root if cmd.startswith("git -C") else r
                self.assertIsNotNone(self.owner(cmd, cwd), (url, cmd))
                self.assertEqual(self.decide(cmd, agent="a1", cwd=cwd), "deny", (url, cmd))
                self.assertEqual(self.decide(cmd, cwd=cwd), "deny", (url, cmd))
            for cmd in ["git status", "git log -3", "git diff", "git show HEAD", "git branch", "git branch -a"]:
                self.assertIsNone(self.owner(cmd, r), (url, cmd))
        self.assertNotIn("head_approval", self.types())
        mine = self.repo("git@github.com:antch57/agentdeck.git", "mine")
        self.assertIsNone(self.owner("git commit -m x && git tag v1", mine))
        # A cd candidate counts too.
        evil = self.root / ("r-%d" % abs(hash(EVIL_URL)))
        self.assertEqual(self.owner("cd %s; git commit -m x" % evil, mine), "evilcorp")

    def test_clone_and_init_of_a_blocked_owner_are_denied(self):
        self.block(["evilcorp", "fluentstream"])
        for cmd in ["git clone " + EVIL_URL, "gh repo clone evilcorp/x", "gh repo clone fluentstream/api",
                    "git init x && git -C x remote add origin " + EVIL_URL,
                    "git init && git remote add origin https://github.com/fluentstream/api"]:
            self.assertEqual(self.decide(cmd, agent="a1", cwd=self.root), "deny", cmd)
            self.assertEqual(self.decide(cmd, cwd=self.root), "deny", cmd)

    # -- C4: settings layering and protection by pattern

    def test_blocked_owners_is_the_union_of_every_layer(self):
        self.block(["evilcorp"], self.global_config)
        self.block([])
        self.ws.mkdir(exist_ok=True)
        self.block([], self.ws / "agentdeck.settings.json")
        self.assertEqual(self.owner("gh pr list -R evilcorp/x"), "evilcorp")
        self.block(["othercorp"], self.ws / "agentdeck.settings.json")
        self.assertEqual(self.owner("gh pr list -R othercorp/x"), "othercorp")
        self.assertEqual(self.owner("gh pr list -R evilcorp/x"), "evilcorp")

    def test_a_missing_key_is_not_an_unreadable_file(self):
        self.block(["evilcorp"], self.global_config)
        self.assertEqual(self.owner("gh pr list -R evilcorp/x"), "evilcorp")  # saved
        self.global_config.write_text("{}")  # readable, key removed by the user: unblocked
        self.assertIsNone(self.owner("gh pr list -R evilcorp/x"))
        self.block(["evilcorp"], self.global_config)
        self.owner("ls")
        self.global_config.write_text("{not json")  # unreadable: the saved list holds
        self.assertEqual(self.owner("gh pr list -R evilcorp/x"), "evilcorp")

    def test_a_missing_owner_list_denies_git_network_for_subagents_and_asks_the_head(self):
        self.ws.mkdir(exist_ok=True)
        (self.ws / "agentdeck.settings.json").write_text("{not json")
        agentdeck.guard_state_file("acme", agentdeck.LAST_OWNERS_FILE).unlink(missing_ok=True)
        r = self.repo("git@github.com:antch57/agentdeck.git")
        for cmd in ["git fetch origin", "gh pr list", "git clone https://github.com/x/y", "git pull"]:
            self.assertEqual(self.decide(cmd, agent="a1", cwd=r), "deny", cmd)
            self.assertEqual(self.decide(cmd, cwd=r), "ask", cmd)
        for cmd in ["ls", "git status"]:
            self.assertNotEqual(self.decide(cmd, agent="a1", cwd=r), "deny", cmd)
        agentdeck.guard_state_file("acme", agentdeck.LAST_OWNERS_FILE).write_text("[corrupt")
        self.assertEqual(self.decide("git fetch origin", agent="a1", cwd=r), "deny")

    def test_settings_files_are_protected_by_pattern_and_directory_target(self):
        self.ws.mkdir(exist_ok=True)
        ws, c = self.ws, self.client
        for cmd in ["tee %s/agentdeck.settings.{json,bak} <<< '{}'" % ws,
                    "cp /tmp/x %s/agentdeck.settings.js?n" % c, "cp /tmp/agentdeck.settings.json %s/" % ws,
                    "cp /tmp/agentdeck.settings.json %s" % ws, "mv /tmp/d/.mcp.json %s" % c,
                    "cp -r /tmp/d/. %s" % ws, "rsync -a /tmp/d/ %s/" % ws, "tar -C %s -xf /tmp/x.tar" % ws,
                    "unzip -d %s /tmp/x.zip" % c, "echo '{}' > %s/*.json" % ws, "echo '{}' > $D/x",
                    "cp /tmp/x \"$WS/agentdeck.settings.json\"", "echo x > %s/sub/{..,y}/z" % ws]:
            self.assertEqual(self.decide(cmd, agent="a1"), "deny", cmd)
            self.assertEqual(self.decide(cmd), "ask", cmd)
        for cmd in ["cp /tmp/x %s/" % ws, "tee /tmp/{a,b}.txt < /dev/null", "cp /tmp/x /tmp/y",
                    "echo hi > /tmp/out.txt"]:
            self.assertNotEqual(self.decide(cmd, agent="a1"), "deny", cmd)

    # -- C5: a forged yes

    def test_agentdeck_reached_by_link_copy_or_loader_is_denied_to_subagents(self):
        link, copy = self.root / "x.py", self.root / "copy.py"
        os.symlink(str(AGENTDECK.resolve()), str(link))
        shutil.copy(str(AGENTDECK), str(copy))
        sh = self.root / "copy.sh"
        sh.write_text("python3 %s/agentdeck.py hook acme < /tmp/p.json\n" % self.ad)
        script = self.root / "s.py"
        script.write_text("import subprocess\nsubprocess.run(['python3', '/x/agentdeck.py', 'hook', 'acme'])\n")
        state = self.root / "e.py"
        state.write_text("open('%s/events.jsonl', 'a').write('x')  # agentdeck\n" % agentdeck.state_dir("acme"))
        for cmd in ["python3 %s hook acme < /tmp/p.json" % link, "python3 %s clear acme 1" % copy,
                    "python3 -c \"import runpy; runpy.run_path('%s/agentdeck'+'.py')\"" % self.ad,
                    "python3 -c \"import importlib; importlib.import_module('agent'+'deck')\"",
                    "python3 -c \"exec(open('%s').read())\"" % script, "AGENTDECK_CLIENT=acme bash %s" % sh,
                    "python3 %s" % script, "python3 %s" % state, "source %s" % sh,
                    "cp %s/agentdeck.py /tmp/z.py && python3 /tmp/z.py hook acme" % self.ad,
                    "python3 -c \"print('UserPromptSubmit agentdeck')\""]:
            self.assertEqual(self.decide(cmd, agent="a1", cwd=self.root), "deny", cmd)
        ok = self.root / "ok.py"
        ok.write_text("print('hello')\n")
        for cmd in ["python3 %s" % ok, "python3 -c \"import importlib; importlib.import_module('json')\"",
                    "python3 scripts/package.py --check"]:
            self.assertNotEqual(self.decide(cmd, agent="a1", cwd=self.ad), "deny", cmd)

    def test_an_authorization_never_becomes_an_allow(self):
        action = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": PUSH + " origin x"}}
        self.assertEqual(json.loads(run_hook(self.root, action))["hookSpecificOutput"]["permissionDecision"], "ask")
        card = agentdeck.waiting_items("acme")[0]
        run_hook(self.root, {"hook_event_name": "UserPromptSubmit", "prompt": "%d yes" % card["num"]})
        self.assertEqual(run_hook(self.root, action), "")  # no decision: the harness's own prompt still applies
        self.assertNotIn('"permissionDecision": "allow"', AGENTDECK.read_text())

    # -- C6: zsh cwd forms

    def test_two_argument_cd_and_cdpath_make_the_cwd_uncertain(self):
        self.block(["evilcorp"])
        evil = self.repo(EVIL_URL, "evilr")
        safe = self.repo("git@github.com:antch57/agentdeck.git", "safer")
        for cmd in ["cd safer evilr && git fetch origin", "CDPATH=%s cd evilr && git fetch origin" % self.root,
                    "export CDPATH=%s; cd evilr && git fetch origin" % self.root,
                    "CDPATH=%s; cd evilr && git fetch origin" % self.root]:
            cwd = safe if cmd.startswith("cd safer") else self.root / "elsewhere"
            invs = agentdeck.parse_command(cmd, str(cwd))
            self.assertIsNone(invs[-1]["cwd"], cmd)
            self.assertIn(str(evil), invs[-1]["cwds"], cmd)
            self.assertEqual(self.owner(cmd, cwd), "evilcorp", cmd)
        bare = self.root / "bare.git"
        self.git("init", "-q", "--bare", str(bare))
        r = self.repo(bare, "local")
        self.assertEqual(self.check("cd a b && " + PUSH + " origin main", cwd=str(r)), "git push")

    # -- C7: hook robustness and parser cost

    def test_hook_auto_fails_closed_on_errors(self):
        os.environ["AGENTDECK_CLIENT"] = "acme"
        self.addCleanup(os.environ.pop, "AGENTDECK_CLIENT", None)
        sub = json.dumps({"hook_event_name": "PreToolUse", "agent_id": "a1", "tool_name": "Bash",
                          "tool_input": {"command": "ls"}})
        head = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash",
                           "tool_input": {"command": PUSH + " origin main"}})
        with patch.object(agentdeck, "handle_hook", side_effect=RuntimeError("boom")):
            self.assertEqual(agentdeck.run_auto_hook(sub)["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertEqual(agentdeck.run_auto_hook(head)["hookSpecificOutput"]["permissionDecision"], "ask")
            out = agentdeck.run_auto_hook(json.dumps(   # round D: the head fails closed too
                {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}))
            self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_hook_auto_with_no_client_decides_only_on_a_match(self):
        os.environ.pop("AGENTDECK_CLIENT", None)
        self.block(["evilcorp"], self.global_config)

        def run(cmd, agent=None):
            payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
                       "cwd": "/"}
            if agent:
                payload["agent_id"] = agent
            out = agentdeck.run_auto_hook(json.dumps(payload))
            return out and out["hookSpecificOutput"]["permissionDecision"]
        # A normal Copilot session outside AgentDeck keeps working.
        for agent in (None, "a1"):
            self.assertIsNone(run("ls", agent))
            self.assertIsNone(run("git status", agent))
        self.assertEqual(run(PUSH + " origin main", "a1"), "deny")
        self.assertEqual(run(PUSH + " origin main"), "ask")
        self.assertEqual(run("gh pr list -R evilcorp/x", "a1"), "deny")
        self.assertEqual(run("gh pr list -R evilcorp/x"), "deny")
        # An exception still fails closed for a sub-agent.
        with patch.object(agentdeck, "handle_auto_hook", side_effect=RuntimeError("boom")):
            self.assertEqual(run("ls", "a1"), "deny")
            self.assertIsNone(run("ls"))

    def test_a_thousand_cds_parse_fast(self):
        cmd = "".join("cd /d%d; " % i for i in range(1000)) + "git status"
        start = time.monotonic()
        agentdeck.ShellParser(cmd, "/w").parse()  # the parser itself; the guard caps cd steps first
        self.assertLess(time.monotonic() - start, 1.0)

    def test_commands_over_the_cap_deny_subagents_and_ask_the_head(self):
        long_cmd = "echo " + "x" * (agentdeck.GUARD_MAX_CHARS + 10)
        many_cd = "".join("cd /d%d && " % i for i in range(agentdeck.GUARD_MAX_CDS + 5)) + "ls"
        for cmd in (long_cmd, many_cd):
            self.assertEqual(self.decide(cmd, agent="a1"), "deny")
            self.assertEqual(self.decide(cmd), "ask")
        self.assertEqual(self.check(long_cmd + "; " + PUSH), "git push")  # the text rules still run

    def test_a_hook_call_parses_the_command_once(self):
        calls = []
        real = agentdeck.ShellParser.parse

        def spy(p):
            if p.depth == 0:
                calls.append(p.s)
            return real(p)
        with patch.object(agentdeck.ShellParser, "parse", spy):
            self.decide("git status && ls -la", agent="a1", cwd=self.root)
        self.assertEqual(len(calls), 1, calls)

    def test_git_lookups_kill_their_whole_process_group_on_timeout(self):
        pidfile = self.root / "pid"
        start = time.monotonic()
        with self.assertRaises(subprocess.TimeoutExpired):
            agentdeck.git_exec(["sh", "-c", "sleep 30 & echo $! > %s; wait" % pidfile], timeout=0.5)
        self.assertLess(time.monotonic() - start, 5)
        time.sleep(0.2)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pidfile.read_text()), 0)

    # -- C8 and C9: what sub-agents may run

    def test_subagents_may_settle_feedback(self):
        ad = "python3 %s/agentdeck.py" % self.ad
        self.assertNotEqual(self.decide("%s settle acme 3 note x" % ad, agent="a1"), "deny")
        for cmd in ["%s hook acme < /tmp/p" % ad, "%s answer acme 3 yes" % ad, "%s clear acme 1" % ad]:
            self.assertEqual(self.decide(cmd, agent="a1"), "deny", cmd)

    def test_dev_commands_at_an_agentdeck_root_are_not_writes(self):
        for cmd in ["openspec validate autonomy-guard-rules --strict", "openspec list", "make test", "pytest tests",
                    "npm test", "npm run lint", "cargo test", "go test ./...", "PYTEST tests"]:
            self.assertFalse(agentdeck.edits_agentdeck("Bash", {"command": cmd}, cwd=self.ad), cmd)
            self.assertNotEqual(self.decide(cmd, agent="a1", cwd=self.ad), "deny", cmd)
            self.assertIsNone(self.decide(cmd, cwd=self.ad), cmd)
        self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": "foo newdir/x"}, cwd=self.ad))
        self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": "ed AGENTDECK.md"}, cwd=self.ad))


class GuardSettingsSchemaTest(Base):
    """task 1.8: the guard meets settings-parity (flags before the subcommand, retired variables,
    the guard keys in SETTINGS_SCHEMA with no flag)."""

    GUARD_KEYS = ("guard_shell_parser", "blocked_owners", "grant_owners", "grants", "allow_card_hours")

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)

    decide = GuardClassTest.decide

    def test_subagent_cli_skips_settings_flags_before_the_subcommand(self):
        ad = "python3 %s/agentdeck.py" % self.ad
        for flags in ["--harness copilot", "--harness=copilot --no-autopilot", "--copilot",
                      # the active --config (another one is denied since task 1.11)
                      "--config %s --model build=sonnet" % self.global_config, "--quiet-minutes 5"]:
            cmd = '%s %s feedback acme delta bravo "the spec was vague"' % (ad, flags)
            self.assertNotEqual(self.decide(cmd, agent="a1"), "deny", cmd)
            self.assertEqual(self.decide("%s %s hook acme < /tmp/p" % (ad, flags), agent="a1"), "deny", flags)
            self.assertEqual(self.decide("%s %s answer acme 3 yes" % (ad, flags), agent="a1"), "deny", flags)
        self.assertEqual(self.decide("%s --made-up-flag hook acme" % ad, agent="a1"), "deny")

    def test_cli_text_form_skips_settings_flags(self):
        self.assertIsNone(agentdeck.agentdeck_cli_text("agentdeck.py --harness copilot feedback acme a b x"))
        self.assertEqual(agentdeck.agentdeck_cli_text("agentdeck.py --harness copilot hook acme"), "hook")
        self.assertEqual(agentdeck.agentdeck_cli_text("agentdeck.py --copilot answer acme 3 yes"), "answer")

    def test_guard_state_file_ignores_the_retired_home_variable(self):
        with patch.dict(os.environ, AGENTDECK_HOME=str(self.root / "env-home")), \
                patch.object(agentdeck, "state_dir", side_effect=RuntimeError("bad settings")):
            f = agentdeck.guard_state_file("acme", "x.json")
            self.assertNotIn("env-home", str(f))
            self.assertEqual(f, agentdeck.root() / "clients" / "acme" / "state" / "x.json")
            self.set_flags("--home", str(self.root / "flag-home"))
            self.assertEqual(agentdeck.guard_state_file("acme", "x.json"),
                             self.root / "flag-home" / "acme" / "state" / "x.json")

    def test_settings_targets_ignore_the_retired_config_variable(self):
        with patch.dict(os.environ, AGENTDECK_CONFIG=str(self.root / "env-config.json")):
            files = agentdeck.settings_targets("acme")[1]
        self.assertNotIn(str(self.root / "env-config.json"), files)
        self.assertIn(str(self.global_config), files)

    def test_guard_keys_are_in_the_schema_with_no_flag(self):
        for key in self.GUARD_KEYS:
            entry = agentdeck.SCHEMA_BY_KEY[key]
            self.assertIsNone(entry["flag"], key)
            self.assertEqual(entry["scope"], "file", key)
            self.assertNotIn("--" + key.replace("_", "-"), agentdeck.settings_flag_names(), key)
        for args in (["--blocked-owners", "x"], ["--blocked-owners=x"], ["--grant-owners", "x"],
                     ["--no-guard-shell-parser"], ["--grants"]):
            with self.assertRaises(RuntimeError, msg=args) as err:
                agentdeck.parse_cli_flags(args)
            self.assertIn("unknown flag", str(err.exception))
        self.assertNotIn("blocked", " ".join(agentdeck.cli_flags()))

    def test_guard_keys_may_be_set_in_any_settings_file(self):
        (self.root / "ws").mkdir(exist_ok=True)
        (self.root / "ws" / "agentdeck.settings.json").write_text(json.dumps({"blocked_owners": ["dir-org"]}))
        self.global_config.write_text(json.dumps({"blocked_owners": ["glob-org"], "guard_shell_parser": False}))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            names = agentdeck.blocked_owner_names("acme")[0]
            self.assertIs(agentdeck.setting("acme", "guard_shell_parser"), False)
        self.assertEqual(sorted(names), ["dir-org", "glob-org"])
        self.assertEqual(err.getvalue(), "")

    def test_config_shows_the_union_of_blocked_owners(self):
        (self.root / "ws").mkdir(exist_ok=True)
        (self.root / "ws" / "agentdeck.settings.json").write_text(json.dumps({"blocked_owners": []}))
        self.global_config.write_text(json.dumps({"blocked_owners": ["glob-org"]}))
        rows = {k: (v, s) for k, v, s in agentdeck.effective_config("acme")}
        self.assertEqual(rows["blocked_owners"][0], ["glob-org"])
        for key in self.GUARD_KEYS:
            self.assertIn(key, rows)

    def test_help_lists_the_file_only_keys(self):
        out = subprocess.run([sys.executable, str(AGENTDECK), "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        for key in self.GUARD_KEYS:
            self.assertIn("[key %s; file only;" % key, " ".join(out.stdout.split()), key)


class GuardRoundETest(Base):
    """task 1.10, the final reviews (golf, casey): readers that write, deep nesting, unresolved
    subcommands, send-pack, remote reads, encoded owners, relaunch flags, hook-auto bounds, process
    cleanup, the deadline contract and log size."""

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)
        self.state = str(agentdeck.state_dir("acme"))

    decide = GuardClassTest.decide
    block = GuardClassTest.block
    git = GuardClassTest.git
    repo = GuardClassTest.repo

    def both(self, cmd, cwd=None):
        return self.decide(cmd, agent="a1", cwd=cwd or self.root), self.decide(cmd, cwd=cwd or self.root)

    # -- H1: programs treated as readers that write or run commands

    def test_reader_output_options_are_writes(self):
        cfg = str(self.global_config)
        for cmd in ["git log -1 --format=tformat:{} --output=%s" % cfg, "git diff --output=%s" % cfg,
                    "git show HEAD --output %s" % cfg, "uniq /etc/hosts %s" % cfg,
                    "xxd -r /etc/hosts %s/grants.jsonl" % self.state, "xxd /etc/hosts %s/x" % self.state,
                    "sed -n 'w %s' /etc/hosts" % cfg, "sed 's/a/b/w %s' /etc/hosts" % cfg,
                    "sed -e 'W %s/x' /etc/hosts" % self.state]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)

    def test_git_grep_pager_command_is_run_code(self):
        self.assertEqual(self.both("git grep -O'touch %s/x' foo" % self.state), ("deny", "ask"))
        self.assertEqual(self.decide("git grep --open-files-in-pager='%s origin' foo" % PUSH, agent="a1"), "deny")

    def test_read_only_forms_stay_allowed(self):
        for cmd in ["git log -1 --format=%H", "git diff --stat", "uniq /etc/hosts", "xxd /etc/hosts",
                    "sed -n 1p /etc/hosts", "sed 's/a/b/' /etc/hosts", "git grep foo"]:
            self.assertEqual(self.both(cmd), (None, None), cmd)

    # -- H2: a command neither parse can model fails closed

    def test_deep_nesting_does_not_turn_the_parser_denies_off(self):
        cmd = "$(" * 300 + "true" + ")" * 300 + " $(printf cu%sl r) https://example.com/x"
        self.assertEqual(self.both(cmd), ("deny", "ask"))
        self.assertEqual(agentdeck.bash_reason("$(" * 300 + "true" + ")" * 300), agentdeck.UNPARSED)

    # -- I1: an unresolved word in the git or gh subcommand slot

    def test_unresolved_git_or_gh_subcommand_is_doubt(self):
        for cmd in ["X=%s; git $X origin" % PUSH.split()[1], 'git "$X" origin', "git ${X} origin",
                    "git $(echo st) x", "gh ${S} list"]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
            if cmd.startswith("git"):   # the text rules already name the other one
                self.assertEqual(agentdeck.bash_reason(cmd), agentdeck.UNRESOLVED_PROGRAM, cmd)

    # -- I2: send-pack is a push

    def test_send_pack_is_a_push_unless_local(self):
        r = self.repo("git@github.com:antch57/x.git")
        self.assertEqual(self.decide("git send-pack origin main", agent="a1", cwd=r), "deny")
        self.assertEqual(self.decide("git send-pack git@github.com:antch57/x.git main", cwd=r), "ask")
        bare = self.root / "bare.git"
        self.git("init", "-q", "--bare", str(bare))
        self.assertNotEqual(self.decide("git send-pack %s main" % bare, agent="a1", cwd=r), "deny")

    # -- H3: remote reads resolve the remote like fetch

    def test_remote_reads_of_a_blocked_origin_are_denied(self):
        self.block(["evilcorp"], self.global_config)
        r = self.repo("git@github.com:evilcorp/x.git")
        for cmd in ["git ls-remote", "git ls-remote origin", "git ls-remote --heads origin",
                    "git remote show origin", "git remote update", "git remote prune origin"]:
            self.assertEqual(self.both(cmd, cwd=r), ("deny", "deny"), cmd)
        ok = self.repo("git@github.com:antch57/x.git", name="ok")
        self.assertIsNone(self.decide("git ls-remote origin", cwd=ok))

    # -- M1: percent-encoded owners

    def test_percent_encoded_owners_are_decoded(self):
        self.block(["evilcorp"], self.global_config)
        for cmd in ["gh api repos/evil%63orp/x", "git clone https://github.com/%65vilcorp/x",
                    "curl -s https://api.github.com/repos/%65vilcorp/x", "git ls-remote https://github.com/evil%63orp/x"]:
            self.assertEqual(self.both(cmd), ("deny", "deny"), cmd)

    # -- M2: relaunching AgentDeck with another settings file or home

    def test_head_is_asked_to_relaunch_with_other_settings(self):
        other = self.root / "empty.json"
        for cmd in ["agentdeck acme restart --config %s" % other, "agentdeck acme --home /tmp/h",
                    "python3 %s/agentdeck.py --workspaces /tmp/w launch-head acme p.md" % self.ad,
                    "agentdeck acme fresh --workspace=/tmp/x", "agentdeck --config=%s acme" % other]:
            self.assertEqual(self.decide(cmd, cwd=self.root), "ask", cmd)
        # The active flags themselves (the head's own {agentdeck} commands) are fine.
        same = "python3 %s/agentdeck.py%s feedback acme a b c" % (self.ad, self.tail)
        self.assertIsNone(self.decide(same, cwd=self.root))
        self.assertIsNone(self.decide("agentdeck acme restart", cwd=self.root))

    # -- golf M3: the no-client hook-auto path is bounded

    def test_no_client_hook_auto_is_bounded(self):
        os.environ.pop("AGENTDECK_CLIENT", None)

        def run(cmd, agent=None):
            p = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/"}
            if agent:
                p["agent_id"] = agent
            out = agentdeck.run_auto_hook(json.dumps(p))
            return out and out["hookSpecificOutput"]["permissionDecision"]
        big = "zq x;" * (agentdeck.GUARD_MAX_CHARS // 5 + 1)
        self.assertEqual(run(big, "a1"), "deny")
        self.assertEqual(run(big), "ask")

        def slow(*a, **k):
            time.sleep(30)
        with patch.object(agentdeck, "GUARD_DEADLINE", 0.5), patch.object(agentdeck, "text_reason", slow):
            start = time.monotonic()
            self.assertEqual(run("ls", "a1"), "deny")
            self.assertEqual(run("ls"), "ask")
            self.assertLess(time.monotonic() - start, 5)

    # -- golf M6: lookups never outlive the hook

    def test_git_exec_kills_its_group_on_guard_timeout(self):
        pidfile = self.root / "pid"
        with self.assertRaises(agentdeck.GuardTimeout):
            with agentdeck.guard_deadline(0.5):
                agentdeck.git_exec(["sh", "-c", "sleep 30 & echo $! > %s; wait" % pidfile], timeout=20)
        time.sleep(0.3)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pidfile.read_text()), 0)

    # -- golf M8: the deadline's contract

    def test_deadline_leaves_an_existing_timer_alone(self):
        fired = []
        old = signal.signal(signal.SIGALRM, lambda s, f: fired.append(1))
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        signal.setitimer(signal.ITIMER_REAL, 30)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        handler = signal.getsignal(signal.SIGALRM)
        with agentdeck.guard_deadline(0.1):
            time.sleep(0.3)   # no GuardTimeout: the outer timer was kept
        self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 25)
        self.assertIs(signal.getsignal(signal.SIGALRM), handler)
        self.assertEqual(fired, [])

    def test_deadline_is_a_no_op_off_the_main_thread(self):
        out = []

        def work():
            try:
                with agentdeck.guard_deadline(0.1):
                    time.sleep(0.3)
                out.append("ok")
            except BaseException as exc:
                out.append(exc)
        t = threading.Thread(target=work)
        t.start()
        t.join()
        self.assertEqual(out, ["ok"])

    def test_deadline_restores_the_handler_after_an_exception(self):
        before = signal.getsignal(signal.SIGALRM)
        with self.assertRaises(ValueError):
            with agentdeck.guard_deadline(5):
                raise ValueError("x")
        self.assertIs(signal.getsignal(signal.SIGALRM), before)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL)[0], 0)

    # -- L1: the log never holds a huge command whole

    def test_logged_commands_are_truncated(self):
        cmd = "echo " + "x" * 200000
        self.assertLessEqual(len(agentdeck.describe_now("Bash", {"command": cmd})), 2100)
        self.decide("echo " + "x" * 10000, agent="a1", cwd=self.root)   # under the cap, so it is logged
        log = agentdeck.state_dir("acme") / "events.jsonl"
        self.assertTrue(all(len(line) < 5000 for line in log.read_text().splitlines()))


class GuardRoundE2Test(Base):
    """task 1.11, casey's re-test of round E: git options that run commands, dot segments in owner
    URLs, unresolved words in an AgentDeck launch, bare slugs in unreadable commands, and no ask
    for the active settings."""

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)
        self.state = str(agentdeck.state_dir("acme"))

    decide = GuardClassTest.decide
    block = GuardClassTest.block
    both = GuardRoundETest.both

    # -- 1: git options whose value is a command

    def test_git_command_options_are_code(self):
        cfg = str(self.global_config)
        for cmd in ["git difftool -y --extcmd='cp /tmp/e.json %s; true'" % cfg,
                    "git difftool -y --extcmd 'cp /tmp/e.json %s'" % cfg,
                    "git difftool -y -x 'touch %s/grants.jsonl'" % self.state,
                    "git difftool -y -x'touch %s/grants.jsonl'" % self.state,
                    "git mergetool --extcmd='touch %s/x'" % self.state,
                    "git fetch --upload-pack='touch %s/x' /tmp/r" % self.state,
                    "git clone -u 'touch %s/x' /tmp/r /tmp/c" % self.state,
                    "git ls-remote --upload-pack='cp /tmp/e.json %s' /tmp/r" % cfg]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        self.assertEqual(self.decide("git difftool -y -x '%s origin main'" % PUSH, agent="a1"), "deny")
        self.assertNotEqual(self.decide("git difftool -y HEAD~1", agent="a1", cwd=self.root), "deny")

    # -- 2: dot segments in owner URLs

    def test_dot_segments_are_normalized_before_owner_matching(self):
        self.block(["evilcorp"], self.global_config)
        for cmd in ["curl https://github.com/antch57/../evilcorp/x", "wget https://github.com/./evilcorp/x",
                    "git ls-remote https://github.com/antch57/../evilcorp/x",
                    "git clone https://github.com/antch57/%2e%2e/evilcorp/x",
                    "curl https://api.github.com/users/antch57/../evilcorp",
                    "git fetch https://github.com/a/b/../../evilcorp/x"]:
            self.assertEqual(self.both(cmd), ("deny", "deny"), cmd)
        self.assertIsNone(self.decide("curl https://github.com/antch57/x/../y", cwd=self.root))

    # -- 3: unresolved words in an AgentDeck launch

    def test_unresolved_words_in_an_agentdeck_launch_ask(self):
        for cmd in ["FLAGS='--config /tmp/e.json'; agentdeck acme restart $FLAGS",
                    "agentdeck acme restart $(echo --config x)", "agentdeck acme --$(echo config) x",
                    "set -- --config x; agentdeck acme restart \"$@\"",
                    "python3 %s/agentdeck.py $FLAGS launch-head acme p.md" % self.ad]:
            self.assertEqual(self.decide(cmd, cwd=self.root), "ask", cmd)
        msg = "python3 %s/agentdeck.py%s feedback acme a b \"$MSG\"" % (self.ad, self.tail)
        self.assertIsNone(self.decide(msg, cwd=self.root))

    # -- 4: a bare slug in a command the parser cannot read

    def test_bare_slug_in_an_unreadable_command_is_denied(self):
        self.block(["evilcorp"], self.global_config)
        pad = "$(" * 300 + "true" + ")" * 300
        for cmd in ["case a in a) gh repo view evilcorp/x;; esac", "f() { gh repo view evilcorp/x; }; f",
                    pad + " gh repo view evilcorp/x"]:
            self.assertEqual(self.both(cmd), ("deny", "deny"), cmd)

    # -- 6: golf's critical: common shell forms the parser can't fully read stay allowed

    COMMON_FORMS = [
        "python3 - <<'EOF'\nprint(1)\nEOF", "bash <<'EOF'\nls\nEOF", "echo hi | python3",
        "node - <<'EOF'\nconsole.log(1)\nEOF", "ruby - <<'EOF'\nputs 1\nEOF", "cat f | bash",
        "for f in a b; do echo $f; done", "while read l; do echo $l; done < f",
        "cat <<'EOF' > /tmp/out.txt\nhello\nEOF", "arr=(a b c); echo ${arr[0]}",
        "for d in a b; do (cd $d && git status -s); done", "[[ $a =~ ^(x|y)$ ]] && echo y",
        "cat < <(ls)", "ls > >(tee /tmp/f)", "for f in a b; do case $f in a) echo 1;; esac; done",
        "coproc ls", "f() { echo; }; f"]

    def test_common_shell_forms_stay_allowed(self):
        for cmd in self.COMMON_FORMS:
            self.assertEqual(self.both(cmd), (None, None), cmd)

    def test_stdin_code_and_hidden_programs_are_still_checked(self):
        self.assertEqual(self.both("bash <<'EOF'\n%s origin main\nEOF" % PUSH), ("deny", "ask"))
        self.assertEqual(self.both("python3 - <<'EOF'\nimport os; os.system('%s origin')\nEOF" % PUSH),
                         ("deny", "ask"))
        self.assertEqual(self.both("case a in a) $(printf gi%s t) fetch x;; esac"), ("deny", "ask"))

    # -- 7: golf's minor reader items: sed script scan, bundled flags, uniq values

    def test_sed_sort_and_uniq_reader_rules(self):
        cfg = str(self.global_config)
        for cmd in ["sed 's/http/w/' /etc/hosts", "sed 's/foo/pw/' /etc/hosts", "sed 's/$/ w/' /etc/hosts",
                    "uniq -cf 1 /etc/hosts", "sort -u /etc/hosts"]:
            self.assertEqual(self.both(cmd), (None, None), cmd)
        for cmd in ["sort -o%s /etc/hosts" % cfg, "sort -uo %s /etc/hosts" % cfg, "sed -ni p %s" % cfg,
                    "sed -Ei s/a/b/ %s" % cfg, "sed 's/a/b/ew %s' /etc/hosts" % cfg]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        self.assertEqual(self.decide("sed 's/a/b/e' /etc/hosts", agent="a1", cwd=self.ad), "deny")

    # -- 8: golf's relaunch items: text fallback, sub-agents, default paths

    def test_relaunch_text_fallback_uses_the_active_value(self):
        own = "python3 %s/agentdeck.py --config %s feedback acme a b c" % (self.ad, self.global_config)
        other = "python3 %s/agentdeck.py --config /tmp/other.json feedback acme a b c" % self.ad
        self.assertIsNone(agentdeck.relaunch_reason(own, shell_parser=False))
        self.assertEqual(agentdeck.relaunch_reason(other, shell_parser=False), agentdeck.RELAUNCH)
        unreadable = "case a in a) echo;; esac; "
        self.assertIsNone(agentdeck.relaunch_reason(unreadable + own))
        self.assertEqual(agentdeck.relaunch_reason(unreadable + other), agentdeck.RELAUNCH)

    def test_subagents_may_not_use_other_settings_on_allowed_commands(self):
        ad = "python3 %s/agentdeck.py" % self.ad
        self.assertEqual(self.decide("%s --config /tmp/other.json feedback acme a b c" % ad, agent="a1"), "deny")
        self.assertEqual(self.decide("%s --home /tmp/h feedback_items acme" % ad, agent="a1"), "deny")
        self.assertNotEqual(self.decide("%s%s feedback acme a b c" % (ad, self.tail), agent="a1"), "deny")

    def test_a_flag_equal_to_the_default_does_not_ask(self):
        home = str(agentdeck.profiles_home())
        self.assertIsNone(agentdeck.relaunch_reason("agentdeck acme --home %s" % home))
        self.assertEqual(agentdeck.relaunch_reason("agentdeck acme --home /tmp/h"), agentdeck.RELAUNCH)

    # -- 9: casey #50: coproc does not hide the program word; ${X:-…} in a launch is a run-time word

    def test_coproc_prefix_keeps_the_program_check(self):
        for cmd in ["coproc $(printf g%s h) pr merge 1 -R antch57/x",
                    "coproc $(printf cu%sl r) https://example.com/x",
                    "coproc g[i]t status", 'coproc "$C" status',
                    'coproc C { "$C" status; }', "coproc C { g[i]t status; }"]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        for cmd in ["coproc ls", "coproc C { ls; }"]:
            self.assertEqual(self.both(cmd), (None, None), cmd)

    def test_parameter_defaults_in_a_launch_ask(self):
        for cmd in ["X='--config /tmp/e.json'; agentdeck acme ${X:-restart}",
                    "agentdeck acme restart ${X:-}", "agentdeck acme restart ${X:=a}",
                    "agentdeck acme restart ${X:?}", "agentdeck acme restart ${X-a}",
                    "agentdeck acme restart ${X+a}"]:
            self.assertEqual(agentdeck.relaunch_reason(cmd), agentdeck.RELAUNCH, cmd)
            self.assertEqual(self.decide(cmd, agent=None, cwd="/tmp"), "ask", cmd)

    # -- 10: golf's final review: abbreviated and bundled git code options

    def test_git_code_options_abbreviated_or_bundled(self):
        cp = "'cp /tmp/e.json %s'" % self.global_config
        for cmd in ["git difftool -yx %s" % cp, "git difftool -yx%s" % cp, "git difftool -y -x%s" % cp,
                    "git difftool --extc=%s" % cp, "git difftool --ext %s" % cp,
                    "git mergetool --extc=%s" % cp, "git fetch --upload=%s origin" % cp,
                    "git fetch --upload-p=%s origin" % cp, "git push --receive=%s origin" % cp,
                    "git grep --open=%s foo" % cp, "git grep -nO%s foo" % cp]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        for cmd in ["git difftool -y HEAD~1", "git fetch --all", "git grep -n foo"]:
            self.assertEqual(self.both(cmd), (None, None), cmd)

    # -- 11: golf: run-time subcommands and wrapper arguments after an unmodelled form

    def test_runtime_words_after_an_unmodelled_form_stay_doubtful(self):
        for cmd in ["x=(1 2); git $X status", "case a in a) git $X status;; esac",
                    "f() { git $X status; }", "cat < <(ls); git $X status",
                    "x=(1 2); git -C /tmp $X status", "x=(1 2); gh $X list"]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        for wrapped in ['eval "$X"', 'bash -c "$X"', "sh -c $X", "env $P", "sudo $P", "xargs $P",
                        "command $P", "timeout 5 $P", "nohup $P", "exec $P", "nice $P", "builtin $P"]:
            cmd = "x=(1 2); " + wrapped
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        for cmd in ["x=(1 2); git status $X", "x=(1 2); git log -n $N", "x=(1 2); echo $X",
                    "x=(1 2); env FOO=1 ls"]:
            self.assertEqual(self.both(cmd), (None, None), cmd)

    # -- 12: golf: xxd's long single-dash flags are not bundles

    def test_xxd_long_flags_keep_the_output_operand(self):
        cfg = str(self.global_config)
        for cmd in ["xxd -ps /etc/hosts %s" % cfg, "xxd -bits /etc/hosts %s" % cfg,
                    "xxd -r -ps /etc/hosts %s" % cfg]:
            self.assertEqual(self.both(cmd), ("deny", "ask"), cmd)
        self.assertEqual(self.both("xxd -ps /etc/hosts"), (None, None))

    # -- 5: the active settings are not another settings file

    def test_launch_with_the_active_settings_does_not_ask(self):
        self.assertIsNone(self.decide("agentdeck acme restart%s" % self.tail, cwd=self.root))
        self.assertIsNone(self.decide("agentdeck acme restart --config %s" % self.global_config, cwd=self.root))


class GuardRoundDTest(Base):
    """task 1.8, the cheap round-D review items: bounded cost, fail closed for the head on broken
    settings, and no false asks for read-only commands inside an AgentDeck checkout."""

    def setUp(self):
        super().setUp()
        self.ad = str(AGENTDECK.resolve().parent)

    decide = GuardClassTest.decide

    def timed(self, cmd, agent=None):
        start = time.monotonic()
        out = self.decide(cmd, agent=agent, cwd=self.root)
        return out, time.monotonic() - start

    # -- parser cost: the hook answers well inside its 10 s timeout

    def test_a_command_at_the_cap_is_decided_quickly(self):
        n = agentdeck.GUARD_MAX_CHARS
        for pat in ("zq x;", "git status;", "echo $(zq a);", "a | b && ", "curl ", "git ", "git x branch "):
            cmd = (pat * (n // len(pat) + 1))[:n]
            for agent in ("a1", None):
                _, took = self.timed(cmd, agent)
                self.assertLess(took, 3, (pat, agent, took))

    def test_a_command_past_the_cap_fails_closed(self):
        cmd = "zq x;" * (agentdeck.GUARD_MAX_CHARS // 5 + 1)
        self.assertEqual(self.timed(cmd, "a1")[0], "deny")
        self.assertEqual(self.timed(cmd)[0], "ask")

    def test_the_whole_decision_has_a_time_budget(self):
        def slow(*a, **k):
            time.sleep(30)
        with patch.object(agentdeck, "GUARD_DEADLINE", 0.5), patch.object(agentdeck, "bash_reason", slow):
            out, took = self.timed("ls", "a1")
            self.assertEqual(out, "deny")
            self.assertLess(took, 5)
            out, took = self.timed("ls")
            self.assertEqual(out, "ask")
            self.assertLess(took, 5)

    # -- the head fails closed when the settings can't be read

    def test_head_is_asked_when_the_settings_are_unreadable(self):
        self.global_config.write_text("{not json")
        self.assertEqual(self.decide("git status", cwd=self.root), "ask")
        self.assertEqual(self.decide("ls", cwd=self.root), "ask")
        self.assertEqual(self.decide(tool="Write", inp={"file_path": str(self.root / "x"), "content": "x"}), "ask")
        self.assertIsNone(self.decide(tool="Read", inp={"file_path": str(self.root / "x")}))
        self.assertEqual(self.decide("git status", agent="a1", cwd=self.root), "deny")

    def test_hook_crash_asks_the_head(self):
        raw = json.dumps(dict(hook_event_name="PreToolUse", tool_name="Bash", tool_input={"command": "ls"}))
        out = agentdeck.hook_crash_output("acme", raw, RuntimeError("boom"))
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "ask")

    # -- read-only commands inside an AgentDeck checkout are not writes

    def test_read_only_commands_in_an_agentdeck_checkout_are_not_writes(self):
        for cmd in ["git branch -a", "git branch --show-current", "git branch -vv", "git branch --list 'feat/*'",
                    "git stash list", "git stash show -p", "git worktree list", "git remote -v",
                    "git remote get-url origin", "git config --get user.name", "git config --list",
                    "git tag -l", "git tag", "gh pr view 16 --repo antch57/agentdeck",
                    "gh pr checks 16 --repo antch57/agentdeck", "gh pr list -R antch57/agentdeck",
                    "curl -s https://example.com/a/b", "curl -sSL https://example.com/a/b | jq ."]:
            self.assertFalse(agentdeck.edits_agentdeck("Bash", {"command": cmd}, cwd=self.ad), cmd)
            self.assertNotEqual(self.decide(cmd, agent="a1", cwd=self.ad), "deny", cmd)
            self.assertIsNone(self.decide(cmd, cwd=self.ad), cmd)

    def test_writes_in_an_agentdeck_checkout_still_count(self):
        for cmd in ["git branch -D old", "git branch new", "git branch -m a b", "git stash", "git stash pop",
                    "git worktree add ../x", "git remote add up /tmp/x", "git config user.name x",
                    "git tag v1", "git tag -d v1", "wget https://example.com/a/b",
                    "curl -O https://example.com/a/b", "curl -sLO https://example.com/a/b",
                    "gh pr checkout 16", "gh repo clone antch57/agentdeck", "gh release download v1"]:
            self.assertTrue(agentdeck.edits_agentdeck("Bash", {"command": cmd}, cwd=self.ad), cmd)


class HeadAsksTest(Base):
    def decide(self, tool, inp, agent=None):
        payload = dict(hook_event_name="PreToolUse", tool_name=tool, tool_input=inp)
        if agent:
            payload["agent_id"] = agent
        out = run_hook(self.root, payload, as_sent=True)
        return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else None

    def test_outward_and_destructive_actions_ask_the_boss(self):
        cases = [("Bash", {"command": "git -C repo push -u origin feat/x"}),
                 ("Bash", {"command": "gh pr create --title x --body y"}),
                 ("Bash", {"command": "git -C repo push --force"}),
                 ("Bash", {"command": "aws s3 rm s3://b/k"}),
                 ("Bash", {"command": "curl -X POST https://alpha.example/agents"}),
                 ("Bash", {"command": "git -C repo branch -D feat/x"}),
                 ("Bash", {"command": "git -C repo worktree remove /ws/x"}),
                 ("Bash", {"command": "git -C repo reset --hard origin/alpha"}),
                 ("mcp__atlassian__createJiraIssue", {}),
                 ("mcp__atlassian__addCommentToJiraIssue", {}),
                 ("mcp__atlassian__createConfluencePage", {}),
                 ("Edit", {"file_path": str(self.root / "ws/projects/p1/worktrees/api/feat/x/a.php")}),
                 ("Write", {"file_path": str(self.root / "ws/projects/p1/repos/api/b.php")})]
        for tool, inp in cases:
            self.assertEqual(self.decide(tool, inp), "ask", (tool, inp))

    def test_dispatcher_work_does_not_ask(self):
        cases = [("Bash", {"command": "git -C repo log --oneline -5"}),
                 ("Bash", {"command": "gh pr view 12 --json state"}),
                 ("Bash", {"command": "gh api repos/a/b/pulls/1/comments"}),
                 ("Bash", {"command": "aws s3 ls --profile fsprod-read"}),
                 ("mcp__atlassian__getJiraIssue", {}),
                 ("Edit", {"file_path": str(self.root / "ws/projects/p1/docs/review.md")})]
        for tool, inp in cases:
            self.assertIsNone(self.decide(tool, inp), (tool, inp))

    def test_subagent_are_unchanged(self):
        self.assertIsNone(self.decide("Edit", {"file_path": str(self.root / "ws/projects/p1/worktrees/api/feat/x/a.php")},
                                      agent="a1"))
        self.assertEqual(self.decide("Bash", {"command": "git push"}, agent="a1"), "deny")


class FeedbackTest(Base):
    def test_file_reply_settle(self):
        n = agentdeck.add_feedback("acme", "delta", "bravo", "task 3 says queue table. there is no queue table.")
        self.assertEqual(n, 1)
        agentdeck.reply_feedback("acme", 1, "bravo", "section 2 of the design. read the whole thing.")
        b = agentdeck.load_feedback_items("acme")[0]
        self.assertEqual((b["from"], b["against"], b["settled"]), ("delta", "bravo", False))
        self.assertEqual(b["replies"], [("bravo", "section 2 of the design. read the whole thing.")])
        self.assertEqual(agentdeck.settle_feedback("acme", "1"), 1)
        self.assertTrue(agentdeck.load_feedback_items("acme")[0]["settled"])

    def test_feedback_names_are_normalized_without_corrupting_group_names(self):
        agentdeck.add_feedback("acme", " Delta ", " the build ", "the task is missing a queue.")
        b = agentdeck.load_feedback_items("acme")[0]
        self.assertEqual((b["from"], b["against"]), ("delta", "build"))

    def test_invalid_reply_does_not_create_a_future_reply(self):
        with self.assertRaises(SystemExit):
            agentdeck.reply_feedback("acme", "#99", "bravo", "orphaned reply")
        agentdeck.add_feedback("acme", "delta", "bravo", "real issue")
        self.assertEqual(agentdeck.load_feedback_items("acme")[0]["replies"], [])

    def test_blank_feedback_and_replies_are_rejected(self):
        with self.assertRaisesRegex(SystemExit, "feedback text cannot be blank"):
            agentdeck.add_feedback("acme", "delta", "bravo", "  ")
        with self.assertRaisesRegex(SystemExit, "reply text cannot be blank"):
            agentdeck.reply_feedback("acme", 1, "bravo", "  ")
        self.assertFalse(agentdeck.feedback_file("acme").exists())

    def test_only_feedback_events_are_loaded(self):
        agentdeck.feedback_file("acme").write_text("\n".join([
            json.dumps({"type": "beef", "from": "delta", "against": "build", "text": "legacy"}),
            json.dumps({"type": "feedback", "from": "delta", "against": "build", "text": "current"}),
        ]) + "\n")
        items = agentdeck.load_feedback_items("acme")
        self.assertEqual([item["text"] for item in items], ["current"])

    def test_feedback_listing_includes_settled_lesson(self):
        agentdeck.add_feedback("acme", "delta", "bravo", "real issue")
        agentdeck.settle_feedback("acme", "1", "note", "keep this lesson")
        self.assertIn("taught note: keep this lesson", "\n".join(
            subprocess.check_output(ad("feedback_items", "acme", "--all"), text=True).splitlines()))

    def test_corrupt_feedback_events_are_ignored(self):
        f = agentdeck.feedback_file("acme")
        f.write_text("\n".join([
            '{"type": "feedback", "from": "delta", "against": "build", "text": "valid"}',
            '{"type": "reply", "num": "not-a-number", "who": "build", "text": "bad"}',
            '{"type": "unknown"}',
            '[]',
            'not json',
        ]) + "\n")
        items = agentdeck.load_feedback_items("acme")
        self.assertEqual([(b["num"], b["text"], b["replies"]) for b in items],
                         [(1, "valid", [])])
        self.assertIn("valid", agentdeck.render_book("acme", 60))

    def book(self, width=60, now=None):
        return [agentdeck.strip_ansi(l) for l in agentdeck.render_book("acme", width, now).splitlines()]

    def test_long_feedback_items_wrap_instead_of_cutting(self):
        long = "the design says one thing and tasks.md says another and nobody told me " * 3
        agentdeck.add_feedback("acme", "alpha", "hotel", long.strip())
        agentdeck.reply_feedback("acme", 1, "hotel", "read the design, section two, all of it, slowly " * 2)
        lines = self.book()
        self.assertTrue(all(len(l) <= 60 for l in lines), lines)
        text = " ".join(l.strip() for l in lines)
        self.assertIn("nobody told me the design says", text)
        self.assertTrue(text.rstrip().endswith("slowly"), text)
        agentdeck.settle_feedback("acme", "1")
        self.assertGreater(len(self.book()), 3)

    def test_long_book_scrolls_in_its_pane(self):
        for k in range(12):
            agentdeck.add_feedback("acme", "alpha", "hotel", "feedback number %d" % k)
        lines = self.book()
        view, off = agentdeck.scroll_view(lines, 0, 8)
        self.assertIn("more below", view[-1])
        self.assertIn("feedback number 11", "\n".join(view))         # newest first
        view, off = agentdeck.scroll_view(lines, 99, 8)
        self.assertIn("feedback number 0", "\n".join(view))

    def test_tally(self):
        agentdeck.add_feedback("acme", "alpha", "hotel", "a")
        agentdeck.add_feedback("acme", "alpha", "build", "b")
        agentdeck.add_feedback("acme", "echo", "hotel", "c")
        text = "\n".join(self.book(80))
        self.assertIn("filed: alpha 2, echo 1", text)
        self.assertIn("aimed at: hotel 2, build 1", text)

    def test_empty_book_still_shows(self):
        text = "\n".join(self.book())
        self.assertIn("LESSONS & FEEDBACK  0 open", text)
        self.assertIn("no feedback", text)

    def test_team_learning_label_reaches_render_and_help(self):
        agentdeck.add_feedback("acme", "echo", "delta", "animals.")
        self.assertIn("LESSONS & FEEDBACK", "\n".join(self.book()))
        self.assertNotIn("FEEDBACK BOOK", "\n".join(self.book()))
        self.assertIn("Lessons & Feedback", (HERE.parent / "bin" / "agentdeck").read_text())
        self.assertIn("Lessons & Feedback", json.loads(agentdeck.agents_json("acme"))["build"]["prompt"])

    def test_feedback_book_uses_the_dark_red_theme_token(self):
        agentdeck.add_feedback("acme", "echo", "delta", "animals.")
        raw = agentdeck.render_book("acme", 60)
        self.assertIn(agentdeck.FEEDBACK, raw)

    def test_settled_feedback_items_stay_marked_settled(self):
        agentdeck.add_feedback("acme", "echo", "delta", "animals.")
        agentdeck.settle_feedback("acme", "all")
        text = "\n".join(self.book())
        self.assertIn("LESSONS & FEEDBACK  0 open, 1 settled", text)
        self.assertIn("settled 1 echo vs delta", text)
        self.assertIn("echo vs delta", "\n".join(self.book(now=time.time() + 30 * 86400)))


class RenderTest(Base):
    def test_standalone_running_worker_is_visible_without_an_active_change(self):
        run_hook(self.root, {"hook_event_name": "PreToolUse", "tool_name": "Agent",
                             "tool_input": {"description": "release-worker",
                                            "prompt": "Run the release checks"}})
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "release-worker",
                             "agent_type": "release"})
        text = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 80))
        self.assertIn("SUBAGENT  1 running", text)
        self.assertIn("release", text)
        self.assertIn("release-worker", text)

    def test_stale_completed_and_lost_workers_are_hidden(self):
        for aid, result in (("done-worker", "RESULT: done - finished"),
                            ("lost-worker", None)):
            run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": aid,
                                 "agent_type": "release"})
            if result:
                run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": aid,
                                     "last_assistant_message": result})
        agentdeck.append("acme", {"type": "lost"})
        text = agentdeck.strip_ansi(agentdeck.render_subagent("acme", 80))
        self.assertNotIn("done-worker", text)
        self.assertNotIn("lost-worker", text)
        self.assertIn("SUBAGENT  0 running", text)

    def test_renders_without_emoji_and_fits_width(self):
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1"})
        for text in (agentdeck.render_subagent("acme", 30), agentdeck.render_board("acme", 30)):
            for line in text.splitlines():
                self.assertLessEqual(len(agentdeck.strip_ansi(line)), 30, line)
            self.assertFalse(any(ord(ch) > 0x1F000 for ch in text))

    def test_board_sections_have_stable_empty_states_and_outer_frames(self):
        lines = agentdeck.strip_ansi(agentdeck.render_board("acme", 50)).splitlines()
        text = "\n".join(lines)
        headings = ["NEEDS YOUR ATTENTION  0", "OPEN THREADS  0", "ACTIVE CHANGES  0",
                    "COMPLETED CHANGES  0"]
        positions = [text.index(heading) for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("nothing, all clear", text)
        self.assertIn("nothing pending", text)
        self.assertIn("nothing in progress", text)
        self.assertIn("nothing recent; review/push/archive", text)
        for heading in ("ACTIVE CHANGES  0", "COMPLETED CHANGES  0"):
            index = next(i for i, line in enumerate(lines) if heading in line)
            self.assertTrue(lines[index - 1].startswith("┌"))
            self.assertTrue(lines[index + 1].startswith("├"))

    def test_open_threads_empty_state_is_rendered(self):
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 70))
        self.assertIn("OPEN THREADS  0", text)
        self.assertIn("nothing pending", text)

    def test_open_threads_populated_items_stay_in_their_section(self):
        agentdeck.add_note("acme", "pause ai call assistants")
        agentdeck.add_note("acme", "rerun the curl check Monday")
        agentdeck.close_note("acme", "L1")
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 70))
        self.assertIn("OPEN THREADS  1", text)
        self.assertIn("○ L2 · rerun the curl check Monday", text)
        self.assertIn("✓ L1 · pause ai call assistants", text)
        self.assertLess(text.index("OPEN THREADS"), text.index("ACTIVE CHANGES"))

    def test_active_and_completed_change_groups_keep_outer_frame_without_inner_cards(self):
        for change, body in (("active", "- [ ] 1 next\n"), ("completed", "- [x] 1 done\n")):
            path = self.repos / "api" / "openspec" / "changes" / change
            path.mkdir(parents=True)
            (path / "tasks.md").write_text(body)
        lines = agentdeck.strip_ansi(agentdeck.render_board("acme", 70)).splitlines()
        text = "\n".join(lines)
        active = text.index("ACTIVE CHANGES  1")
        completed = text.index("COMPLETED CHANGES  1")
        active_text = text[active:completed]
        completed_text = text[completed:]
        self.assertIn("┌", text[:active])
        self.assertIn("├", active_text)
        self.assertIn("└", active_text)
        self.assertIn("├", completed_text)
        self.assertIn("└", completed_text)
        self.assertIn("next:", active_text)
        self.assertNotIn("│ ┌", active_text)
        self.assertNotIn("│ └", active_text)
        self.assertNotIn("│ ┌", completed_text)
        self.assertNotIn("│ └", completed_text)
        self.assertIn("- api / active", text)
        self.assertIn("- api / completed", text)

    def test_change_rows_keep_separator_and_complete_progress_counter(self):
        for change, body in (("active-change", "- [ ] 1 next\n- [ ] 2 later\n- [ ] 3 last\n- [ ] 4 final\n"),
                             ("completed-change", "- [x] 1 done\n- [x] 2 done\n- [x] 3 done\n- [x] 4 done\n")):
            path = self.repos / "api" / "openspec" / "changes" / change
            path.mkdir(parents=True)
            (path / "tasks.md").write_text(body)
        for width in (70, 24):
            text = agentdeck.strip_ansi(agentdeck.render_board("acme", width))
            self.assertIn("0/4", text)
            self.assertIn("4/4", text)
            self.assertTrue(all(len(line) <= width for line in text.splitlines()), (width, text))
        text = agentdeck.strip_ansi(agentdeck.render_board("acme", 70))
        self.assertIn("api / active-change", text)
        self.assertIn("api / completed-change", text)

    def test_long_waiting_card_title_stays_inside_narrow_board(self):
        agentdeck.add_wait("acme", "approve " + "very-long-change-name " * 8)
        lines = agentdeck.strip_ansi(agentdeck.render_board("acme", 30)).splitlines()
        self.assertTrue(all(len(line) <= 30 for line in lines), lines)
        self.assertIn("1 yes", "\n".join(lines))

    def test_status_bar_theme_keeps_exit_red_and_badge_distinct(self):
        launcher = (HERE.parent / "bin" / "agentdeck").read_text()
        self.assertIn("bg=#DC2626,fg=#FFFFFF,bold", launcher)
        self.assertIn("bg=#1E293B,fg=#FFFFFF,bold", launcher)

    def test_status_bar(self):
        (self.client / "state" / "mcp.json").write_text(json.dumps(
            {"ts": 9e12, "servers": {"atlassian": "ok", "claude.ai Slack": "down"}}))
        agentdeck.add_wait("acme", "x")
        s = agentdeck.strip_tmux(agentdeck.render_status("acme"))
        self.assertIn("atlassian ok", s)
        self.assertIn("slack down", s)
        self.assertNotIn("superpowers", s)
        self.assertNotIn("datadog", s)
        self.assertIn("1 waiting", s)
        self.assertEqual(agentdeck.short_name("plugin:slack:slack"), "slack")

    def test_parse_mcp_list(self):
        out = ("Checking MCP server health...\n\n"
               "atlassian: https://mcp.atlassian.com/v2/mcp (HTTP) - \u2714 Connected\n"
               "claude.ai Slack: https://x (HTTP) - ! Needs authentication\n"
               "datadog: https://y (HTTP) - \u2718 Failed to connect\n")
        self.assertEqual(agentdeck.parse_mcp_list(out),
                         {"atlassian": "ok", "claude.ai Slack": "auth", "datadog": "down"})

def usage_line(mid, model="claude-sonnet-4-5", inp=0, cw=0, cr=0, out=0, **extra):
    msg = {"id": mid, "model": model, "role": "assistant",
           "usage": {"input_tokens": inp, "cache_creation_input_tokens": cw,
                     "cache_read_input_tokens": cr, "output_tokens": out}}
    if mid is None:
        del msg["id"]
    return json.dumps(dict({"type": "assistant", "message": msg}, **extra))


class UsageCollectTest(Base):
    def setUp(self):
        super().setUp()
        self.claude = self.root / "claude"
        self.claude.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.claude)

    def tearDown(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        super().tearDown()

    def transcript(self, name, lines):
        p = self.root / name
        p.write_text("\n".join(lines) + "\n")
        return p

    def test_stop_event_keeps_harness_transcript_path(self):
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1", "agent_type": "build"})
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                             "agent_transcript_path": "/tmp/t/agent-a1.jsonl",
                             "last_assistant_message": "RESULT: done - ok"})
        stops = [e for e in agentdeck.read_events("acme") if e["type"] == "stop" and e["agent"] == "a1"]
        self.assertEqual(stops[-1]["agent_transcript_path"], "/tmp/t/agent-a1.jsonl")

    def test_stop_event_without_path_has_no_path_field(self):
        run_hook(self.root, {"hook_event_name": "SubagentStart", "agent_id": "a1"})
        run_hook(self.root, {"hook_event_name": "SubagentStop", "agent_id": "a1",
                             "last_assistant_message": "RESULT: done - ok"})
        stop = [e for e in agentdeck.read_events("acme") if e["type"] == "stop"][-1]
        self.assertNotIn("agent_transcript_path", stop)

    def test_transcript_found_by_session_id_when_no_path_recorded(self):
        d = self.claude / "projects" / "x" / "s9" / "subagents"
        d.mkdir(parents=True)
        (d / "agent-a2.jsonl").write_text(usage_line("m1", inp=5, out=7) + "\n")
        agentdeck.append("acme", {"type": "start", "agent": "a2", "agent_type": "build", "session_id": "s9"})
        self.assertEqual(agentdeck.locate_transcript("a2", "s9"), str(d / "agent-a2.jsonl"))
        self.assertEqual(agentdeck.collect_usage("acme"), {"a2": {"claude-sonnet-4-5": 12}})

    def test_recorded_path_wins_over_located(self):
        d = self.claude / "projects" / "x" / "s9" / "subagents"
        d.mkdir(parents=True)
        (d / "agent-a3.jsonl").write_text(usage_line("m1", out=1) + "\n")
        rec = self.transcript("rec.jsonl", [usage_line("m1", model="claude-opus-4-1", out=9)])
        agentdeck.append("acme", {"type": "start", "agent": "a3", "session_id": "s9"})
        agentdeck.append("acme", {"type": "stop", "agent": "a3", "agent_transcript_path": str(rec)})
        self.assertEqual(agentdeck.collect_usage("acme"), {"a3": {"claude-opus-4-1": 9}})

    def test_repeated_message_lines_count_once(self):
        m1 = usage_line("m1", inp=2, cw=100, cr=50, out=10)
        t = self.transcript("t.jsonl", [m1, m1, m1, usage_line("m2", inp=1, out=5),
                                        json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}})])
        self.assertEqual(agentdeck.read_transcript_usage(t), {"claude-sonnet-4-5": 168})

    def test_tokens_split_per_model(self):
        t = self.transcript("t.jsonl", [usage_line("m1", out=10),
                                        usage_line("m2", model="claude-haiku-4-5", inp=3)])
        self.assertEqual(agentdeck.read_transcript_usage(t),
                         {"claude-sonnet-4-5": 10, "claude-haiku-4-5": 3})

    def test_id_fallbacks_request_id_then_line(self):
        t = self.transcript("t.jsonl", [usage_line(None, out=4, requestId="r1"),
                                        usage_line(None, out=4, requestId="r1"),
                                        usage_line(None, out=6), usage_line(None, out=7)])
        self.assertEqual(agentdeck.read_transcript_usage(t), {"claude-sonnet-4-5": 17})

    def test_malformed_lines_are_skipped(self):
        t = self.transcript("t.jsonl", ["{not json", "[1, 2]", json.dumps({"message": "x"}),
                                        json.dumps({"message": {"id": "z", "usage": {"input_tokens": "lots"}}}),
                                        usage_line("m1", inp=5, out=15)])
        self.assertEqual(agentdeck.read_transcript_usage(t), {"claude-sonnet-4-5": 20})

    def test_missing_transcript_means_unknown_usage(self):
        agentdeck.append("acme", {"type": "start", "agent": "copilot-1", "agent_type": "qa"})
        agentdeck.append("acme", {"type": "start", "agent": "a4", "agent_type": "qa", "session_id": "s1"})
        agentdeck.append("acme", {"type": "stop", "agent": "a5", "agent_transcript_path": str(self.root / "gone")})
        self.assertEqual(agentdeck.collect_usage("acme"), {"copilot-1": None, "a4": None, "a5": None})

    def test_unchanged_transcript_is_not_reread(self):
        t = self.transcript("t.jsonl", [usage_line("m1", out=10)])
        agentdeck.append("acme", {"type": "stop", "agent": "a1", "agent_transcript_path": str(t)})
        first = agentdeck.collect_usage("acme")
        self.assertTrue((self.client / "state" / "usage.json").exists())
        with patch.object(agentdeck, "read_transcript_usage", wraps=agentdeck.read_transcript_usage) as rd:
            again = agentdeck.collect_usage("acme")
        rd.assert_not_called()
        self.assertEqual(first, again)
        self.assertEqual(again, {"a1": {"claude-sonnet-4-5": 10}})

    def test_grown_transcript_is_reread(self):
        t = self.transcript("t.jsonl", [usage_line("m1", out=10)])
        agentdeck.append("acme", {"type": "stop", "agent": "a1", "agent_transcript_path": str(t)})
        agentdeck.collect_usage("acme")
        with open(t, "a") as f:
            f.write(usage_line("m2", inp=5) + "\n")
        self.assertEqual(agentdeck.collect_usage("acme"), {"a1": {"claude-sonnet-4-5": 15}})

    def test_deleted_transcript_keeps_cached_totals(self):
        t = self.transcript("t.jsonl", [usage_line("m1", out=10)])
        agentdeck.append("acme", {"type": "stop", "agent": "a1", "agent_transcript_path": str(t)})
        self.assertEqual(agentdeck.collect_usage("acme"), {"a1": {"claude-sonnet-4-5": 10}})
        t.unlink()
        self.assertEqual(agentdeck.collect_usage("acme"), {"a1": {"claude-sonnet-4-5": 10}})
        cache = {str(t): {"size": 1, "mtime": 1, "tokens_by_model": {"m": 3}}}
        self.assertEqual(agentdeck.transcript_tokens(str(t), cache), {"m": 3})
        self.assertIsNone(agentdeck.transcript_tokens(str(t), {}))

    def test_corrupt_or_deleted_cache_costs_only_a_reread(self):
        t = self.transcript("t.jsonl", [usage_line("m1", out=10)])
        agentdeck.append("acme", {"type": "stop", "agent": "a1", "agent_transcript_path": str(t)})
        cache = self.client / "state" / "usage.json"
        cache.write_text("{broken")
        self.assertEqual(agentdeck.collect_usage("acme"), {"a1": {"claude-sonnet-4-5": 10}})
        cache.unlink()
        self.assertEqual(agentdeck.collect_usage("acme"), {"a1": {"claude-sonnet-4-5": 10}})


class UsageBase(Base):
    DAY = 86400

    def setUp(self):
        super().setUp()
        self.claude = self.root / "claude"
        self.claude.mkdir()
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.claude)
        self.now = time.time()

    def tearDown(self):
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        super().tearDown()

    def run_agent(self, aid, agent_type="", tokens=None, model="claude-sonnet-4-5", age_days=0, parent=None):
        """Start (and stop) a subagent; tokens=None leaves it without a transcript."""
        ts = self.now - age_days * self.DAY
        if parent:
            agentdeck.append("acme", {"type": "sublaunch", "parent": parent, "description": "h", "ts": ts})
        start = {"type": "start", "agent": aid, "ts": ts}
        if agent_type:
            start["agent_type"] = agent_type
        agentdeck.append("acme", start)
        if tokens is not None:
            t = self.root / ("%s.jsonl" % aid)
            t.write_text(usage_line("m-" + aid, model=model, out=tokens) + "\n")
            return t
        return None

    def stop(self, aid, transcript=None, ts=None):
        e = {"type": "stop", "agent": aid, "kind": "done", "ok": True, "ts": ts or self.now}
        if transcript:
            e["agent_transcript_path"] = str(transcript)
        agentdeck.append("acme", e)

    def agg(self, **kw):
        return agentdeck.aggregate_usage("acme", now=self.now, **kw)


class UsageAggregateTest(UsageBase):
    def test_helper_usage_rolls_up_to_the_members_group(self):
        d1 = self.run_agent("d1", "design", tokens=1000)
        h1 = self.run_agent("h1", tokens=500, parent="d1")
        self.stop("h1", h1)
        self.stop("d1", d1)
        g = self.agg()["groups"]
        self.assertEqual(g["design"]["tokens"], 1500)
        self.assertEqual(g["design"]["runs"], 1)
        self.assertNotIn("other", g)

    def test_ungrouped_subagent_lands_in_other(self):
        t = self.run_agent("g1", "general-purpose", tokens=300)
        self.stop("g1", t)
        g = self.agg()["groups"]
        self.assertEqual(g["other"]["tokens"], 300)
        self.assertEqual(g["other"]["runs"], 1)

    def test_every_team_listed_in_order_other_only_with_runs(self):
        out = self.agg()
        self.assertEqual(list(out["groups"]), list(agentdeck.TEAMS))
        self.assertEqual(out["total"], 0)
        for row in out["groups"].values():
            self.assertEqual((row["runs"], row["share"], row["tokens"], row["family"]), (0, 0, None, None))
        self.assertEqual(out["days"], 30)

    def test_shares_of_the_total(self):
        for aid, role, n in (("b1", "build", 600), ("r1", "review", 300), ("d1", "design", 100)):
            self.stop(aid, self.run_agent(aid, role, tokens=n))
        out = self.agg()
        g = out["groups"]
        self.assertEqual(out["total"], 1000)
        self.assertEqual((g["build"]["share"], g["review"]["share"], g["design"]["share"]), (60, 30, 10))
        self.assertEqual(g["qa"]["share"], 0)

    def test_unknown_tokens_excluded_from_both_sides(self):
        self.stop("b1", self.run_agent("b1", "build", tokens=400))
        self.run_agent("copilot-1", "qa")
        self.run_agent("q2", "qa")
        g = self.agg()["groups"]
        self.assertEqual(self.agg()["total"], 400)
        self.assertEqual(g["build"]["share"], 100)
        self.assertEqual((g["qa"]["runs"], g["qa"]["tokens"], g["qa"]["share"]), (2, None, 0))

    def test_old_runs_fall_outside_the_default_window(self):
        self.stop("b1", self.run_agent("b1", "build", tokens=50, age_days=40), ts=self.now - 40 * self.DAY)
        self.stop("b2", self.run_agent("b2", "build", tokens=10))
        g = self.agg()["groups"]
        self.assertEqual((g["build"]["runs"], g["build"]["tokens"]), (1, 10))
        g = self.agg(days=0)["groups"]
        self.assertEqual((g["build"]["runs"], g["build"]["tokens"]), (2, 60))
        self.assertEqual(self.agg(days=60)["groups"]["build"]["runs"], 2)

    def test_dominant_model_family(self):
        self.stop("r1", self.run_agent("r1", "review", tokens=700, model="claude-sonnet-4-5"))
        self.stop("r2", self.run_agent("r2", "review", tokens=200, model="claude-opus-4-1"))
        self.stop("x1", self.run_agent("x1", "triage", tokens=5, model="gpt-5"))
        g = self.agg()["groups"]
        self.assertEqual(g["review"]["family"], "sonnet")
        self.assertEqual(g["triage"]["family"], "gpt-5")
        self.assertEqual(agentdeck.model_family("claude-haiku-4-5-20251001"), "haiku")

    def test_frontmatter_helper_and_group_models(self):
        meta, body = agentdeck.read_frontmatter("---\nname: x\nmodel: opus\n---\n# Body\n")
        self.assertEqual(meta, {"name": "x", "model": "opus"})
        self.assertEqual(body, "# Body\n")
        self.assertEqual(agentdeck.read_frontmatter("no header"), ({}, "no header"))
        models = agentdeck.group_models({"review": "opus", "triage": "default"})
        self.assertEqual(list(models), list(agentdeck.TEAMS))
        self.assertEqual((models["review"], models["triage"], models["build"]), ("opus", "inherit", "inherit"))



class UsageDashboardTest(UsageBase):
    def models(self, **configured):
        return agentdeck.group_models(configured)

    def render(self, width=100, models=None, **kw):
        text = agentdeck.render_usage("acme", width, now=self.now, models=models or self.models(), **kw)
        return agentdeck.strip_ansi(text).splitlines()

    def row(self, lines, group):
        return next(ln for ln in lines if ln.startswith(group + " \u00b7 "))

    def cli(self, *args):
        env = dict(os.environ, AGENTDECK_ROOT=str(self.root), COLUMNS="100")
        return subprocess.run(ad("usage", "acme", *args),
                              capture_output=True, text=True, env=env)

    def test_row_format(self):
        b = self.run_agent("b0", "build", tokens=1200000)
        self.stop("b0", b)
        for i in range(1, 5):
            self.run_agent("b%d" % i, "build")
        self.stop("r1", self.run_agent("r1", "review", tokens=2329412))
        lines = self.render(models=self.models(build="sonnet"))
        row = self.row(lines, "build")
        self.assertTrue(row.startswith("build \u00b7 sonnet \u00b7 34% ###....... \u00b7 "), row)
        self.assertIn("1.2M tokens", row)
        self.assertIn("5 runs", row)
        self.assertTrue(lines[0].startswith("GROUP USAGE \u00b7 last 30 days \u00b7 3.5M tokens"), lines[0])

    def test_one_row_per_team_in_order_other_only_with_runs(self):
        lines = self.render()
        rows = lines[1:]
        self.assertEqual([r.split(" \u00b7 ")[0] for r in rows], list(agentdeck.TEAMS))
        self.assertTrue(self.row(lines, "triage").endswith("\u00b7 no runs"))
        self.stop("g1", self.run_agent("g1", "general-purpose", tokens=3))
        rows = self.render()[1:]
        self.assertEqual([r.split(" \u00b7 ")[0] for r in rows], list(agentdeck.TEAMS) + ["other"])

    def test_unknown_tokens(self):
        self.run_agent("copilot-1", "qa")
        self.run_agent("q2", "qa")
        row = self.row(self.render(), "qa")
        self.assertTrue(row.startswith("qa \u00b7 "))
        self.assertIn("\u00b7 n/a \u00b7", row)
        self.assertIn("2 runs", row)

    def test_narrow_pane(self):
        self.stop("r1", self.run_agent("r1", "review", tokens=735000))
        self.run_agent("q1", "qa")
        lines = self.render(width=40, models=self.models(review="opus"))
        self.assertEqual(len(lines), 1 + len(agentdeck.TEAMS))
        for ln in lines:
            self.assertLessEqual(len(ln), 40, ln)
        for ln, group in zip(lines[1:], agentdeck.TEAMS):
            self.assertTrue(ln.startswith(group + " \u00b7"), ln)

    def test_very_narrow_pane_keeps_share(self):
        self.stop("d1", self.run_agent("d1", "documentation", tokens=340, model="claude-sonnet-4-5"))
        self.stop("b1", self.run_agent("b1", "build", tokens=660))
        lines = self.render(width=36, models=self.models(documentation="haiku"))
        for ln in lines:
            self.assertLessEqual(len(ln), 36, ln)
        self.assertTrue(self.row(lines, "documentation").startswith("documentation \u00b7 34% \u00b7 haiku"),
                        self.row(lines, "documentation"))
        self.assertTrue(self.row(lines, "triage").startswith("triage \u00b7 0% \u00b7 inherit"))

    def test_one_day_window_is_singular(self):
        self.assertIn("last 1 day \u00b7", self.render(days=1)[0])
        self.assertIn("last 7 days \u00b7", self.render(days=7)[0])

    def test_other_row_model_is_mixed(self):
        self.stop("g1", self.run_agent("g1", "general-purpose", tokens=3))
        row = self.row(self.render(), "other")
        self.assertTrue(row.startswith("other \u00b7 mixed (ran sonnet) \u00b7"), row)

    def test_cli_days_equals_form(self):
        self.stop("b1", self.run_agent("b1", "build", tokens=50, age_days=10), ts=self.now - 10 * self.DAY)
        self.stop("b2", self.run_agent("b2", "build", tokens=10))
        p = self.cli("--once", "--days=7")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = agentdeck.strip_ansi(p.stdout).splitlines()
        self.assertIn("last 7 days", out[0])
        self.assertIn("\u00b7 1 run", self.row(out, "build"))
        for bad in ("--days=", "--days=soon", "--days=-3"):
            p = self.cli("--once", bad)
            self.assertNotEqual(p.returncode, 0, bad)
            self.assertIn("usage: agentdeck.py usage <client> [--once] [--days N]", p.stdout + p.stderr)

    def test_configured_and_actual_model_differ(self):
        self.stop("r1", self.run_agent("r1", "review", tokens=100, model="claude-sonnet-4-5"))
        self.stop("b1", self.run_agent("b1", "build", tokens=100, model="claude-sonnet-4-5"))
        lines = self.render(models=self.models(review="opus", build="sonnet"))
        self.assertTrue(self.row(lines, "review").startswith("review \u00b7 opus (ran sonnet) \u00b7"))
        self.assertTrue(self.row(lines, "build").startswith("build \u00b7 sonnet \u00b7"))

    def test_group_with_no_model_configured(self):
        lines = self.render(models=self.models(review="opus"))
        self.assertTrue(self.row(lines, "triage").startswith("triage \u00b7 inherit \u00b7"))

    def test_compact_numbers(self):
        cases = {0: "0", 999: "999", 1000: "1.0K", 9949: "9.9K", 12345: "12K", 735000: "735K",
                 999999: "1.0M", 1200000: "1.2M", 25000000: "25M"}
        for n, want in cases.items():
            self.assertEqual(agentdeck.compact(n), want, n)

    def test_cli_once_and_days_window(self):
        self.stop("b1", self.run_agent("b1", "build", tokens=50, age_days=40), ts=self.now - 40 * self.DAY)
        self.stop("b2", self.run_agent("b2", "build", tokens=10))
        p = self.cli("--once")
        self.assertEqual(p.returncode, 0, p.stderr)
        out = agentdeck.strip_ansi(p.stdout)
        self.assertIn("last 30 days", out)
        self.assertIn("\u00b7 1 run", self.row(out.splitlines(), "build"))
        out = agentdeck.strip_ansi(self.cli("--once", "--days", "0").stdout)
        self.assertIn("all time", out.splitlines()[0])
        self.assertIn("2 runs", self.row(out.splitlines(), "build"))

    def test_bad_days_is_rejected(self):
        for bad in (["--days", "soon"], ["--days", "-3"], ["--days"]):
            p = self.cli("--once", *bad)
            self.assertNotEqual(p.returncode, 0, bad)
            self.assertIn("usage: agentdeck.py usage <client> [--once] [--days N]", p.stdout + p.stderr)

    def test_help_lists_usage(self):
        self.assertIn("agentdeck.py usage <client> [--once] [--days N]", agentdeck.__doc__)


class UsagePaneTest(unittest.TestCase):
    """bin/agentdeck opens a Usage pane; bin/update respawns exactly the launcher's panes."""

    @staticmethod
    def launcher_panes():
        import re
        text = (HERE.parent / "bin" / "agentdeck").read_text()
        panes = {}
        lines = text.splitlines()
        for i, line in enumerate(lines):
            m = re.search(r'split-window .*"\$AGENTDECK (\w+) \$client"', line)
            if m:
                t = re.search(r'select-pane -t "\$client:(1\.\d)" -T "([^"]+)"', lines[i + 1])
                panes[t.group(1)] = (m.group(1), t.group(2))
        return panes

    def test_launcher_opens_usage_pane(self):
        panes = self.launcher_panes()
        self.assertEqual(panes.get("1.5"), ("usage", "Usage"))
        self.assertEqual(panes.get("1.4"), ("book", "Lessons & Feedback"))
        text = (HERE.parent / "bin" / "agentdeck").read_text()
        self.assertIn('-t "$client:1.4" -c "$ws" "$AGENTDECK usage $client"', text)

    def test_update_respawns_exactly_launcher_panes(self):
        import re
        text = (HERE.parent / "bin" / "update").read_text()
        respawns = dict(re.findall(r'respawn-pane -k -t "\$c:(1\.\d)" "\$AGENTDECK (\w+) \$c"', text))
        launcher = {idx: cmd for idx, (cmd, _title) in self.launcher_panes().items()}
        self.assertEqual(respawns, launcher)
        self.assertEqual(len(re.findall(r"respawn-pane", text)), len(launcher))
        self.assertNotIn("stage", text)

    def test_update_adds_usage_pane_to_old_windows(self):
        text = (HERE.parent / "bin" / "update").read_text()
        launcher = (HERE.parent / "bin" / "agentdeck").read_text()
        self.assertIn('display -p -t "$c:1.5"', text)
        self.assertIn('split-window -v -l 50% -t "$c:1.4"', text)
        self.assertIn('select-pane -t "$c:1.5" -T "Usage"', text)
        self.assertIn('split-window -v -l 50% -t "$client:1.4"', launcher)

    def test_update_pane_reload_against_fake_tmux(self):
        """Run bin/update's reload block with a fake tmux: old windows get a split, new ones a respawn."""
        import re
        import tempfile
        text = (HERE.parent / "bin" / "update").read_text()
        block = re.search(r"\n(sessions=.*?\nfi)\n", text, re.S).group(1)
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "log"
            fake = Path(d) / "tmux"
            fake.write_text('#!/bin/bash\necho "$*" >> "%s"\n'
                            'case "$*" in\n'
                            '  *list-sessions*) echo old; echo new ;;\n'
                            '  *"display -p -t old:1.5"*) exit 1 ;;\n'
                            '  *"show-options -v -t old @agentdeck_flags"*) echo "--harness copilot" ;;\n'
                            'esac\nexit 0\n' % log)
            fake.chmod(0o755)
            script = ('say() { echo "$*"; }\nHOME_DIR=/x\nAGENTDECK="python3 /x/agentdeck.py"\n' + block
                      + '\necho "after: $AGENTDECK"\n')
            env = dict(os.environ, PATH="%s:%s" % (d, os.environ["PATH"]))
            p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            calls = log.read_text().splitlines()
        self.assertTrue(any("split-window -v -l 50% -t old:1.4" in c and "usage old" in c for c in calls), calls)
        self.assertIn("-L agentdeck select-pane -t old:1.5 -T Usage", calls)
        self.assertFalse(any("respawn-pane -k -t old:1.5" in c for c in calls), calls)
        self.assertTrue(any("respawn-pane -k -t new:1.5" in c and "usage new" in c for c in calls), calls)
        self.assertFalse(any("split-window" in c and "new:" in c for c in calls), calls)
        # Each window keeps the flags it was launched with.
        self.assertIn("-L agentdeck respawn-pane -k -t old:1.2 python3 /x/agentdeck.py --harness copilot sub_agents old", calls)
        self.assertIn("-L agentdeck respawn-pane -k -t new:1.2 python3 /x/agentdeck.py sub_agents new", calls)
        self.assertIn("after: python3 /x/agentdeck.py", p.stdout)

    def test_scripts_parse(self):
        p = subprocess.run(["bash", "-n", str(HERE.parent / "bin" / "agentdeck"),
                            str(HERE.parent / "bin" / "update")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


class UpdateSourceStepTest(unittest.TestCase):
    """bin/update step 1 fetches and merges only AgentDeck's own checkout, never an outer repo."""

    BREW = "brew upgrade antch57/tap/agentdeck"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com",
                        GIT_CEILING_DIRECTORIES=str(self.root))
        text = (HERE.parent / "bin" / "update").read_text()
        self.block = re.search(r"\n(# 1\. AgentDeck source.*?\nfi)\n", text, re.S).group(1)

    def git(self, cwd, *args):
        p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.strip()

    def repo_behind_origin(self, name):
        """A clone of a bare origin whose main is one commit ahead of it; returns (clone, origin head)."""
        origin = self.root / (name + "-origin.git")
        self.git(self.root, "init", "--quiet", "--bare", "-b", "main", str(origin))
        clone = self.root / name
        self.git(self.root, "clone", "--quiet", str(origin), str(clone))
        (clone / "file.txt").write_text("one\n")
        (clone / ".gitignore").write_text("Cellar/\n")
        self.git(clone, "add", "-A")
        self.git(clone, "commit", "--quiet", "-m", "one")
        self.git(clone, "push", "--quiet", "origin", "main")
        other = self.root / (name + "-other")
        self.git(self.root, "clone", "--quiet", str(origin), str(other))
        (other / "file.txt").write_text("two\n")
        self.git(other, "commit", "--quiet", "-am", "two")
        self.git(other, "push", "--quiet", "origin", "main")
        return clone, self.git(other, "rev-parse", "HEAD")

    def run_step(self, home_dir):
        script = ('say() { echo "  $*"; }\n'
                  'fail() { echo "update stopped: $*"; exit 1; }\n'
                  'HOME_DIR=%s\n' % shlex.quote(str(home_dir)) + self.block + "\n")
        return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=self.env)

    def assert_skipped(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotIn("update stopped", p.stdout)
        lines = [line for line in p.stdout.splitlines() if line.strip().startswith("source:")]
        self.assertEqual(len(lines), 1, p.stdout)
        self.assertIn(self.BREW, lines[0])

    def test_keg_inside_outer_repo_is_skipped_and_untouched(self):
        outer, _ahead = self.repo_behind_origin("homebrew")
        keg = outer / "Cellar" / "agentdeck" / "0.8.0" / "libexec"
        keg.mkdir(parents=True)
        fetch_head = outer / ".git" / "FETCH_HEAD"

        def snapshot():
            return (self.git(outer, "rev-parse", "HEAD"),
                    self.git(outer, "for-each-ref", "refs/remotes/origin/"),
                    fetch_head.read_bytes() if fetch_head.exists() else None)

        before = snapshot()
        p = self.run_step(keg)
        self.assertEqual(snapshot(), before, p.stdout + p.stderr)
        self.assert_skipped(p)

    def test_folder_without_git_is_skipped(self):
        plain = self.root / "plain" / "libexec"
        plain.mkdir(parents=True)
        self.assert_skipped(self.run_step(plain))

    def test_clean_checkout_behind_origin_fast_forwards(self):
        clone, ahead = self.repo_behind_origin("src")
        p = self.run_step(clone)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.git(clone, "rev-parse", "HEAD"), ahead)
        self.assertIn("source: updated to " + self.git(clone, "rev-parse", "--short", ahead), p.stdout)

    def test_checkout_with_local_changes_is_left_alone(self):
        clone, _ahead = self.repo_behind_origin("dirty")
        head = self.git(clone, "rev-parse", "HEAD")
        (clone / "file.txt").write_text("local work\n")
        p = self.run_step(clone)
        self.assertEqual(self.git(clone, "rev-parse", "HEAD"), head)
        self.assertEqual((clone / "file.txt").read_text(), "local work\n")
        self.assertIn("source: local changes detected; skipped automatic source update", p.stdout)


class LauncherNoSessionTest(Base):
    """bin/agentdeck fresh/restart must start the session when no tmux session or server exists."""

    def setUp(self):
        super().setUp()
        self.stub_dir = self.root / "stub-bin"
        self.stub_dir.mkdir()
        self.tmux_log = self.root / "tmux.log"
        stub = self.stub_dir / "tmux"
        # A stub tmux: logs every call, fails has-session and kill-session (nothing running).
        stub.write_text(
            "#!/usr/bin/env bash\n"
            'printf "%s\\n" "$*" >> "$TMUX_STUB_LOG"\n'
            'for a in "$@"; do case "$a" in has-session|kill-session) exit 1 ;; esac; done\n'
            "exit 0\n")
        stub.chmod(0o755)
        (self.root / "ws").mkdir(exist_ok=True)
        (self.client / "AGENT.md").write_text("# AgentDeck: acme\n")  # read by `agentdeck.py prompt`
        stamp = self.root / "update-stamp"
        stamp.write_text("fresh\n")
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"}
        self.env.update({
            "PATH": "%s:%s" % (self.stub_dir, os.environ.get("PATH", "")),
            "TMUX_STUB_LOG": str(self.tmux_log),
            "AGENTDECK_ROOT": str(self.root),
            "AGENTDECK_UPDATE_STAMP": str(stamp),
            "COPILOT_HOME": str(self.root / "copilot-home"),
            "TERM": "dumb",
        })

    def launcher_flags(self):
        """Isolating flags every launch gets, after the test's own."""
        return ["--config", str(self.global_config), "--workspaces", str(self.root / "ws-home")]

    def run_launcher(self, *args):
        launcher = HERE.parent / "bin" / "agentdeck"
        return subprocess.run([str(launcher), "acme", *args, *self.launcher_flags()], capture_output=True, text=True,
                              env=self.env, stdin=subprocess.DEVNULL, timeout=60, check=False)

    def new_session_lines(self):
        log = self.tmux_log.read_text() if self.tmux_log.exists() else ""
        return [line for line in log.splitlines() if " new-session " in " %s " % line]

    def test_fresh_starts_session_when_nothing_is_running(self):
        p = self.run_launcher("fresh")
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = self.new_session_lines()
        self.assertEqual(len(lines), 1, self.tmux_log.read_text() if self.tmux_log.exists() else "")
        self.assertIn("launch-head acme", lines[0])
        self.assertTrue(lines[0].rstrip().endswith("--fresh"), lines[0])
        self.assertIn("-L agentdeck", lines[0])

    def test_restart_starts_session_when_nothing_is_running(self):
        p = self.run_launcher("restart")
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = self.new_session_lines()
        self.assertEqual(len(lines), 1, self.tmux_log.read_text() if self.tmux_log.exists() else "")
        self.assertIn("launch-head acme", lines[0])
        self.assertNotIn("--fresh", lines[0])

    def test_harness_flag_reaches_every_pane(self):
        p = self.run_launcher("fresh", "--harness", "copilot")
        self.assertEqual(p.returncode, 0, p.stderr)
        log = self.tmux_log.read_text()
        start = self.new_session_lines()[0]
        tail = "".join(" " + shlex.quote(a) for a in self.launcher_flags())
        self.assertIn("agentdeck.py --harness copilot%s launch-head acme" % tail, start)
        self.assertNotIn("AGENTDECK_HARNESS", log)
        self.assertTrue(start.rstrip().endswith("--fresh"), start)
        panes = [l for l in log.splitlines() if " split-window " in " %s " % l]
        self.assertTrue(panes and all("agentdeck.py --harness copilot " in l for l in panes), log)
        self.assertTrue(any("agentdeck.py --harness copilot%s sub_agents acme" % tail in l for l in panes), log)
        self.assertIn("@agentdeck_harness copilot", log)
        self.assertIn("@agentdeck_flags --harness copilot", log)

    def test_short_harness_flags(self):
        p = self.run_launcher("--claude", "restart")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("agentdeck.py --claude --config ", self.new_session_lines()[0])
        self.assertIn(" launch-head acme", self.new_session_lines()[0])

    def test_any_settings_flag_reaches_every_pane(self):
        p = self.run_launcher("fresh", "--model", "design=opus", "--no-autopilot",
                              "--notifier-app=My App")
        self.assertEqual(p.returncode, 0, p.stderr)
        log = self.tmux_log.read_text()
        lines = [l for l in log.splitlines() if " split-window " in " %s " % l or " new-session " in " %s " % l]
        self.assertTrue(lines, log)
        for line in lines:
            self.assertIn("--model design=opus --no-autopilot --notifier-app=My\\ App ", line)

    def test_flags_reach_a_subcommand(self):
        p = self.run_launcher("harness", "--copilot")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), "copilot")

    def test_bad_flag_value_is_refused(self):
        p = self.run_launcher("--quiet-minutes", "soon")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("invalid quiet_minutes soon from --quiet-minutes", p.stderr)
        self.assertEqual(self.new_session_lines(), [])

    def test_bad_harness_name_is_refused(self):
        p = self.run_launcher("--harness", "rm -rf")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Unknown harness", p.stdout)
        self.assertEqual(self.new_session_lines(), [])


class HarnessFlagTest(Base):
    def test_flag_wins_over_the_settings_for_this_launch(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "claude"}))
        with agentdeck.cli_override(["--harness", "copilot"]):
            self.assertEqual(agentdeck.harness_name("acme"), "copilot")
            row = [r for r in agentdeck.effective_config("acme") if r[0] == "harness"][0]
        self.assertEqual(row[1:], ("copilot", "--harness"))

    def test_settings_apply_without_the_flag(self):
        (self.client / "agentdeck.settings.json").write_text(json.dumps({"harness": "copilot"}))
        self.assertEqual(agentdeck.harness_name("acme"), "copilot")

    def test_new_client_takes_the_flags_harness(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        with agentdeck.cli_override(["--copilot"]):
            agentdeck.init_client("fresh")
        self.assertFalse((self.root / "clients" / "fresh" / ".claude").exists())
        profile = json.loads((self.root / "clients" / "fresh" / "agentdeck.settings.json").read_text())
        self.assertEqual(profile["harness"], "copilot")


class StablePathTest(Base):
    """Generated script paths survive a Homebrew upgrade (Cellar -> opt)."""

    def fake_brew(self, link=True):
        prefix = self.root / "brew"
        libexec = prefix / "Cellar" / "agentdeck" / "9.9.9" / "libexec"
        libexec.mkdir(parents=True)
        script = libexec / "agentdeck.py"
        script.write_text("# fake\n")
        if link:
            (prefix / "opt").mkdir()
            (prefix / "opt" / "agentdeck").symlink_to(Path("..") / "Cellar" / "agentdeck" / "9.9.9")
        return prefix.resolve(), script.resolve()

    def test_cellar_path_maps_to_opt(self):
        prefix, script = self.fake_brew()
        self.assertEqual(agentdeck.agentdeck_script(script),
                         prefix / "opt" / "agentdeck" / "libexec" / "agentdeck.py")

    def test_cellar_path_without_opt_link_is_unchanged(self):
        prefix, script = self.fake_brew(link=False)
        self.assertEqual(agentdeck.agentdeck_script(script), script)

    def test_opt_link_to_other_version_is_unchanged(self):
        prefix, script = self.fake_brew(link=False)
        other = prefix / "Cellar" / "agentdeck" / "1.0.0" / "libexec"
        other.mkdir(parents=True)
        (other / "agentdeck.py").write_text("# other\n")
        (prefix / "opt").mkdir()
        (prefix / "opt" / "agentdeck").symlink_to(Path("..") / "Cellar" / "agentdeck" / "1.0.0")
        self.assertEqual(agentdeck.agentdeck_script(script), script)

    def test_checkout_path_is_unchanged(self):
        checkout = self.root / "agentdeck"
        checkout.mkdir()
        script = checkout / "agentdeck.py"
        script.write_text("# checkout\n")
        self.assertEqual(agentdeck.agentdeck_script(script), script.resolve())

    def test_default_is_this_checkout(self):
        self.assertEqual(agentdeck.agentdeck_script(), AGENTDECK.resolve())

    STABLE = Path("/stable-test-prefix/opt/agentdeck/libexec/agentdeck.py")

    def assert_stable(self, text):
        self.assertIn(str(self.STABLE), text)
        self.assertNotIn(str(AGENTDECK.resolve()), text)

    def test_hooks_permission_and_prompts_use_the_stable_path(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        ws_home = self.root / "workspaces"
        self.set_flags("--workspaces", str(ws_home))
        with patch.object(agentdeck, "agentdeck_script", return_value=self.STABLE):
            self.assert_stable(json.dumps(agentdeck.profile_hooks("acme")))
            home = self.root / "copilot-home"
            self.assert_stable(agentdeck.install_copilot_hooks(home).read_text())
            agentdeck.init_client("fresh")
            settings = json.loads(agentdeck.launch_settings("fresh").read_text())
            self.assertIn("Bash(python3 %s *)" % self.STABLE, settings["permissions"]["allow"])
            self.assert_stable(json.dumps(settings))
            self.assert_stable(agentdeck.role_prompt("fresh"))
            for agent in json.loads(agentdeck.agents_json("fresh")).values():
                self.assert_stable(agent["prompt"])
            with patch.object(agentdeck, "review_session_due", return_value=True):
                self.assert_stable(agentdeck.ledger_context("fresh"))

    def test_self_edit_detection_sees_both_roots(self):
        with patch.object(agentdeck, "agentdeck_script", return_value=self.STABLE):
            self.assertFalse(agentdeck.edits_agentdeck(
                "Bash", {"command": "python3 %s board acme" % self.STABLE}))
            self.assertTrue(agentdeck.edits_agentdeck(
                "Edit", {"file_path": "%s/agentdeck.py" % self.STABLE.parent}))
            self.assertTrue(agentdeck.edits_agentdeck(
                "Bash", {"command": "rm %s/AGENTDECK.md" % self.STABLE.parent}))
            root = AGENTDECK.resolve().parent
            self.assertFalse(agentdeck.edits_agentdeck(
                "Bash", {"command": "python3 %s/agentdeck.py board acme" % root}))
            self.assertTrue(agentdeck.edits_agentdeck("Edit", {"file_path": "%s/agentdeck.py" % root}))


class ThreadCliTest(Base):
    def run_cli(self, *args):
        return subprocess.run(
            ad(*args),
            capture_output=True,
            text=True,
            check=False,
            env=dict(os.environ),
        )

    def test_help_documents_thread_workflow(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("thread <client> save|list|close", result.stdout)
        self.assertNotIn("compatibility", result.stdout)

    def test_save_and_list_share_persistent_ledger_across_processes(self):
        saved = self.run_cli("thread", "acme", "save", "follow up on the API review")
        self.assertEqual(saved.returncode, 0)
        self.assertEqual(saved.stdout.strip(), "on the books as L1")
        self.assertEqual(saved.stderr, "")

        listed = self.run_cli("thread", "acme", "list")
        self.assertEqual(listed.returncode, 0)
        self.assertIn("L1", listed.stdout)
        self.assertIn("follow up on the API review", listed.stdout)
        events = [json.loads(line) for line in agentdeck.ledger_file("acme").read_text().splitlines()]
        self.assertEqual([event["type"] for event in events], ["note"])

    def test_close_workflow_removes_thread_from_subsequent_listing(self):
        self.run_cli("thread", "acme", "save", "finish the API review")
        closed = self.run_cli("thread", "acme", "close", "1")
        self.assertEqual(closed.returncode, 0)
        self.assertEqual(closed.stdout.strip(), "closed 1")

        listed = self.run_cli("thread", "acme", "list")
        self.assertEqual(listed.returncode, 0)
        self.assertNotIn("finish the API review", listed.stdout)
        self.assertIn("Open threads · acme", listed.stdout)

    def test_invalid_thread_commands_do_not_write_ledger_entries(self):
        missing_text = self.run_cli("thread", "acme", "save")
        unknown = self.run_cli("thread", "acme", "archive", "L1")
        for result in (missing_text, unknown):
            self.assertEqual(result.returncode, 1)
            self.assertIn("usage: agentdeck.py thread", result.stdout)
        self.assertFalse(agentdeck.ledger_file("acme").exists())

    def test_cli_saved_thread_reaches_session_context_and_board(self):
        self.run_cli("thread", "acme", "save", "carry this into the next session")
        context = agentdeck.ledger_context("acme")
        board = agentdeck.strip_ansi(agentdeck.render_board("acme", 100))
        self.assertIn("carry this into the next session", context)
        self.assertIn("○ L1 · carry this into the next session", board)

    def test_ledger_context_does_not_claim_removed_aliases(self):
        context = agentdeck.ledger_context("acme")
        self.assertIn("thread acme save", context)
        self.assertNotIn("compatibility alias", context)
        self.assertNotIn("`note`, `ledger`, and `close`", context)

    def test_cli_list_tolerates_malformed_historical_lines(self):
        ledger = agentdeck.ledger_file("acme")
        ledger.write_text("not json\n" + json.dumps({
            "type": "note", "text": "survives malformed history", "ts": time.time(),
        }) + "\n")
        listed = self.run_cli("thread", "acme", "list")
        self.assertEqual(listed.returncode, 0)
        self.assertIn("L1", listed.stdout)
        self.assertIn("survives malformed history", listed.stdout)


class ClientConfigTest(Base):
    """Models, plugins, skills and personality are set per client."""

    def set_profile(self, **extra):
        data = json.loads((self.client / "agentdeck.settings.json").read_text())
        data.update(extra)
        (self.client / "agentdeck.settings.json").write_text(json.dumps(data))

    def claude_command(self):
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        return agentdeck.harness_command("acme", prompt, fresh=True)

    def test_without_overrides_roles_use_the_repo_defaults(self):
        agents = json.loads(agentdeck.agents_json("acme"))
        defaults = agentdeck.repo_defaults()["models"]
        for role in agentdeck.TEAMS:
            self.assertEqual(agents[role]["model"], defaults[role])
        command = self.claude_command()
        self.assertEqual(command[command.index("--model") + 1], defaults["orchestrator"])

    def test_client_models_override_groups(self):
        self.set_profile(models={"build": "sonnet", "research": "claude-haiku-5-5"})
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertEqual(agents["build"]["model"], "sonnet")
        self.assertEqual(agents["research"]["model"], "claude-haiku-5-5")
        self.assertEqual(agents["design"]["model"], "opus")

    def test_default_clears_a_group_model(self):
        self.set_profile(models={"design": "default", "orchestrator": "default", "subagents": "default"})
        self.assertNotIn("model", json.loads(agentdeck.agents_json("acme"))["design"])
        self.assertNotIn("--model", self.claude_command())
        self.assertNotIn("env", json.loads(agentdeck.launch_settings("acme").read_text()))

    def test_orchestrator_model_is_passed_to_claude(self):
        self.set_profile(models={"orchestrator": "sonnet"})
        command = self.claude_command()
        self.assertEqual(command[command.index("--model") + 1], "sonnet")

    def test_global_settings_apply_but_nearer_layers_win(self):
        self.global_config.write_text(json.dumps({"models": {"orchestrator": "opus", "build": "haiku"}}))
        command = self.claude_command()
        self.assertEqual(command[command.index("--model") + 1], "opus")
        self.set_profile(models={"build": "sonnet"})
        self.assertEqual(json.loads(agentdeck.agents_json("acme"))["build"]["model"], "sonnet")
        ws = Path(agentdeck.workspace("acme"))
        (ws / "agentdeck.settings.json").write_text(json.dumps({"models": {"orchestrator": "haiku"}}))
        command = self.claude_command()
        self.assertEqual(command[command.index("--model") + 1], "haiku")

    def test_directory_files_walk_up_to_home_and_merge(self):
        home = self.root
        ws = Path(agentdeck.workspace("acme"))
        (home / "agentdeck.settings.json").write_text(json.dumps(
            {"style": "far", "quiet_minutes": 2, "models": {"qa": "haiku", "build": "haiku"}}))
        (ws / "agentdeck.settings.json").write_text(json.dumps(
            {"style": "conventional", "models": {"build": "sonnet"}}))
        with patch("agentdeck.Path.home", return_value=home):
            self.assertEqual(agentdeck.settings_files("acme"),
                             [ws / "agentdeck.settings.json", home / "agentdeck.settings.json"])
            self.assertEqual(agentdeck.setting("acme", "style"), "conventional")   # nearest wins
            self.assertEqual(agentdeck.setting("acme", "quiet_minutes"), 2)        # farther fills in
            self.assertEqual(agentdeck.client_model("acme", "build"), "sonnet")  # objects merge per key
            self.assertEqual(agentdeck.client_model("acme", "qa"), "haiku")
            self.assertEqual(agentdeck.client_model("acme", "design"), "opus")   # built-in

    def test_workspace_outside_home_reads_only_its_own_file(self):
        ws = Path(agentdeck.workspace("acme"))
        (ws.parent / "agentdeck.settings.json").write_text(json.dumps({"style": "nope"}))
        with patch("agentdeck.Path.home", return_value=self.root / "elsewhere"):
            self.assertEqual(agentdeck.settings_files("acme"), [])
            self.assertEqual(agentdeck.setting("acme", "style"), "conventional")

    def test_unknown_role_or_bad_value_is_a_clear_error(self):
        self.set_profile(models={"biuld": "opus"})
        with self.assertRaisesRegex(RuntimeError, "unknown role.*biuld"):
            agentdeck.agents_json("acme")
        self.set_profile(models={"build": 5})
        with self.assertRaisesRegex(RuntimeError, "invalid models.build 5 from acme profile: expected a model name"):
            agentdeck.agents_json("acme")
        self.set_profile(models={}, skills={"pdf": "maybe"})
        with self.assertRaisesRegex(RuntimeError, "invalid skills.pdf maybe from acme profile: expected one of"):
            agentdeck.launch_settings("acme")

    def test_launch_settings_layer_client_choices_over_its_claude_settings(self):
        (self.client / ".claude").mkdir()
        (self.client / ".claude" / "settings.json").write_text(json.dumps({
            "env": {"KEEP": "1"}, "enabledPlugins": {"a@m": True, "b@m": True},
            "hooks": {"SessionStart": []}}))
        self.set_profile(models={"subagents": "haiku"}, plugins={"b@m": False}, skills={"pdf": "off"})
        with patch.object(agentdeck, "installed_plugins", return_value={"a@m", "b@m", "other@m"}):
            command = self.claude_command()
        path = Path(command[command.index("--settings") + 1])
        self.assertEqual(path, self.client / "state" / "claude-settings.json")
        data = json.loads(path.read_text())
        self.assertEqual(data["env"], {"KEEP": "1", "CLAUDE_CODE_SUBAGENT_MODEL": "haiku"})
        self.assertEqual(data["enabledPlugins"], {"a@m": True, "b@m": False, "other@m": False})
        self.assertEqual(data["skillOverrides"], {"pdf": "off"})
        self.assertEqual(data["hooks"], agentdeck.profile_hooks("acme"))

    def test_superpowers_stays_out_of_the_session_even_if_claude_settings_enable_it(self):
        (self.client / ".claude").mkdir()
        (self.client / ".claude" / "settings.json").write_text(json.dumps(
            {"enabledPlugins": {"superpowers@claude-plugins-official": True}}))
        with patch.object(agentdeck, "installed_plugins", return_value=set()):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertFalse(data["enabledPlugins"]["superpowers@claude-plugins-official"])
        self.set_profile(plugins={"superpowers@claude-plugins-official": True})  # explicit opt-in
        with patch.object(agentdeck, "installed_plugins", return_value=set()):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertTrue(data["enabledPlugins"]["superpowers@claude-plugins-official"])

    def test_groups_read_superpowers_skills_from_disk(self):
        root = self.root / "sp"
        for skill in ("brainstorming", "test-driven-development", "verification-before-completion",
                      "requesting-code-review"):
            (root / "skills" / skill).mkdir(parents=True)
            (root / "skills" / skill / "SKILL.md").write_text("x")
        with patch.object(agentdeck, "plugin_install_path", return_value=root):
            agents = json.loads(agentdeck.agents_json("acme"))
        for role, skill in (("build", "test-driven-development"), ("design", "brainstorming"),
                            ("review", "requesting-code-review")):
            self.assertIn("read `%s`" % (root / "skills" / skill / "SKILL.md"), agents[role]["prompt"])
        for agent in agents.values():
            self.assertNotIn("{skill:", agent["prompt"])

    def test_groups_may_read_skill_files_without_a_prompt(self):
        (self.client / ".claude").mkdir()
        (self.client / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"allow": ["Bash(git status*)"]}}))
        root = self.root / "sp"
        (root / "skills").mkdir(parents=True)
        with patch.object(agentdeck, "plugin_install_path", return_value=root), \
                patch.object(agentdeck, "installed_plugins", return_value=set()):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertEqual(data["permissions"]["allow"], ["Bash(git status*)",
                                                        "Bash(python3 %s *)" % agentdeck.agentdeck_script(),
                                                        "Read(%s/skills/**)" % root])

    def test_missing_skill_is_reported_not_invented(self):
        with patch.object(agentdeck, "plugin_install_path", return_value=None):
            prompt = json.loads(agentdeck.agents_json("acme"))["build"]["prompt"]
        self.assertIn("`test-driven-development` skill (not available here", prompt)
        self.set_profile(subagent_plugins=[])
        prompt = json.loads(agentdeck.agents_json("acme"))["build"]["prompt"]
        self.assertIn("not available here", prompt)

    def test_launch_settings_work_without_a_claude_settings_file(self):
        with patch.object(agentdeck, "installed_plugins", return_value={"x@m"}), \
                patch.object(agentdeck, "plugin_install_path", return_value=None):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertEqual(data.pop("hooks"), agentdeck.profile_hooks("acme"))
        self.assertEqual(data.pop("permissions"), {"allow": ["Bash(python3 %s *)" % agentdeck.agentdeck_script()]})
        self.assertEqual(data, {"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"},
                                "enabledPlugins": {"x@m": False}})

    def test_client_can_keep_all_its_installed_plugins(self):
        self.set_profile(plugins={"*": True})
        with patch.object(agentdeck, "installed_plugins", return_value={"a@m"}):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertEqual(data["enabledPlugins"], {"a@m": True})

    def test_new_claude_client_gets_an_empty_workspace_settings_file(self):
        agentdeck.init_client("fresh")
        ws_file = Path(agentdeck.workspace("fresh")) / "agentdeck.settings.json"
        self.assertEqual(json.loads(ws_file.read_text()), {"models": {}, "plugins": {}, "skills": {}})
        profile = agentdeck.config("fresh")
        for key in ("models", "plugins", "skills", "style", "quiet_minutes", "personality"):
            self.assertNotIn(key, profile)
        self.assertEqual(agentdeck.client_model("fresh", "orchestrator"), "sonnet")
        self.assertEqual(agentdeck.setting("fresh", "style"), "conventional")
        settings = json.loads((self.root / "clients" / "fresh" / ".claude" / "settings.json").read_text())
        self.assertNotIn("enabledPlugins", settings)

    def test_a_better_default_reaches_existing_clients(self):
        better = dict(agentdeck.repo_defaults(), quiet_minutes=3)
        better["models"] = dict(better["models"], build="sonnet")
        with patch.object(agentdeck, "repo_defaults", return_value=better):
            self.assertEqual(agentdeck.quiet_limit("acme"), 180)
            self.assertEqual(agentdeck.client_model("acme", "build"), "sonnet")

    def test_built_in_defaults_are_complete_and_valid(self):
        d = agentdeck.repo_defaults()
        self.assertEqual(set(d["models"]), set(agentdeck.MODEL_ROLES) | set(agentdeck.TEAMS))
        self.assertTrue(all(v in ("opus", "sonnet", "haiku") for v in d["models"].values()))
        self.assertEqual(d["plugins"], {"*": False})
        self.assertEqual(d["subagent_plugins"], ["superpowers"])
        agentdeck.style_path(d["style"])
        agentdeck.personality_path(d["personality"])
        self.assertFalse((Path(agentdeck.__file__).resolve().parent / "defaults.json").exists())

    def test_effective_config_says_where_each_comes_from(self):
        self.global_config.write_text(json.dumps({"personality": "focused", "models": {"qa": "haiku"}}))
        self.set_profile(models={"orchestrator": "opus", "review": "default"})
        models = agentdeck.effective_models("acme")
        self.assertEqual(models["orchestrator"], ("opus", "acme profile"))
        self.assertEqual(models["review"], ("Claude default", "acme profile"))
        self.assertEqual(models["qa"], ("haiku", "global " + str(self.global_config)))
        self.assertEqual(models["design"], ("opus", "built-in"))
        rows = {k: (v, src) for k, v, src in agentdeck.effective_config("acme")}
        self.assertEqual(rows["personality"], ("focused", "global " + str(self.global_config)))
        self.assertEqual(rows["style"], ("conventional", "built-in"))
        self.assertEqual(rows["plugins.*"], (False, "built-in"))

    def test_usage_pane_shows_the_clients_models(self):
        self.set_profile(models={"build": "sonnet", "review": "default"})
        models = agentdeck.client_group_models("acme")
        self.assertEqual(models["build"], "sonnet")
        self.assertEqual(models["review"], "inherit")
        self.assertEqual(models["design"], "opus")

    def test_client_personality_beats_global_but_not_the_flag(self):
        self.global_config.write_text(json.dumps({"personality": "playful"}))
        self.set_profile(personality="focused")
        self.assertEqual(agentdeck.personality_name("acme"), "focused")
        self.assertEqual(agentdeck.personality_name(), "playful")
        with agentdeck.cli_override(["--personality", "default"]):
            self.assertEqual(agentdeck.personality_name("acme"), "default")


class SettingsFlagsTest(Base):
    """Every schema setting is a flag; a flag beats every settings file."""

    def set_profile(self, **extra):
        data = json.loads((self.client / "agentdeck.settings.json").read_text())
        data.update(extra)
        (self.client / "agentdeck.settings.json").write_text(json.dumps(data))

    def rows(self):
        return {key: (value, source) for key, value, source in agentdeck.effective_config("acme")}

    def run_cli(self, *args):
        return subprocess.run(ad(*args),
                              capture_output=True, text=True)

    def test_every_schema_key_has_a_unique_flag(self):
        keys = [e["key"] for e in agentdeck.SETTINGS_SCHEMA]
        flags = [e["flag"] for e in agentdeck.SETTINGS_SCHEMA if e["flag"]]   # the guard's keys have none
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(flags), len(set(flags)))
        for key in ("harness", "harness_command", "personality", "style", "quiet_minutes",
                    "desktop_notifications", "notifier_app", "autopilot", "subagent_plugins",
                    "models", "plugins", "skills", "home", "workspaces", "workspace"):
            self.assertIn(key, keys)
        for e in agentdeck.SETTINGS_SCHEMA:
            if e["key"] in agentdeck.BUILTIN_DEFAULTS and not e["type"].startswith("map:"):
                self.assertEqual(e["default"], agentdeck.BUILTIN_DEFAULTS[e["key"]], e["key"])

    def test_a_flag_overrides_every_file(self):
        self.global_config.write_text(json.dumps({"personality": "default"}))
        self.set_profile(personality="calm")
        self.assertEqual(agentdeck.personality_name("acme"), "calm")
        with agentdeck.cli_override(["--personality", "terse"]):
            self.assertEqual(agentdeck.personality_name("acme"), "terse")
            self.assertEqual(self.rows()["personality"], ("terse", "--personality"))
        self.assertEqual(agentdeck.personality_name("acme"), "calm")  # override is restored
        out = self.run_cli("--personality", "terse", "config", "acme")
        self.assertEqual(out.returncode, 0, out.stderr)
        line = next(l for l in out.stdout.splitlines() if l.startswith("personality "))
        self.assertEqual(line.split()[1:], ["terse", "--personality"])

    def test_nearest_layer_wins_per_key(self):
        self.global_config.write_text(json.dumps({"models": {"build": "sonnet"}}))
        self.set_profile(models={"review": "opus"})
        rows = self.rows()
        self.assertEqual(rows["models.build"], ("sonnet", "global " + str(self.global_config)))
        self.assertEqual(rows["models.review"], ("opus", "acme profile"))

    def test_repeatable_object_flag(self):
        self.global_config.write_text(json.dumps({"models": {"build": "sonnet", "qa": "haiku"}}))
        with agentdeck.cli_override(["--model", "build=opus", "--model", "triage=haiku"]):
            self.assertEqual(agentdeck.client_model("acme", "build"), "opus")
            self.assertEqual(agentdeck.client_model("acme", "triage"), "haiku")
            rows = self.rows()
            self.assertEqual(rows["models.build"], ("opus", "--model"))
            self.assertEqual(rows["models.qa"], ("haiku", "global " + str(self.global_config)))
            self.assertEqual(rows["models.design"], ("opus", "built-in"))

    def test_negated_boolean(self):
        self.global_config.write_text(json.dumps({"autopilot": True}))
        with agentdeck.cli_override(["--no-autopilot"]):
            self.assertIs(agentdeck.setting("acme", "autopilot"), False)
            self.assertEqual(self.rows()["autopilot"], (False, "--no-autopilot"))
        with agentdeck.cli_override(["--autopilot"]):
            self.assertIs(agentdeck.setting("acme", "autopilot"), True)

    def test_harness_shortcuts_and_value_forms(self):
        with agentdeck.cli_override(["--copilot"]):
            self.assertEqual(agentdeck.harness_name("acme"), "copilot")
        with agentdeck.cli_override(["--quiet-minutes=7", "--subagent-plugins", "a,b"]):
            self.assertEqual(agentdeck.setting("acme", "quiet_minutes"), 7)
            self.assertEqual(agentdeck.setting("acme", "subagent_plugins"), ["a", "b"])

    def test_flags_stop_at_the_subcommand(self):
        values, sources, rest = agentdeck.parse_cli_flags(
            ["--style", "far", "note", "acme", "--personality", "x"])
        self.assertEqual(values, {"style": "far"})
        self.assertEqual(rest, ["note", "acme", "--personality", "x"])

    def test_unknown_flag_and_missing_value_are_errors(self):
        with self.assertRaisesRegex(RuntimeError, "unknown flag --nope"):
            agentdeck.parse_cli_flags(["--nope"])
        with self.assertRaisesRegex(RuntimeError, "--style needs a value"):
            agentdeck.parse_cli_flags(["--style"])
        out = self.run_cli("--nope", "clients")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("unknown flag --nope", out.stderr)

    def test_boolean_flag_rejects_an_inline_value(self):
        for arg in ("--autopilot=false", "--autopilot=true"):
            with self.assertRaisesRegex(RuntimeError, "^--autopilot takes no value; use "
                                        "--autopilot or --no-autopilot$"):
                agentdeck.parse_cli_flags([arg, "clients"])
            out = self.run_cli(arg, "clients")
            self.assertEqual(out.returncode, 1)
            self.assertEqual(out.stderr.strip().splitlines(),
                             ["--autopilot takes no value; use --autopilot or --no-autopilot"])

    def test_bad_config_file_is_one_line_not_a_traceback(self):
        broken = self.root / "broken.json"
        broken.write_text("{not json")
        wrong = self.root / "wrong.json"
        wrong.write_text(json.dumps({"autopilot": "false"}))
        for path, expect in ((self.root / "missing.json", "invalid AgentDeck config"),
                             (broken, "invalid AgentDeck config"),
                             (wrong, "invalid autopilot false from global")):
            out = subprocess.run([sys.executable, str(AGENTDECK), "--config", str(path),
                                  "config", "acme"], capture_output=True, text=True)
            self.assertEqual(out.returncode, 1, out.stdout)
            self.assertNotIn("Traceback", out.stderr)
            lines = out.stderr.strip().splitlines()
            self.assertEqual(len(lines), 1, out.stderr)
            self.assertIn(expect, lines[0])

    def test_flags_command_lists_every_flag(self):
        out = self.run_cli("flags")
        self.assertEqual(out.returncode, 0, out.stderr)
        listed = dict(line.split() for line in out.stdout.splitlines())
        for e in agentdeck.SETTINGS_SCHEMA:
            if not e["flag"]:
                continue
            self.assertEqual(listed[e["flag"]], "none" if e["type"] == "bool" else "value")
            if e["type"] == "bool":
                self.assertEqual(listed["--no-" + e["flag"][2:]], "none")
        self.assertEqual(listed["--claude"], "none")
        self.assertEqual(listed["--copilot"], "none")

    def test_help_after_flags_still_prints_help(self):
        out = self.run_cli("--harness", "copilot", "--help")
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_bad_number(self):
        out = self.run_cli("--quiet-minutes", "soon", "clients")
        self.assertNotEqual(out.returncode, 0)
        self.assertEqual(out.stderr.strip(),
                         "invalid quiet_minutes soon from --quiet-minutes: expected a number")

    def test_one_validation_function_for_flags_and_files(self):
        check = agentdeck.validate_setting
        self.assertEqual(check("quiet_minutes", "7", "--quiet-minutes"), 7)
        self.assertEqual(check("quiet_minutes", 2.5, "acme profile"), 2.5)
        self.assertEqual(check("subagent_plugins", "a,b", "--subagent-plugins"), ["a", "b"])
        self.assertEqual(check("subagent_plugins", ["a"], "acme profile"), ["a"])
        self.assertEqual(check("plugins", "x=on", "--plugin"), {"x": True})
        self.assertEqual(check("plugins", {"x": False}, "acme profile"), {"x": False})
        self.assertEqual(check("harness_command", ["my-ai", "{prompt}"], "acme profile"),
                         ["my-ai", "{prompt}"])
        cases = [
            (("quiet_minutes", True, "acme profile"),
             "invalid quiet_minutes true from acme profile: expected a number"),
            (("autopilot", "yes", "g.json"), "invalid autopilot yes from g.json: expected true or false"),
            (("style", 3, "acme profile"), "invalid style 3 from acme profile: expected text"),
            (("subagent_plugins", [1], "acme profile"),
             "invalid subagent_plugins [1] from acme profile: expected a list of names"),
            (("models", "build", "--model"), "invalid models build from --model: expected NAME=VALUE"),
            (("models", {"build": 5}, "acme profile"),
             "invalid models.build 5 from acme profile: expected a model name"),
            (("plugins", "x=maybe", "--plugin"), "invalid plugins.x maybe from --plugin: expected on or off"),
            (("plugins", {"x": "on"}, "acme profile"),
             "invalid plugins.x on from acme profile: expected true or false"),
            (("plugins", [], "acme profile"), "invalid plugins [] from acme profile: expected an object"),
            (("skills", "pdf=maybe", "--skill"),
             "invalid skills.pdf maybe from --skill: expected one of " + ", ".join(agentdeck.SKILL_STATES)),
        ]
        for args, message in cases:
            with self.assertRaises(RuntimeError) as caught:
                check(*args)
            self.assertEqual(str(caught.exception), message)

    def test_bad_file_value_names_its_file(self):
        self.global_config.write_text(json.dumps({"quiet_minutes": "soon"}))
        with self.assertRaisesRegex(RuntimeError, re.escape(
                "invalid quiet_minutes soon from global %s: expected a number" % self.global_config)):
            agentdeck.setting("acme", "quiet_minutes")
        self.global_config.write_text("{}")
        self.set_profile(skills={"pdf": "maybe"})
        with self.assertRaisesRegex(RuntimeError, "invalid skills.pdf maybe from acme profile: expected one of"):
            agentdeck.launch_settings("acme")

    def test_source_is_shown_for_a_global_value(self):
        self.global_config.write_text(json.dumps({"quiet_minutes": 15}))
        self.assertEqual(self.rows()["quiet_minutes"], (15, "global " + str(self.global_config)))
        out = self.run_cli("config", "acme")
        self.assertEqual(out.returncode, 0, out.stderr)
        line = next(l for l in out.stdout.splitlines() if l.startswith("quiet_minutes "))
        self.assertEqual(line.split(None, 2)[1:], ["15", "global " + str(self.global_config)])

    def test_retired_notifier_variable_is_not_read(self):
        env_app = self.root / "env.app" / "Contents" / "MacOS"
        env_app.mkdir(parents=True)
        (env_app / "terminal-notifier").write_text("")
        file_app = self.root / "file.app"
        self.global_config.write_text(json.dumps({"notifier_app": str(file_app)}))
        saved = os.environ.get("AGENTDECK_NOTIFIER_APP")
        os.environ["AGENTDECK_NOTIFIER_APP"] = str(self.root / "env.app")
        try:
            self.assertEqual(self.rows()["notifier_app"],
                             (str(file_app), "global " + str(self.global_config)))
            self.assertNotEqual(agentdeck.find_notifier("acme"), str(env_app / "terminal-notifier"))
            out = subprocess.run(ad("config", "acme"),
                                 capture_output=True, text=True, env=dict(os.environ))
        finally:
            if saved is None:
                os.environ.pop("AGENTDECK_NOTIFIER_APP", None)
            else:
                os.environ["AGENTDECK_NOTIFIER_APP"] = saved
        self.assertEqual(out.returncode, 0, out.stderr)
        line = next(l for l in out.stdout.splitlines() if l.startswith("notifier_app "))
        self.assertEqual(line.split(None, 2)[1:], [str(file_app), "global " + str(self.global_config)])

    def test_retired_harness_and_personality_variables_are_not_read(self):
        saved = {k: os.environ.get(k) for k in ("AGENTDECK_HARNESS", "AGENTDECK_PERSONALITY")}
        os.environ["AGENTDECK_HARNESS"] = "copilot"
        os.environ["AGENTDECK_PERSONALITY"] = "terse"
        try:
            self.assertEqual(self.rows()["harness"], ("claude", "built-in"))
            self.assertEqual(self.rows()["personality"], ("default", "built-in"))
            self.assertEqual(agentdeck.harness_name("acme"), "claude")
            self.assertEqual(agentdeck.personality_name("acme"), "default")
            agentdeck.init_client("fresh")
            profile = json.loads((self.root / "clients" / "fresh" / "agentdeck.settings.json").read_text())
            self.assertEqual(profile["harness"], "claude")
            out = subprocess.run(ad("config", "acme"),
                                 capture_output=True, text=True, env=dict(os.environ))
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = {l.split(None, 1)[0]: l.split(None, 2)[1:] for l in out.stdout.splitlines() if l.strip()}
        self.assertEqual(rows["harness"], ["claude", "built-in"])
        self.assertEqual(rows["personality"], ["default", "built-in"])

    def config_rows(self, out):
        return {l.split(None, 1)[0]: l.split(None, 2)[1:] for l in out.stdout.splitlines() if l.strip()}

    def test_retired_location_variables_are_not_read(self):
        env_config = self.root / "env-config.json"
        env_config.write_text(json.dumps({"quiet_minutes": 99}))
        home, workspaces = self.root / "global-home", self.root / "global-workspaces"
        self.global_config.write_text(json.dumps({"home": str(home), "workspaces": str(workspaces)}))
        self.drop_flag("workspaces")
        retired = {"AGENTDECK_HOME": str(self.root / "env-home"),
                   "AGENTDECK_WORKSPACES": str(self.root / "env-workspaces"),
                   "AGENTDECK_CONFIG": str(env_config)}
        with patch.dict(os.environ, retired):
            rows = self.rows()
            self.assertEqual(agentdeck.profiles_home(), home)
            self.assertEqual(agentdeck.workspaces_home(), str(workspaces))
            out = subprocess.run(ad("config", "acme"), capture_output=True, text=True, env=dict(os.environ))
        source = "global " + str(self.global_config)
        self.assertEqual(rows["home"], (str(home), source))
        self.assertEqual(rows["workspaces"], (str(workspaces), source))
        self.assertEqual(rows["quiet_minutes"], (10, "built-in"))
        self.assertEqual(out.returncode, 0, out.stderr)
        cli = self.config_rows(out)
        self.assertEqual(cli["home"], [str(home), source])
        self.assertEqual(cli["workspaces"], [str(workspaces), source])
        self.assertEqual(cli["quiet_minutes"], ["10", "built-in"])

    def test_config_file_comes_from_the_flag(self):
        other = self.root / "other" / "settings.json"
        other.parent.mkdir()
        other.write_text(json.dumps({"quiet_minutes": 7}))
        self.set_flags("--config", str(other))
        self.assertEqual(self.rows()["quiet_minutes"], (7, "global " + str(other)))
        out = subprocess.run([sys.executable, str(AGENTDECK), "--config", str(other), "config", "acme"],
                             capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.config_rows(out)["quiet_minutes"], ["7", "global " + str(other)])

    def test_local_file_sets_home(self):
        local = self.root / "ws" / "agentdeck.settings.json"
        local.write_text(json.dumps({"home": "/tmp/x"}))
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True, cwd=str(local.parent))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stderr.splitlines(), [
            'warning: %s sets "home", which is ignored there; only the global file or --home sets it'
            % local])
        self.assertEqual(self.config_rows(out)["home"], ["(unset)", "built-in"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.rows()["home"], ("(unset)", "built-in"))
            self.assertEqual(agentdeck.profiles_home(), self.root / "clients")

    def test_local_file_sets_workspace(self):
        local = self.root / "ws" / "agentdeck.settings.json"
        local.write_text(json.dumps({"workspace": "/tmp/w", "quiet_minutes": 3}))
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stderr.splitlines(), [
            'warning: %s sets "workspace", which is ignored there; only the client profile or '
            '--workspace sets it' % local])
        rows = self.config_rows(out)
        self.assertEqual(rows["workspace"], [str(self.root / "ws"), "acme profile"])
        self.assertEqual(rows["quiet_minutes"], ["3", str(local)])

    def test_profile_file_sets_workspaces(self):
        self.drop_flag("workspaces")
        self.set_profile(workspaces=str(self.root / "y"))
        self.global_config.write_text(json.dumps({"workspaces": str(self.root / "g")}))
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        profile = self.client / "agentdeck.settings.json"
        self.assertEqual(out.stderr.splitlines(), [
            'warning: %s sets "workspaces", which is ignored there; only the global file or '
            '--workspaces sets it' % profile])
        source = "global " + str(self.global_config)
        self.assertEqual(self.config_rows(out)["workspaces"], [str(self.root / "g"), source])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.rows()["workspaces"], (str(self.root / "g"), source))
            self.assertEqual(agentdeck.workspaces_home(), str(self.root / "g"))
            self.rows()
        self.assertEqual(len(err.getvalue().splitlines()), 1, err.getvalue())

    def test_config_lists_every_schema_key(self):
        self.drop_flag("workspaces")
        rows = self.rows()
        self.assertEqual(rows["config"], (str(self.global_config), "--config"))
        for e in agentdeck.SETTINGS_SCHEMA:
            key = e["key"]
            if e["type"].startswith("map:"):
                self.assertTrue(key in rows or any(r.startswith(key + ".") for r in rows), key)
            else:
                self.assertIn(key, rows)
        for key in ("harness_command", "notifier_app", "home", "workspaces"):
            self.assertEqual(rows[key], ("(unset)", "built-in"), key)
        self.assertEqual(rows["workspace"], (str(self.root / "ws"), "acme profile"))
        self.assertEqual(rows["skills"], ("(unset)", "built-in"))
        with agentdeck.cli_override(["--notifier-app", "Alerter", "--skill", "pdf=off"]):
            rows = self.rows()
            self.assertEqual(rows["notifier_app"], ("Alerter", "--notifier-app"))
            self.assertEqual(rows["skills.pdf"], ("off", "--skill"))
            self.assertNotIn("skills", rows)


class FlagsReachSubprocessesTest(Base):
    """Active settings flags ride along on hook commands and sub-agent prompts."""

    def test_cli_flags_round_trip(self):
        self.assertEqual(agentdeck.cli_flags(), ["--config", str(self.global_config),
                                                 "--workspaces", str(self.root / "workspaces-home")])
        args = ["--copilot", "--model", "design=opus", "--model", "build=haiku", "--no-autopilot",
                "--quiet-minutes", "15", "--subagent-plugins", "a,b", "--plugin", "x@m=off",
                "--harness-command", "my harness --fast"]
        with agentdeck.cli_override(args):
            flags = agentdeck.cli_flags()
            self.assertIn("--harness", flags)
            self.assertEqual(flags[flags.index("--harness") + 1], "copilot")
            self.assertIn("--no-autopilot", flags)
            values, sources, rest = agentdeck.parse_cli_flags(flags)
            self.assertEqual(rest, [])
            self.assertEqual(values, agentdeck.CLI["values"])

    def test_hook_command_carries_the_flags(self):
        script = agentdeck.agentdeck_script()
        with agentdeck.cli_override(["--harness", "copilot", "--personality", "two words"]):
            hooks = agentdeck.profile_hooks("acme")
        command = hooks["PreToolUse"][0]["hooks"][0]["command"]
        self.assertEqual(command, "python3 %s --harness copilot --personality 'two words'%s hook acme"
                         % (script, self.tail))
        self.assertTrue(agentdeck.is_agentdeck_hook_group(hooks["PreToolUse"][0]))

    def test_old_hook_text_still_matches(self):
        old = {"hooks": [{"type": "command", "command": "python3 /old/agentdeck.py hook acme"}]}
        new = {"hooks": [{"type": "command",
                          "command": "python3 /old/agentdeck.py --harness copilot --model design=opus hook acme"}]}
        mine = {"hooks": [{"type": "command", "command": "python3 /x/other.py hook acme"}]}
        self.assertTrue(agentdeck.is_agentdeck_hook_group(old))
        self.assertTrue(agentdeck.is_agentdeck_hook_group(new))
        self.assertFalse(agentdeck.is_agentdeck_hook_group(mine))

    def test_reinstalling_hooks_replaces_the_old_group(self):
        (self.client / ".claude").mkdir()
        (self.client / ".claude" / "settings.json").write_text(json.dumps({"hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": "python3 /old/agentdeck.py hook acme"}]}],
        }}))
        with agentdeck.cli_override(["--model", "design=opus"]):
            data = json.loads(Path(agentdeck.launch_settings("acme")).read_text())
            self.assertEqual(data["hooks"], agentdeck.profile_hooks("acme"))
        self.assertEqual(len(data["hooks"]["SessionStart"]), 1)
        self.assertIn("--model design=opus%s hook acme" % self.tail,
                      data["hooks"]["SessionStart"][0]["hooks"][0]["command"])

    def test_agentdeck_placeholder_carries_the_flags(self):
        script = str(agentdeck.agentdeck_script())
        with agentdeck.cli_override(["--harness", "copilot"]):
            agents = json.loads(agentdeck.agents_json("acme"))
        self.assertIn("python3 %s --harness copilot%s feedback acme" % (script, self.tail),
                      agents["build"]["prompt"])
        agents = json.loads(agentdeck.agents_json("acme"))
        self.assertIn("python3 %s%s feedback acme" % (script, self.tail), agents["build"]["prompt"])


class RetiredEnvTest(Base):
    """A retired AGENTDECK_* variable still set gets one pointer line and no effect."""

    RETIRED = ("AGENTDECK_HARNESS", "AGENTDECK_PERSONALITY", "AGENTDECK_HOME",
               "AGENTDECK_WORKSPACES", "AGENTDECK_CONFIG", "AGENTDECK_NOTIFIER_APP")

    def test_an_old_environment_variable_is_ignored_with_a_pointer(self):
        env = dict(os.environ, AGENTDECK_HARNESS="copilot")
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stderr.splitlines()
        self.assertEqual(len(lines), 1, out.stderr)
        self.assertIn("AGENTDECK_HARNESS", lines[0])
        self.assertIn("--harness", lines[0])
        self.assertIn('"harness" key', lines[0])
        harness = next(l for l in out.stdout.splitlines() if l.startswith("harness "))
        self.assertEqual(harness.split(None, 2)[1:], ["claude", "built-in"])

    def test_every_retired_name_has_a_replacement(self):
        self.assertEqual(sorted(agentdeck.RETIRED_ENV), sorted(self.RETIRED))
        for name, key in agentdeck.RETIRED_ENV.items():
            self.assertIn(key, agentdeck.SCHEMA_BY_KEY, name)
            line = agentdeck.retired_env_line(name)
            self.assertIn(name, line)
            self.assertIn(agentdeck.SCHEMA_BY_KEY[key]["flag"], line)

    def test_each_set_variable_gets_one_line(self):
        env = dict(os.environ, **{name: "/tmp/x" for name in self.RETIRED})
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stderr.splitlines()
        self.assertEqual(len(lines), len(self.RETIRED), out.stderr)
        for name in self.RETIRED:
            self.assertEqual(sum(name + " " in l for l in lines), 1, name)
        self.assertIn('"home" key in the global file', out.stderr)
        self.assertIn("use --config", out.stderr)

    def test_unset_variables_print_nothing(self):
        out = subprocess.run(ad("config", "acme"), capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stderr, "")

    def test_hooks_stay_quiet(self):
        env = dict(os.environ, AGENTDECK_HARNESS="copilot")
        payload = {"hook_event_name": "Stop", "session_id": "s1"}
        for args in (("hook", "acme"), ("hook-auto",)):
            out = subprocess.run(ad(*args), input=json.dumps(payload), capture_output=True,
                                 text=True, env=env)
            self.assertNotIn("AGENTDECK_HARNESS", out.stderr, args)

    def test_launcher_warns_once(self):
        home = self.root / "home"
        home.mkdir()
        env = dict(os.environ, HOME=str(home), AGENTDECK_HARNESS="copilot")
        launcher = HERE.parent / "bin" / "agentdeck"
        out = subprocess.run([str(launcher)], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(sum("AGENTDECK_HARNESS" in l for l in out.stderr.splitlines()), 1, out.stderr)


class DesignRoleTest(Base):
    """The design role writes changes with the openspec CLI and checks facts before handoff."""

    OPENSPEC_STEPS = ("openspec new change <change>",
                      "openspec instructions <artifact> --change <change>",
                      "openspec validate <change>")

    def design_prompt(self):
        return json.loads(agentdeck.agents_json("acme"))["design"]["prompt"]

    def doc(self, name):
        """A tracked file's text with line breaks folded, so phrases can span lines."""
        return " ".join((HERE.parent / name).read_text().split())

    def test_design_uses_the_openspec_cli_not_a_missing_skill(self):
        prompt = " ".join(self.design_prompt().split())
        self.assertNotIn("openspec-propose", prompt)
        for step in self.OPENSPEC_STEPS:
            self.assertIn(step, prompt)

    def test_head_docs_describe_the_design_role_the_same_way(self):
        for name in ("AGENTDECK.md", "agents/agentdeck.agent.md"):
            text = self.doc(name)
            self.assertNotIn("openspec-propose", text, name)
            for step in self.OPENSPEC_STEPS:
                self.assertIn(step, text, name)

    def test_agentdeck_md_says_brief_md_is_written_by_hand(self):
        self.assertIn("`brief.md` by hand", self.doc("AGENTDECK.md"))

    def test_readme_does_not_promise_the_missing_skill(self):
        for name in ("README.md", "docs/settings.md"):
            text = self.doc(name)
            self.assertNotIn("openspec-propose", text, name)
            self.assertNotIn("CLI is set up", text, name)
        settings = self.doc("docs/settings.md")
        self.assertIn("creates the repo's `openspec/` folder", settings)
        self.assertIn("installed separately", settings)

    def test_design_checks_facts_against_the_base_branch_before_handoff(self):
        body = self.doc("sub_agents/design/AGENT.md")
        for phrase in ("Before handoff, check the change's facts against the base branch",
                       "the test baseline",
                       "cite functions by name",
                       "the commit scope and trailer from `brief.md`",
                       "tasks naming tracked files only",
                       "every spec scenario passes under its own rule"):
            self.assertIn(phrase, body)

    def test_design_role_names_brainstorming_plainly(self):
        self.assertIn("Brainstorming's \"human partner\" is AgentDeck",
                      self.doc("sub_agents/design/AGENT.md"))


class StyleSplitTest(Base):
    """Technical style (git, lint, PR conventions) is per client and separate from personality."""

    def set_profile(self, **extra):
        data = json.loads((self.client / "agentdeck.settings.json").read_text())
        data.update(extra)
        (self.client / "agentdeck.settings.json").write_text(json.dumps(data))

    def build_prompt(self):
        return json.loads(agentdeck.agents_json("acme"))["build"]["prompt"]

    def test_groups_get_the_conventional_style_by_default(self):
        prompt = self.build_prompt()
        self.assertIn("## Technical style", prompt)
        self.assertIn("Conventional Commit titles", prompt)
        self.assertLess(prompt.index("## Technical style"), prompt.index("## Active personality"))

    def test_commit_rules_live_only_in_the_style(self):
        root = Path(agentdeck.__file__).resolve().parent
        for f in ("sub_agents/build/AGENT.md", "sub_agents/build/GUIDE.md", "sub_agents/review/GUIDE.md"):
            text = (root / f).read_text()
            self.assertNotIn("Allowed types", text, f)
            self.assertNotIn("Co-authored-by", text, f)

    def test_copilot_trailer_only_for_copilot(self):
        self.set_profile(harness="claude")
        self.assertNotIn("Co-authored-by: Copilot", self.build_prompt())
        self.assertIn("co-author trailer the harness adds", self.build_prompt())
        self.set_profile(harness="copilot")
        self.assertIn("Co-authored-by: Copilot <223556219+Copilot@users.noreply.github.com>",
                      self.build_prompt())

    def test_client_style_file_and_style_md_are_used(self):
        own = self.root / "house.md"
        own.write_text("# House\n\n- Tabs only.\n{coauthor}\n")
        self.set_profile(style=str(own))
        (self.client / "STYLE.md").write_text("# acme\n\n%s\n\n- Branches start with ACME-123.\n"
                                              % agentdeck.STYLE_PLACEHOLDER)
        text = agentdeck.style_text("acme")
        self.assertIn("- Tabs only.", text)
        self.assertNotIn("Conventional Commit", text)
        self.assertIn("## acme conventions (these win over the above)", text)
        self.assertIn("ACME-123", text)
        self.assertNotIn("# acme\n", text)

    def test_empty_style_md_adds_nothing(self):
        agentdeck.init_client("fresh")
        self.assertTrue((agentdeck.client_dir("fresh") / "STYLE.md").exists())
        self.assertEqual(agentdeck.setting("fresh", "style"), "conventional")
        self.assertNotIn("conventions (these win", agentdeck.style_text("fresh"))

    def test_unknown_style_is_a_clear_error(self):
        self.set_profile(style="nope")
        with self.assertRaisesRegex(RuntimeError, "style not found: nope.md"):
            agentdeck.style_text("acme")

    def test_personalities_are_voice_only(self):
        root = Path(agentdeck.__file__).resolve().parent / "personalities"
        for f in root.glob("*.md"):
            text = f.read_text().lower()
            for word in ("commit", "branch", "lint", "delegate", "verification"):
                self.assertNotIn(word, text, "%s mentions %s" % (f.name, word))


class LaunchRegenerationTest(Base):
    """AgentDeck's own hooks and command rule are written fresh at every launch."""

    def write_settings(self, data):
        path = self.client / ".claude" / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return path

    def launched(self):
        with patch.object(agentdeck, "installed_plugins", return_value=set()), \
                patch.object(agentdeck, "plugin_install_path", return_value=None):
            return json.loads(agentdeck.launch_settings("acme").read_text())

    def test_stale_agentdeck_hooks_and_rule_are_replaced_and_others_kept(self):
        stale = "python3 /old/worktree/agentdeck.py hook acme"
        mine = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo mine"}]}
        self.write_settings({
            "hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": stale}]}, mine],
                      "Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]},
            "permissions": {"allow": ["Bash(python3 /old/worktree/agentdeck.py *)", "Bash(make *)"]}})
        data = self.launched()
        self.assertNotIn("/old/worktree", json.dumps(data))
        expected = agentdeck.profile_hooks("acme")
        self.assertEqual(data["hooks"]["PreToolUse"], [mine] + expected["PreToolUse"])
        self.assertEqual(data["hooks"]["Stop"], [{"hooks": [{"type": "command", "command": "say done"}]}])
        self.assertEqual(data["hooks"]["SessionStart"], expected["SessionStart"])
        self.assertEqual(data["permissions"]["allow"],
                         ["Bash(make *)", "Bash(python3 %s *)" % agentdeck.agentdeck_script()])

    def test_hooks_exist_without_any_stored_settings(self):
        data = self.launched()
        self.assertEqual(data["hooks"], agentdeck.profile_hooks("acme"))

    def test_launch_is_idempotent(self):
        self.write_settings({"permissions": {"allow": ["Bash(make *)"]}})
        first = self.launched()
        self.write_settings(first)
        self.assertEqual(self.launched(), first)

    def test_copilot_launch_rewrites_its_global_hook_file(self):
        cfg = json.loads((self.client / "agentdeck.settings.json").read_text())
        cfg["harness"] = "copilot"
        (self.client / "agentdeck.settings.json").write_text(json.dumps(cfg))
        os.environ["COPILOT_HOME"] = str(self.root / "copilot-global")
        dest = self.root / "copilot-global" / "hooks" / "agentdeck.json"
        dest.parent.mkdir(parents=True)
        dest.write_text('{"hooks": {"PreToolUse": [{"command": "python3 /old/agentdeck.py hook-auto"}]}}')
        (self.root / "prompt.md").write_text("head")
        try:
            with patch("agentdeck.os.chdir"), patch("agentdeck.os.execvp"):
                agentdeck.launch_head("acme", str(self.root / "prompt.md"))
        finally:
            os.environ.pop("COPILOT_HOME", None)
        self.assertNotIn("/old/", dest.read_text())
        self.assertIn("python3 %s hook-auto" % agentdeck.agentdeck_script(), dest.read_text())


class HarnessAgnosticSkillsTest(Base):
    """Subagent plugins resolve by name under Claude or Copilot."""

    def fake_homes(self):
        home = self.root / "home"
        claude = home / ".claude" / "plugins" / "cache" / "claude-plugins-official" / "superpowers" / "7.0.2"
        copilot = home / ".copilot" / "installed-plugins" / "superpowers-marketplace" / "superpowers"
        for root in (claude, copilot):
            (root / "skills" / "test-driven-development").mkdir(parents=True)
            (root / "skills" / "test-driven-development" / "SKILL.md").write_text("x")
        return home, claude, copilot

    def set_harness(self, name):
        data = json.loads((self.client / "agentdeck.settings.json").read_text())
        data["harness"] = name
        (self.client / "agentdeck.settings.json").write_text(json.dumps(data))

    def test_each_harness_finds_its_own_copy_first(self):
        home, claude, copilot = self.fake_homes()
        with patch.dict(os.environ, {"HOME": str(home)}):
            os.environ.pop("COPILOT_HOME", None)
            self.assertEqual(agentdeck.plugin_install_path("superpowers", "claude"), claude)
            self.assertEqual(agentdeck.plugin_install_path("superpowers", "copilot"), copilot)
            self.assertEqual(agentdeck.plugin_install_path("superpowers@superpowers-marketplace"), copilot)
            self.assertIsNone(agentdeck.plugin_install_path("nope"))

    def test_copilot_plugins_come_from_the_users_copilot_home(self):
        home, _, copilot = self.fake_homes()
        with patch.dict(os.environ, {"HOME": str(home)}):
            os.environ.pop("COPILOT_HOME", None)
            self.assertEqual(agentdeck.plugin_install_path("superpowers", "copilot"), copilot)

    def test_copilot_groups_read_copilots_copy_and_may_read_it(self):
        home, _, copilot = self.fake_homes()
        self.set_harness("copilot")
        (self.root / "prompt.md").write_text("head")
        with patch.dict(os.environ, {"HOME": str(home)}):
            os.environ.pop("COPILOT_HOME", None)
            prompt = json.loads(agentdeck.agents_json("acme"))["build"]["prompt"]
            command = agentdeck.harness_command("acme", self.root / "prompt.md", fresh=True)
        self.assertIn("read `%s`" % (copilot / "skills" / "test-driven-development" / "SKILL.md"), prompt)
        self.assertEqual(command[-2:], ["--add-dir", str(copilot / "skills")])

    def test_harness_command_comes_from_any_settings_layer(self):
        ws = Path(agentdeck.workspace("acme"))
        (ws / "agentdeck.settings.json").write_text(json.dumps(
            {"harness": "other", "harness_command": ["other-cli", "{client}"]}))
        (self.root / "p.md").write_text("prompt")
        self.assertEqual(agentdeck.harness_command("acme", self.root / "p.md"), ["other-cli", "acme"])


DOC_PAGES = ("README.md",) + tuple(
    "docs/" + p.name for p in sorted((HERE.parent / "docs").glob("*.md"))) if (HERE.parent / "docs").is_dir() else ("README.md",)


def table_rows(text, name):
    """The body rows of the README table between <!-- name:start --> and
    <!-- name:end -->, as lists of cells with backticks stripped."""
    m = re.search(r"<!-- %s:start -->(.*?)<!-- %s:end -->" % (name, name), text, re.S)
    if not m:
        return None
    rows = []
    for line in m.group(1).splitlines():
        line = line.strip()
        if not line.startswith("|") or set(line) <= set("|- "):
            continue
        rows.append([c.strip().replace("`", "") for c in line.strip("|").split("|")])
    return rows[1:]   # drop the header


def settings_docs_drift(text, schema):
    """Every way the README settings table disagrees with the schema, each
    naming its key; empty when they match."""
    rows = table_rows(text, "settings-table")
    if rows is None:
        return ["README has no settings-table block"]
    by_key = {r[0]: r for r in rows}
    problems = []
    for e in schema:
        row = by_key.get(e["key"])
        if row is None:
            problems.append("%s: no README row" % e["key"])
            continue
        flag = row[1]
        if flag != agentdeck.flag_text(e):
            problems.append("%s: README flag %r, schema %r" % (e["key"], flag, agentdeck.flag_text(e)))
        if row[2] != agentdeck.scope_text(e):
            problems.append("%s: README scope %r, schema %r" % (e["key"], row[2], agentdeck.scope_text(e)))
        if row[-1] != agentdeck.doc_default(e):
            problems.append("%s: README default %r, schema %r" % (e["key"], row[-1], agentdeck.doc_default(e)))
    known = {e["key"] for e in schema}
    problems += ["%s: README row for a key not in the schema" % k for k in by_key if k not in known]
    return problems


class DocsParityTest(unittest.TestCase):
    """--help, the README settings table and its Upgrading table follow the schema."""

    README = (HERE.parent / "docs" / "settings.md").read_text()   # the settings docs page

    def test_readme_settings_table_matches_the_schema(self):
        self.assertEqual(settings_docs_drift(self.README, agentdeck.SETTINGS_SCHEMA), [])

    def test_drift_is_caught(self):
        extra = {"key": "brand_new", "flag": "--brand-new", "type": "str", "default": None,
                 "help": "a key nobody documented", "scope": "any"}
        problems = settings_docs_drift(self.README, agentdeck.SETTINGS_SCHEMA + [extra])
        self.assertEqual(problems, ["brand_new: no README row"])

    def test_changed_default_is_caught(self):
        schema = [dict(e) for e in agentdeck.SETTINGS_SCHEMA]
        quiet = next(e for e in schema if e["key"] == "quiet_minutes")
        quiet["default"] = 99
        problems = settings_docs_drift(self.README, schema)
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith("quiet_minutes: README default"), problems)

    def test_help_lists_every_setting(self):
        out = subprocess.run([sys.executable, str(AGENTDECK), "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        lines = out.stdout.splitlines()
        for e in agentdeck.SETTINGS_SCHEMA:
            usage = agentdeck.flag_text(e) if e["flag"] else "(%s)" % e["key"]   # file-only keys
            at = [i for i, l in enumerate(lines) if l.split()[:1] == [usage]]
            self.assertEqual(len(at), 1, e["key"])
            entry = " ".join(lines[at[0]:at[0] + 2])   # flag and help, then key, scope, default
            self.assertIn("[key %s;" % e["key"], entry)
            self.assertIn("default: %s]" % agentdeck.doc_default(e), entry)
        self.assertIn("--claude", out.stdout)
        self.assertIn("--copilot", out.stdout)

    def test_help_says_where_flags_go(self):
        out = subprocess.run([sys.executable, str(AGENTDECK), "--help"], capture_output=True, text=True)
        text = " ".join(out.stdout.split())
        self.assertIn("Running agentdeck.py directly, put them before the subcommand", text)
        self.assertIn("never --x=false", text)

    def test_readme_warns_about_string_booleans(self):
        self.assertIn('`"autopilot": "false"` stops the run', " ".join(self.README.split()))

    def test_upgrading_table_matches_the_retired_variables(self):
        rows = table_rows(self.README, "upgrading-table")
        self.assertIsNotNone(rows, "README has no upgrading-table block")
        by_name = {r[0]: r for r in rows}
        self.assertEqual(sorted(by_name), sorted(agentdeck.RETIRED_ENV))
        for name, key in agentdeck.RETIRED_ENV.items():
            self.assertIn(agentdeck.SCHEMA_BY_KEY[key]["flag"], by_name[name][1], name)
            if agentdeck.SCHEMA_BY_KEY[key]["scope"] != "flag":
                self.assertIn(key, by_name[name][1], name)

    def test_docs_name_no_retired_variable_as_a_setting(self):
        for doc in DOC_PAGES + ("DESIGN.md", "NEXT.md"):
            text = (HERE.parent / doc).read_text()
            if doc == "docs/settings.md":   # the Upgrading table names them on purpose
                text = re.sub(r"<!-- upgrading-table:start -->.*?<!-- upgrading-table:end -->", "",
                              text, flags=re.S)
            for name in agentdeck.RETIRED_ENV:
                self.assertFalse(name in text, "%s mentions %s" % (doc, name))

    def test_agent_instructions_name_no_retired_variable(self):
        # AGENTS.md is generated and git-ignored; check it only where it exists.
        for doc in ("AGENTDECK.md", "AGENTS.md"):
            path = HERE.parent / doc
            if not path.exists():
                continue
            text = path.read_text()
            for name in agentdeck.RETIRED_ENV:
                self.assertFalse(name in text, "%s mentions %s" % (doc, name))

    def test_internal_log_variables_stay_undocumented(self):
        for doc in DOC_PAGES + ("DESIGN.md",):
            text = (HERE.parent / doc).read_text()
            for name in ("AGENTDECK_NOTIFY_LOG", "AGENTDECK_DESKTOP_LOG"):
                self.assertFalse(name in text, "%s mentions %s" % (doc, name))


if __name__ == "__main__":
    unittest.main()
