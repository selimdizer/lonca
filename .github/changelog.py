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


def run(*a, cwd, ok=True, err=""):
    """err: text the refusal must print; a refusal test without it can pass for the wrong reason."""
    p = subprocess.run(a, cwd=cwd, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, (a, p.stdout, p.stderr)
    assert ok or err, a
    assert err in p.stderr, (a, err, p.stderr)
    return p


with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "changelog.d").mkdir()
    (d / "CHANGELOG.md").write_text(LOG)
    (d / "changelog.d" / "2.fixed.md").write_text("- fixed b\n")
    (d / "changelog.d" / "1.added.md").write_text("- added a\n  more a\n- added a2\n")
    run(BUILD, "1.2.3", "2026-12-02", cwd=d)
    want = ("# Changelog\n\n## [Unreleased]\n\nPending changes are in `changelog.d/` (one fragment per PR); the release step folds them in.\n\n"
            "## [1.2.3] - 2026-12-02\n\n### Added\n\n- added a\n  more a\n- added a2\n\n### Fixed\n\n- fixed b\n\n"
            "## [0.1.0] - 2026-01-01\n\n### Added\n\n- old\n\n[Unreleased]: x\n")
    assert (d / "CHANGELOG.md").read_text() == want, (d / "CHANGELOG.md").read_text()
    assert not list((d / "changelog.d").glob("*.md"))
    run(BUILD, "1.2.4", cwd=d, ok=False, err="no fragments")
    (d / "changelog.d" / "x.added.md").write_text("- x\n")
    run(BUILD, "1.2.4", cwd=d, ok=False, err="bad fragment name x.added.md")  # nothing changed
    assert (d / "CHANGELOG.md").read_text() == want
    (d / "changelog.d" / "x.added.md").unlink()
    for name, body, err in (
        ("7.bogus.md", "- x\n", "bad fragment name"), ("7-abc.added.md", "- x\n", "bad fragment name"),
        ("843.fixed.markdown", "- x\n", "bad fragment name"), ("843.fixed.md.bak", "- x\n", "bad fragment name"),
        ("7-2.added.md", "## Added\n- x\n", "only '- ' bullets"), ("8.added.md", "prose\n", "only '- ' bullets"),
        ("8.fixed.md", "- x\nprose\n", "only '- ' bullets"), ("8.changed.md", "\n", "only '- ' bullets"),
        ("8.added.md", "- x\n  ## h\n", "only '- ' bullets"), ("8.removed.md", "- x\n\t## h\n", "only '- ' bullets"),
        ("8.fixed.md", "- x\n  #\n", "only '- ' bullets"), ("٣.added.md", "- x\n", "bad fragment name"),
    ):
        (d / "changelog.d" / name).write_text(body)
        run(BUILD, "--check", cwd=d, ok=False, err=err)
        (d / "changelog.d" / name).unlink()
    (d / "real").write_text("- x\n")
    (d / "changelog.d" / "9.added.md").symlink_to(d / "real")
    run(BUILD, "--check", cwd=d, ok=False, err="not a regular file")  # symlink
    (d / "changelog.d" / "9.added.md").unlink()
    (d / "changelog.d" / "7-2.added.md").write_text("- ok\n  continued\n\tand tabbed\n  #848 is the issue\n  #hashtag\n")
    run(BUILD, "--check", cwd=d)
    (d / "changelog.d" / "7-2.added.md").unlink()
    (d / "changelog.d" / "7.added.md").write_text("- x\n")
    run(BUILD, "1.2.3", "2026-12-03", cwd=d, ok=False, err="already has a [1.2.3] section")
    for bad in ("2026-13-40", "20261203", "2026-W49-1"):
        run(BUILD, "1.2.4", bad, cwd=d, ok=False, err="bad date")
    (d / "CHANGELOG.md").write_text(want.replace("Pending changes are", "Hand written, not the pointer. Pending changes are"))
    run(BUILD, "1.2.4", cwd=d, ok=False, err="text of its own")

with tempfile.TemporaryDirectory() as d:
    for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        run("git", *c, cwd=d)
    (Path(d) / "CHANGELOG.md").write_text("a\n")
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "base", cwd=d)
    (Path(d) / "CHANGELOG.md").write_text("b\n")
    run("git", "commit", "-qam", "edit", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d, ok=False, err="CHANGELOG.md is edited")
    run(sys.executable, GUARD, "release/0.7.0", "HEAD~1", "HEAD", cwd=d)
    (Path(d) / "other").write_text("c\n")
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "other", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d)
    run("git", "mv", "CHANGELOG.md", "OLD.md", cwd=d)
    run("git", "commit", "-qm", "rename", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d, ok=False, err="CHANGELOG.md is edited")
    (Path(d) / "OLD.md").rename(Path(d) / "CHANGELOG.md")
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "back", cwd=d)
    run("git", "rm", "-q", "CHANGELOG.md", cwd=d)
    run("git", "commit", "-qm", "delete", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d, ok=False, err="CHANGELOG.md is edited")
    (Path(d) / "old CHANGELOG.md").write_text("x\n")  # whitespace split read this as CHANGELOG.md
    run("git", "add", "-A", cwd=d)
    run("git", "commit", "-qm", "spaced", cwd=d)
    run(sys.executable, GUARD, "chore/x", "HEAD~1", "HEAD", cwd=d)  
print("ok")
