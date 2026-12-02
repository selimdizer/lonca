#!/usr/bin/env python3
"""changelog-guard HEAD_REF BASE HEAD: fail when a PR edits, renames or deletes CHANGELOG.md and its branch is not release/*.

Every PR editing the same [Unreleased] lines made all other open PRs conflict; PRs add changelog.d/ fragments instead. Release branches are exempt by name (anyone can name a branch release/*; review catches that).
"""
import subprocess
import sys

ref, base, head = sys.argv[1:4]
if not ref.startswith("release/"):
    files = subprocess.run(["git", "diff", "--name-status", "--no-renames", base, head], capture_output=True, text=True, check=True).stdout.splitlines()
    if any(l.split("\t")[-1] == "CHANGELOG.md" for l in files):
        sys.exit("CHANGELOG.md is edited only on release/* branches: add a changelog.d/<card number>.<added|changed|fixed|removed|security>.md fragment")
