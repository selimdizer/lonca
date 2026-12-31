#!/usr/bin/env python3
"""lane-done and the check behind it (lonca#1552): real git repos in a disposable HOME, a stub hc."""
import json
import re, os, subprocess, sys, tempfile, time
from pathlib import Path

from lead_shell import lead_shell

BIN = Path(__file__).resolve().parent.parent / "bin"
lead_shell()   # --round is the lead's


def main():
    home = Path(tempfile.mkdtemp(prefix="lane-done-"))
    env = dict({k: v for k, v in os.environ.items() if k != "LONCA_LANE"}, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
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
    report = lambda text: result.write_text(text + "\n\n## Left out on purpose\nnone\n")

    # lonca#2905: what a lane left out on purpose has its own section, "none" included; without it the report is refused
    for text in ("nothing to change", "nothing to change\n\n## Not verified\nWhat I left out on purpose is not said.",
                 "Left out on purpose we have nothing."):
        result.write_text(text)
        assert 'FAIL: the report has no "Left out on purpose" section' in done(), text
    for text in ("## Left out on purpose\n", "## Left out on purpose\n\n## Lessons\nnone", "**Left out on purpose**\n\n**Lessons**\nnone"):
        result.write_text(text)
        assert 'FAIL: the "Left out on purpose" section is empty' in done(), text
    for text in ("## Left out on purpose\n\nnone\n", "Left out on purpose: none", "**Left out on purpose:** none", "- **Left out on purpose** — none",
                 "## 7. Left out on purpose\n### Retry\n- no retry button; who: mobile users; why: needs an API; cure: shop#9",
                 "# LEFT OUT ON PURPOSE\r\n- a\r\n"):
        result.write_text(text)
        assert done().startswith("check: OK; left out: "), text
    # lonca#2908, #2911: what counts as an entry, and how many there are; None: no section, or nothing in it
    sys.path.insert(0, str(BIN))
    from lonca_done import left_out
    head = "## Left out on purpose\n"
    for text, count in (
            (head + "---\n\n## Lessons\nnone", None), (head + "- \n***\n", None),   # a rule or an empty bullet says nothing
            ("```\nLeft out on purpose: none\n```\n", None), ("~~~~md\n## Left out on purpose\n~~~\nnone\n~~~~\n", None),   # an example is no section
            (head + "```\nretry\n```\n", None), ("```\nx\n```\n" + head + "none", 0),
            ("Left out on purpose:\nLessons: none", None), ("**Left out on purpose:**\n**Not verified:** x", None),
            (head + "\nVERDICT: SHIP\nHEAD: abc1234\n", None), ("# Left out on purpose\n## Lessons\n- x", None),
            (head + "**Retry button**\n- who: mobile users\n- why: needs an API\n\n**Undo**\n- who: all\n\n**Lessons**\n- x", 2),
            (head + "### Retry\n- who: a\n- why: b\n### Undo\n- who: c", 2),
            (head + "- a\n  - who: x\n- b\n  wrapped\n- **c**: d\n\n## Lessons\n- x\n- y", 3), (head + "Two things:\n1. a\n2. b", 2),
            (head + "a — who — why — cure\nb — who — why — cure\n", 2), (head + "**None.**\n\nHEAD: abc1234\n", 0),
            (head + "- None of the retries work offline\n", 1), (head + "* none\n", 0),
            ("Left out on purpose: none\nThe PR is open.", 0), ("Left out on purpose: no retry; who: mobile\nThe PR is open.", 1),
            ("- Left out on purpose:\n  - a\n  - b\n- Lessons: x", 2), ("Left out on purpose (none)", 0),
            (head + "none\n\n# Round 2\n" + head + "- a\n", 1),
            # lonca#2913: text on the label's line is an entry beside a list, unless it only introduces the list
            ("Left out on purpose: retry; who; why; cure\n- cache; who; why; cure", 2), ("**Left out on purpose:** retry\n\n- cache\n- undo\n", 3),
            ("Left out on purpose: two things:\n- a\n- b", 2), (head.strip() + " (accepted limits)\n- a\n- b", 2),
            # a table's header row is none; a table without rows says nothing
            (head + "| What | Who |\n|---|:-:|\n| retry | all |\n| undo | all |\n", 2), (head + "What | Who\n--- | ---\nretry | all\n", 1),
            (head + "| What | Who |\n|---|---|\n", None), (head + "| What | Who |\n|---|---|\n| none | |\n", 0),
            (head + "| What |\n|---|\n| a |\n\n| What |\n|---|\n| b |\n| - |\n", 2),
            # indented by 4 or more it is no fence, but a list item's own text starts further in
            ("Log:\n\n    ```\n\n" + head + "none", 0), ("```\n    ```\n" + head + "none\n```\n", None),
            ("- Example:\n    ```\n    Left out on purpose: none\n    ```\n", None), ("1. a\n   - b\n\n     ```\n     Left out on purpose: none\n     ```\n", None),
            ("Log:\n\n    ```\n    Left out on purpose: none\n    ```\n", None)):
        assert left_out(text)[0] == count and (left_out(text)[1] is None) == (count is not None), (text, left_out(text))
    # lonca#2907: time grows with the length of a line, not with its square
    for line in ("- " + " " * 200000 + "x", "- " * 100000 + "x", "#" * 200000, "*" * 200000 + "x", "**" + " " * 200000, "_ " * 100000 + "left out on purpose" + "* " * 100000,
                 head + "none" + "* " * 100000 + "x"):
        begun = time.monotonic()
        left_out(head + line)
        assert time.monotonic() - begun < 2, line[:10]
    begun = time.monotonic()   # nor with the square of the number of labels
    assert left_out("Left out on purpose: x\n" * 100000)[0] == 100000 and time.monotonic() - begun < 3, time.monotonic() - begun

    # no commit yet: nothing to push, a clean report passes; a cited log that is missing fails
    report("nothing to change")
    assert done().strip() == "check: OK; left out: 0"
    report(f"see {run_dir}/missing/pw.log")
    assert "FAIL: the result cites logs that do not exist" in done()
    (run_dir / "ok.log").write_text("x")
    report(f"see {run_dir}/ok.log")
    assert done().strip() == "check: OK; left out: 0"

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
    report(f"pushed {head[:9]}")
    out = done()
    assert out.startswith("check: OK; WARN: 1 file(s) outside the brief's Paths: other.txt"), out
    assert not calls.exists()
    out = done("PR #1 opened")
    assert re.sub(r"\[LONCA [^\]]*\] ", "", calls.read_text().strip().splitlines()[-1]) == f"send lead-1 -- DONE: PR #1 opened [check: {out.split('check: ', 1)[1].strip()}] — {result}"
    assert "; left out: 0] — " in calls.read_text(), calls.read_text()
    result.write_text(f"pushed {head[:9]}\n\n## Left out on purpose\n- a\n- b\n")   # the lead sees how many lines need a place
    done("PR #1 opened")
    assert "; left out: 2] — " in calls.read_text().splitlines()[-1], calls.read_text()

    # fix round: the lead marks HEAD; a DONE without a new commit says so, a new commit clears it
    fix = run_dir / "x.fix1.md"
    fix.write_text("# fix\n1. one\n2) two\nprose\n")
    run(BIN / "lane-done", "--round", result, run_dir / "nope.md", ok=False)
    empty = run_dir / "empty.md"
    empty.write_text("no numbered items\n")
    run(BIN / "lane-done", "--round", result, empty, ok=False)
    # inside a lane the round is the lead's: refused, nothing marked
    inlane = subprocess.run([str(BIN / "lane-done"), "--round", str(result), str(fix)], env=dict(env, LONCA_LANE="x"), text=True, capture_output=True)
    assert inlane.returncode != 0 and "for the lead" in inlane.stderr, inlane
    assert "starts at " + head[:9] + ", 2 numbered item(s)" in run(BIN / "lane-done", "--round", result, fix)
    assert "FAIL: fix round: no new commit since the round started (2 item(s))" in done()
    (wt / "other.txt").write_text("fixed")
    run("git", "-C", wt, "commit", "-qam", "fix")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    report(f"pushed {head[:9]}")
    assert "fix round" not in done()

    # a check without an outcome is not a DONE: it must not silence the lane-watch backstop (item 4)
    marks = lambda: [json.loads(f.read_text()).get("checked") for f in (home / ".local/state/lonca").rglob("watch/*.json")]
    report(f"pushed {head[:9]} again")
    done()
    assert marks()[0] != result.stat().st_mtime_ns, marks()
    done("PR #1 fixed")
    assert marks() and marks()[0] == result.stat().st_mtime_ns, marks()

    # logs: relative to the worktree, $TMPDIR, an absolute path under the run dir; prose mentions elsewhere are not ours
    report(f"pushed {head[:9]}; log run/x.log, $TMPDIR/q.log, {run_dir}/gone.log, see /var/log/other.log")
    out = done()
    assert "run/x.log" in out and "q.log" in out and "gone.log" in out and "other.log" not in out, out
    (wt / "run").mkdir()
    (wt / "run/x.log").write_text("x")
    (home / "tmp").mkdir()
    (home / "tmp/q.log").write_text("q")
    (run_dir / "gone.log").write_text("g")
    assert done().startswith("check: OK"), done()
    # path parsing: a leading ./ , a plain relative dir, a URL; a branch named feat/lane on origin is not `lane`
    report(f"pushed {head[:9]}; ./run/x.log, run/x.log, https://ci.example/a/build.log, (run/x.log).")
    assert done().startswith("check: OK"), done()
    report(f"pushed {head[:9]}; logs/pw.log")
    assert "logs/pw.log" in done() and "/pw.log," not in done()
    report(f"pushed {head[:9]}")
    # 7+ hex in any case
    report(f"pushed {head[:9].upper()}")
    assert done().startswith("check: OK")
    # a lane that must not push (the brief says so) and has no remote branch
    run("git", "-C", wt, "push", "-q", "origin", ":refs/heads/lane")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/feat/lane")
    assert "branch lane is not on origin" in done()
    run("git", "-C", wt, "push", "-q", "origin", ":refs/heads/feat/lane")
    brief.write_text("# Lane\nPush: no\nPaths: other.txt\n")
    assert done().startswith("check: OK")
    brief.write_text("# Lane\nPaths: other.txt\n")
    # a fork flow: the branch lives on its push remote, not on origin
    fork = home / "fork.git"
    run("git", "init", "-q", "--bare", "-b", "main", fork)
    run("git", "-C", wt, "remote", "add", "fork", fork)
    run("git", "-C", wt, "push", "-q", "fork", "HEAD:refs/heads/lane")
    run("git", "-C", wt, "config", "branch.lane.pushRemote", "fork")
    assert done().startswith("check: OK"), done()
    run("git", "-C", wt, "config", "--unset", "branch.lane.pushRemote")
    # gh that hangs: the PR body is skipped, said so, nothing raises, the DONE still goes out
    (stubs / "gh").write_text("#!/bin/sh\nsleep 5\n")
    run("git", "-C", wt, "config", "branch.lane.pushRemote", "fork")
    env["LONCA_GH_TIMEOUT"] = "1"
    calls.unlink()
    out = done("slow gh")
    assert out.startswith("check: OK") and "gh did not answer: the PR body was not checked" in out and "DONE: slow gh" in calls.read_text(), out
    del env["LONCA_GH_TIMEOUT"]
    (stubs / "gh").write_text('#!/bin/sh\ncat "$HOME/pr.json" 2>/dev/null || echo "[]"\n')
    run("git", "-C", wt, "config", "--unset", "branch.lane.pushRemote")

    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    # item 6: a bare word is not a path; ~/ is checked once expanded (HOME is the fixture's); under the lane's temp folder
    report(f"pushed {head[:9]}; see build.log and ~/tmp/gone2.log")
    out = done()
    assert "build.log" not in out and "~/tmp/gone2.log" in out, out
    (home / "tmp/gone2.log").write_text("x")
    assert done().startswith("check: OK"), done()
    # a relative log the lane wrote next to its report (the run folder) is found there, not only in the worktree
    report(f"pushed {head[:9]}; live-data/admin.log and live-data/none.log")
    (run_dir / "live-data").mkdir()
    (run_dir / "live-data/admin.log").write_text("x")
    out = done()
    assert "none.log" in out and "admin.log" not in out, out
    (run_dir / "live-data/none.log").write_text("x")
    assert done().startswith("check: OK"), done()
    # item 4: `Push: no` while the remote branch sits at another head is a warning, not a failure
    run("git", "-C", wt, "push", "-q", "origin", f"{head}:refs/heads/lane")
    (wt / "z.txt").write_text("z")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "ahead of origin")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    report(f"pushed {head[:9]}")
    assert "FAIL" in done()
    brief.write_text("# Lane\nPush: no\n")
    out = done()
    assert out.startswith("check: OK") and "origin has" in out, out
    brief.write_text("# Lane\n")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    # item 5: only the lane's own commits count: a scratch file in a commit before the lane's start commit is not its fault
    (wt / "theirs.bak").write_text("t")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "someone else's commit")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    start = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    (wt / "mine.txt").write_text("m")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "lane work")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    report(f"pushed {head[:9]}")
    assert "scratch files committed: theirs.bak" in done()
    lane_json = Path(str(result) + ".lane.json")
    lane_json.write_text(json.dumps({**rec, "start_head": start}))
    assert "scratch" not in done(), done()
    version = tuple(map(int, re.match(r"git version (\d+)\.(\d+)", run("git", "--version")).groups()))
    if version < (2, 38):
        print("SKIP diverged lane baseline: git merge-tree --write-tree requires Git 2.38+")
    else:
        # The launch commit and the incoming base must diverge to exercise the virtual merge.
        base_wt = home / "base"
        run("git", "-C", wt, "worktree", "add", "-q", base_wt, "main")
        (base_wt / "incoming.bak").write_text("base scratch")
        fake = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        (base_wt / "incoming.txt").write_text(fake)
        run("git", "-C", base_wt, "add", "-A")
        run("git", "-C", base_wt, "commit", "-qm", "incoming base")
        run("git", "-C", base_wt, "push", "-q", "origin", "main")
        run("git", "-C", wt, "merge-base", "--is-ancestor", start, "origin/main", ok=False)
        run("git", "-C", wt, "merge-base", "--is-ancestor", "origin/main", start, ok=False)
        (wt / "mine.txt").write_text(fake + "\n")
        run("git", "-C", wt, "commit", "-qm", "lane file with synthetic token", "--", "mine.txt")
        run("git", "-C", wt, "merge", "-q", "--no-edit", "origin/main")
        run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
        head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
        report(f"pushed {head[:9]}")
        brief.write_text("# Lane\nPaths: mine.txt\n")
        out = done()
        assert out.strip() == "check: FAIL: secret scan: 1 hit(s): mine.txt:1 github-token; left out: 0", out
        (wt / "mine.txt").write_text("m")
        run("git", "-C", wt, "commit", "-qm", "clean lane file", "--", "mine.txt")
        run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
        head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
        report(f"pushed {head[:9]}")
        assert done().strip() == "check: OK; left out: 0"
    for value in ("bad", "nan", "inf", "0"):
        invalid = subprocess.run([BIN / "lane-done", result], env={**env, "LONCA_GIT_TIMEOUT": value},
                                 capture_output=True, text=True)
        assert invalid.returncode == 0 and invalid.stdout.strip() == "check: OK; left out: 0", invalid
        assert invalid.stderr.count("LONCA_GIT_TIMEOUT must be a positive finite number") == 1, invalid.stderr
    # item 3: a remote that cannot be reached (or hangs) is a warning; the DONE still goes out
    run("git", "-C", wt, "remote", "add", "slow", "ssh://nowhere.invalid/x.git")
    run("git", "-C", wt, "config", "branch.lane.pushRemote", "slow")
    env.update(GIT_SSH_COMMAND="sh -c 'sleep 5' x", LONCA_GIT_TIMEOUT="1")
    calls.unlink()
    out = done("slow remote")
    assert "could not reach slow" in out and "FAIL" not in out and "DONE: slow remote" in calls.read_text(), out
    del env["GIT_SSH_COMMAND"], env["LONCA_GIT_TIMEOUT"]

    # lonca#1554: secrets stay out of the report and the lane's new commits; a hit names rule and place, never the value
    run("git", "-C", wt, "config", "--unset", "branch.lane.pushRemote")
    tok = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"        # fake, built here so this file holds no token
    pw = "Sandbox" + "-Pw-" + "7731x"                                # fake, only ever in the environment
    (home / "proj").mkdir()
    (home / "proj/.lonca.toml").write_text('secrets = [\n  "FAKE_SANDBOX_PW",  # declared\n]\n')
    env["FAKE_SANDBOX_PW"] = pw
    lane_json.write_text(json.dumps({**rec, "start_head": start}))
    calls.unlink(missing_ok=True)
    report(f"pushed {head[:9]}\nthe token is {tok}\n")
    out = done()
    assert "secret scan:" in out and f"{result.name}:2 github-token" in out and tok not in out, out
    report(f"pushed {head[:9]}\nlogin with {pw} please\n")
    out = done()
    assert f"{result.name}:2 project-secret:FAKE_SANDBOX_PW" in out and pw not in out, out
    report(f"pushed {head[:9]}\nDB_PASSWORD=hunter2-not-real\n$KEY_FILE token = args.token\n{tok} lonca:allow-secret\n")
    out = done()
    assert "generic-secret-assignment" in out and "args.token" not in out and ":4 " not in out, out
    report(f"pushed {head[:9]}\nclean\n")
    assert "secret scan" not in done()
    (wt / "conf.env").write_text(f"x=1\nAPI_TOKEN={tok[:20]}0a9B8c7D6e5F4g3H2i1J0k9\n")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "oops")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    report(f"pushed {head[:9]}\n")
    out = done()
    assert "conf.env:2 " in out and "FAIL" in out and "0a9B8c7D6e5F4g3H2i1J0k9" not in out, out
    # lonca redact: the lead cleans a file by rule name
    (home / "t.txt").write_text(f"a {tok} b\nok\n")
    assert run(BIN / "lonca", "redact", home / "t.txt", "github-token").strip() == "1 replacement(s)"
    assert (home / "t.txt").read_text() == "a [REDACTED:github-token] b\nok\n"
    del env["FAKE_SANDBOX_PW"]

    # fix round 1: ordinary code is not a hit; more formats; whole key block; bad input is an error or a warning, never a traceback
    sys.path.insert(0, str(BIN))
    import lonca_secrets as ls
    corpus = ["token = get_token(user)", "api_key = os.environ['API_KEY']", "self.token = token", "secret = compute_hash(arg)",
              "password = args.password", "const apiKey = process.env.API_KEY;", "if token == None: return", "TOKEN_TTL = 3600",
              "key = lookup(\"abc\")", "password: str = field()", "SECRET_KEY = settings.SECRET_KEY", "token_type = 'bearer'",
              "def check_password(pw, hash):", "auth_token = request.headers['Authorization']", "key=value", "export PATH=$HOME/bin",
              "monkey = banana1234", "the secret is out", "password = \"$DB_PASSWORD\"", "url = postgres://lane:lane@db.invalid:5432/none"]
    assert [l for l in corpus if ls.scan_line(l)] == [], [l for l in corpus if ls.scan_line(l)]
    fake = {"sk-key": "sk-" + "ant-api03-" + "Ab1" * 12, "gitlab-token": "glpat-" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn", "npm-token": "npm_" + "Ab1Cd2Ef3G" * 3 + "h4Ij5K",
            "sendgrid-key": "SG." + "Ab1" * 7 + "A" + "." + "Cd2" * 14 + "C", "webhook-secret": "whsec_" + "Ab1Cd2Ef3Gh4Ij5Kl6Mn7Op8",
            "db-uri-password": "postgres://app:" + "S3cr3t" + "Pw9@db.example.com/app", "generic-secret-assignment": 'api_key = "' + "Zq8" + "x7Lm2Pw9Rt4" + '"'}
    for rule, v in fake.items():
        assert rule in ls.scan_line("x " + v + " y"), rule
    assert "generic-secret-assignment" in ls.scan_line("DB_PASSWORD=hunter2-not-real")
    key = "-----" + "BEGIN PGP PRIVATE KEY BLOCK-----\nAAAA\nBBBB\n-----END PGP PRIVATE KEY BLOCK-----"   # built, so this file scans clean
    assert "private-key" in ls.scan_line(key.splitlines()[0])
    (home / "k.txt").write_text(f"before\n{key}\nafter\n")
    assert run(BIN / "lonca", "redact", home / "k.txt", "private-key").strip() == "1 replacement(s)"
    assert (home / "k.txt").read_text() == "before\n[REDACTED:private-key]\nafter\n", (home / "k.txt").read_text()
    for bad in ("no-such-rule", "project-secret:NOT_SET_ANYWHERE"):
        r = subprocess.run([str(BIN / "lonca"), "redact", str(home / "k.txt"), bad], env=env, text=True, capture_output=True)
        assert r.returncode == 1 and "Traceback" not in r.stderr and r.stderr.strip(), (bad, r)
    (home / "bin.dat").write_bytes(b"\xff\xfe\x00bad")
    r = subprocess.run([str(BIN / "lonca"), "redact", str(home / "bin.dat"), "all"], env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "Traceback" not in r.stderr, r
    # a relative secrets file entry is read from the project folder
    (home / "proj/creds.txt").write_text("PW=" + pw + "\n")
    (home / "proj/.lonca.toml").write_text('secrets = ["creds.txt"]\n')
    assert [r for r, v in ls.declared(home / "proj")] == ["project-secret-file:creds.txt"]
    # a non-UTF-8 diff and secrets file do not kill the check; an unreadable diff is a warning
    pre = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    (wt / "latin.txt").write_bytes(b"caf\xe9 \xff\n")
    run("git", "-C", wt, "add", "-A")
    run("git", "-C", wt, "commit", "-qm", "latin1")
    run("git", "-C", wt, "push", "-q", "origin", "HEAD:refs/heads/lane")
    head = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    (home / "proj/creds.txt").write_bytes(b"\xff\xfe")
    lane_json.write_text(json.dumps({**rec, "start_head": pre}))
    report(f"pushed {head[:9]}\n")
    out = done()
    assert "Traceback" not in out and "secret scan" not in out and "WARN" in out, out
    lane_json.write_text(json.dumps({**rec, "start_head": "0" * 40}))   # unusable: falls back to origin/main...HEAD
    out = done()
    assert "could not run" not in out and "could not count" not in out and "Traceback" not in out, out
    lane_json.write_text(json.dumps({**rec, "start_head": "0" * 40, "base": "nobase"}))   # both fail: fail closed
    out = done()
    assert "FAIL" in out and "secret scan could not run" in out and "could not count" in out, out
    lane_json.write_text(json.dumps({**rec, "start_head": start}))

    # fix round 2: bare names and YAML hit again; paths and well-known placeholder credentials do not; a non-UTF-8 report warns
    for l in ("PASSWORD=Zq8x7Lm2Pw9Rt4", "SECRET=Zq8x7Lm2Pw9Rt4", "TOKEN=Zq8x7Lm2Pw9Rt4", "password: Zq8x7Lm2Pw9Rt4", "  token: Zq8x7Lm2Pw9Rt4",
              "DB_PASSWORD=Zq8x7Lm2Pw9Rt4", "API_KEY=Zq8x7Lm2Pw9Rt4"):
        assert "generic-secret-assignment" in ls.scan_line(l), l
    for l in ("ssh_key = ~/.ssh/id_ed25519.pub", 'key: "~/.ssh/id_ed25519.pub"', "SSH_KEY=/home/u/.ssh/id_ed25519", "key_file: server.pem",
              "DATABASE_URL=postgres://user:password@localhost/app", "url = postgres://postgres:postgres@db:5432/x", "u = redis://app:example@h/0",
              "u = mysql://root:root@127.0.0.1/db"):
        assert ls.scan_line(l) == [], l
    (run_dir / "latin.result.md").write_bytes(b"pushed \xe9\xff\nLeft out on purpose: none\n")
    rec2 = {**rec, "result": str(run_dir / "latin.result.md")}
    r2 = Path(rec2["result"] + ".lane.json")
    r2.write_text(json.dumps(rec2))
    out = run(BIN / "lane-done", rec2["result"])
    assert "not valid UTF-8" in out and "Traceback" not in out, out
    # fix round 2, addendum: re.M for whole-text redact, path-valued names, whole-word keywords, URI passwords by entropy, file limits, spans
    (home / "m.txt").write_text("PASSWORD=Zq8x7Lm2Pw9Rt4\nok\n  secret: Zq8x7Lm2Pw9Rt4\nTOKEN_FILE=/etc/x/tok\n")
    assert run(BIN / "lonca", "redact", home / "m.txt", "generic-secret-assignment").strip() == "2 replacement(s)"
    assert (home / "m.txt").read_text().count("[REDACTED:generic-secret-assignment]") == 2
    for l in ("TOKEN_FILE=Zq8x7Lm2Pw9Rt4", "KEY_PATH=Zq8x7Lm2Pw9Rt4", "TOKEN_ENDPOINT: Zq8x7Lm2Pw9Rt4", 'token_file = "Zq8x7Lm2Pw9Rt4"',
              'keyboard_layout = "Zq8x7Lm2Pw9Rt4"', "KEYBOARD_LAYOUT=Zq8x7Lm2Pw9Rt4", 'monkeyId = "Zq8x7Lm2Pw9Rt4"',
              "postgres://user:pass@h/x", "postgres://u:changeme@h/x", "postgres://app:hunter@h/x"):
        assert ls.scan_line(l) == [], l
    V = "Zq8" + "x7Lm2Pw9Rt4"
    for l in (f'apiKey = "{V}"', f"passwords: {V}", f'client_secret = "{V}"', "postgres://app:" + "S3cr3t" + "Pw9@h/x"):
        assert ls.scan_line(l), l
    (home / "proj/adir").mkdir()
    (home / "proj/big.txt").write_text("PW=" + "x" * (2 << 20))
    (home / "proj/.lonca.toml").write_text('secrets = ["adir/", "big.txt"]\n')
    w = []
    assert ls.declared(home / "proj", w) == [] and len(w) == 2, w
    # fix round 3: kind-of-value names and locations are quiet, a trailing comment still hits, redact keeps the file mode
    for l in ('token_url = "https://auth.acme.io/oauth/token"', 'secret_arn = "arn:aws:secretsmanager:eu-west-1:1234:secret:x"',
              'password_hash = "argon2id"', 'tokenId = "Zq8x7Lm2Pw9Rt4"', "SECRET_REF=Zq8x7Lm2Pw9Rt4", 'auth_header = "Zq8x7Lm2Pw9Rt4"',
              'key_name = "Zq8x7Lm2Pw9Rt4"', 'token = "https://auth.acme.io/x1"'):
        assert ls.scan_line(l) == [], l
    for l in (f'API_TOKEN="{V}"', "PASSWORD=" + "hunter2" + "x9  # note", f'secretKey = "{V}"', f'valid_token = "{V}"'):
        assert "generic-secret-assignment" in ls.scan_line(l), l
    (home / "mode.txt").write_text("PASSWORD=Zq8x7Lm2Pw9Rt4\n")
    (home / "mode.txt").chmod(0o600)
    run(BIN / "lonca", "redact", home / "mode.txt", "all")
    assert (home / "mode.txt").stat().st_mode & 0o777 == 0o600
    # fix round 4: id/ref are quiet for a UUID or a short value; a long random one hits; the test file itself scans clean
    uuid, rnd = "123e4567-e89b-12d3-a456-426614174000", "Zq8x7Lm2Pw9Rt4Vb5Nc6X" + "d3Fg1Hj0Kl9Mn8Bq7Ws"
    r19, r22 = "Zq8x7Lm2Pw9Rt4Vb5Nc", "Zq8x7Lm2Pw9Rt4Vb5Nc6X"
    for l in (f'secret_id = "{uuid}"', f"TOKEN_REF={uuid}", f'token_id = "{V}"', f'secret_id = "{uuid.replace("-", "")}"', f'secret_id = "{r19}"'):
        assert ls.scan_line(l) == [], l
    for l in (f'secret_id = "{rnd}"', f"TOKEN_REF={rnd}", f'secret_id = "{r22}"'):
        assert "generic-secret-assignment" in ls.scan_line(l), l
    own = Path(__file__).read_text()
    assert ls.scan_text(own, "lane-done.py") == [], ls.scan_text(own, "lane-done.py")
    # fix round 6: a worktree whose git fails is a FAIL, not an early OK
    (home / "notgit").mkdir()
    lane_json.write_text(json.dumps({**rec, "worktree": str(home / "notgit")}))
    report("pushed nothing\n")
    out = done()
    assert "FAIL: could not read the worktree HEAD" in out, out
    lane_json.write_text(json.dumps({**rec, "worktree": str(home / "gone")}))   # no worktree: as before
    assert "FAIL" not in done()
    lane_json.write_text(json.dumps({**rec, "start_head": start}))
    # ack: `lane` waits for this file
    run(BIN / "lane-done", "--ack", result)
    assert Path(str(result) + ".ack").exists()
    run(BIN / "lane-done", "--ack", run_dir / "nope", ok=False)
    print("lane-done: ok")


main()
