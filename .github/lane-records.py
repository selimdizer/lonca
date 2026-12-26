#!/usr/bin/env python3
"""ai-cleanup removes the record of a lane that is over, and only that (throwaway HOME, fake hc, gh and docker)."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from fixture_home import cache_env, refuse_real_cache
from lane_scope import DETACH, detached, scopes_work
from lead_shell import lead_shell

lead_shell()
BIN = Path(__file__).resolve().parents[1] / "bin"
STUBS = {
    "hc": '#!/bin/sh\n[ ! -e "$HOME/hc.down" ] || exit 1\ncase "$1" in ls) cat "$HOME/hc.json" ;; *) exit 3 ;; esac\n',
    "gh": '#!/bin/sh\n[ ! -e "$HOME/gh.down" ] || exit 1\ncase "$*" in "pr list --state open --limit 1000 "*) [ ! -e "$HOME/open.down" ] || exit 1; cat "$HOME/open.json" ;; "pr list "*) cat "$HOME/prs.json" ;; *) exit 1 ;; esac\n',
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
    lane("open-old", watch=closed)          # its open PR is older than the newest ones `gh pr list` gives
    lane("forged-copy", watch=closed, check_of="nobody")   # a lane that writes code is no checker's copy, whatever its record says
    (h / "open.json").write_text(json.dumps([p for p in prs if p["state"] == "OPEN"] + [pr("open-old", "OPEN", 0), pr("forged-copy", "OPEN", 0)]))
    lane("reporter", watch=closed)          # the owner has not seen what it wrote: its name is shown as a lane's only while it has a record
    gone.add("told")
    lane("told", watch=closed)
    (shop / ".lonca").mkdir()
    digest = shop / ".lonca/digest.jsonl"
    digest.write_text("".join(json.dumps({"id": f"D-{n}", "at": "2026-12-24 10:00", "kind": "result", "by": by, "text": "42 passed", **more}) + "\n"
                              for n, (by, more) in enumerate([("reporter", {}), ("told", {"shown": "2026-12-24 11:00"})], 1)))
    (h / "hc.json").write_text(json.dumps({"terminals": [{"name": "running", "address": "t5", "state": "live", "cwd": str(h), "labels": {}}]}))

    # A lane whose task is not settled keeps its record: lane-watch moves the task from it.
    tasks = project("tasks", 'board = "files"\n')
    lane("task-open", tasks, watch=closed, card="tasks#1")
    lane("task-settled", tasks, watch={**closed, "task_settled": True}, card="tasks#1")
    gone.add("task-settled")
    kept = set(records) - gone

    for folder in (shop, tasks):
        (folder / ".git/info/exclude").write_text(".lonca\n")
    texts = {name: file.read_text() for name, file in records.items()}
    watches = {name: registry.read_state(registry.lane_watch_path(json.loads(text))) for name, text in texts.items()}

    # A source that does not answer proves nothing.
    for source in ("hc", "gh", "docker"):
        (h / f"{source}.down").touch()
        cleanup()
        assert left() >= kept, set(records) - left()
        if source == "hc":
            assert left() == set(records)
        (h / f"{source}.down").unlink()
        if source == "gh":   # only what needs no answer of it went; Docker's turn finds nothing more
            assert set(records) - left() == {"read-done", "orphan-check-verifier-2b"}, set(records) - left()
        if source == "docker":
            assert "merged" in left()
    before = files()
    said = cleanup("--dry-run")
    assert files() == before and all(f"would remove lane record {records[name]}" in said for name in left() - kept), said
    assert "open-paused" not in said

    # Every record is archived before it goes; when that fails it stays.
    def lines(folder=shop):
        return [json.loads(line) for file in sorted((folder / ".lonca/lanes-archive").glob("*.jsonl")) for line in file.read_text().splitlines()]

    def lanes(*args, code=0, **more):
        p = subprocess.run([sys.executable, BIN / "lanes", *args], env={**env, **more}, capture_output=True, text=True, cwd=shop)
        assert p.returncode == code and "Traceback" not in p.stderr, p
        return p.stdout + p.stderr

    (h / "open.down").touch()
    cleanup()
    assert records["merged"].exists(), "the open PRs could not be read"
    (h / "open.down").unlink()
    waiting, folder = left(), shop / ".lonca/lanes-archive"
    (shop / ".git/info/exclude").write_text("")
    said = cleanup()
    assert left() == waiting - {"task-settled"}, "another project's archive works on"
    assert f"lane record {records['merged']} kept" in said and "would show in git" in said, said
    (shop / ".git/info/exclude").write_text(".lonca\n")
    waiting = left()
    folder.rename(h / "aside")
    folder.write_text("in the way")
    said = cleanup()
    assert left() == waiting and f"lane record {records['merged']} kept" in said, said
    folder.unlink()
    (h / "aside").rename(folder)

    said = cleanup()
    assert left() == kept, (left() - kept, kept - left())
    assert f"removed lane record {records['merged']}" in said, said
    entries = {e["name"]: e for e in lines()}
    assert len(entries) == len(lines()) and set(entries) == set(texts) - kept - {"task-settled"}, entries.keys()
    assert all(e["record"] == texts[name] and e["watch"] == watches[name] and e["removed"] for name, e in entries.items())
    assert (entries["merged"]["branch"], entries["merged"]["result"]) == ("merged", str(records["merged"])[:-len(".lane.json")])
    assert [e["name"] for e in lines(tasks)] == ["task-settled"]

    # Archived is not live: only --archived names it, and only in its own project.
    assert "merged" not in {row["name"] for row in json.loads(lanes("--json"))}
    assert "rejected" in lanes("--archived") and "task-settled" not in lanes("--archived")
    assert "rejected" in lanes("--archived", "REJ", "day1") and "No archived lanes match rej nothing" in lanes("--archived", "rej", "nothing")

    # Restored, it is the lane it was for every reader; ai-cleanup leaves it alone for a day.
    assert "only the lead or the owner" in lanes("--restore", "rejected", code=1, LONCA_LANE="x")
    if scopes_work():
        for way in DETACH:
            said = detached(h, "lonca-lane-0123456789abcdef0123456789abcdef-1", "x", way, "env", "-C", shop, BIN / "lanes", "--restore", "rejected")
            assert said.startswith("1:") and "only the lead or the owner" in said and not records["rejected"].exists(), (way, said)
    assert "no archived lane" in lanes("--restore", "running", code=1)
    lanes("--restore", "rejected")
    assert records["rejected"].read_text() == texts["rejected"]
    back = {rec["name"]: rec for _, rec in registry.records(registry.registered())}["rejected"]
    assert back == json.loads(texts["rejected"]) and registry.read_state(registry.lane_watch_path(back)).items() >= closed.items()
    assert "rejected" in {row["name"] for row in json.loads(lanes("--json"))} and "rejected" not in lanes("--archived")
    assert "no archived lane" in lanes("--restore", "rejected", code=1)
    cleanup()
    assert records["rejected"].exists()
    watch = registry.lane_watch_path(back)
    registry.save(watch, {**registry.read_state(watch), "restored_at": now - 2 * day})
    cleanup()
    assert not records["rejected"].exists() and lanes("--archived", "rejected").count("removed ") == 1

    # A run that stopped between the archive and the removal: archived once. Half a line of a broken write harms no other.
    lane("cut", watch=closed)
    text, receipt = records["cut"].read_text(), registry.STATE / "activity" / registry.key(shop) / "lane" / (registry.key(records["cut"]) + ".json")
    seen = registry.lane_watch_path(json.loads(text))
    state, kept_receipt = seen.read_text(), json.loads(receipt.read_text())
    month = sorted((shop / ".lonca/lanes-archive").glob("*.jsonl"))[-1]
    with month.open("a") as out:
        out.write('{"name": "half')
    cleanup()
    assert not records["cut"].exists() and "cut" in lanes("--archived", "cut")
    records["cut"].write_text(text)
    registry.save(receipt, {**kept_receipt, "identity": registry.identity(records["cut"])})
    seen.write_text(state)
    cleanup()
    assert not records["cut"].exists() and month.read_text().count('\n{"name": "cut"') == 1, month.read_text()
    month.write_text("".join(line + "\n" for line in month.read_text().splitlines() if not line.endswith("half")))

    reports = h / ".cache/ai-runs/shop/day1"
    assert (reports / "merged.result.md").is_file(), "the report stays with its run folder"
    known = {rec["name"] for _, rec in registry.records(registry.registered())}
    assert known == kept, known ^ kept
    before = files()
    assert "lane record" not in cleanup() and files() - before == set() and before - files() == set(), "a second run does nothing"

    # Once its item was shown, or when the digest cannot be read.
    text = digest.read_text()
    digest.unlink()
    digest.symlink_to(h / "elsewhere")
    cleanup()
    assert records["reporter"].exists()
    digest.unlink()
    digest.write_text(text.replace('"text"', '"shown": "2026-12-24 11:00", "text"', 1))
    cleanup()
    assert not records["reporter"].exists()

    # A run folder whose records are all gone still ends after 30 unused days; not one that was made again after its lane began.
    lane("last", run="day0", watch=closed)
    lane("remade", run="day9", watch=closed, run_id=[1, 1])
    folder = records["last"].parent
    cleanup()
    assert not {"last", "remade"} & left() and folder.is_dir()
    ages = "import os, sys; sys.path.insert(0, sys.argv.pop(1)); import runpy, time; now = time.time; time.time = lambda: now() + 40 * 86400; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"

    def later():
        p = subprocess.run([sys.executable, "-c", ages, BIN, BIN / "ai-cleanup"], env=env, capture_output=True, text=True, cwd=h)
        assert p.returncode == 0, p
        return p.stdout

    later()
    assert not folder.exists() and reports.is_dir() and records["remade"].parent.is_dir()
    # That sweep also takes records that were kept until then: archived first, or the folder stays.
    lane("swept", run="day2", watch=closed)
    (h / "gh.down").touch()
    (shop / ".git/info/exclude").write_text("")
    assert "could not be archived" in later() and records["swept"].exists()
    (shop / ".git/info/exclude").write_text(".lonca\n")
    later()
    assert not records["swept"].parent.exists() and "swept" in lanes("--archived", "swept")
    # A lane's canvas is stopped before the record goes; while one that cannot be stopped uses the temp folder, the record stays.
    CANVAS = """import http.server, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import lonca_excalidraw as c
root = Path.cwd()
class Canvas(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        state = f"{self.server.server_port}:{c.project_id(root)}:{os.getpid()}:{'0' * 12}:{'0' * 32}"
        self.send_response(200)
        self.send_header("X-Lonca-Canvas", state)
        self.send_header("X-Lonca-Proof", c.sign(root, f"proof:{self.headers['X-Lonca-Nonce']}:{state}") if sys.argv[2] == "signs" else "0")
        self.end_headers()
    def log_message(self, *a): pass
server = http.server.HTTPServer(("127.0.0.1", 0), Canvas)
(root / c.STATE).mkdir(parents=True)
(root / c.STATE / "key").write_text("k")
(root / c.STATE / "port").write_text(str(server.server_port))
print("up", flush=True)
server.serve_forever()
"""
    for name, kind, keeps in (("drew", "signs", False), ("draws", "silent", True)):
        temp = Path(lane(name, run=f"day-{name}", watch=closed)["temp"])
        temp.mkdir(parents=True)
        canvas = subprocess.Popen([sys.executable, "-c", CANVAS, BIN, kind], cwd=temp, env=env, stdout=subprocess.PIPE, text=True)
        try:
            assert canvas.stdout.readline() == "up\n"
            threading.Thread(target=canvas.wait).start()   # reaps it: a process that ended but was not waited for looks alive
            said = later()
            assert records[name].exists() == keeps and (canvas.poll() is None) == keeps, (name, said)
            assert ("a process still uses" if keeps else f"stopped the canvas of lane {name}") in said, said
        finally:
            canvas.kill()
            canvas.wait()
        later()
        assert not records[name].exists() and name in lanes("--archived", name)
    (h / "gh.down").unlink()
    lanes("--restore", "last")   # its folder is gone with the report: the record comes back without it
    assert records["last"].is_file() and "last" in {rec["name"] for _, rec in registry.records(registry.registered())}

    # Thousands of closed lanes take seconds: a loop that reads every record once for each of them needs over an hour.
    big = project("big")
    for n in range(3000):
        lane(f"old-{n}", big, watch=closed, report=False)
    started = time.monotonic()
    p = subprocess.run([sys.executable, BIN / "ai-cleanup", "--dry-run"], env=env, capture_output=True, text=True, cwd=h, timeout=180)
    assert p.returncode == 0 and p.stdout.count("would remove lane record") >= 3000, p.stdout[-2000:]
    print(f"3000 records: {time.monotonic() - started:.1f} s")
print("lane records: ok")
