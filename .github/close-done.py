#!/usr/bin/env python3
"""A finished lane closes its terminal once its DONE is delivered and it is idle; any later message resumes it (stub hc, disposable HOME)."""
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from lead_shell import lead_shell

lead_shell()
BIN = Path(__file__).resolve().parents[1] / "bin"
SID = "11111111-1111-4111-8111-111111111111"
HC = r'''#!/usr/bin/env python3
import fcntl, json, os, sys, time
from pathlib import Path
home, a = Path(os.environ["HOME"]), sys.argv[1:]
if a[0] == "wait":   # before the lock: the others go on meanwhile
    with open(home / "hc.waits", "a") as log: log.write(a[1] + "\n")
    for _ in range(int(a[3]) * 20):
        try: t = next((t for t in json.loads((home / "terms.json").read_text()) if t["name"] == a[1]), None)
        except ValueError: t = {"status": "working"}
        if not t or t["status"] != "working": break
        time.sleep(0.05)
    sys.exit(0)
lock = open(home / "hc.lock", "a"); fcntl.flock(lock, fcntl.LOCK_EX)
terms = json.loads((home / "terms.json").read_text())
with open(home / "hc.calls", "a") as log:
    log.write(json.dumps({"argv": a, "from": os.environ.get("HC_TERMINAL_ID", "")}) + "\n")
def keep(): (home / "terms.json").write_text(json.dumps(terms))
def fail(kind, code):
    print(json.dumps({"error": {"kind": kind, "message": kind}}), file=sys.stderr); sys.exit(code)
def find(who):
    return next((t for t in terms if who in (t["name"], t["address"])), None) or fail("not_found", 3)
if a[0] == "get" and (home / "closing.json").exists():   # the lane is closed while its caller looks: marked first, then its terminal goes
    c = json.loads((home / "closing.json").read_text())
    if a[1] == c["name"]:
        (home / "closing.json").unlink()
        Path(c["state"]).write_text(json.dumps({**json.loads(Path(c["state"]).read_text()), "paused": True, "done_closed": True}))
        terms = [t for t in terms if t["name"] != c["name"]]; keep()
if a[0] == "ls":
    print(json.dumps({"terminals": terms}))
elif a[0] == "get":
    print(json.dumps(find(a[1])))
elif a[0] == "send":
    t = find(a[1])
    if t["status"] == "blocked": fail("blocked", 9)
elif a[0] == "kill":
    find(a[1])["state"] = "finished"; keep()
elif a[0] == "rm":
    terms.remove(find(a[1])); keep()
elif a[0] == "run":
    if (home / "run.fails").exists(): fail("no_core", 1)
    opt = lambda k: a[a.index(k) + 1]
    labels = dict(a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "--label")
    terms.append({"name": opt("--name"), "address": "t%d" % (100 + len(terms)), "state": "live", "status": "working", "cwd": opt("--cwd"),
                  "labels": labels, "argv": a[a.index("--") + 1:], "created_ms": 9, "foreground": {"pid": 999999999}})
    keep()
'''

tmp = tempfile.TemporaryDirectory()
home = Path(tmp.name).resolve()
stubs, root, run_dir = home / "stubs", home / "work/repo", home / ".cache/ai-runs/demo/run"
for d in (stubs, root, run_dir, home / "lonca/bin"):
    d.mkdir(parents=True)
env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
       "PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.invalid",
       "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.invalid", "LONCA_TELL_WAIT": "0", "LONCA_TELL_STEP": "0.1",
       "LONCA_CLOSE_WAIT": "5", "LONCA_CLOSE_DONE_STEP": "0.1", "LONCA_CLOSE_DONE_WAIT": "30", "LONCA_READY_WAIT": "5"}
if "XDG_RUNTIME_DIR" in os.environ:
    env["XDG_RUNTIME_DIR"] = os.environ["XDG_RUNTIME_DIR"]
(stubs / "hc").write_text(HC)
(stubs / "gh").write_text("#!/bin/sh\necho '[]'\n")
GIT = shutil.which("git", path="/usr/local/bin:/usr/bin:/bin")
(stubs / "git").write_text(f'#!/bin/sh\necho "$*" >> "$HOME/git.calls"\nexec {GIT} "$@"\n')
for f in stubs.iterdir():
    f.chmod(0o755)
for f in BIN.iterdir():
    if f.name != "lonca":
        (home / "lonca/bin" / f.name).symlink_to(f)
(home / "lonca/bin/lonca").write_text("#!/bin/sh\nexit 0\n")   # the fixture project is not `lonca init`ed
(home / "lonca/bin/lonca").chmod(0o755)
(home / "lonca/shims").symlink_to(BIN.parent / "shims")
marker = root / ".lonca.toml"


def run(*args, ok: "bool | None" = True, cwd=root, **more):
    r = subprocess.run([str(a) for a in args], env={**env, **more}, cwd=cwd, text=True, capture_output=True)
    assert ok is None or (r.returncode == 0) == ok, (args, r.stdout, r.stderr)
    return r


def registry(code, *args):
    return run(sys.executable, "-c", f"import json, sys; sys.path.insert(0, {str(BIN)!r}); from pathlib import Path; import lonca_registry as r; {code}",
               *args).stdout.strip()


marker.write_text('name = "demo"\n')
run("git", "init", "-q", "-b", "main", root)
run("git", "-C", root, "add", ".lonca.toml")
run("git", "-C", root, "commit", "-qm", "start")
run("git", "init", "-q", "--bare", home / "origin.git")
run("git", "-C", root, "remote", "add", "origin", home / "origin.git")
run("git", "-C", root, "push", "-q", "origin", "main")
registry("root = Path(sys.argv[1]); r.save(r.REGISTRY / (r.key(root) + '.json'), "
         "{'root': str(root), 'repos': {str(root): {'identity': r.identity(root / '.git'), 'ready': True}}})", root)
LEAD = {"name": "boss", "address": "t1", "state": "live", "status": "idle", "cwd": str(root), "labels": {"lonca.role": "lead"},
        "agent": "claude", "created_ms": 1, "foreground": {"pid": 999999998, "cwd": str(root)}}


class Lane:
    def __init__(self, tag, status="working", work=True, agent="claude:implementer:opus:high"):
        self.name, self.result = f"demo-{tag}", run_dir / f"{tag}.result.md"
        self.wt = Path(registry("print(r.branch_worktree(Path(sys.argv[1]), sys.argv[2]))", root, tag))
        run("git", "-C", root, "worktree", "add", "-q", "-b", tag, self.wt)
        if work:
            run("git", "-C", self.wt, "commit", "-q", "--allow-empty", "-m", "work")
            run("git", "-C", self.wt, "push", "-q", "origin", tag)
        self.temp = Path(tempfile.mkdtemp(prefix="lane-", dir=home))
        (self.temp / "lane.env").write_text("")
        brief = run_dir / f"{tag}.brief.md"
        brief.write_text("do it\n")
        self.id = run(BIN / "lane-record", self.name, self.wt, "t1", agent, "main", self.result, "", tag, root, root,
                      self.temp, "1", brief, SID, "0", "", "", "", "high").stdout.strip()
        self.state_file = Path(registry("print(r.lane_watch_path(json.load(open(sys.argv[1]))))", f"{self.result}.lane.json"))
        self.result.write_text("Left out on purpose: none\ndone, HEAD " + run("git", "-C", self.wt, "rev-parse", "HEAD").stdout)
        self.term = {"name": self.name, "address": f"t-{tag}", "state": "live", "status": status, "cwd": str(self.wt), "created_ms": 2,
                     "labels": {"lonca.run": str(self.temp)}, "argv": ["env", f"LONCA_LANE_ID={self.id}"], "foreground": {"pid": 999999997}}
        self.log = home / ".claude/projects" / re.sub("[^A-Za-z0-9]", "-", str(self.wt)) / f"{SID}.jsonl"
        self.log.parent.mkdir(parents=True)
        self.logs("user", message={"content": "do the lane"})
        put(LEAD, self.term)

    def logs(self, kind, **fields):
        """An entry of the agent's session log, written now."""
        now = datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        with open(self.log, "a") as f:
            f.write(json.dumps({"type": kind, "timestamp": now, **fields}) + "\n")

    def done(self, outcome="PR #1 opened"):
        return run(BIN / "lane-done", self.result, outcome, LONCA_LANE=self.name, LONCA_LANE_ID=self.id, HC_TERMINAL_ID=self.term["address"])

    def says(self, text):
        return run(BIN / "tell", "t1", text, LONCA_LANE=self.name, LONCA_LANE_ID=self.id, HC_TERMINAL_ID=self.term["address"])

    @property
    def state(self):
        return json.loads(self.state_file.read_text()) if self.state_file.exists() else {}

    def goes(self, status):
        put(LEAD, {**self.term, "status": status})

    def wait_closed(self):
        end = time.time() + 20
        while time.time() < end:
            if self.state.get("paused") and not any(t["name"] == self.name for t in terms()):
                return
            time.sleep(0.05)
        raise AssertionError(("not closed", self.state, terms()))

    def stays_open(self, seconds=1.5):
        time.sleep(seconds)
        assert not killed(self.name) and not self.state.get("paused"), (self.state, calls())


def put(*t):
    (home / "terms.json").write_text(json.dumps(t))


def terms():
    for _ in range(50):
        try:
            return json.loads((home / "terms.json").read_text())
        except ValueError:   # the stub is writing it
            time.sleep(0.01)
    raise AssertionError("terms.json stays unreadable")


def calls():
    f = home / "hc.calls"
    return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


def killed(name):
    return any(c["argv"][:2] == ["kill", name] for c in calls())


def launches(name):
    return [c for c in calls() if c["argv"][0] == "run" and name in c["argv"]]


# DONE while the agent works: nothing stops; it goes idle: the terminal goes, everything else stays
lane = Lane("a")
os.utime(lane.result, (time.time() - 700, time.time() - 700))   # past lane-watch's 10 min grace for a fresh report
record =Path(f"{lane.result}.lane.json").read_bytes()
looks = len(calls())
lane.done()
lane.logs("user", message={"content": [{"type": "tool_result", "content": "check: OK"}]})   # its own turn goes on
lane.stays_open()
assert len(calls()) - looks < 15 and (home / "hc.waits").read_text() == f"{lane.name}\n", calls()[looks:]   # one wait, no polling
lane.goes("idle")
lane.wait_closed()
assert killed(lane.name) and any(c["argv"][:2] == ["rm", lane.name] for c in calls())
assert lane.wt.is_dir() and lane.temp.is_dir() and lane.result.is_file() and Path(f"{lane.result}.lane.json").read_bytes() == record
assert run("git", "-C", root, "branch", "--list", "a").stdout.strip() and lane.state["session"] == SID

# lane-watch: neither stalled nor gone, and no message about it; ai-cleanup keeps the unmerged worktree
before = len(calls())
(home / "git.calls").write_text("")
out = run(BIN / "lane-watch").stdout
assert "ls-remote" not in (home / "git.calls").read_text()   # no network for a closed lane that waits for its merge
assert "STALLED" not in out and lane.wt.is_dir() and lane.temp.is_dir() and not lane.state.get("closed"), out
assert not [c for c in calls()[before:] if c["argv"][0] == "send"], calls()[before:]

def delivery():
    """What tell's timing log says about the last delivery."""
    row = json.loads((home / ".local/state/lonca/tell.log").read_text().splitlines()[-1])
    return row["kind"], row["to"], row["outcome"]


# a message resumes it with the recorded agent and effort, the message is the first prompt, the sender sees one line; the
# terminal belongs to the lead, whatever terminal of the project sends
for target, more in ((lane.name, {}), ("t-a", {"HC_TERMINAL_ID": "t55"})):
    count = len(launches(lane.name))
    r = run(BIN / "tell", target, "what's the port?", **more)
    assert r.stdout == f"resumed lane {lane.name}\n" and not r.stderr, r
    started = launches(lane.name)
    assert len(started) == count + 1 and started[-1]["from"] == "t1", started
    line = " ".join(started[-1]["argv"])
    assert f"--resume '{SID}'" in line and "--model 'opus' --effort 'high'" in line and "s the port?" in line and "Your lead resumed you" not in line, line
    assert delivery() == ("resume", target, "resumed")
    assert not [c for c in calls() if c["argv"][:2] == ["send", lane.name]] and "paused" not in lane.state, lane.state
    if target == lane.name:   # answered, idle: an old DONE does not close it; the next one does
        put(LEAD, {**terms()[-1], "status": "idle"})
        run(BIN / "lane-watch")
        lane_open = [t for t in terms() if t["name"] == lane.name]
        assert lane_open and "paused" not in lane.state, lane.state
        put(LEAD, {**lane_open[0], "address": "t-a"})
        lane.done("answered")
        lane.wait_closed()

# tell --fix: resumed with the fix file, the round is marked
lane = Lane("fix", "idle")
lane.done()
lane.wait_closed()
fix = home / "fix.md"
fix.write_text("1. rename it\n")
r = run(BIN / "tell", "--fix", lane.name, fix)
assert r.stdout == f"resumed lane {lane.name}\n" and lane.state["round_items"] == ["1. rename it"], (r, lane.state)
assert f"Read {fix} and fix" in " ".join(launches(lane.name)[-1]["argv"])

assert delivery()[::2] == ("resume", "resumed")
run(BIN / "tell", "--fix", lane.name, fix)
assert delivery()[::2] == ("fix", "typed")

# a resume that fails: the send fails and says so
lane = Lane("broken", "idle")
lane.done()
lane.wait_closed()
(home / "run.fails").touch()
r = run(BIN / "tell", lane.name, "hello", ok=False)
assert "not delivered" in r.stderr and "could not be resumed" in r.stderr and "hc could not start" in r.stderr and "resumed lane" not in r.stdout, r
assert delivery() == ("resume", lane.name, "failed:resume")   # not `lane`'s own words, which can quote the message
(home / "run.fails").unlink()
assert lane.state["paused"] and run(BIN / "tell", lane.name, "hello").stdout == f"resumed lane {lane.name}\n"

# its worktree is gone: made again from the local branch, else from the pushed one, and the record knows the new folder; with neither the send fails
for tag, local in (("lostwt", True), ("lostall", False)):
    lane = Lane(tag, "idle")
    head = run("git", "-C", lane.wt, "rev-parse", "HEAD").stdout
    lane.done()
    lane.wait_closed()
    shutil.rmtree(lane.wt)
    os.utime(lane.result, (time.time() - 700, time.time() - 700))
    run(BIN / "lane-watch")   # its 10 min timer comes by before the message
    assert not lane.state.get("closed") and lane.state["paused"], lane.state
    if not local:
        run("git", "-C", root, "worktree", "prune")
        run("git", "-C", root, "branch", "-D", tag)
    r = run(BIN / "tell", lane.name, "go on")
    assert r.stdout == f"resumed lane {lane.name}\n" and "made again from" in r.stderr, r
    assert run("git", "-C", lane.wt, "rev-parse", "HEAD").stdout == head and "go on" in " ".join(launches(lane.name)[-1]["argv"])
    options = launches(lane.name)[-1]["argv"]
    assert "-b" not in options[:options.index("--")], options
    assert registry("print(r.lane_worktree(next(x for _, x in r.records(r.registered()) if x['name'] == sys.argv[1])))", lane.name) == "True"
# the pushed branch is ahead: that is the work; both moved on: refused, nothing is touched
for tag in ("behind", "diverged"):
    lane = Lane(tag, "idle")
    lane.done()
    lane.wait_closed()
    shutil.rmtree(lane.wt)
    commit = lambda msg: run("git", "-C", root, "commit-tree", f"{tag}^{{tree}}", "-p", tag, "-m", msg).stdout.strip()
    pushed, local = commit("pushed by someone else"), commit("only here")
    run("git", "-C", root, "push", "-q", "origin", f"{pushed}:refs/heads/{tag}")
    if tag == "behind":
        assert run(BIN / "tell", lane.name, "go on").stdout == f"resumed lane {lane.name}\n"
        assert run("git", "-C", lane.wt, "rev-parse", "HEAD").stdout.strip() == pushed
    else:
        run("git", "-C", root, "update-ref", f"refs/heads/{tag}", local)
        r = run(BIN / "tell", lane.name, "go on", ok=False)
        assert "have diverged" in r.stderr and not launches(lane.name) and not lane.wt.exists(), r
        assert run("git", "-C", root, "rev-parse", tag).stdout.strip() == local
lane = Lane("lostremote", "idle")
lane.done()
lane.wait_closed()
shutil.rmtree(lane.wt)
run("git", "-C", root, "worktree", "prune")
run("git", "-C", root, "branch", "-D", "lostremote")
run("git", "-C", root, "push", "-q", "origin", ":lostremote")
r = run(BIN / "tell", lane.name, "go on", ok=False)
assert "not delivered" in r.stderr and "neither here nor on origin" in r.stderr and not launches(lane.name) and not lane.wt.exists(), r

# a message queued for a blocked lane resumes it when the lane was closed meanwhile
lane = Lane("queued", "blocked")
assert "queued" in run(BIN / "tell", lane.name, "later").stdout
lane.goes("idle")
lane.done()
lane.stays_open()   # a message waits for it
run(BIN / "lane", "--pause", lane.name)
assert f"resumed lane {lane.name}" in run(BIN / "tell", "--flush").stdout
assert delivery() == ("flush", lane.name, "resumed")
assert "later" in " ".join(launches(lane.name)[-1]["argv"]) and not list((home / ".cache/ai-runs/setup/tell-queue").iterdir())

# only the lead or the owner resumes a lane, from inside its project: not a lane, not another project, not through the queue
other = home / "work/other"
other.mkdir()
(other / ".lonca.toml").write_text('name = "other"\n')
run("git", "init", "-q", "-b", "main", other)
registry("root = Path(sys.argv[1]); r.save(r.REGISTRY / (r.key(root) + '.json'), "
         "{'root': str(root), 'repos': {str(root): {'identity': r.identity(root / '.git'), 'ready': True}}})", other)
lane = Lane("mine", "idle")
lane.done()
lane.wait_closed()
as_lane = {"LONCA_LANE": "demo-other", "LONCA_LANE_ID": "0" * 32, "HC_TERMINAL_ID": "t55"}
for args, more, why in (((BIN / "tell", lane.name, "push it"), as_lane, "not a lane"), ((BIN / "tell", lane.id, "push it"), as_lane, "not a lane"),
                        ((BIN / "lane", "--resume", lane.name), as_lane, "not a lane"),
                        ((BIN / "tell", lane.name, "push it"), {"cwd": other}, "inside its own project"),
                        ((BIN / "tell", "--fix", lane.name, fix), {"cwd": other}, "inside its own project"),
                        ((BIN / "tell", lane.name, "push it"), {"cwd": home}, "inside its own project")):
    r = run(*args, ok=False, **more)
    assert why in r.stderr and not launches(lane.name) and lane.state["paused"], (args, r)
lane = Lane("later", "blocked")
assert "queued" in run(BIN / "tell", lane.name, "push it", **as_lane).stdout
lane.goes("idle")
run(BIN / "lane", "--pause", lane.name)
run(BIN / "tell", "--flush")
dead = list((home / ".cache/ai-runs/setup/tell-queue").glob("*.undeliverable"))
assert len(dead) == 1 and "push it" in dead[0].read_text() and not launches(lane.name) and lane.state["paused"], (dead, lane.state)
dead[0].unlink()

# the DONE only reached the queue: open until the lead has it
lane = Lane("held", "idle")
put({**LEAD, "status": "blocked"}, lane.term)
lane.done()
lane.stays_open()
put(LEAD, lane.term)
run(BIN / "tell", "--flush")
lane.wait_closed()

# no close: a failed check, BLOCKED, a QUESTION after the DONE, a message or a fix round after it, the project's opt-out
lane = Lane("failed", "idle")
lane.result.write_text(f"see {run_dir}/missing/test.log")
assert "FAIL" in lane.done().stdout
lane.stays_open()
lane = Lane("stuck", "idle")
lane.done("blocked on the API key")
lane.stays_open()
for tag, act in (("asks", lambda l: l.says("QUESTION: which port?")), ("told", lambda l: run(BIN / "tell", l.name, "one more thing")),
                 ("round", lambda l: run(BIN / "tell", "--fix", l.name, fix))):
    lane = Lane(tag)
    lane.done()
    act(lane)
    lane.goes("idle")
    lane.stays_open()
# only the DONE that lane-done recorded for this lane closes it: not a repeat of its text after a QUESTION, not a variable, not another lane's lane-done
lane = Lane("replay")
lane.done()
text = next(c["argv"][-1] for c in reversed(calls()) if c["argv"][0] == "send").partition("] ")[2]
assert text.startswith("DONE: PR #1 opened [check: OK"), text
lane.says("QUESTION: which port?")
lane.says(text)
lane.goes("idle")
lane.stays_open()
lane = Lane("forged", "idle")
run(BIN / "tell", "t1", "DONE: x", LONCA_TELL_DONE=str(lane.result), **as_lane)
lane.says("DONE: PR #1 opened")
run(BIN / "lane-done", lane.result, "PR #1 opened", **as_lane)
lane.stays_open()
assert "done_at" not in lane.state, lane.state

# text typed into its terminal after the DONE, sent or still queued behind the turn, or a session log that cannot tell: open, for lane-watch
# too, until the agent sat idle for 15 min; what the harness itself puts in is no such text
for tag, act in (("typed", lambda l: l.logs("user", message={"content": "wait, one question"})),
                 ("typing", lambda l: l.logs("queue-operation", operation="enqueue", content="wait, one question")),
                 ("nolog", lambda l: l.log.unlink())):
    old = time.time() - 1200
    env["GIT_COMMITTER_DATE"] = f"{int(old)} +0000"
    lane = Lane(tag)
    del env["GIT_COMMITTER_DATE"]
    lane.done()
    act(lane)
    lane.goes("idle")
    lane.stays_open()
    for f in (lane.result, *lane.wt.rglob("*"), lane.wt):
        os.utime(f, (old, old))
    put(LEAD, {**lane.term, "status": "idle", "status_ms": int((time.time() - 60) * 1000)})
    run(BIN / "lane-watch")
    assert not killed(lane.name) and not lane.state.get("paused"), lane.state
    put(LEAD, {**lane.term, "status": "idle", "status_ms": int(old * 1000)})
    out = run(BIN / "lane-watch").stdout
    if Path("/proc").is_dir():
        assert f"paused {lane.name}: report written, idle for 15 min" in out and lane.state["paused"], out
lane = Lane("notified")
lane.done()
lane.logs("user", message={"content": "<task-notification>\nyour watch ended"})
lane.goes("idle")
lane.wait_closed()
# unsaved or unpushed work keeps it open, for lane-watch too; once it is pushed lane-watch closes it
for tag, act in (("dirty", lambda l: (l.wt / "new.txt").write_text("x")), ("ahead", lambda l: run("git", "-C", l.wt, "commit", "-q", "--allow-empty", "-m", "more"))):
    lane = Lane(tag)
    assert "check: OK" in lane.done().stdout
    act(lane)   # after the DONE: its check refuses such a lane already
    lane.goes("idle")
    lane.stays_open()
    run(BIN / "lane-watch")
    assert not killed(lane.name) and lane.state["done_at"], lane.state
run("git", "-C", lane.wt, "push", "-q", "origin", "ahead")
run(BIN / "lane-watch")
assert killed("demo-ahead") and lane.state["done_closed"], lane.state
marker.write_text('name = "demo"\nclose_done_lanes = false\n')
lane = Lane("optout", "idle")
lane.done()
lane.stays_open()
run(BIN / "lane-watch")
assert not killed(lane.name)
# the setting is back on: lane-watch closes what no closer closed, without a message to the lead
marker.write_text('name = "demo"\n')
before = len(calls())
assert "closed the terminal of" in run(BIN / "lane-watch").stdout and lane.state["paused"]
assert not [c for c in calls()[before:] if c["argv"][0] == "send"]

# lane-watch removes the pushed worktree of a lane whose terminal died (a bare `hc kill` + `hc rm` looks like that), never that of
# a closed one, also when it is closed while lane-watch looks. The lanes are older than its 10 min grace for fresh starts.
def aged(tag):
    lane = Lane(tag, "idle")
    f = Path(f"{lane.result}.lane.json")
    f.write_text(json.dumps({**json.loads(f.read_text()), "started": time.time() - 3600}))
    return lane


marker.write_text('name = "demo"\nclose_done_lanes = false\n')   # only the steps below stop a terminal
died, raced = aged("died"), aged("raced")
for lane in (died, raced):
    put(LEAD, lane.term)
    lane.done()
put(LEAD, raced.term)
(home / "closing.json").write_text(json.dumps({"name": raced.name, "state": str(raced.state_file)}))
marker.write_text('name = "demo"\n')
closed = aged("closed")
put(LEAD, closed.term, raced.term)
closed.done()
closed.wait_closed()
out = run(BIN / "lane-watch").stdout
assert not (home / "closing.json").exists() and raced.state["paused"], raced.state
assert closed.wt.is_dir() and closed.temp.is_dir() and raced.wt.is_dir() and raced.temp.is_dir(), out
if Path("/proc").is_dir():
    assert not died.wt.exists() and f"removed worktree {died.wt}" in out, out

# a closed lane that left nothing behind is cleaned up 10 min after its report, as an open one is
lane = Lane("empty", "idle", work=False)
lane.done("nothing to change")
lane.wait_closed()
run(BIN / "lane-watch")
assert lane.wt.is_dir()
os.utime(lane.result, (time.time() - 700, time.time() - 700))
out = run(BIN / "lane-watch").stdout
if Path("/proc").is_dir():
    assert lane.state.get("closed") and not lane.wt.exists(), (out, lane.state)

# without /proc a finished Codex lane stays open: lane-watch says why once, not on every run
noproc = home / "noproc"
noproc.mkdir()
(noproc / "sitecustomize.py").write_text("import pathlib\nreal = pathlib.Path.is_dir\n"
                                         "pathlib.Path.is_dir = lambda self, **k: str(self) != '/proc' and real(self, **k)\n")
env["PYTHONPATH"] = str(noproc)
lane = Lane("codex", agent="codex:gpt-x")
rollout = home / ".codex/sessions/2026/12/25/rollout-x.jsonl"
rollout.parent.mkdir(parents=True)
lane.log = rollout
lane.logs("session_meta", payload={"id": SID, "cwd": str(lane.wt)})
lane.done()
lane.goes("idle")
outs = [run(BIN / "lane-watch").stdout for _ in range(3)]
refused = f"could not pause {lane.name}: "
assert [refused in out for out in outs] == [True, False, False] and "no /proc" in outs[0], outs
assert (home / ".cache/ai-runs/setup/lane-watch.log").read_text().count(refused) == 1
assert not killed(lane.name) and not lane.state.get("paused"), lane.state
del env["PYTHONPATH"]
put(LEAD)   # its terminal is gone: the closer that DONE started ends, before the home it writes to does
end = time.time() + 20
while subprocess.run(["pgrep", "-f", f"lane-pause close-done {lane.id}"], capture_output=True).returncode == 0:
    assert time.time() < end, "the closer still runs"
    time.sleep(0.1)

# without /proc a Claude lane's jobs come from ps: a helper of the agent is none, what its tool shell runs is one
agent = subprocess.Popen([sys.executable, "-c", """import subprocess, sys
subprocess.Popen(["sleep", "60"]); print("helper", flush=True); sys.stdin.readline()
subprocess.Popen(["sh", "-c", "sleep 61; :"]); print("job", flush=True); sys.stdin.readline()"""], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
try:
    for said, jobs in (("helper", "[]"), ("job", "['sleep']")):
        assert agent.stdout.readline() == said + "\n"
        for _ in range(50):   # the shell needs a moment to start its command
            got = registry("r.lane_containers = lambda rec: []; print(r.ps_work({}, int(sys.argv[1])))", agent.pid)
            if got == jobs:
                break
            time.sleep(0.1)
        assert got == jobs, (said, got)
        agent.stdin.write("\n"); agent.stdin.flush()
finally:
    os.killpg(agent.pid, 15)
print("close done lanes: ok")
