import json
import time
import os
import subprocess
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent
AGENTDECK = HERE.parent / "agentdeck.py"
sys.path.insert(0, str(HERE.parent))
import agentdeck  # noqa: E402


def make_client(root):
    c = Path(root) / "clients" / "acme"
    (c / "state").mkdir(parents=True)
    (c / ".github" / "copilot").mkdir(parents=True)
    (c / "agentdeck.json").write_text(json.dumps({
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
               AGENTDECK_DESKTOP_LOG=str(Path(root) / "desktop.log"),
               AGENTDECK_POPUP_LOG=str(Path(root) / "popup.log"))
    p = subprocess.run([sys.executable, str(AGENTDECK), "hook", "acme"], input=json.dumps(payload),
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
        os.environ["AGENTDECK_CONFIG"] = str(self.global_config)
        os.environ["AGENTDECK_NOTIFY_LOG"] = str(self.root / "notify.log")  # never flash the real window
        os.environ["AGENTDECK_DESKTOP_LOG"] = str(self.root / "desktop.log")  # never post a real notification

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("AGENTDECK_ROOT", None)
        os.environ.pop("AGENTDECK_CONFIG", None)
        os.environ.pop("AGENTDECK_HOME", None)
        os.environ.pop("AGENTDECK_NOTIFY_LOG", None)
        os.environ.pop("AGENTDECK_DESKTOP_LOG", None)
        os.environ.pop("AGENTDECK_POPUP_LOG", None)
        os.environ.pop("AGENTDECK_WORKSPACES", None)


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
        (self.client / "agentdeck.json").write_text("not json")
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
        cfg = json.loads((self.client / "agentdeck.json").read_text())
        del cfg["workspace"]
        (self.client / "agentdeck.json").write_text(json.dumps(cfg))
        self.assertEqual(agentdeck.workspace("acme"), os.path.expanduser("~/da_lab/clients/acme"))


class NewClientTest(Base):
    def setUp(self):
        super().setUp()
        self.global_config.write_text(json.dumps({"harness": "copilot"}))
        self.ws_home = self.root / "da_lab_clients"
        (self.ws_home / "foobar" / "projects" / "p" / "repos").mkdir(parents=True)
        os.environ["AGENTDECK_WORKSPACES"] = str(self.ws_home)

    def tearDown(self):
        os.environ.pop("AGENTDECK_WORKSPACES", None)
        super().tearDown()

    def test_new_client_creates_workspace_mcp_config(self):
        agentdeck.init_client("acme2")
        cfg = json.loads((self.root / "da_lab_clients" / "acme2" / ".mcp.json").read_text())
        self.assertEqual(cfg, {"mcpServers": {}})

    def test_workspace_follows_client_name(self):
        self.assertEqual(agentdeck.workspace("foobar"), str(self.ws_home / "foobar"))

    def test_profiles_can_live_outside_the_repository(self):
        profiles = self.root / "profiles"
        os.environ["AGENTDECK_HOME"] = str(profiles)
        agentdeck.init_client("portable")
        self.assertTrue((profiles / "portable" / "agentdeck.json").exists())
        self.assertIn("portable", agentdeck.clients())
        self.assertEqual(agentdeck.client_dir("portable"), profiles / "portable")

    def test_paths_can_come_from_agentdeck_config(self):
        profiles = self.root / "configured-profiles"
        workspaces = self.root / "configured-workspaces"
        config = self.root / "settings" / "config.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"home": str(profiles), "workspaces": str(workspaces)}))
        os.environ.pop("AGENTDECK_WORKSPACES", None)
        os.environ["AGENTDECK_CONFIG"] = str(config)
        self.assertEqual(agentdeck.profiles_home(), profiles)
        self.assertEqual(agentdeck.workspaces_home(), str(workspaces))
        agentdeck.init_client("configured")
        self.assertTrue((profiles / "configured" / "agentdeck.json").exists())

    def test_clients_include_workspaces_without_a_profile(self):
        self.assertEqual(agentdeck.clients(), ["acme", "foobar"])

    def test_init_creates_a_working_profile(self):
        agentdeck.init_client("foobar")
        c = self.root / "clients" / "foobar"
        md = (c / "AGENT.md").read_text()
        self.assertIn("foobar", md)
        self.assertIn("AGENTDECK.md", md)
        self.assertIn("The feedback round, before your RESULT line", (self.ws_home / "foobar" / "AGENTS.md").read_text())
        self.assertTrue((self.ws_home / "foobar" / "AGENTS.md").exists())
        self.assertEqual(json.loads((c / ".mcp.json").read_text()), {"mcpServers": {}})
        self.assertEqual(json.loads((self.ws_home / "foobar" / ".mcp.json").read_text()),
                         {"mcpServers": {}})
        self.assertEqual(agentdeck.config("foobar")["connectors"], [])
        self.assertEqual(agentdeck.find_specs("foobar"), [])

    def test_copilot_agents_include_role_feedback_rules(self):
        agentdeck.init_client("foobar")
        agentdeck.ensure_copilot_agents("foobar")
        role = agentdeck.copilot_runtime_home("foobar") / "agents" / "build.agent.md"
        text = role.read_text()
        self.assertTrue(text.startswith("---\ndescription: AgentDeck build group."))
        self.assertIn("Generated by AgentDeck; do not edit.", text)
        self.assertIn("The feedback round, before your RESULT line", text)
        self.assertIn("feedback_items foobar", text)
        self.assertFalse((self.ws_home / "foobar" / ".github" / "agents").exists())

    def test_copilot_agents_do_not_replace_custom_roles(self):
        directory = self.ws_home / "foobar" / ".github" / "agents"
        directory.mkdir(parents=True)
        custom = directory / "build.agent.md"
        custom.write_text("---\ndescription: Local build specialist\n---\ncustom\n")
        generated = directory / "research.agent.md"
        generated.write_text("<!-- Generated by AgentDeck; do not edit. -->\nold\n")
        agentdeck.ensure_copilot_agents("foobar")
        self.assertEqual(custom.read_text(), "---\ndescription: Local build specialist\n---\ncustom\n")
        self.assertFalse(generated.exists())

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
        os.environ["AGENTDECK_PERSONALITY"] = str(personality)
        try:
            self.assertEqual(agentdeck.personality_text(), "Be curious, relaxed, and concise.")
            agents = json.loads(agentdeck.agents_json("acme"))
            self.assertIn("Be curious, relaxed, and concise.", agents["research"]["prompt"])
        finally:
            os.environ.pop("AGENTDECK_PERSONALITY", None)

    def test_custom_harness_command_uses_safe_template_arguments(self):
        (self.client / "agentdeck.json").write_text(json.dumps({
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
        (self.client / "agentdeck.json").write_text(json.dumps({
            "harness": "opencode",
            "harness_command": ["opencode", "--prompt", "{prompt_text}"],
        }))
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        self.assertEqual(agentdeck.harness_command("acme", prompt),
                         ["opencode", "--prompt", "head prompt"])

    def test_clients_can_select_different_harnesses_concurrently(self):
        (self.client / "agentdeck.json").write_text(json.dumps({"harness": "copilot"}))
        other = self.root / "clients" / "other"
        (other / "state").mkdir(parents=True)
        (other / "agentdeck.json").write_text(json.dumps({"harness": "claude"}))
        self.assertEqual(agentdeck.harness_name("acme"), "copilot")
        self.assertEqual(agentdeck.harness_name("other"), "claude")

    def test_copilot_uses_persistent_interactive_mode(self):
        (self.client / "agentdeck.json").write_text(json.dumps({"harness": "copilot"}))
        self.assertEqual(agentdeck.harness_command("acme", self.root / "prompt.md"),
                         ["copilot", "--autopilot", "--continue", "--add-dir", agentdeck.workspace("acme")])
        self.assertEqual(agentdeck.harness_command("acme", self.root / "prompt.md", fresh=True),
                         ["copilot", "--autopilot", "--add-dir", agentdeck.workspace("acme")])

    def test_legacy_workspaces_dir_is_supported(self):
        config = self.root / "settings.json"
        config.write_text(json.dumps({"workspaces_dir": str(self.root / "legacy-workspaces")}))
        os.environ["AGENTDECK_CONFIG"] = str(config)
        os.environ.pop("AGENTDECK_WORKSPACES", None)
        self.assertEqual(agentdeck.workspaces_home(), str(self.root / "legacy-workspaces"))

    def test_claude_remains_the_default_harness_command(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        prompt = self.root / "prompt.md"
        prompt.write_text("head prompt")
        command = agentdeck.harness_command("acme", prompt, fresh=True)
        self.assertEqual(command[0], "claude")
        self.assertIn("--agents", command)
        self.assertIn("--append-system-prompt", command)
        self.assertEqual(command[-1], "head prompt")

    def test_new_claude_profile_writes_nested_hooks(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        agentdeck.init_client("foobar")
        data = json.loads((self.root / "clients" / "foobar" / ".claude" / "settings.json").read_text())
        self.assertEqual(data["hooks"], agentdeck.profile_hooks("foobar"))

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
        cfg = self.root / "clients" / "acme" / "agentdeck.json"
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
        f = self.root / "clients" / "acme" / "agentdeck.json"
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
        p = subprocess.run([sys.executable, str(AGENTDECK), "wait", "acme", "approve", "the", "push"],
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
        os.environ["AGENTDECK_NOTIFIER_APP"] = str(self.root / "AgentDeck.app")
        try:
            self.assertEqual(agentdeck.find_notifier(), str(app / "terminal-notifier"))
        finally:
            del os.environ["AGENTDECK_NOTIFIER_APP"]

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
        p = subprocess.run([sys.executable, str(AGENTDECK), "desktop", "update", "update failed: tests"],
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
            self.assertIn("agentdeck.py feedback", a["prompt"])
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
                    "build": "opus", "qa": "sonnet", "integrations": "sonnet",
                    "triage": "sonnet", "research": "sonnet",
                    "documentation": "sonnet", "release": "sonnet"}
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
        command = "python3 %s hook acme" % Path(agentdeck.__file__).resolve()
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


class ClaudeRepairTest(Base):
    """repair_claude_settings(): flat Claude hooks become nested, nothing else changes."""

    CMD = "python3 /x/agentdeck.py hook acme"

    def flat_hooks(self):
        def entry(matcher=None):
            return [{"type": "command", "command": self.CMD,
                     **({"matcher": matcher} if matcher else {}), "timeoutSec": 10}]
        return {"PreToolUse": entry(".*"), "PostToolUse": entry("Agent|Task"),
                "SubagentStart": entry(), "SubagentStop": entry(),
                "SessionStart": entry(), "UserPromptSubmit": entry()}

    def settings_file(self):
        return self.client / ".claude" / "settings.json"

    def write_settings(self, data=None, raw=None):
        path = self.settings_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(raw if raw is not None else json.dumps(data, indent=2) + "\n")
        return path

    def repair(self):
        from io import StringIO
        err = StringIO()
        with patch("sys.stderr", err):
            result = agentdeck.repair_claude_settings("acme")
        return result, err.getvalue()

    def test_helper_converts_flat_entries(self):
        new, changed = agentdeck.claude_hooks_from_flat(self.flat_hooks())
        self.assertTrue(changed)
        self.assertEqual(new["PreToolUse"], [{"matcher": ".*", "hooks": [
            {"type": "command", "command": self.CMD, "timeout": 10}]}])
        self.assertEqual(new["PostToolUse"][0]["matcher"], "Agent|Task")
        self.assertEqual(new["SessionStart"], [{"hooks": [
            {"type": "command", "command": self.CMD, "timeout": 10}]}])

    def test_helper_defaults_type_and_existing_timeout_wins(self):
        new, changed = agentdeck.claude_hooks_from_flat(
            {"Stop": [{"command": "x", "timeout": 5, "timeoutSec": 9}]})
        self.assertTrue(changed)
        self.assertEqual(new, {"Stop": [{"hooks": [{"command": "x", "timeout": 5, "type": "command"}]}]})

    def test_helper_is_idempotent_and_keeps_odd_values(self):
        once, _ = agentdeck.claude_hooks_from_flat(self.flat_hooks())
        twice, changed = agentdeck.claude_hooks_from_flat(once)
        self.assertFalse(changed)
        self.assertEqual(twice, once)
        odd = {"A": "not a list", "B": [1, {"foo": "bar"}]}
        same, changed = agentdeck.claude_hooks_from_flat(odd)
        self.assertFalse(changed)
        self.assertEqual(same, odd)

    def test_helper_does_not_mutate_input(self):
        hooks = self.flat_hooks()
        before = json.dumps(hooks)
        agentdeck.claude_hooks_from_flat(hooks)
        self.assertEqual(json.dumps(hooks), before)

    def test_flat_hooks_are_converted_and_other_keys_kept(self):
        original = {
            "permissions": {"allow": ["Bash(make *)", "Edit(/w/**)"], "deny": []},
            "env": {"FOO": "1"},
            "enabledPlugins": {"superpowers@x": True},
            "hooks": self.flat_hooks(),
            "model": "opus",
        }
        path = self.write_settings(original)
        original_bytes = path.read_bytes()
        result, err = self.repair()
        self.assertTrue(result)
        data = json.loads(path.read_text())
        self.assertEqual(list(data), list(original))  # key order preserved
        for key in ("permissions", "env", "enabledPlugins", "model"):
            self.assertEqual(data[key], original[key])
        for event, groups in data["hooks"].items():
            for group in groups:
                self.assertNotIn("command", group)
                self.assertNotIn("timeoutSec", group)
                for entry in group["hooks"]:
                    self.assertEqual(entry, {"type": "command", "command": self.CMD, "timeout": 10})
        self.assertEqual(data["hooks"]["PreToolUse"][0]["matcher"], ".*")
        self.assertEqual(data["hooks"]["PostToolUse"][0]["matcher"], "Agent|Task")
        self.assertNotIn("matcher", data["hooks"]["SessionStart"][0])
        backup = path.with_name("settings.json.bak")
        self.assertEqual(backup.read_bytes(), original_bytes)
        self.assertTrue(path.read_text().endswith("}\n"))
        self.assertIn(str(backup), err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_write_is_atomic_via_os_replace(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        calls = []
        real = os.replace

        def spy(src, dst):
            calls.append((Path(src), Path(dst)))
            return real(src, dst)

        with patch("agentdeck.os.replace", side_effect=spy):
            self.assertTrue(self.repair()[0])
        self.assertEqual(len(calls), 1)
        src, dst = calls[0]
        self.assertEqual(dst, path)
        self.assertEqual(src.parent, path.parent)
        self.assertNotEqual(src, path)
        self.assertFalse(src.exists())
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()),
                         ["settings.json", "settings.json.bak"])

    def test_mixed_hooks_convert_only_flat_entries(self):
        nested = {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine", "timeout": 3}]}
        flat = {"type": "command", "command": self.CMD, "matcher": ".*", "timeoutSec": 10}
        path = self.write_settings({"hooks": {"PreToolUse": [nested, flat]}})
        self.assertTrue(self.repair()[0])
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(groups[0], nested)
        self.assertEqual(groups[1], {"matcher": ".*", "hooks": [
            {"type": "command", "command": self.CMD, "timeout": 10}]})

    def test_repair_is_idempotent(self):
        path = self.write_settings({"permissions": {"allow": ["Bash(make *)"]},
                                    "hooks": agentdeck.profile_hooks("acme")})
        before = path.read_bytes()
        os.utime(path, (1_000_000, 1_000_000))
        mtime = path.stat().st_mtime_ns
        result, err = self.repair()
        self.assertFalse(result)
        self.assertEqual(err, "")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(path.stat().st_mtime_ns, mtime)
        self.assertFalse(path.with_name("settings.json.bak").exists())

    def test_second_repair_is_a_no_op(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        self.assertTrue(self.repair()[0])
        after_first = path.read_bytes()
        backup = path.with_name("settings.json.bak").read_bytes()
        self.assertFalse(self.repair()[0])
        self.assertEqual(path.read_bytes(), after_first)
        self.assertEqual(path.with_name("settings.json.bak").read_bytes(), backup)

    def test_no_hooks_key_is_left_alone(self):
        path = self.write_settings({"env": {"FOO": "1"}})
        before = path.read_bytes()
        self.assertEqual(self.repair(), (False, ""))
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(path.with_name("settings.json.bak").exists())

    def test_unreadable_settings_are_left_alone(self):
        for raw in ("{not json", "[1, 2]", json.dumps({"hooks": ["flat"]})):
            with self.subTest(raw=raw):
                path = self.write_settings(raw=raw)
                result, err = self.repair()
                self.assertFalse(result)
                self.assertEqual(path.read_text(), raw)
                self.assertFalse(path.with_name("settings.json.bak").exists())
                self.assertEqual(len(err.strip().splitlines()), 1)
                self.assertIn(str(path), err)

    def test_os_errors_never_raise(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        before = path.read_bytes()
        with patch("agentdeck.os.replace", side_effect=OSError("disk full")):
            result, err = self.repair()
        self.assertFalse(result)
        self.assertIn(str(path), err)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()),
                         ["settings.json", "settings.json.bak"])

    def test_missing_settings_are_ignored(self):
        result, err = self.repair()
        self.assertFalse(result)
        self.assertEqual(err, "")
        self.assertFalse(self.settings_file().exists())
        self.assertFalse((self.client / ".claude").exists())


class ClaudeRepairWiringTest(Base):
    """The repair runs at Claude launch and on init, and only for Claude."""

    CMD = ClaudeRepairTest.CMD
    flat_hooks = ClaudeRepairTest.flat_hooks
    settings_file = ClaudeRepairTest.settings_file
    write_settings = ClaudeRepairTest.write_settings

    def setUp(self):
        super().setUp()
        self.prompt = self.root / "prompt.md"
        self.prompt.write_text("head prompt")
        self.saved_copilot_home = os.environ.get("COPILOT_HOME")
        os.environ["COPILOT_HOME"] = str(self.root / "copilot-unused")  # never the real ~/.copilot

    def tearDown(self):
        if self.saved_copilot_home is None:
            os.environ.pop("COPILOT_HOME", None)
        else:
            os.environ["COPILOT_HOME"] = self.saved_copilot_home
        super().tearDown()

    def set_harness(self, name):
        cfg = json.loads((self.client / "agentdeck.json").read_text())
        cfg["harness"] = name
        (self.client / "agentdeck.json").write_text(json.dumps(cfg))

    def launch(self, execvp):
        from io import StringIO
        with patch("agentdeck.os.chdir"), patch("agentdeck.os.execvp", side_effect=execvp) as ex, \
                patch("sys.stderr", StringIO()):
            agentdeck.launch_head("acme", str(self.prompt))
        return ex

    def assert_nested(self, path):
        for groups in json.loads(path.read_text())["hooks"].values():
            for group in groups:
                self.assertIn("hooks", group)
                self.assertNotIn("command", group)
                self.assertNotIn("timeoutSec", group)

    def test_launch_repairs_before_exec(self):
        path = self.write_settings({"env": {"FOO": "1"}, "hooks": self.flat_hooks()})
        seen = {}

        def execvp(file, args):
            seen["args"] = args
            self.assert_nested(path)  # repaired before exec
            seen["nested"] = True

        ex = self.launch(execvp)
        ex.assert_called_once()
        self.assertTrue(seen.get("nested"))
        args = seen["args"]
        self.assertEqual(args[0], "claude")
        launched = Path(args[args.index("--settings") + 1])
        self.assertEqual(launched, agentdeck.state_dir("acme") / "claude-settings.json")
        # Built from the repaired file, so it carries the nested hooks too.
        self.assertEqual(json.loads(launched.read_text())["hooks"], json.loads(path.read_text())["hooks"])
        self.assertEqual(json.loads(path.read_text())["env"], {"FOO": "1"})

    def test_launch_repairs_before_harness_command(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        real = agentdeck.harness_command

        def spy(*a, **kw):
            self.assert_nested(path)
            return real(*a, **kw)

        with patch("agentdeck.harness_command", side_effect=spy) as hc:
            self.launch(None)
        hc.assert_called_once()

    def test_repair_failure_never_blocks_launch(self):
        self.write_settings({"hooks": self.flat_hooks()})
        with patch("agentdeck.repair_claude_settings", side_effect=RuntimeError("boom")):
            ex = self.launch(None)
        ex.assert_called_once()
        self.assertEqual(ex.call_args[0][0], "claude")

    def test_copilot_launch_does_not_touch_claude_settings(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        before = path.read_bytes()
        self.set_harness("copilot")
        with patch("agentdeck.repair_claude_settings") as repair:
            ex = self.launch(None)
        repair.assert_not_called()
        self.assertEqual(ex.call_args[0][0], "copilot")
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(path.with_name("settings.json.bak").exists())

    def test_custom_harness_launch_does_not_touch_claude_settings(self):
        path = self.write_settings({"hooks": self.flat_hooks()})
        before = path.read_bytes()
        cfg = json.loads((self.client / "agentdeck.json").read_text())
        cfg.update(harness="other", harness_command="other-cli {prompt}")
        (self.client / "agentdeck.json").write_text(json.dumps(cfg))
        with patch("agentdeck.repair_claude_settings") as repair:
            ex = self.launch(None)
        repair.assert_not_called()
        self.assertEqual(ex.call_args[0][0], "other-cli")
        self.assertEqual(path.read_bytes(), before)

    def init(self):
        from io import StringIO
        with patch("sys.stderr", StringIO()):
            agentdeck.init_client("acme")

    def test_init_repairs_existing_file(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        original = {"permissions": {"allow": ["Bash(make *)"]}, "env": {"FOO": "1"},
                    "hooks": self.flat_hooks(), "model": "opus"}
        path = self.write_settings(original)
        self.init()
        data = json.loads(path.read_text())
        self.assert_nested(path)
        self.assertEqual(data["hooks"], agentdeck.claude_hooks_from_flat(self.flat_hooks())[0])
        for key in ("permissions", "env", "model"):
            self.assertEqual(data[key], original[key])
        self.assertEqual(list(data), list(original))

    def test_init_leaves_nested_file_untouched(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        path = self.write_settings({"permissions": {"allow": ["Bash(make *)"]},
                                    "hooks": agentdeck.profile_hooks("acme")})
        before = path.read_bytes()
        self.init()
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(path.with_name("settings.json.bak").exists())

    def test_init_without_settings_does_not_call_repair(self):
        self.global_config.write_text(json.dumps({"harness": "claude"}))
        with patch("agentdeck.repair_claude_settings") as repair:
            self.init()
        repair.assert_not_called()
        self.assertEqual(json.loads(self.settings_file().read_text())["hooks"],
                         agentdeck.profile_hooks("acme"))

    def test_copilot_init_does_not_touch_claude_settings(self):
        self.global_config.write_text(json.dumps({"harness": "copilot"}))
        path = self.write_settings({"hooks": self.flat_hooks()})
        before = path.read_bytes()
        with patch("agentdeck.repair_claude_settings") as repair:
            self.init()
        repair.assert_not_called()
        self.assertEqual(path.read_bytes(), before)


    def stale_copilot_home(self):
        prefix, script = StablePathTest.fake_brew(self)
        stable = agentdeck.agentdeck_script(script)
        home = self.root / "copilot-global"
        dest = agentdeck.install_copilot_hooks(home)
        data = json.loads(dest.read_text())
        for entries in data["hooks"].values():
            for entry in entries:
                entry["command"] = "python3 %s hook-auto" % StaleScriptRepairTest.STALE
        dest.write_text(json.dumps(data, indent=2) + "\n")
        return home, dest, data, stable

    def test_copilot_launch_repairs_global_hook_file(self):
        home, dest, before, stable = self.stale_copilot_home()
        os.environ["COPILOT_HOME"] = str(home)
        self.set_harness("copilot")
        seen = {}

        def execvp(file, args):
            seen["home"] = os.environ.get("COPILOT_HOME")

        with patch("agentdeck.agentdeck_script", return_value=stable):
            ex = self.launch(execvp)
        ex.assert_called_once()
        self.assertEqual(ex.call_args[0][0], "copilot")
        self.assertEqual(seen["home"], str(agentdeck.copilot_runtime_home("acme")))
        data = json.loads(dest.read_text())
        self.assertEqual(data["version"], before["version"])
        self.assertEqual(list(data["hooks"]), list(before["hooks"]))
        for event, entries in data["hooks"].items():
            for new, old in zip(entries, before["hooks"][event]):
                self.assertEqual(new["command"], "python3 %s hook-auto" % stable)
                self.assertEqual(new["timeoutSec"], old["timeoutSec"])
                self.assertEqual(new.get("matcher"), old.get("matcher"))

    def test_copilot_launch_uses_home_copilot_by_default(self):
        home, dest, before, stable = self.stale_copilot_home()
        fake_home = self.root / "userhome"
        fake_home.mkdir()
        shutil.move(str(home), str(fake_home / ".copilot"))
        dest = fake_home / ".copilot" / "hooks" / "agentdeck.json"
        os.environ.pop("COPILOT_HOME", None)
        self.set_harness("copilot")
        with patch.dict(os.environ, {"HOME": str(fake_home)}), \
                patch("agentdeck.agentdeck_script", return_value=stable):
            self.launch(None)
        self.assertIn("python3 %s hook-auto" % stable, dest.read_text())

    def test_copilot_hook_repair_failure_never_blocks_launch(self):
        self.set_harness("copilot")
        os.environ["COPILOT_HOME"] = str(self.root / "copilot-global")
        with patch("agentdeck.repair_copilot_hook_file", side_effect=RuntimeError("boom")) as rep:
            ex = self.launch(None)
        rep.assert_called_once()
        self.assertEqual(ex.call_args[0][0], "copilot")

    def test_claude_launch_does_not_touch_copilot_hook_file(self):
        self.write_settings({"hooks": self.flat_hooks()})
        with patch("agentdeck.repair_copilot_hook_file") as rep:
            self.launch(None)
        rep.assert_not_called()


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
            subprocess.check_output([sys.executable, str(HERE.parent / "agentdeck.py"), "feedback_items", "acme", "--all"], text=True).splitlines()))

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
        return subprocess.run([sys.executable, str(AGENTDECK), "usage", "acme"] + list(args),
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
                            'esac\nexit 0\n' % log)
            fake.chmod(0o755)
            script = 'say() { echo "$*"; }\nHOME_DIR=/x\nAGENTDECK="python3 /x/agentdeck.py"\n' + block
            env = dict(os.environ, PATH="%s:%s" % (d, os.environ["PATH"]))
            p = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 0, p.stderr)
            calls = log.read_text().splitlines()
        self.assertTrue(any("split-window -v -l 50% -t old:1.4" in c and "usage old" in c for c in calls), calls)
        self.assertIn("-L agentdeck select-pane -t old:1.5 -T Usage", calls)
        self.assertFalse(any("respawn-pane -k -t old:1.5" in c for c in calls), calls)
        self.assertTrue(any("respawn-pane -k -t new:1.5" in c and "usage new" in c for c in calls), calls)
        self.assertFalse(any("split-window" in c and "new:" in c for c in calls), calls)

    def test_scripts_parse(self):
        p = subprocess.run(["bash", "-n", str(HERE.parent / "bin" / "agentdeck"),
                            str(HERE.parent / "bin" / "update")], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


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
        (self.client / "CLAUDE.md").write_text("# AgentDeck: acme\n")  # read by `agentdeck.py prompt`
        stamp = self.root / "update-stamp"
        stamp.write_text("fresh\n")
        self.env = {k: v for k, v in os.environ.items() if k != "TMUX"}
        self.env.update({
            "PATH": "%s:%s" % (self.stub_dir, os.environ.get("PATH", "")),
            "TMUX_STUB_LOG": str(self.tmux_log),
            "AGENTDECK_ROOT": str(self.root),
            "AGENTDECK_HOME": str(self.root / "clients"),
            "AGENTDECK_WORKSPACES": str(self.root / "ws-home"),
            "AGENTDECK_CONFIG": str(self.global_config),
            "AGENTDECK_UPDATE_STAMP": str(stamp),
            "COPILOT_HOME": str(self.root / "copilot-home"),
            "TERM": "dumb",
        })

    def run_launcher(self, *args):
        launcher = HERE.parent / "bin" / "agentdeck"
        return subprocess.run([str(launcher), "acme", *args], capture_output=True, text=True,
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
        os.environ["AGENTDECK_WORKSPACES"] = str(ws_home)
        with patch.object(agentdeck, "agentdeck_script", return_value=self.STABLE):
            self.assert_stable(json.dumps(agentdeck.profile_hooks("acme")))
            home = self.root / "copilot-home"
            self.assert_stable(agentdeck.install_copilot_hooks(home).read_text())
            agentdeck.init_client("fresh")
            settings = json.loads((agentdeck.client_dir("fresh") / ".claude" / "settings.json").read_text())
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


class StaleScriptRepairTest(Base):
    """Stale versioned Cellar paths are rewritten to the stable script path."""

    STALE = "/opt/homebrew/Cellar/agentdeck/0.2.1/libexec/agentdeck.py"
    settings_file = ClaudeRepairTest.settings_file
    write_settings = ClaudeRepairTest.write_settings
    repair = ClaudeRepairTest.repair
    fake_brew = StablePathTest.fake_brew

    def setUp(self):
        super().setUp()
        prefix, script = self.fake_brew()
        self.stable = agentdeck.agentdeck_script(script)
        self.assertEqual(self.stable, prefix / "opt" / "agentdeck" / "libexec" / "agentdeck.py")
        patcher = patch("agentdeck.agentdeck_script", return_value=self.stable)
        patcher.start()
        self.addCleanup(patcher.stop)

    def nested(self, path):
        entry = {"type": "command", "command": "python3 %s hook acme" % path, "timeout": 10}
        return {"PreToolUse": [{"matcher": ".*", "hooks": [dict(entry)]}],
                "SessionStart": [{"hooks": [dict(entry)]}]}

    def settings(self, path):
        return {"permissions": {"allow": ["Bash(python3 %s *)" % path, "Bash(make *)"],
                                "deny": ["Bash(rm -rf %s)" % path]},
                "env": {"FOO": "1"}, "hooks": self.nested(path), "model": "opus"}

    def test_helper_replaces_only_versioned_cellar_paths(self):
        text, changed = agentdeck.replace_stale_script("python3 %s hook acme" % self.STALE)
        self.assertTrue(changed)
        self.assertEqual(text, "python3 %s hook acme" % self.stable)
        for same in ("python3 /x/agentdeck.py hook acme", "python3 %s hook acme" % self.stable,
                     "Bash(make *)", "/opt/homebrew/Cellar/other/1.0/libexec/agentdeck.py"):
            self.assertEqual(agentdeck.replace_stale_script(same), (same, False))

    def test_helper_keeps_text_around_the_path(self):
        text, changed = agentdeck.replace_stale_script("Bash(%s *)" % self.STALE)
        self.assertTrue(changed)
        self.assertEqual(text, "Bash(%s *)" % self.stable)

    def test_helper_skips_when_stable_path_is_the_same(self):
        with patch("agentdeck.agentdeck_script", return_value=Path(self.STALE)):
            self.assertEqual(agentdeck.replace_stale_script(self.STALE), (self.STALE, False))

    def test_stale_claude_hook_and_permission_paths_rewritten(self):
        original = self.settings(self.STALE)
        path = self.write_settings(original)
        before = path.read_bytes()
        result, err = self.repair()
        self.assertTrue(result)
        data = json.loads(path.read_text())
        self.assertEqual(data["hooks"], self.nested(self.stable))
        self.assertEqual(data["permissions"]["allow"],
                         ["Bash(python3 %s *)" % self.stable, "Bash(make *)"])
        self.assertEqual(data["permissions"]["deny"], original["permissions"]["deny"])
        for key in ("env", "model"):
            self.assertEqual(data[key], original[key])
        self.assertEqual(list(data), list(original))
        self.assertEqual(path.with_name("settings.json.bak").read_bytes(), before)
        self.assertIn("repaired", err)

    def test_flat_hooks_with_stale_paths_converted_and_rewritten(self):
        flat = {"SessionStart": [{"type": "command", "command": "python3 %s hook acme" % self.STALE,
                                  "timeoutSec": 10}]}
        path = self.write_settings({"hooks": flat})
        result, _ = self.repair()
        self.assertTrue(result)
        self.assertEqual(json.loads(path.read_text())["hooks"], {"SessionStart": [{"hooks": [
            {"type": "command", "command": "python3 %s hook acme" % self.stable, "timeout": 10}]}]})

    def test_stale_permission_only_is_rewritten(self):
        path = self.write_settings({"permissions": {"allow": ["Bash(python3 %s *)" % self.STALE]}})
        result, _ = self.repair()
        self.assertTrue(result)
        self.assertEqual(json.loads(path.read_text())["permissions"]["allow"],
                         ["Bash(python3 %s *)" % self.stable])

    def test_current_paths_are_left_alone(self):
        path = self.write_settings(self.settings(self.stable))
        before = path.read_bytes()
        mtime = path.stat().st_mtime_ns
        result, err = self.repair()
        self.assertFalse(result)
        self.assertEqual(err, "")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(path.stat().st_mtime_ns, mtime)
        self.assertFalse(path.with_name("settings.json.bak").exists())

    def test_odd_permissions_are_left_alone(self):
        path = self.write_settings({"permissions": {"allow": "not a list"}, "hooks": {"A": "x"}})
        before = path.read_bytes()
        result, _ = self.repair()
        self.assertFalse(result)
        self.assertEqual(path.read_bytes(), before)

    # repair_copilot_hook_file()

    def copilot_file(self, command_path, home=None):
        home = home or self.root / "copilot-global"
        dest = agentdeck.install_copilot_hooks(home)
        data = json.loads(dest.read_text())
        for entries in data["hooks"].values():
            for entry in entries:
                entry["command"] = "python3 %s hook-auto" % command_path
        dest.write_text(json.dumps(data, indent=2) + "\n")
        return dest

    def repair_copilot(self, path):
        from io import StringIO
        err = StringIO()
        with patch("sys.stderr", err):
            result = agentdeck.repair_copilot_hook_file(path)
        return result, err.getvalue()

    def test_copilot_hook_file_repaired(self):
        dest = self.copilot_file(self.STALE)
        before = json.loads(dest.read_text())
        result, _ = self.repair_copilot(dest)
        self.assertTrue(result)
        data = json.loads(dest.read_text())
        self.assertEqual(data["version"], before["version"])
        self.assertEqual(list(data["hooks"]), list(before["hooks"]))
        for event, entries in data["hooks"].items():
            for new, old in zip(entries, before["hooks"][event]):
                self.assertEqual(new["command"], "python3 %s hook-auto" % self.stable)
                self.assertEqual({k: v for k, v in new.items() if k != "command"},
                                 {k: v for k, v in old.items() if k != "command"})
                self.assertEqual(new["timeoutSec"], 10)
        self.assertEqual(json.loads(dest.with_name("agentdeck.json.bak").read_text()), before)

    def test_copilot_current_file_left_alone(self):
        dest = self.copilot_file(self.stable)
        before = dest.read_bytes()
        mtime = dest.stat().st_mtime_ns
        result, err = self.repair_copilot(dest)
        self.assertFalse(result)
        self.assertEqual(err, "")
        self.assertEqual(dest.read_bytes(), before)
        self.assertEqual(dest.stat().st_mtime_ns, mtime)

    def test_copilot_missing_file_is_ignored(self):
        result, err = self.repair_copilot(self.root / "nope" / "hooks" / "agentdeck.json")
        self.assertFalse(result)
        self.assertEqual(err, "")
        self.assertFalse((self.root / "nope").exists())

    def test_copilot_malformed_file_warns_and_is_left_alone(self):
        dest = self.root / "copilot-global" / "hooks" / "agentdeck.json"
        dest.parent.mkdir(parents=True)
        for raw in ("{not json", "[1, 2]", '{"hooks": "x"}'):
            dest.write_text(raw)
            result, err = self.repair_copilot(dest)
            self.assertFalse(result)
            self.assertIn("left unchanged", err)
            self.assertEqual(dest.read_text(), raw)

    def test_copilot_repair_never_raises(self):
        dest = self.copilot_file(self.STALE)
        before = dest.read_bytes()
        with patch("agentdeck.os.replace", side_effect=OSError("disk full")):
            result, err = self.repair_copilot(dest)
        self.assertFalse(result)
        self.assertIn("could not repair", err)
        self.assertEqual(dest.read_bytes(), before)
        self.assertEqual(sorted(p.name for p in dest.parent.iterdir()),
                         ["agentdeck.json", "agentdeck.json.bak"])


class ThreadCliTest(Base):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(AGENTDECK), *args],
            capture_output=True,
            text=True,
            check=False,
            env=dict(os.environ),
        )

    def test_help_documents_thread_workflow_and_legacy_aliases(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("thread <client> save|list|close", result.stdout)
        self.assertIn("note/ledger/close remain compatibility aliases", result.stdout)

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

    def test_legacy_note_ledger_and_close_commands_remain_usable(self):
        noted = self.run_cli("note", "acme", "legacy", "thread")
        self.assertEqual(noted.returncode, 0)
        self.assertEqual(noted.stdout.strip(), "on the books as L1")

        listed = self.run_cli("ledger", "acme")
        self.assertEqual(listed.returncode, 0)
        self.assertIn("legacy thread", listed.stdout)

        closed = self.run_cli("close", "acme", "L1")
        self.assertEqual(closed.returncode, 0)
        self.assertEqual(closed.stdout.strip(), "closed 1")

    def test_cli_saved_thread_reaches_session_context_and_board(self):
        self.run_cli("thread", "acme", "save", "carry this into the next session")
        context = agentdeck.ledger_context("acme")
        board = agentdeck.strip_ansi(agentdeck.render_board("acme", 100))
        self.assertIn("carry this into the next session", context)
        self.assertIn("○ L1 · carry this into the next session", board)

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
    """Models, plugins, skills and personality are set per client, in agentdeck.json."""

    def set_profile(self, **extra):
        data = json.loads((self.client / "agentdeck.json").read_text())
        data.update(extra)
        (self.client / "agentdeck.json").write_text(json.dumps(data))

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
        with self.assertRaisesRegex(RuntimeError, "build must be a model name"):
            agentdeck.agents_json("acme")
        self.set_profile(models={}, skills={"pdf": "maybe"})
        with self.assertRaisesRegex(RuntimeError, "pdf must be one of"):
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
        self.assertEqual(data["enabledPlugins"], {"a@m": True, "b@m": False, "other@m": False,
                                                  "superpowers@claude-plugins-official": False})
        self.assertEqual(data["skillOverrides"], {"pdf": "off"})
        self.assertEqual(data["hooks"], {"SessionStart": []})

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
        with patch.object(agentdeck, "plugin_install_path", return_value=root), \
                patch.object(agentdeck, "installed_plugins", return_value=set()):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertEqual(data["permissions"]["allow"], ["Bash(git status*)", "Read(%s/skills/**)" % root])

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
        self.assertEqual(data, {"env": {"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"},
                                "enabledPlugins": {"superpowers@claude-plugins-official": False,
                                                   "x@m": False}})

    def test_client_can_keep_all_its_installed_plugins(self):
        self.set_profile(plugins={"*": True})
        with patch.object(agentdeck, "installed_plugins", return_value={"a@m"}):
            data = json.loads(agentdeck.launch_settings("acme").read_text())
        self.assertEqual(data["enabledPlugins"], {"a@m": True, "superpowers@claude-plugins-official": False})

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
        self.assertEqual(d["subagent_plugins"], ["superpowers@claude-plugins-official"])
        agentdeck.style_path(d["style"])
        agentdeck.personality_path(d["personality"])
        self.assertFalse((Path(agentdeck.__file__).resolve().parent / "defaults.json").exists())

    def test_effective_config_says_where_each_comes_from(self):
        self.global_config.write_text(json.dumps({"personality": "focused", "models": {"qa": "haiku"}}))
        self.set_profile(models={"orchestrator": "opus", "review": "default"})
        models = agentdeck.effective_models("acme")
        self.assertEqual(models["orchestrator"], ("opus", "acme/agentdeck.json"))
        self.assertEqual(models["review"], ("Claude default", "acme/agentdeck.json"))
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

    def test_client_personality_beats_global_but_not_env(self):
        self.global_config.write_text(json.dumps({"personality": "playful"}))
        self.set_profile(personality="focused")
        self.assertEqual(agentdeck.personality_name("acme"), "focused")
        self.assertEqual(agentdeck.personality_name(), "playful")
        os.environ["AGENTDECK_PERSONALITY"] = "default"
        try:
            self.assertEqual(agentdeck.personality_name("acme"), "default")
        finally:
            os.environ.pop("AGENTDECK_PERSONALITY")


class StyleSplitTest(Base):
    """Technical style (git, lint, PR conventions) is per client and separate from personality."""

    def set_profile(self, **extra):
        data = json.loads((self.client / "agentdeck.json").read_text())
        data.update(extra)
        (self.client / "agentdeck.json").write_text(json.dumps(data))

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


if __name__ == "__main__":
    unittest.main()
