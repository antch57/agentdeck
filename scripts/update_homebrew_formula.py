#!/usr/bin/env python3
"""Update a Homebrew formula to a released AgentDeck archive."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

SHA256 = re.compile(r"[0-9a-f]{64}\Z")
SEMVER = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")


def update_formula_text(text: str, version: str, sha256: str, repository: str) -> str:
    if not SEMVER.fullmatch(version):
        raise ValueError(f"invalid semantic version: {version}")
    if not SHA256.fullmatch(sha256):
        raise ValueError("sha256 must be 64 lowercase hexadecimal characters")
    url = f"https://github.com/{repository}/releases/download/v{version}/agentdeck-{version}.tar.gz"
    updated, urls = re.subn(r'(?m)^(\s*url )".*"$', rf'\1"{url}"', text, count=1)
    updated, hashes = re.subn(r'(?m)^(\s*sha256 )".*"$', rf'\1"{sha256}"', updated, count=1)
    if urls != 1 or hashes != 1:
        raise ValueError("formula must contain exactly one url and sha256 declaration")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--formula", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--repository", default="antch57/agentdeck")
    args = parser.parse_args()
    formula = args.formula
    formula.write_text(update_formula_text(formula.read_text(), args.version, args.sha256, args.repository))
    print(formula)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
