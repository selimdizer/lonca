#!/usr/bin/env python3
"""lane-done and the check behind it (lonca#1552): real git repos in a disposable HOME, a stub hc."""
import json, os, subprocess, sys, tempfile, time
from pathlib import Path

BIN = Path(__file__).resolve().parent.parent / "bin"


def main():
    home = Path(tempfile.mkdtemp(prefix="lane-done-"))
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
               GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1", GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@e.invalid",
               GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@e.invalid")
    stubs = home / "bin"
    stubs.mkdir()
    (stubs / "hc").write_text('#!/bin/sh\necho "$@" >> "$HOME/hc.calls"\n')
    (stubs / "gh").write_text('#!/bin/sh\ncat "$HOME/pr.json" 2>/dev/null || echo "[]"\n')
    for f in stubs.iterdir():
        f.chmod(0o755)
    env["PATH"] = f"{stubs}{os.pathsep}{env['PATH']}"

    def run(*args, ok=True, **kw):
        r = subprocess.run([str(a) for a in args], env=env, text=True, capture_output=True, **kw)
        assert (r.returncode == 0) == ok, (args, r.stdout, r.stderr)
        return r.stdout

    bare, wt, run_dir = home / "origin.git", home / "wt", home / "run"
    run_dir.mkdir()
    run("git", "init", "-q", "--bare", "-b", "main", bare)
    run("git", "clone", "-q", bare, wt)
    (wt / "a.txt").write_text("a")
    run("git", "-C", wt, "add", ".")
    run("git", "-C", wt, "commit", "-qm", "base")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/main")
    run("git", "-C", wt, "switch", "-qc", "lane")
    brief, result = run_dir / "x.brief.md", run_dir / "x.result.md"
    brief.write_text("# Lane\nPaths: src/, `docs/*.md`\n")
    rec = {"name": "lane-x", "worktree": str(wt), "lead": "lead-1", "agent": "claude:implementer", "base": "main", "result": str(result),
           "card": "", "branch": "lane", "repo": str(wt), "project": str(home / "proj"), "temp": str(home / "tmp"), "brief": str(brief)}
    Path(str(result) + ".lane.json").write_text(json.dumps(rec))
    calls = home / "hc.calls"
    done = lambda *a, **k: run(BIN / "lane-done", result, *a, **k)

    # no commit yet: nothing to push, a clean report passes; a cited log that is missing fails
    result.write_text("nothing to change")
    assert done().strip() == "check: OK"
    result.write_text(f"see {home}/missing/pw.log")
    assert "FAIL: the result cites logs that do not exist" in done()
    (home / "ok.log").write_text("x")
    result.write_text(f"see {home}/ok.log")
    assert done().strip() == "check: OK"

    # a commit that was not pushed, and a report that does not name it
    (wt / "src").mkdir()
    (wt / "src/f.py").write_text("x = 1")
    (wt / "other.txt").write_text("o")
    (wt / ".tmp-notes").write_text("scratch")
    (wt / "docs.md").write_text(f"path {home}/x")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "work")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    out = done()
    for want in ("branch lane is not on origin", "the result does not name HEAD " + head[:9], "scratch files committed: .tmp-notes",
                 "added line(s) hold the absolute home path", "WARN: 3 file(s) outside the brief's Paths: .tmp-notes, docs.md, other.txt"):
        assert want in out, (want, out)
    # pushed, then committed again: origin differs from HEAD
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    (wt / "more.txt").write_text("m")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "more")
    out = done()
    assert "origin has " + head[:9] + ", local HEAD is" in out, out
    # PR body with the home path
    (home / "pr.json").write_text(json.dumps([{"body": f"log at {home}/run"}]))
    assert "the PR body holds the absolute home path" in done()
    (home / "pr.json").unlink()
    # one clean commit, pushed and named
    run("git", "-C", wt, "reset", "-q", "--soft", "origin/main")
    for f in (".tmp-notes", "docs.md", "more.txt"):
        run("git", "-C", wt, "rm", "-qf", "--cached", f)
        (wt / f).unlink()
    run("git", "-C", wt, "commit", "-qm", "clean")
    run("git", "-C", wt, "push", "-qf", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    result.write_text(f"pushed {head[:9]}")
    out = done()
    assert out.startswith("check: OK; WARN: 1 file(s) outside the brief's Paths: other.txt"), out
    assert not calls.exists()
    out = done("PR #1 opened")
    assert calls.read_text().strip() == f"send lead-1 DONE: PR #1 opened [check: {out.split('check: ', 1)[1].strip()}] — {result}"

    # fix round: the lead marks HEAD; a DONE without a new commit says so, a new commit clears it
    assert "starts at " + head[:9] in run(BIN / "lane-done", "--round", result, "fix.md")
    assert "FAIL: fix round: no new commit since the round started" in done()
    (wt / "other.txt").write_text("fixed")
    run("git", "-C", wt, "commit", "-qam", "fix")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    result.write_text(f"pushed {head[:9]}")
    assert "fix round" not in done()

    # ack: `lane` waits for this file
    run(BIN / "lane-done", "--ack", result)
    assert Path(str(result) + ".ack").exists()
    run(BIN / "lane-done", "--ack", run_dir / "nope", ok=False)
    print("lane-done: ok")


main()
