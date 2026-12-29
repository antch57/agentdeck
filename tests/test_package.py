import importlib.util
import json
from pathlib import Path
import os
import re
import shutil
import tarfile
import tempfile
import zipfile
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "scripts" / "package.py"
SPEC = importlib.util.spec_from_file_location("package", PACKAGE)
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)
RELEASE_SPEC = importlib.util.spec_from_file_location("release_version", ROOT / "scripts" / "release_version.py")
release_version = importlib.util.module_from_spec(RELEASE_SPEC)
RELEASE_SPEC.loader.exec_module(release_version)
FORMULA_SPEC = importlib.util.spec_from_file_location(
    "update_homebrew_formula", ROOT / "scripts" / "update_homebrew_formula.py"
)
update_homebrew_formula = importlib.util.module_from_spec(FORMULA_SPEC)
FORMULA_SPEC.loader.exec_module(update_homebrew_formula)


class PackageTest(unittest.TestCase):
    def test_release_metadata_is_consistent(self):
        result = subprocess.run(
            [sys.executable, str(PACKAGE), "--check"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        )
        self.assertIn("metadata is consistent", result.stdout)

    def test_package_version_matches_plugin_manifest(self):
        text = (ROOT / "VERSION").read_text()
        self.assertRegex(text, r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\n\Z")
        version = text.strip()
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(manifest["version"], version)
        market_version = market["metadata"]["version"] if "metadata" in market else market["plugins"][0]["version"]
        self.assertEqual(market_version, version)

    def test_copilot_plugin_files_are_gone(self):
        tracked = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True
        ).stdout.decode().split("\0")
        for name in ("plugin.json", "hooks.json", ".github/plugin/marketplace.json",
                     "agents/agentdeck.agent.md", "docs/harnesses.md"):
            self.assertNotIn(name, tracked)
        for name in (".claude-plugin/plugin.json", ".claude-plugin/marketplace.json", "hooks/hooks.json"):
            self.assertIn(name, tracked)

    def test_version_prints_from_version_file(self):
        result = subprocess.run([sys.executable, str(ROOT / "agentdeck.py"), "--version"],
                                capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.strip(), "AgentDeck " + (ROOT / "VERSION").read_text().strip())

    def test_release_tooling_names_the_three_version_files(self):
        wanted = ["VERSION", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"]
        for module in (package, release_version):
            self.assertEqual([p.relative_to(ROOT).as_posix() for p in module.VERSION_FILES], wanted)
        branch = (ROOT / "scripts" / "release_branch.sh").read_text()
        self.assertIn("git add " + " ".join(wanted) + "\n", branch)
        self.assertNotIn(".github/plugin", branch)

    def _fixture(self, version, claude_version=None):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        (tmp / ".claude-plugin").mkdir()
        (tmp / "VERSION").write_text(version + "\n")
        claude_version = claude_version or version
        (tmp / ".claude-plugin" / "plugin.json").write_text(json.dumps({"version": claude_version}) + "\n")
        (tmp / ".claude-plugin" / "marketplace.json").write_text(
            json.dumps({"metadata": {"version": claude_version}, "plugins": [{"version": claude_version}]}) + "\n")
        return tmp, tuple(tmp / n for n in ("VERSION", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json"))

    def test_release_bump_rewrites_version_file(self):
        tmp, files = self._fixture("0.1.0")
        original = release_version.VERSION_FILES
        release_version.VERSION_FILES = files
        try:
            release_version.update_metadata("0.1.1")
            self.assertEqual(release_version.package_version(), "0.1.1")
        finally:
            release_version.VERSION_FILES = original
        self.assertEqual((tmp / "VERSION").read_text(), "0.1.1\n")
        market = json.loads((tmp / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual(market["metadata"]["version"], "0.1.1")
        self.assertEqual(json.loads((tmp / ".claude-plugin" / "plugin.json").read_text())["version"], "0.1.1")

    def test_disagreeing_version_files_are_caught(self):
        tmp, files = self._fixture("9.9.9", "0.8.2")
        saved = (package.VERSION_FILES, package.ROOT)
        package.VERSION_FILES, package.ROOT = files, tmp
        try:
            with self.assertRaisesRegex(ValueError, r"version mismatch.*VERSION=9\.9\.9"):
                package.version()
        finally:
            package.VERSION_FILES, package.ROOT = saved

    def test_package_rejects_semver_leading_zeroes(self):
        self.assertIsNone(package.SEMVER.fullmatch("01.2.3"))

    def test_release_tag_matches_package_version(self):
        version = (ROOT / "VERSION").read_text().strip()
        self.assertEqual(package.validate_tag(f"v{version}"), version)
        with self.assertRaisesRegex(ValueError, "does not match package version"):
            package.validate_tag("v9.9.9")
        with self.assertRaisesRegex(ValueError, "vMAJOR.MINOR.PATCH"):
            package.validate_tag("release-0.1.0")

    def test_build_contains_installable_source_files(self):
        output = ROOT / "dist" / "test-package"
        shutil.rmtree(output, ignore_errors=True)
        try:
            subprocess.run(
                [sys.executable, str(PACKAGE), "--output-dir", str(output)],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            )
            version = (ROOT / "VERSION").read_text().strip()
            root = f"agentdeck-{version}/"
            with tarfile.open(output / f"agentdeck-{version}.tar.gz") as archive:
                names = archive.getnames()
            with zipfile.ZipFile(output / f"agentdeck-{version}.zip") as archive:
                zip_names = archive.namelist()
            for nameset in (names, zip_names):
                self.assertIn(root + "install.sh", nameset)
                self.assertIn(root + "agentdeck.py", nameset)
                self.assertIn(root + "VERSION", nameset)
                self.assertNotIn(root + "agentdeck.rb", nameset)
        finally:
            shutil.rmtree(output, ignore_errors=True)

    def test_homebrew_formula_is_a_valid_release_scaffold(self):
        formula = (ROOT / "agentdeck.rb").read_text()
        self.assertIn("class Agentdeck < Formula", formula)
        self.assertIn('homepage "https://github.com/antch57/agentdeck"', formula)
        self.assertRegex(
            formula,
            r'https://github\.com/antch57/agentdeck/releases/download/'
            r'v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)/'
            r'agentdeck-(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.tar\.gz',
        )
        self.assertRegex(formula, r'sha256 "[0-9a-f]{64}"')
        for dependency in ('"gh"', '"git"', '"python"', '"tmux"'):
            self.assertIn(f'depends_on {dependency}', formula)
        self.assertIn("def install", formula)
        self.assertIn("test do", formula)

    def test_homebrew_formula_uses_homebrew_formula_path_helpers(self):
        formula = (ROOT / "agentdeck.rb").read_text()
        self.assertIn('shell_output(bin/"agentdeck")', formula)
        self.assertNotIn('shell_output("#{bin}/agentdeck")', formula)

    def test_conventional_commit_bump_rules(self):
        self.assertEqual(
            release_version.bump_for_commits([("fix(packaging): tighten checks", "")]),
            "patch",
        )
        self.assertEqual(
            release_version.bump_for_commits([("feat: add Homebrew support", "")]),
            "minor",
        )
        self.assertEqual(
            release_version.bump_for_commits([("feat!: change the install contract", "")]),
            "major",
        )
        self.assertIsNone(release_version.bump_for_commits([("chore: tidy CI", "")]))

    def test_homebrew_formula_update_rewrites_release_url_and_checksum(self):
        formula = (ROOT / "agentdeck.rb").read_text()
        updated = update_homebrew_formula.update_formula_text(
            formula,
            "1.2.3",
            "a" * 64,
            "antch57/agentdeck",
        )
        self.assertIn("releases/download/v1.2.3/agentdeck-1.2.3.tar.gz", updated)
        self.assertIn(f'sha256 "{"a" * 64}"', updated)

    def test_release_workflow_retries_archive_download_with_bounded_backoff(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("release_tag:", workflow)
        self.assertIn("default: v0.1.0", workflow)
        self.assertIn("release_tag must match vMAJOR.MINOR.PATCH", workflow)
        self.assertIn("RELEASE_TAG: ${{ github.event_name == 'workflow_dispatch' && inputs.release_tag || github.ref_name }}", workflow)
        self.assertIn(
            "github.event_name == 'workflow_dispatch' && inputs.release_tag || github.ref_name",
            workflow,
        )
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)
        self.assertIn('gh api "repos/${GITHUB_REPOSITORY}/releases/tags/${RELEASE_TAG}"', workflow)
        self.assertIn('| .id', workflow)
        self.assertIn('asset_endpoint="/repos/${GITHUB_REPOSITORY}/releases/assets/${asset_id}"', workflow)
        self.assertIn('gh api', workflow)
        self.assertIn('Accept: application/octet-stream', workflow)
        self.assertNotIn("gh release view", workflow)
        self.assertNotIn("curl --fail", workflow)
        self.assertIn("max_attempts=5", workflow)
        self.assertIn("delay=5", workflow)
        self.assertIn("delay=$((delay * 2))", workflow)
        self.assertIn("Authenticated release archive download failed after $max_attempts attempts", workflow)
        self.assertIn('git switch --track -c "$branch" "origin/$branch"', workflow)
        self.assertIn("Homebrew formula PR already exists", workflow)

    def test_tag_release_dispatches_release_workflow_after_pushing_tag(self):
        workflow = (ROOT / ".github" / "workflows" / "tag-release.yml").read_text()
        self.assertIn("gh workflow run release.yml", workflow)
        self.assertIn('--ref "$RELEASE_TAG"', workflow)
        self.assertIn('-f release_tag="$RELEASE_TAG"', workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)

    def test_tag_release_grants_permissions_to_dispatch_release(self):
        workflow = (ROOT / ".github" / "workflows" / "tag-release.yml").read_text()
        permissions = workflow.split("permissions:", 1)[1].split("jobs:", 1)[0]
        self.assertIn("contents: write", permissions)
        self.assertIn("actions: write", permissions)

    def test_tag_release_dispatch_failure_explains_manual_recovery(self):
        workflow = (ROOT / ".github" / "workflows" / "tag-release.yml").read_text()
        step = workflow.split("- name: Dispatch release workflow", 1)[1]
        self.assertIn("if ! gh workflow run release.yml", step)
        self.assertIn(
            'echo "::error::Could not dispatch release.yml for $RELEASE_TAG. '
            "The tag exists but the release did not start. Start it manually: "
            'gh workflow run release.yml --repo $GITHUB_REPOSITORY --ref $RELEASE_TAG '
            '-f release_tag=$RELEASE_TAG"',
            step,
        )
        self.assertIn("exit 1", step)

    def test_release_workflow_publishes_dispatch_tags_from_requested_tag(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
        self.assertIn('git checkout --detach "$RELEASE_TAG"', workflow)
        self.assertIn("tag_name: ${{ env.RELEASE_TAG }}", workflow)
        self.assertIn("git rev-parse --verify", workflow)

    def test_release_workflow_runs_repository_tests_only_for_push_releases(self):
        workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
        self.assertIn(
            "      - name: Run tests\n"
            "        if: github.event_name == 'push'\n"
            "        run: python3 -m unittest discover -s tests -p 'test_*.py'",
            workflow,
        )

    def test_semantic_version_workflow_calls_release_branch_script(self):
        workflow = (ROOT / ".github" / "workflows" / "semantic-version.yml").read_text()
        self.assertIn("run: bash scripts/release_branch.sh", workflow)
        self.assertIn("VERSION: ${{ steps.release.outputs.version }}", workflow)
        self.assertIn("BUMP: ${{ steps.release.outputs.bump }}", workflow)
        self.assertIn("PREVIOUS_TAG: ${{ steps.release.outputs.previous_tag }}", workflow)
        self.assertIn("GH_TOKEN: ${{ github.token }}", workflow)
        self.assertNotIn("git push --set-upstream", workflow)
        self.assertNotIn('git switch --track -c "$branch" "origin/$branch"', workflow)

    def test_release_branch_script_never_pushes_unconditionally(self):
        script = (ROOT / "scripts" / "release_branch.sh").read_text()
        code = "\n".join(line.split("#", 1)[0] for line in script.splitlines())
        self.assertIsNone(re.search(r"--force(?!-with-lease)", code))
        self.assertIsNone(re.search(r"\bpush\b[^\n]*\s-[a-zA-Z]*f[a-zA-Z]*(\s|$)", code))
        self.assertIsNone(re.search(r"\bpush\b[^\n]*\s\+\S", code))
        self.assertIn("--force-with-lease=", code)
        self.assertNotIn("--set-upstream", script)

    def test_shell_validation_covers_release_branch_script(self):
        for name in ("ci.yml", "release.yml"):
            workflow = (ROOT / ".github" / "workflows" / name).read_text()
            self.assertIn(
                "bash -n install.sh uninstall.sh bin/agentdeck bin/update bin/make-notifier "
                "hooks/agentdeck-hook.sh scripts/release_branch.sh",
                workflow,
            )

    def test_semantic_version_workflow_skips_release_merge_commits(self):
        workflow = (ROOT / ".github" / "workflows" / "semantic-version.yml").read_text()
        self.assertIn(
            "!startsWith(github.event.head_commit.message, 'chore(release): v')",
            workflow,
        )


GH_STUB = """#!{python}
import json
import sys
from pathlib import Path

state_path = Path({state!r})
state = json.loads(state_path.read_text())
args = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["pr", "list"]:
    answers = state["pr_list"]
    index = min(state.get("pr_list_calls", 0), len(answers) - 1)
    state["pr_list_calls"] = state.get("pr_list_calls", 0) + 1
    state_path.write_text(json.dumps(state))
    answer = answers[index]
    if answer is None:
        sys.stderr.write("gh: pr list failed\\n")
        sys.exit(1)
    print(answer)
    sys.exit(0)
if args[:2] == ["pr", "create"]:
    sys.exit(state["pr_create_rc"])
sys.stderr.write("gh stub: unexpected call\\n")
sys.exit(2)
"""

APPLY_HELPER = """import json
import os
import re
import subprocess
import sys
from pathlib import Path

version = os.environ["VERSION"]
written = os.environ.get("APPLY_VERSION", version)
names = () if os.environ.get("APPLY_NOOP") else (
    "VERSION", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json")
for name in names:
    path = Path(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    if name == "VERSION":
        path.write_text(written + "\\n")
        continue
    if name.endswith("marketplace.json"):
        data = {"metadata": {"version": written}, "plugins": [{"version": written}]}
    else:
        data = {"version": written}
    path.write_text(json.dumps(data) + "\\n")
race = os.environ.get("RACE_ORIGIN")
if race:
    branch = "refs/heads/chore/release-v" + version
    def git(*args):
        return subprocess.run(["git", "--git-dir", race, *args], check=True,
                              capture_output=True, text=True).stdout.strip()
    tree = git("rev-parse", "main^{tree}")
    sha = git("commit-tree", tree, "-p", "main", "-m", "other writer")
    git("update-ref", branch, sha)
    Path(os.environ["RACE_SHA_FILE"]).write_text(sha)
"""


class ReleaseBranchScriptTest(unittest.TestCase):
    """Runs scripts/release_branch.sh against temp repos with a stubbed gh."""

    VERSION = "1.2.3"
    BRANCH = "chore/release-v1.2.3"
    MISMATCH_ERROR = (
        "::error::Manifests do not match v1.2.3: main moved since planning. "
        "Nothing was pushed; the next run on main, or a manual dispatch with "
        "dry_run=false, will create it."
    )

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GH_"))}
        self.env.update(
            GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
        )
        seed = self.tmp / "seed"
        self.git("init", "-q", "-b", "main", str(seed))
        (seed / "README.md").write_text("seed\n")
        self.git("add", "README.md", cwd=seed)
        self.git("commit", "-q", "-m", "initial", cwd=seed)
        (seed / "README.md").write_text("seed two\n")
        (seed / "scripts").mkdir()
        shutil.copy(PACKAGE, seed / "scripts" / "package.py")
        self.git("add", "README.md", "scripts/package.py", cwd=seed)
        self.git("commit", "-q", "-m", "second", cwd=seed)
        self.origin = self.tmp / "origin.git"
        self.git("clone", "-q", "--bare", str(seed), str(self.origin))
        self.work = self.tmp / "work"
        self.git("clone", "-q", str(self.origin), str(self.work))

        stub_dir = self.tmp / "bin"
        stub_dir.mkdir()
        self.gh_state = self.tmp / "gh_state.json"
        self.gh_log = self.tmp / "gh_log.jsonl"
        self.gh_log.write_text("")
        gh = stub_dir / "gh"
        gh.write_text(GH_STUB.format(python=sys.executable, state=str(self.gh_state), log=str(self.gh_log)))
        gh.chmod(0o755)
        helper = self.tmp / "apply_helper.py"
        helper.write_text(APPLY_HELPER)
        self.env["PATH"] = str(stub_dir) + os.pathsep + self.env.get("PATH", "")
        self.env["RELEASE_APPLY_CMD"] = f"{sys.executable} {helper}"
        self.env["VERSION"] = self.VERSION
        self.env["BUMP"] = "patch"
        self.env["PREVIOUS_TAG"] = "v1.2.2"
        self.race_sha_file = self.tmp / "race_sha"

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True
        ).stdout.strip()

    def origin_git(self, *args):
        return self.git("--git-dir", str(self.origin), *args)

    def origin_refs(self):
        return self.origin_git("for-each-ref", "--format=%(refname) %(objectname)")

    def remote_branch_sha(self):
        out = self.origin_git("for-each-ref", "--format=%(objectname)", f"refs/heads/{self.BRANCH}")
        return out or None

    def make_stale_branch(self):
        root = self.origin_git("rev-list", "--max-parents=0", "main")
        tree = self.origin_git("rev-parse", f"{root}^{{tree}}")
        sha = self.origin_git("commit-tree", tree, "-p", root, "-m", "chore(release): v1.2.3 (stale)")
        self.origin_git("update-ref", f"refs/heads/{self.BRANCH}", sha)
        return sha

    def run_script(self, pr_list, pr_create_rc=0, race=False):
        self.gh_state.write_text(json.dumps({"pr_list": pr_list, "pr_create_rc": pr_create_rc}))
        if race:
            self.env["RACE_ORIGIN"] = str(self.origin)
            self.env["RACE_SHA_FILE"] = str(self.race_sha_file)
        result = subprocess.run(
            ["bash", str(ROOT / "scripts" / "release_branch.sh")],
            cwd=self.work, env=self.env, capture_output=True, text=True,
        )
        result.output = result.stdout + result.stderr
        return result

    def gh_calls(self):
        return [json.loads(line) for line in self.gh_log.read_text().splitlines()]

    def pr_creates(self):
        return [call for call in self.gh_calls() if call[:2] == ["pr", "create"]]

    def assert_fresh_release_commit(self):
        sha = self.remote_branch_sha()
        self.assertIsNotNone(sha)
        main = self.origin_git("rev-parse", "refs/heads/main")
        self.assertEqual(self.origin_git("rev-parse", f"{sha}^"), main)
        self.assertEqual(self.origin_git("log", "-1", "--format=%s", sha), "chore(release): v1.2.3")
        self.assertEqual(self.origin_git("rev-list", "--count", f"main..{sha}"), "1")

    def test_no_branch_no_pr_creates_branch_and_pr(self):
        result = self.run_script(["0"])
        self.assertEqual(result.returncode, 0, result.output)
        self.assert_fresh_release_commit()
        creates = self.pr_creates()
        self.assertEqual(len(creates), 1)
        self.assertIn("--base", creates[0])
        self.assertEqual(creates[0][creates[0].index("--base") + 1], "main")
        self.assertEqual(creates[0][creates[0].index("--head") + 1], self.BRANCH)

    def test_open_pr_leaves_branch_alone(self):
        stale = self.make_stale_branch()
        result = self.run_script(["1"])
        self.assertEqual(result.returncode, 0, result.output)
        self.assertIn(f"Release PR {self.BRANCH} already exists", result.output)
        self.assertEqual(self.remote_branch_sha(), stale)
        self.assertEqual(self.pr_creates(), [])

    def test_stale_branch_without_pr_is_replaced(self):
        stale = self.make_stale_branch()
        result = self.run_script(["0"])
        self.assertEqual(result.returncode, 0, result.output)
        self.assertNotIn("non-fast-forward", result.output)
        self.assertNotEqual(self.remote_branch_sha(), stale)
        self.assert_fresh_release_commit()
        self.assertEqual(len(self.pr_creates()), 1)

    def test_lost_race_with_open_pr_exits_zero(self):
        result = self.run_script(["0", "1"], race=True)
        self.assertEqual(result.returncode, 0, result.output)
        self.assertEqual(self.remote_branch_sha(), self.race_sha_file.read_text())
        self.assertEqual(self.pr_creates(), [])

    def test_lost_race_over_stale_branch_keeps_other_writer(self):
        self.make_stale_branch()
        result = self.run_script(["0", "1"], race=True)
        self.assertEqual(result.returncode, 0, result.output)
        self.assertEqual(self.remote_branch_sha(), self.race_sha_file.read_text())
        self.assertEqual(self.pr_creates(), [])

    def test_lost_race_without_pr_fails_naming_branch(self):
        result = self.run_script(["0", "0"], race=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            f"::error::Push of {self.BRANCH} was rejected: another writer moved it, "
            "or see the git error above; re-run the workflow if it was a race.",
            result.output,
        )
        self.assertEqual(self.remote_branch_sha(), self.race_sha_file.read_text())
        self.assertEqual(self.pr_creates(), [])

    def test_version_moved_since_planning_fails_without_pushing(self):
        self.env["APPLY_VERSION"] = "1.2.4"
        before = self.origin_refs()
        result = self.run_script(["0"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(self.MISMATCH_ERROR, result.output)
        self.assertNotIn("Re-run the workflow", result.output)
        self.assertEqual(self.origin_refs(), before)
        self.assertEqual(self.pr_creates(), [])

    def test_apply_without_bump_fails_without_pushing(self):
        self.env["APPLY_NOOP"] = "1"
        before = self.origin_refs()
        result = self.run_script(["0"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(self.MISMATCH_ERROR, result.output)
        self.assertNotIn("version moved", result.output)
        self.assertEqual(self.origin_refs(), before)
        self.assertEqual(self.pr_creates(), [])

    def test_pr_create_race_rechecks_and_exits_zero(self):
        result = self.run_script(["0", "1"], pr_create_rc=1)
        self.assertEqual(result.returncode, 0, result.output)
        self.assertIn("another run already opened it", result.output)
        self.assertEqual(len(self.pr_creates()), 1)
        self.assert_fresh_release_commit()

    def test_pr_create_failure_without_pr_fails(self):
        result = self.run_script(["0", "0"], pr_create_rc=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"Failed to create release PR for {self.BRANCH}", result.output)
        self.assertEqual(len(self.pr_creates()), 1)

    def test_pr_list_failure_fails_without_pushing(self):
        before = self.origin_refs()
        result = self.run_script([None])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"Failed to query release PR {self.BRANCH}", result.output)
        self.assertEqual(self.origin_refs(), before)
        self.assertEqual(self.pr_creates(), [])

    def test_ls_remote_failure_fails_without_pushing(self):
        before = self.origin_refs()
        self.git("remote", "set-url", "origin", str(self.tmp / "missing.git"), cwd=self.work)
        result = self.run_script(["0"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"Failed to query remote release branch {self.BRANCH}", result.output)
        self.assertEqual(self.origin_refs(), before)
        self.assertEqual(self.pr_creates(), [])

    def test_fetch_failure_when_origin_has_no_main(self):
        self.origin_git("update-ref", "-d", "refs/heads/main")
        before = self.origin_refs()
        result = self.run_script(["0"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Failed to fetch origin/main", result.output)
        self.assertEqual(self.origin_refs(), before)
        self.assertEqual(self.pr_creates(), [])

    def test_version_unset_fails_before_any_call(self):
        del self.env["VERSION"]
        before = self.origin_refs()
        result = self.run_script(["0"])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("VERSION is required", result.output)
        self.assertEqual(self.gh_calls(), [])
        self.assertEqual(self.origin_refs(), before)


class CopilotHookCleanupTest(unittest.TestCase):
    """install.sh and uninstall.sh remove AgentDeck's old Copilot hook file."""

    OURS = '{"hooks": {"x": [{"command": "python3 /x/agentdeck.py hook-auto --copilot"}]}}'

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = self.tmp / "home"
        self.prefix = self.tmp / "bin"
        self.copilot = self.tmp / "copilot"
        self.stubs = self.tmp / "stubs"
        for path in (self.home, self.prefix, self.stubs, self.copilot / "hooks"):
            path.mkdir(parents=True)
        stub = self.stubs / "uname"
        stub.write_text("#!/bin/sh\necho Linux\n")
        stub.chmod(0o755)
        self.hook = self.copilot / "hooks" / "agentdeck.json"
        self.disabled = self.copilot / "hooks" / "agentdeck.json.disable"

    def run_script(self, script, *args):
        env = {
            "HOME": str(self.home),
            "COPILOT_HOME": str(self.copilot),
            "PATH": f"{self.stubs}{os.pathsep}{os.environ['PATH']}",
        }
        return subprocess.run(
            ["bash", str(ROOT / script), *args, "--prefix", str(self.prefix)],
            env=env, capture_output=True, text=True,
        )

    def test_uninstall_removes_agentdeck_hook_file(self):
        self.hook.write_text(self.OURS)
        result = self.run_script("uninstall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.hook.exists())
        self.assertIn(f"Removed old Copilot hook: {self.hook}", result.stdout)

    def test_install_removes_agentdeck_hook_file_before_macos_check(self):
        self.hook.write_text(self.OURS)
        result = self.run_script("install.sh", "--no-notifier")
        self.assertFalse(self.hook.exists())
        self.assertIn(f"Removed old Copilot hook: {self.hook}", result.stdout)

    def test_install_check_removes_nothing(self):
        self.hook.write_text(self.OURS)
        self.run_script("install.sh", "--check")
        self.assertEqual(self.hook.read_text(), self.OURS)

    def test_foreign_hook_file_and_disable_sibling_are_kept(self):
        self.hook.write_text('{"hooks": {}}')
        self.disabled.write_text(self.OURS)
        for script in ("uninstall.sh", "install.sh"):
            result = self.run_script(script)
            if script == "uninstall.sh":
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.hook.read_text(), '{"hooks": {}}')
            self.assertEqual(self.disabled.read_text(), self.OURS)
            self.assertNotIn("Removed old Copilot hook", result.stdout)

    def test_file_naming_only_one_marker_is_kept(self):
        self.hook.write_text('{"command": "python3 /x/agentdeck.py status"}')
        result = self.run_script("uninstall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.hook.exists())

    def test_missing_file_is_not_an_error(self):
        result = self.run_script("uninstall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Copilot", result.stdout)

    def test_symlink_is_not_removed(self):
        target = self.tmp / "elsewhere.json"
        target.write_text(self.OURS)
        self.hook.symlink_to(target)
        result = self.run_script("uninstall.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.hook.is_symlink())
        self.assertTrue(target.exists())

    def test_installer_installs_no_copilot_hook(self):
        text = (ROOT / "install.sh").read_text()
        self.assertNotIn("install-hooks", text)
        self.assertNotRegex(text, r"(?m)^\s*(have )?copilot\b")

