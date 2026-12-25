#!/usr/bin/env python3
"""ai-cleanup removes the record of a lane that is over, and only that (throwaway HOME, fake hc, gh and docker)."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from fixture_home import cache_env, refuse_real_cache
from lead_shell import lead_shell

lead_shell()
BIN = Path(__file__).resolve().parents[1] / "bin"
STUBS = {
    "hc": '#!/bin/sh\n[ ! -e "$HOME/hc.down" ] || exit 1\ncase "$1" in ls) cat "$HOME/hc.json" ;; *) exit 3 ;; esac\n',
    "gh": '#!/bin/sh\n[ ! -e "$HOME/gh.down" ] || exit 1\ncase "$1 $2" in "pr list") cat "$HOME/prs.json" ;; *) exit 1 ;; esac\n',
    "docker": '#!/bin/sh\n[ ! -e "$HOME/docker.down" ] || exit 1\nexit 0\n',
}

with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    (h / "bin").mkdir()
    for name, text in STUBS.items():
        (h / "bin" / name).write_text(text)
        (h / "bin" / name).chmod(0o755)
    path = [d for d in os.environ["PATH"].split(":") if not d.endswith("/shims")]
    env = {**cache_env(h), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1", "PATH": ":".join([str(h / "bin"), *path]),
           "PYTHONDONTWRITEBYTECODE": "1"}
    refuse_real_cache(env, h)
    os.environ["HOME"] = str(h)
    registry = importlib.reload(sys.modules["lonca_registry"])   # lead_shell read it with the real HOME
    assert registry.HOME == h
    now, day = time.time(), 86400

    def git(folder, *args):
        return subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", *map(str, args)], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def project(name, marker=""):
        folder = h / "work" / name
        folder.mkdir(parents=True)
        (folder / ".lonca.toml").write_text(marker)
        git(folder, "init", "-q", "-b", "main")
        git(folder, "commit", "-q", "--allow-empty", "-m", "start")
        git(folder, "remote", "add", "origin", f"https://github.com/example/{name}.git")
        common = folder / ".git"
        registry.save(registry.REGISTRY / (registry.key(folder) + ".json"),
                      {"root": str(folder), "repos": {str(folder): {"ready": True, "common": str(common), "identity": registry.identity(common)}}})
        return folder

    shop = project("shop")

    def lane(name, folder=shop, days=3.0, report=True, watch=None, run="day1", worktree=None, **fields):
        """A lane that started `days` ago; its worktree and temp folder are gone unless the test makes them."""
        run_dir = h / ".cache/ai-runs" / folder.name / run
        run_dir.mkdir(parents=True, exist_ok=True)
        result = run_dir / f"{name}.result.md"
        at = now - days * day
        if report:
            result.write_text("Done.\n")
            os.utime(result, (at, at))
        rec = {"name": name, "agent": "claude:implementer", "result": str(result), "repo": str(folder), "project": str(folder), "branch": name,
               "base": "main", "worktree": str(worktree or h / "gone" / name), "temp": str(h / "temp" / f"lane-{name}"), "lead": "t1", "started": at,
               "card": "", "lane_id": f"{len(records):032x}", "run_id": registry.identity(run_dir), **fields}
        file = Path(f"{result}.lane.json")
        file.write_text(json.dumps(rec))
        registry.remember(folder, "lane", file)
        if watch:
            registry.save(registry.lane_watch_path(rec), watch)
        records[name] = file
        return rec

    def pr(branch, state, days=2.0):
        ended = datetime.fromtimestamp(now - days * day, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return {"headRefName": branch, "headRefOid": "0" * 40, "baseRefName": "main", "number": len(prs) + 1, "state": state, "isCrossRepository": False,
                "url": f"https://github.com/example/shop/pull/{len(prs) + 1}", "closedAt": None if state == "OPEN" else ended}

    def cleanup(*args):
        p = subprocess.run([sys.executable, BIN / "ai-cleanup", *args], env=env, capture_output=True, text=True, cwd=h)
        assert p.returncode == 0 and "Traceback" not in p.stderr, p
        return p.stdout

    def left():
        return {name for name, file in records.items() if file.exists()}

    def files():
        return {p for p in h.rglob("*") if p.is_file()}

    records, prs = {}, []
    closed, paused = {"closed": True, "closed_at": now - 2 * day}, {"paused": True, "done_closed": True}
    gone = {"merged", "rejected", "merged-by-hand", "closed-no-pr", "crashed-no-pr", "read-done", "merged-check-reviewer-1a", "orphan-check-verifier-2b"}
    lane("merged")
    lane("rejected", watch=closed)
    lane("merged-by-hand", watch=paused)
    lane("closed-no-pr", report=False, watch=closed)
    lane("crashed-no-pr", report=False, watch={"notified_causes": ["terminal-gone"]})
    lane("read-done", base="-", branch="-", worktree=shop, watch=closed)   # it read in the checkout itself
    lane("merged-check-reviewer-1a", report=False, base="-", check_of="merged")
    lane("orphan-check-verifier-2b", report=False, base="-", check_of="long-gone")

    lane("open-paused", watch=paused)       # its lead can still send a fix round: `tell --fix` resumes it
    lane("open-closed", watch=closed)
    lane("open-again", watch=paused)        # its first PR was closed, a second one is open
    lane("open-check-reviewer-3c", report=False, base="-", check_of="open-paused")
    lane("paused-no-pr", watch=paused)      # a message makes its worktree again
    lane("paused-old-pr", watch=paused)     # the PR on its branch ended before this lane began
    lane("untold", report=False)            # stopped, and no lead was told yet
    lane("running")
    lane("fresh", days=0.2, watch=closed)
    lane("just-merged", watch=closed)
    busy = lane("has-worktree", watch=closed, worktree=h / "wt/has-worktree")
    Path(busy["worktree"]).mkdir(parents=True)
    Path(lane("has-temp", watch=closed)["temp"]).mkdir(parents=True)
    lane("being-checked")
    Path(lane("being-checked-check-verifier-4d", report=False, base="-", check_of="being-checked", worktree=h / "wt/copy")["worktree"]).mkdir()
    for branch, state, days in (("merged", "MERGED", 2), ("rejected", "CLOSED", 2), ("merged-by-hand", "MERGED", 2), ("open-paused", "OPEN", 0), ("open-closed", "OPEN", 0),
                                ("open-again", "CLOSED", 2), ("open-again", "OPEN", 0), ("paused-old-pr", "MERGED", 9), ("just-merged", "MERGED", 0.1),
                                ("has-worktree", "MERGED", 2), ("being-checked", "MERGED", 2)):
        prs.append(pr(branch, state, days))
    (h / "prs.json").write_text(json.dumps(prs))
    (h / "hc.json").write_text(json.dumps({"terminals": [{"name": "running", "address": "t5", "state": "live", "cwd": str(h), "labels": {}}]}))

    # A lane whose task is not settled keeps its record: lane-watch moves the task from it.
    tasks = project("tasks", 'board = "files"\n')
    lane("task-open", tasks, watch=closed, card="tasks#1")
    lane("task-settled", tasks, watch={**closed, "task_settled": True}, card="tasks#1")
    gone.add("task-settled")
    kept = set(records) - gone

    # A source that does not answer proves nothing.
    for source in ("hc", "gh", "docker"):
        (h / f"{source}.down").touch()
        cleanup()
        assert left() >= kept, set(records) - left()
        if source == "hc":
            assert left() == set(records)
        (h / f"{source}.down").unlink()
        for name in set(records) - left():   # what needs no answer of this source may go; put it back for the next one
            file = records[name]
            assert source != "gh" or name in ("read-done", "orphan-check-verifier-2b"), (source, name)
            assert source != "docker" or name in ("read-done", "orphan-check-verifier-2b"), (source, name)
    before = files()
    said = cleanup("--dry-run")
    assert files() == before and all(f"would remove lane record {records[name]}" in said for name in left() - kept), said
    assert "open-paused" not in said

    said = cleanup()
    assert left() == kept, (left() - kept, kept - left())
    assert f"removed lane record {records['merged']}" in said, said
    reports = h / ".cache/ai-runs/shop/day1"
    assert (reports / "merged.result.md").is_file(), "the report stays with its run folder"
    known = {rec["name"] for _, rec in registry.records(registry.registered())}
    assert known == kept, known ^ kept
    before = files()
    assert "lane record" not in cleanup() and files() - before == set() and before - files() == set(), "a second run does nothing"

    # A run folder whose records are all gone still ends after 30 unused days.
    lane("last", run="day0", watch=closed)
    folder = records["last"].parent
    cleanup()
    assert "last" not in left() and folder.is_dir()
    ages = "import os, sys; sys.path.insert(0, sys.argv.pop(1)); import runpy, time; now = time.time; time.time = lambda: now() + 40 * 86400; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
    p = subprocess.run([sys.executable, "-c", ages, BIN, BIN / "ai-cleanup"], env=env, capture_output=True, text=True, cwd=h)
    assert p.returncode == 0 and not folder.exists() and reports.is_dir(), p
print("lane records: ok")
