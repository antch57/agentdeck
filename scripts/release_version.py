#!/usr/bin/env python3
"""Plan or apply semantic versions from Conventional Commit messages."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_FILES = (
    ROOT / "VERSION",
    ROOT / ".claude-plugin" / "plugin.json",
    ROOT / ".claude-plugin" / "marketplace.json",
)
SEMVER = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
COMMIT = re.compile(r"^(?P<type>[a-z]+)(?:\([^)]*\))?(?P<breaking>!)?:\s")
RELEASE_TYPES = {"docs", "feat", "fix", "perf", "refactor", "revert"}


def package_version() -> str:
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
        versions.append(value)
    if len(set(versions)) != 1 or not SEMVER.fullmatch(versions[0]):
        raise ValueError(f"package metadata has inconsistent or invalid versions: {versions}")
    return versions[0]


def latest_tag() -> str | None:
    tags = subprocess.run(
        ["git", "-C", str(ROOT), "tag", "--list", "v*.*.*", "--sort=-version:refname"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    return next((tag for tag in tags if re.fullmatch(r"v" + SEMVER.pattern, tag)), None)


def commits_since(ref: str | None) -> list[tuple[str, str]]:
    revision = f"{ref}..HEAD" if ref else "HEAD"
    output = subprocess.run(
        ["git", "-C", str(ROOT), "log", revision, "--format=%s%x00%b%x1e"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    commits = []
    for record in output.split("\x1e"):
        fields = record.strip("\n").split("\x00", 1)
        if len(fields) == 2 and fields[0]:
            commits.append((fields[0], fields[1]))
    return commits


def bump_for_commits(commits: list[tuple[str, str]]) -> str | None:
    bump = None
    for subject, body in commits:
        match = COMMIT.match(subject)
        breaking = bool(match and match.group("breaking")) or bool(
            re.search(r"^BREAKING CHANGE(?:S)?:", body, re.MULTILINE)
        )
        if breaking:
            return "major"
        if not match or match.group("type") not in RELEASE_TYPES:
            continue
        if match.group("type") == "feat":
            bump = "minor" if bump != "major" else bump
        elif bump is None:
            bump = "patch"
    return bump


def increment(version: str, bump: str) -> str:
    major, minor, patch = (int(part) for part in version.split("."))
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def update_metadata(version: str) -> None:
    for path in VERSION_FILES:
        if path.name == "VERSION":
            path.write_text(version + "\n")
            continue
        data = json.loads(path.read_text())
        if path.name == "marketplace.json":
            if "metadata" in data:
                data["metadata"]["version"] = version
            else:
                data["plugins"][0]["version"] = version
        else:
            data["version"] = version
        path.write_text(json.dumps(data, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="plan without changing metadata")
    parser.add_argument("--apply", action="store_true", help="update all package manifests")
    parser.add_argument("--github-output", type=Path, help="write release, version, and bump outputs")
    args = parser.parse_args()
    if args.apply and args.dry_run:
        parser.error("--apply and --dry-run are mutually exclusive")

    current = package_version()
    tag = latest_tag()
    if tag is None:
        print("No previous semantic version tag; bootstrap the first release manually.")
        return 0
    tagged_version = tag[1:]
    if current != tagged_version:
        raise SystemExit(f"package version {current} does not match latest tag {tag}")
    commits = commits_since(tag)
    bump = bump_for_commits(commits)
    if bump is None:
        print(f"No release-worthy Conventional Commits since {tag}.")
        return 0
    next_version = increment(current, bump)
    print(f"{tag} -> v{next_version} ({bump})")
    if args.apply:
        update_metadata(next_version)
    if args.github_output:
        args.github_output.write_text(
            f"release=true\nversion={next_version}\nbump={bump}\nprevious_tag={tag}\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
