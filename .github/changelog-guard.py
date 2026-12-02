#!/usr/bin/env python3
"""changelog-guard HEAD_REF BASE HEAD: fail when a PR edits CHANGELOG.md and its branch is not release/*.

Every PR editing the same [Unreleased] lines made all other open PRs conflict; PRs add changelog.d/ fragments instead.
"""
import subprocess
import sys

ref, base, head = sys.argv[1:4]
if not ref.startswith("release/"):
    files = subprocess.run(["git", "diff", "--name-only", base, head], capture_output=True, text=True, check=True).stdout.split()
    if "CHANGELOG.md" in files:
        sys.exit("CHANGELOG.md is edited only on release/* branches: add a changelog.d/<topic>.<added|changed|fixed|removed|security>.md fragment")
