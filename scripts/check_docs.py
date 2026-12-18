#!/usr/bin/env python3
"""Fail when the documentation says something that is no longer true.

Run by CI (and by hand: `python scripts/check_docs.py`). Four checks, all cheap:

  1. Release. Each status document has "Release: X.Y.Z" equal to the version in pyproject.toml.
  2. Test count. TESTING.md has a line "Tests collected: N" that equals what pytest collects now.
  3. Stale claims. A list of sentences that used to be true and must not come back.
  4. Links. Every relative Markdown link points at a file that exists.

Standard library only.
"""

from __future__ import annotations

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATUS_DOCS = [
    "README.md",
    "TESTING.md",
    "docs/PRODUCTION_READINESS.md",
    "docs/project/PROJECT_STATUS.md",
]
STALE_PHRASES = [
    "application-only MVP",
    "intentionally out of scope",
    "out of scope for this stage",
    "Containers, Kubernetes, Terraform, AWS and CI/CD",
    "Terraform-generated database password in state",
    "never planned or applied",
    "nothing here is **AWS tested**",
    "It has never been deployed to AWS",
    "Nothing has been deployed, so no real cost exists yet",
]
LINK = re.compile(r"\]\((?!https?://|mailto:|#)([^)#\s]+)")


def markdown_files() -> list[Path]:
    skip = {".git", ".venv", "node_modules", ".terraform"}
    return [p for p in ROOT.rglob("*.md") if not skip & set(p.relative_to(ROOT).parts)]


def check_release(problems: list[str]) -> None:
    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    for name in STATUS_DOCS:
        match = re.search(r"^Release: (\S+)\s*$", (ROOT / name).read_text(), re.MULTILINE)
        if not match:
            problems.append(f"{name}: missing a line 'Release: {version}'")
        elif match.group(1) != version:
            problems.append(f"{name}: says release {match.group(1)}, pyproject.toml says {version}")


def check_test_count(problems: list[str]) -> None:
    text = (ROOT / "TESTING.md").read_text()
    match = re.search(r"^Tests collected: (\d+)\s*$", text, re.MULTILINE)
    if not match:
        problems.append("TESTING.md: missing a line 'Tests collected: N'")
        return
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    counted = re.search(r"(\d+) tests? collected", result.stdout)
    if not counted:
        problems.append(f"could not count the tests: {result.stdout[-300:]}{result.stderr[-300:]}")
    elif int(counted.group(1)) != int(match.group(1)):
        problems.append(
            f"TESTING.md says {match.group(1)} tests, pytest collects {counted.group(1)}"
        )


def check_stale_and_links(problems: list[str]) -> None:
    for path in markdown_files():
        text = path.read_text()
        rel = path.relative_to(ROOT)
        # Records of the past (reviews, logs, ADRs) may quote old wording.
        if "decisions" not in rel.parts and rel.name not in {"IMPLEMENTATION_LOG.md", "REVIEWS.md"}:
            for phrase in STALE_PHRASES:
                if phrase in text:
                    problems.append(f"{rel}: stale claim '{phrase}'")
        for target in LINK.findall(text):
            if not (path.parent / target).exists():
                problems.append(f"{rel}: broken link {target}")


def main() -> int:
    problems: list[str] = []
    check_release(problems)
    check_test_count(problems)
    check_stale_and_links(problems)
    for line in problems:
        print(f"FAIL {line}")
    print("Documentation is consistent." if not problems else f"{len(problems)} problem(s).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
