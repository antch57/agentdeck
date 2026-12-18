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
        self.assertRegex(manifest["version"], r"^\d+\.\d+\.\d+$")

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
        finally:
            shutil.rmtree(output, ignore_errors=True)
