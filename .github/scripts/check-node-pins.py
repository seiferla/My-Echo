#!/usr/bin/env python3
"""Check that the Node.js versions pinned in this repo are not behind.

Why: Trivy cannot see the Node version from actions/setup-node or from a
`node:` Docker tag in a script. A Node.js security release (for example
CVE-2026-143945, fixed in 26.15.1) would go unnoticed.

How:
- Find Node pins in workflow files, shell scripts and Dockerfiles.
- Compare each exact pin (26.15.1) with the newest stable release of the
  same major line from https://nodejs.org/dist/index.json.
- A floating pin ("26", "26.15") resolves to the newest release at run time,
  so it is fine.

We do NOT use the "security" flag of the feed: it was not set for 26.15.1,
which is exactly the release that fixed a critical bug.

Exit code:
- default: only prints warnings (pull requests must not break because the
  outside world changed).
- --strict: exit 1 if a pin is behind (used for the daily scheduled run).

Usage: check-node-pins.py [--strict] [--index FILE]   (--index = offline test)
"""

import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

INDEX_URL = "https://nodejs.org/dist/index.json"
VERSION = r"(\d+(?:\.\d+){0,2})"
PATTERNS = [
    re.compile(r"\bnode:" + VERSION),  # Docker tag: node:26.15.1-slim
    re.compile(r"NODE_VERSION:\s*[\"']?" + VERSION),  # env in workflows
    re.compile(r"node-version:\s*[\"']" + VERSION),  # setup-node, literal
]


def to_tuple(text: str) -> tuple:
    return tuple(int(part) for part in text.split("."))


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", ".github", "deploy", "backend", "mobile-app", "*Dockerfile"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    wanted = (".yml", ".yaml", ".sh", "Dockerfile")
    return [f for f in out.splitlines() if f.endswith(wanted)]


def find_pins() -> list[tuple[str, int, str]]:
    pins = []
    for name in tracked_files():
        for number, line in enumerate(Path(name).read_text().splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for pattern in PATTERNS:
                for match in pattern.finditer(line):
                    pins.append((name, number, match.group(1)))
    return pins


def load_releases(index_file: str | None) -> list[tuple]:
    if index_file:
        data = json.loads(Path(index_file).read_text())
    else:
        with urllib.request.urlopen(INDEX_URL, timeout=30) as response:
            data = json.load(response)
    # Stable releases only: alpha / rc versions contain a "-".
    return [to_tuple(r["version"].lstrip("v")) for r in data if "-" not in r["version"]]


def main() -> int:
    args = sys.argv[1:]
    strict = "--strict" in args
    index_file = args[args.index("--index") + 1] if "--index" in args else None

    releases = load_releases(index_file)
    pins = find_pins()
    if not pins:
        print("No Node.js pins found. Check the search patterns in this script.")
        return 1

    behind = 0
    for name, line, text in pins:
        pin = to_tuple(text)
        # Newest release that starts with the pin ("26" or "26.15" or "26.15.1").
        same_line = [r for r in releases if r[: len(pin)] == pin]
        # For a floating pin we look at its whole major line.
        newest_in_major = max((r for r in releases if r[0] == pin[0]), default=None)
        if len(pin) < 3:
            print(f"ok       {name}:{line} Node {text} (floating, resolves to the newest)")
            continue
        if newest_in_major is None or not same_line:
            print(f"::warning file={name},line={line}::Node {text} not found in the release feed")
            continue
        if newest_in_major > pin:
            newest = ".".join(map(str, newest_in_major))
            print(
                f"::{'error' if strict else 'warning'} file={name},line={line}::"
                f"Node {text} is behind. Newest {pin[0]}.x release is {newest}. "
                "Check the Node.js security blog and update the pin."
            )
            behind += 1
        else:
            print(f"ok       {name}:{line} Node {text} (newest of its line)")

    return 1 if (strict and behind) else 0


if __name__ == "__main__":
    sys.exit(main())
