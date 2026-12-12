#!/usr/bin/env python3
"""gh-wait-comments: conditional reads (a 304 is free), --since and --user, a re-armed watcher continuing from its
state file, an issue (no reviews endpoint), an older gh without `event listen`, and a review waking the watcher
through `gh event listen`. Stub gh, no network."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]

GH = r'''#!/usr/bin/env python3
import hashlib, json, os, sys, time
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
if kind == "reviews" and (home / "issue").exists():
    log("reviews 404")
    sys.stdout.buffer.write(b"HTTP/2.0 404 Not Found\r\nContent-Type: application/json\r\n\r\n"
                            b'{"message":"Not Found"}')
    sys.exit(1)
source = home / (kind + ".json")
data = source.read_text() if source.exists() else "[]"
tag = '"' + hashlib.sha256(data.encode()).hexdigest() + '"'
if etag == tag:
    log(kind + " 304")
    sys.stdout.buffer.write(b"HTTP/2.0 304 Not Modified\r\nETag: " + tag.encode() + b"\r\n\r\n")
    sys.exit(1)
log(kind + " 200")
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
    watcher = subprocess.Popen([SRC / "bin/gh-wait-comments", "owner/repo", "7", "--timeout", "8", "--interval", "5"],
                               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    log = events / "api.log"
    end = time.time() + 5
    while log.exists() is False or log.read_text().count("reviews 200") < 2:   # the baseline read is done
        assert time.time() < end, "the watcher never read the reviews"
        time.sleep(0.05)
    put("reviews.json", [review(1, "carol", NEW, "APPROVED")])
    out, err = watcher.communicate(timeout=20)
    assert watcher.returncode == 0 and "new review (approved) by carol" in out, (out, err)
    assert "listen" in (events / "api.log").read_text(), (events / "api.log").read_text()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as base:
        directory = Path(base).resolve() / "gh-wait"
        directory.mkdir()
        main(directory)
        print("ok gh-wait-comments")
