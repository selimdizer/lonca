#!/usr/bin/env python3
"""changelog-build on a throwaway copy, and the CHANGELOG.md guard on a throwaway repo."""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "bin" / "changelog-build"
GUARD = ROOT / ".github" / "changelog-guard.py"
LOG = "# Changelog\n\n## [Unreleased]\n\n## [0.1.0] - 2026-01-01\n\n### Added\n\n- old\n\n[Unreleased]: x\n"


def run(*a, cwd, ok=True):
    p = subprocess.run(a, cwd=cwd, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, (a, p.stdout, p.stderr)
    return p


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "changelog.d").mkdir()
    (d / "CHANGELOG.md").write_text(LOG)
    (d / "changelog.d" / "b.fixed.md").write_text("- fixed b\n")
    (d / "changelog.d" / "a.added.md").write_text("- added a\n  more a\n- added a2\n")
    run(BUILD, "1.2.3", "2026-12-02", cwd=d)
    want = ("# Changelog\n\n## [Unreleased]\n\nPending changes are in `changelog.d/` (one fragment per PR); the release step folds them in.\n\n"
            "## [1.2.3] - 2026-12-02\n\n### Added\n\n- added a\n  more a\n- added a2\n\n### Fixed\n\n- fixed b\n\n"
            "## [0.1.0] - 2026-01-01\n\n### Added\n\n- old\n\n[Unreleased]: x\n")
    assert (d / "CHANGELOG.md").read_text() == want, (d / "CHANGELOG.md").read_text()
    assert not list((d / "changelog.d").glob("*.md"))
    run(BUILD, "1.2.4", cwd=d, ok=False)  # no fragments
    (d / "changelog.d" / "x.bogus.md").write_text("- x\n")
    run(BUILD, "1.2.4", cwd=d, ok=False)  # bad name, nothing changed
    assert (d / "CHANGELOG.md").read_text() == want
    (d / "changelog.d" / "x.bogus.md").unlink()
    (d / "changelog.d" / "x.added.md").write_text("- x\n")
    (d / "CHANGELOG.md").write_text(want.replace("Pending changes are", "Hand written, not the pointer. Pending changes are"))
    run(BUILD, "1.2.4", cwd=d, ok=False)  # own text under [Unreleased]

with tempfile.TemporaryDirectory() as d:
    for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        run("git", *c, cwd=d)
    (Path(d) / "CHANGELOG.md").write_text("a\n")
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "base", cwd=d)
    (Path(d) / "CHANGELOG.md").write_text("b\n")
    run("git", "commit", "-qam", "edit", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d, ok=False)
    run(sys.executable, GUARD, "release/0.7.0", "HEAD~1", "HEAD", cwd=d)
    (Path(d) / "other").write_text("c\n")
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "other", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d)
print("ok")
