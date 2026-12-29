#!/usr/bin/env python3
"""Build reproducible source archives for an AgentDeck release."""

from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILES = (
    ROOT / "VERSION",
    ROOT / ".claude-plugin" / "plugin.json",
    ROOT / ".claude-plugin" / "marketplace.json",
)
ARCHIVE_EXCLUDED_TOP_LEVEL = {"Formula"}
ARCHIVE_EXCLUDED_FILES = {"agentdeck.rb"}
SEMVER = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")


def version() -> str:
    versions = []
    for path in VERSION_FILES:
        if path.name == "VERSION":
            value = path.read_text().strip()
        else:
            data = json.loads(path.read_text())
            if path.name == "marketplace.json":
                value = data["metadata"]["version"] if "metadata" in data else data["plugins"][0]["version"]
            else:
                value = data["version"]
        versions.append((path, value))
    values = {value for _, value in versions}
    if len(values) != 1:
        details = ", ".join(f"{path.relative_to(ROOT)}={value}" for path, value in versions)
        raise ValueError(f"version mismatch: {details}")
    value = versions[0][1]
    if not SEMVER.fullmatch(value):
        raise ValueError(f"version must be semantic major.minor.patch: {value}")
    return value


def validate_tag(tag: str) -> str:
    """Validate a release tag and return the matching package version."""
    if not re.fullmatch(r"v" + SEMVER.pattern, tag):
        raise ValueError(f"release tag must use vMAJOR.MINOR.PATCH: {tag}")
    release_version = version()
    if tag != f"v{release_version}":
        raise ValueError(f"release tag {tag} does not match package version {release_version}")
    return release_version


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    return [
        ROOT / name
        for name in result.stdout.decode().split("\0")
        if (
            name
            and Path(name).parts[0] not in ARCHIVE_EXCLUDED_TOP_LEVEL
            and name not in ARCHIVE_EXCLUDED_FILES
        )
    ]


def build(output_dir: Path) -> list[Path]:
    release_version = version()
    files = tracked_files()
    archive_name = f"agentdeck-{release_version}"
    output_dir.mkdir(parents=True, exist_ok=True)
    tar_path = output_dir / f"{archive_name}.tar.gz"
    zip_path = output_dir / f"{archive_name}.zip"

    with tar_path.open("wb") as raw:
        with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for path in files:
                    info = archive.gettarinfo(path, arcname=f"{archive_name}/{path.relative_to(ROOT)}")
                    info.mtime = 0
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    with path.open("rb") as source:
                        archive.addfile(info, source)

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            info = zipfile.ZipInfo(f"{archive_name}/{path.relative_to(ROOT)}")
            info.date_time = (1980, 1, 1, 0, 0, 0)
            info.external_attr = (path.stat().st_mode & 0xFFFF) << 16
            archive.writestr(info, path.read_bytes())
    return [tar_path, zip_path]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="validate release metadata without creating archives")
    parser.add_argument("--tag", help="validate a vMAJOR.MINOR.PATCH tag against package metadata")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    release_version = version()
    if args.tag:
        release_version = validate_tag(args.tag)
    if args.check:
        print(f"AgentDeck version {release_version}: metadata is consistent")
        return 0
    for path in build(args.output_dir):
        print(path.relative_to(ROOT) if path.is_relative_to(ROOT) else os.fspath(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
