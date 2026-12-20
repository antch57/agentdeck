import importlib.util
import json
from pathlib import Path
import shutil
import tarfile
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
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertRegex(manifest["version"], r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$")

    def test_package_rejects_semver_leading_zeroes(self):
        self.assertIsNone(package.SEMVER.fullmatch("01.2.3"))

    def test_release_tag_matches_package_version(self):
        manifest = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual(package.validate_tag(f"v{manifest['version']}"), manifest["version"])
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
            version = json.loads((ROOT / "plugin.json").read_text())["version"]
            root = f"agentdeck-{version}/"
            with tarfile.open(output / f"agentdeck-{version}.tar.gz") as archive:
                names = archive.getnames()
            with zipfile.ZipFile(output / f"agentdeck-{version}.zip") as archive:
                zip_names = archive.namelist()
            for nameset in (names, zip_names):
                self.assertIn(root + "install.sh", nameset)
                self.assertIn(root + "agentdeck.py", nameset)
                self.assertIn(root + "plugin.json", nameset)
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

    def test_release_branch_script_pushes_with_lease_and_reports_failures(self):
        script = (ROOT / "scripts" / "release_branch.sh").read_text()
        self.assertIn("set -euo pipefail", script)
        self.assertIn('--force-with-lease="refs/heads/$branch:$remote_sha"', script)
        self.assertIn('git switch -C "$branch" origin/main', script)
        self.assertIn("Failed to query release PR", script)
        self.assertIn("Failed to query remote release branch", script)
        self.assertIn("Failed to fetch origin/main", script)
        self.assertIn("::error::Release branch $branch changed during this run", script)
        self.assertNotIn("git push --set-upstream", script)
        self.assertNotIn("--force ", script)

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

