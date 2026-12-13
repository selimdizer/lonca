#!/usr/bin/env python3
"""gh-wait-comments: conditional reads (a 304 is free), --since and --user, a re-armed watcher continuing from its
state file, an issue (no reviews endpoint), an older gh without `event listen`, and a review waking the watcher
through `gh event listen`. Stub gh, no network."""
import json
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]

GH = r'''#!/usr/bin/env python3
import hashlib, json, os, re, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
args = sys.argv[1:]
def log(line):
    with open(home / "api.log", "a") as f:
        f.write(line + "\n")
if args[:2] == ["repo", "view"]:
    print("owner/repo")
    sys.exit(0)
if args[:2] == ["event", "listen"]:
    if "--help" in args:
        if (home / "events").exists():
            print("Listen to events. USAGE gh event listen")
            sys.exit(0)
        sys.exit(1)
    log("listen")
    if (home / "instant").exists():
        sys.exit(8)
    time.sleep(0.25)
    sys.exit(8)
assert args[:1] == ["api"] and "-i" in args, args
rest = [a for a in args[1:] if a != "-i"]
etag = None
if "-H" in rest:
    at = rest.index("-H")
    etag = rest[at + 1].split(":", 1)[1].strip()
    del rest[at:at + 2]
path = rest[0]
kind = "comments" if "/comments" in path else "reviews" if "/reviews" in path else "?"
page = int(m.group(1)) if (m := re.search(r"[?&]page=(\d+)", path)) else 1
if kind == "reviews" and (home / "issue").exists():
    log("reviews 404")
    sys.stdout.buffer.write(b"HTTP/2.0 404 Not Found\r\nContent-Type: application/json\r\n\r\n"
                            b'{"message":"Not Found"}')
    sys.exit(1)
source = home / (kind + ("" if page == 1 else str(page)) + ".json")
data = source.read_text() if source.exists() else "[]"
tag = '"' + hashlib.sha256(data.encode()).hexdigest() + '"'
if etag == tag:
    log(f"{kind} 304 page={page}")
    sys.stdout.buffer.write(b"HTTP/2.0 304 Not Modified\r\nETag: " + tag.encode() + b"\r\n\r\n")
    sys.exit(1)
log(f"{kind} 200 page={page}")
sys.stdout.buffer.write(b"HTTP/2.0 200 OK\r\nETag: " + tag.encode() + b"\r\n\r\n" + data.encode())
'''
OLD = "2026-12-01T10:00:00Z"
NEW = "2026-12-12T10:00:00Z"


def comment(number, login, at):
    return dict(id=number, user=dict(login=login), created_at=at, body=f"body {number}",
                html_url=f"https://github.com/owner/repo/issues/7#issuecomment-{number}")


def review(number, login, at, state):
    return dict(id=number, user=dict(login=login), submitted_at=at, body=f"review {number}", state=state,
                html_url=f"https://github.com/owner/repo/pull/7#pullrequestreview-{number}")


def fixture(home):
    env = dict(os.environ, HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    env.pop("GH_HOST", None)
    stubs = home / "stubs"
    stubs.mkdir()
    (stubs / "gh").write_text(GH)
    (stubs / "gh").chmod(0o755)
    env["PATH"] = f"{stubs}:{env['PATH']}"

    def put(name, value):
        (home / name).write_text(json.dumps(value))

    def run(*args, **kwargs):
        return subprocess.run([SRC / "bin/gh-wait-comments", "owner/repo", "7", *args], env=env,
                              capture_output=True, text=True, timeout=30, **kwargs)

    return env, put, run


def main(home):
    # --since reports what came after it, also comments that are already there
    base = home / "a"
    base.mkdir()
    env, put, run = fixture(base)
    put("comments.json", [comment(1, "alice", OLD), comment(2, "bob", NEW)])
    put("reviews.json", [])
    r = run("--since", "2026-12-10T00:00:00Z", "--timeout", "5")
    assert r.returncode == 0 and "new comment by bob" in r.stdout and "alice" not in r.stdout, (r.stdout, r.stderr)

    # re-arm: the first run takes what is there as old, repeated reads are 304 (free); the second run reports the
    # new comment only
    again = home / "b"
    again.mkdir()
    env, put, run = fixture(again)
    put("comments.json", [comment(1, "alice", OLD)])
    put("reviews.json", [])
    quiet = subprocess.Popen([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--timeout", "20", "--interval", "0.1"],
                             env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    log = again / "api.log"
    end = time.time() + 10
    while not log.exists() or "comments 304" not in log.read_text():
        assert time.time() < end and quiet.poll() is None, "the watcher never made a conditional read"
        time.sleep(0.05)
    quiet.kill()
    out, err = quiet.communicate()
    assert not out, (out, err)
    put("comments.json", [comment(1, "alice", OLD), comment(2, "bob", NEW)])
    r = run("--timeout", "5")
    assert r.returncode == 0 and "new comment by bob" in r.stdout and "alice" not in r.stdout, (r.stdout, r.stderr)

    # an issue has no reviews endpoint: the watcher still reports comments
    issue = home / "c"
    issue.mkdir()
    env, put, run = fixture(issue)
    (issue / "issue").write_text("")
    put("comments.json", [comment(2, "bob", NEW)])
    r = run("--since", "2026-12-10T00:00:00Z", "--timeout", "5")
    assert r.returncode == 0 and "new comment by bob" in r.stdout, (r.stdout, r.stderr)
    assert "reviews 404" in (issue / "api.log").read_text()

    # --user names the one login we wait for
    user = home / "d"
    user.mkdir()
    env, put, run = fixture(user)
    put("comments.json", [comment(2, "bob", NEW)])
    put("reviews.json", [])
    r = run("--since", "2026-12-10T00:00:00Z", "--user", "alice", "--timeout", "0.4", "--interval", "0.1")
    assert r.returncode == 8 and not r.stdout, (r.stdout, r.stderr)

    # an older gh without `event listen` falls back to the interval, no probe error on stdout
    old = home / "e"
    old.mkdir()
    env, put, run = fixture(old)
    put("comments.json", [comment(2, "bob", NEW)])
    put("reviews.json", [])
    r = run("--since", "2026-12-10T00:00:00Z", "--timeout", "5")
    assert r.returncode == 0 and "new comment by bob" in r.stdout, (r.stdout, r.stderr)
    assert "listen" not in (old / "api.log").read_text()

    # a review submitted while watching wakes the watcher through the event listener
    events = home / "f"
    events.mkdir()
    env, put, run = fixture(events)
    (events / "events").write_text("")
    put("comments.json", [])
    put("reviews.json", [])
    watcher = subprocess.Popen([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--timeout", "8", "--interval", "0.3"],
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    states = events / ".cache/lonca/gh-wait"
    end = time.time() + 5

    def saved():
        return any('"review_id"' in p.read_text() for p in states.glob("*.json"))

    while not saved():                 # the baseline round (and its state) is done
        assert time.time() < end, "the watcher never read the reviews"
        time.sleep(0.05)
    put("reviews.json", [review(1, "carol", NEW, "APPROVED")])
    out, err = watcher.communicate(timeout=20)
    assert watcher.returncode == 0 and "new review (approved) by carol" in out, (out, err)
    assert "listen" in (events / "api.log").read_text(), (events / "api.log").read_text()

    # a full page of comments: older unread ones on page 2 are not hidden behind the newest-first page
    many = home / "g"
    many.mkdir()
    env, put, run = fixture(many)
    put("comments.json", [comment(i, "alice", OLD) for i in range(100, 0, -1)])
    put("reviews.json", [])
    r = run("--timeout", "0.3", "--interval", "0.1")      # baseline: id 100
    assert r.returncode == 8 and not r.stdout, (r.stdout, r.stderr)
    put("comments.json", [comment(i, "alice", NEW) for i in range(300, 200, -1)])
    put("comments2.json", [comment(i, "alice", NEW) for i in range(200, 100, -1)])
    r = run("--timeout", "5")
    assert r.returncode == 0 and "#issuecomment-101" in r.stdout and "#issuecomment-300" in r.stdout, (r.stdout[-500:], r.stderr)
    assert "comments 200 page=2" in (many / "api.log").read_text()

    # a full page of reviews: the newest review is on page 2, and page 1 is unchanged
    revs = home / "h"
    revs.mkdir()
    env, put, run = fixture(revs)
    put("comments.json", [])
    put("reviews.json", [review(i, "alice", OLD, "COMMENTED") for i in range(1, 101)])
    r = run("--timeout", "0.3", "--interval", "0.1")      # baseline walks page 2 (empty), id 100
    assert r.returncode == 8 and not r.stdout, (r.stdout, r.stderr)
    put("reviews2.json", [review(101, "carol", NEW, "APPROVED")])
    r = run("--timeout", "5")
    assert r.returncode == 0 and "new review (approved) by carol" in r.stdout, (r.stdout, r.stderr)

    # the state name carries the GitHub host: the same owner/repo on two hosts cannot share one file
    hosts = home / "i"
    hosts.mkdir()
    env, put, run = fixture(hosts)
    put("comments.json", [])
    put("reviews.json", [])
    r = subprocess.run([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--timeout", "0.3", "--interval", "0.1"],
                       env=dict(env, GH_HOST="ghe.example"), capture_output=True, text=True)
    files = list((hosts / ".cache/lonca/gh-wait").glob("*.json"))
    assert r.returncode == 8 and len(files) == 1 and files[0].name.startswith("ghe.example-"), (r.stdout, r.stderr, files)

    # a listener that returns 8 at once: the same floor as merge-checks, one message, a bounded number of reads.
    # Wait for the message with a generous deadline instead of timing the run: a loaded machine only slows it.
    fast = home / "k"
    fast.mkdir()
    env, put, run = fixture(fast)
    (fast / "events").write_text("")
    (fast / "instant").write_text("")
    put("comments.json", [])
    put("reviews.json", [])
    watcher = subprocess.Popen([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--timeout", "30", "--interval", "0.1"],
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    end, seen = time.time() + 30, ""
    while "returns without waiting" not in seen:
        left = end - time.time()
        assert left > 0, ("the guard message never came", seen)
        ready, _, _ = select.select([watcher.stderr], [], [], left)
        assert ready, ("the guard message never came", seen)
        seen += watcher.stderr.readline()
    api_log = fast / "api.log"
    start = time.monotonic()
    before = api_log.read_text().count("comments ")
    try:
        watcher.wait(timeout=1)
        raise AssertionError("watcher exited before the fallback was exercised")
    except subprocess.TimeoutExpired:
        elapsed = time.monotonic() - start
    finally:
        if watcher.poll() is None:
            watcher.kill()
        watcher.communicate(timeout=20)
    reads = api_log.read_text().count("comments ") - before
    assert 1 <= reads <= 1 + int(elapsed / 0.1), (reads, elapsed, api_log.read_text())

    # a --since walk that stops at the page cap says so instead of silently dropping the older comments
    deep = home / "l"
    deep.mkdir()
    env, put, run = fixture(deep)
    for page in range(10):
        numbers = range(1000 - page * 100, 1000 - (page + 1) * 100, -1)
        put("comments.json" if page == 0 else f"comments{page + 1}.json",
            [comment(i, "alice", NEW) for i in numbers])
    put("reviews.json", [])
    r = run("--since", "2026-12-10T00:00:00Z", "--user", "nobody", "--timeout", "0.5", "--interval", "0.2")
    assert r.returncode == 8 and "older ones are not shown" in r.stderr, (r.stdout[:200], r.stderr)
    # A re-armed watcher with no --since can hit the same cap after a burst of new comments.
    burst = home / "m"
    burst.mkdir()
    _, put, run = fixture(burst)
    put("comments.json", [comment(1, "alice", OLD)])
    r = run("--timeout", "0.2")
    assert r.returncode == 8 and not r.stdout, r.stderr
    for f in deep.glob("comments*.json"):
        items = json.loads(f.read_text())
        put(f.name, [{**item, "id": item["id"] + 1} for item in items])
    r = run("--user", "nobody", "--timeout", "0.2")
    assert r.returncode == 8 and r.stderr.count("older ones are not shown") == 1, r.stderr

    # the default timeout: a wait ends on its own without --timeout (the help states the value)
    r = subprocess.run([SRC / "bin/gh-wait-comments", "--help"], capture_output=True, text=True)
    assert r.returncode == 0 and "default 1800" in r.stdout, (r.stdout, r.stderr)

    # Ctrl-C on a following watcher reports its own exit code (130), not a traceback
    follow = home / "j"
    follow.mkdir()
    env, put, run = fixture(follow)
    put("comments.json", [])
    put("reviews.json", [])
    watcher = subprocess.Popen([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--follow", "--timeout", "30",
                                "--interval", "0.2"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(1.0)
    watcher.send_signal(signal.SIGINT)
    out, err = watcher.communicate(timeout=10)
    assert watcher.returncode == 130 and "Traceback" not in err, (watcher.returncode, out, err)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as base:
        directory = Path(base).resolve() / "gh-wait"
        directory.mkdir()
        main(directory)
        print("ok gh-wait-comments")
