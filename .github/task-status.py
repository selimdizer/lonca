#!/usr/bin/env python3
"""With `board = "files"` Lonca's own commands move a lane's tasks (real lane, merge-pr and lane-watch; stub hc and gh, disposable HOME)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from lead_shell import lead_shell

lead_shell()
BIN = Path(__file__).resolve().parents[1] / "bin"
HC = r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
home, a = Path(os.environ["HOME"]), sys.argv[1:]
file = home / "terms.json"
terms = json.loads(file.read_text())
def fail(kind, code):
    print(json.dumps({"error": {"kind": kind, "message": kind}}), file=sys.stderr); sys.exit(code)
def find(who):
    return next((t for t in terms if who in (t["name"], t["address"])), None) or fail("not_found", 3)
if a[0] == "ls":
    print(json.dumps({"terminals": terms}))
    if (hook := home / "hc.ls.hook").exists():   # what happens between two looks of merge-pr
        import subprocess
        args = json.loads(hook.read_text()); hook.unlink(); subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
elif a[0] == "get": print(json.dumps(find(a[1])))
elif a[0] == "send":
    if find(a[1])["status"] == "blocked": fail("blocked", 9)
    with open(home / "sent", "a") as f: f.write(a[-1] + "\n")
    if (home / "hold.send").exists():   # the text is there, and hc takes its time to say so
        (home / "hold.send").rename(home / "typed")
        for _ in range(100):
            if (home / "answered").exists(): break
            time.sleep(0.05)
elif a[0] in ("kill", "rm"):
    terms.remove(find(a[1])); file.write_text(json.dumps(terms))
elif a[0] == "run":
    if (home / "run.fails").exists(): fail("no_core", 1)
    opt = lambda k: a[a.index(k) + 1]
    terms.append({"name": opt("--name"), "address": "t%d" % (100 + len(terms)), "state": "live", "status": "working", "cwd": opt("--cwd"),
                  "labels": dict(a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "--label"), "argv": a[a.index("--") + 1:],
                  "created_ms": 9, "foreground": {"pid": 999999999}})
    file.write_text(json.dumps(terms))
'''
GH = r'''#!/usr/bin/env python3
import json, os, subprocess, sys, time
from pathlib import Path
file, a = Path(os.environ["HOME"]) / "prs.json", sys.argv[1:]
prs = json.loads(file.read_text())
opt = lambda k: a[a.index(k) + 1] if k in a else None
if (file.parent / "gh.down").exists(): sys.exit(1)
if (file.parent / "gh.odd").exists(): print("[1]")
elif a[:2] == ["repo", "view"]: print("own/shop" if "nameWithOwner" in a else "merge")
elif a[:2] == ["pr", "list"]:
    with open(os.environ["HOME"] + "/gh.lists", "a") as f: f.write(opt("--head") + "\n")
    print(json.dumps([p for p in prs if p["headRefName"] == opt("--head") and opt("--base") in (None, p["baseRefName"])
                      and (opt("--state") == "all" or p["state"] == "OPEN")]))
    if (hook := file.parent / f"gh.hook.{opt('--head')}").exists():   # what happens while GitHub's answer is on its way
        args = json.loads(hook.read_text()); hook.unlink(); subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
elif a[:2] == ["pr", "view"]: print(json.dumps(next(p for p in prs if str(p["number"]) == a[2])))
elif a[:2] == ["pr", "merge"]:
    next(p for p in prs if str(p["number"]) == a[2]).update(state="MERGED", closedAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    file.write_text(json.dumps(prs))
else: sys.exit(1)
'''

tmp = tempfile.TemporaryDirectory()
home = Path(tmp.name).resolve()
stubs, root, run_dir = home / "stubs", home / "work/shop", home / ".cache/ai-runs/shop/run"
for d in (stubs, root, run_dir, home / "lonca/bin", home / ".config/lonca"):
    d.mkdir(parents=True)
env = {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
       "PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.invalid",
       "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@e.invalid", "HC_TERMINAL_ID": "t1", "LONCA_ACK_WAIT": "0", "LONCA_READY_WAIT": "5",
       "LONCA_CLOSE_WAIT": "1", "LONCA_TELL_WAIT": "0", "LONCA_TELL_STEP": "0.1"}
(home / ".config/lonca/config.toml").write_text("min_free_gb = 0\nmin_unallocated_gb = 0\n")
(stubs / "hc").write_text(HC)
(stubs / "gh").write_text(GH)
(stubs / "kanzo").write_text('#!/bin/sh\necho "$*" >> "$HOME/kanzo.calls"\necho \'{"projects":[]}\'\n')
# the checks before a merge have their own test (merge-gate.py)
gates = {"lonca": "exit 0", "merge-tier": '[ "$1" = --config ] && echo "{}" || printf "low\\tdocs\\n"', "merge-checks": "",
         "merge-reviews": "", "merge-evidence": "echo ok"}   # an empty one also runs in Python
for f in BIN.iterdir():
    if f.name not in gates and f.name != "__pycache__":
        (home / "lonca/bin" / f.name).symlink_to(f)
for name, body in gates.items():
    (home / "lonca/bin" / name).write_text(f"#!/bin/sh\n{body}\n")
for f in [*stubs.iterdir(), *(home / "lonca/bin" / name for name in gates)]:
    f.chmod(0o755)
(home / "lonca/shims").symlink_to(BIN.parent / "shims")
L = home / "lonca/bin"
(home / "prs.json").write_text("[]")
(home / "terms.json").write_text(json.dumps([{"name": "boss", "address": "t1", "state": "live", "status": "idle", "cwd": str(root), "labels": {},
                                              "agent": "claude", "created_ms": 1, "foreground": {"pid": 999999998, "cwd": str(root)}}]))


def run(*args, ok=True, cwd=root, **more):
    r = subprocess.run([str(a) for a in args], env={**env, **more}, cwd=cwd, text=True, capture_output=True, stdin=subprocess.DEVNULL)
    assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (args, r.stdout, r.stderr)
    return r


def git(*args):
    return run("git", *args).stdout.strip()


def registry(code, *args):
    return run(sys.executable, "-c", f"import json, sys; sys.path.insert(0, {str(BIN)!r}); from pathlib import Path; import lonca_registry as r; {code}",
               *args).stdout.strip()


def status_code(code, *args):
    """Code that uses lonca_task_status as `s`, with the first argument's lane record as `rec`."""
    return [sys.executable, "-c", f"import json, sys; sys.path.insert(0, {str(BIN)!r}); import lonca_task_status as s; "
            f"rec = s.read_lane_record(s.Path(sys.argv[1]))\n{code}", *map(str, args)]


def tasks(*args):
    return run(BIN / "lonca", "tasks", *args).stdout.strip()


def add(title="Work"):
    return tasks("add", title)


def file_of(ref):
    return next((root / ".lonca/tasks").rglob(f"{ref.split('#')[1]}-*.md"))


def status(ref):
    return next(line[8:] for line in file_of(ref).read_text().splitlines() if line.startswith("status: "))


def logged(ref):
    """The entries of the task's log, without their time."""
    return [line[19:] for line in file_of(ref).read_text().splitlines() if line.startswith("- 20")]


class Lane:
    def __init__(self, tag, brief, *options, base="main"):
        self.tag, self.result = tag, run_dir / f"{tag}.result.md"
        (run_dir / f"{tag}.brief.md").write_text(brief + "\n")
        self.start = run(L / "lane", *options, root, tag, "omp:example/small", run_dir / f"{tag}.brief.md", self.result, base)
        self.rec = json.loads(Path(f"{self.result}.lane.json").read_bytes())
        self.name = self.rec["name"]
        self.term = next(t for t in terms() if t["name"] == self.name)
        self.state_file = Path(registry("print(r.lane_watch_path(json.load(open(sys.argv[1]))))", f"{self.result}.lane.json"))

    def pr(self, number, state="OPEN", ago=0, **fields):
        """The lane's branch as pull request `number`; ago: minutes since it was opened and closed."""
        wt = self.rec["worktree"]
        git("-C", wt, "commit", "-q", "--allow-empty", "-m", f"work {number}")
        git("-C", wt, "push", "-q", "origin", self.tag)
        when = f"{datetime.now(timezone.utc) - timedelta(minutes=ago):%Y-%m-%dT%H:%M:%SZ}"
        prs = [p for p in json.loads((home / "prs.json").read_text()) if p["number"] != number]
        prs.append({"number": number, "headRefName": self.tag, "baseRefName": "main", "headRefOid": git("-C", wt, "rev-parse", "HEAD"),
                    "url": f"https://github.com/own/shop/pull/{number}", "state": state, "isDraft": False, "isCrossRepository": False,
                    "mergeable": "MERGEABLE", "statusCheckRollup": [{"x": 1}], "body": "", "createdAt": when,
                    "closedAt": None if state == "OPEN" else when, **fields})
        (home / "prs.json").write_text(json.dumps(prs))

    def merge(self, number):
        return run(L / "merge-pr", root, number, run_dir, self.tag)

    def says(self, text):
        return run(L / "tell", "t1", text, LONCA_LANE=self.name, LONCA_LANE_ID=self.rec["lane_id"], HC_TERMINAL_ID=self.term["address"])

    def done(self, outcome, ok=True, **more):
        head = git("-C", self.rec["worktree"], "rev-parse", "HEAD")
        self.result.write_text(f"HEAD {head}\nLeft out on purpose: none\n")
        return run(L / "lane-done", self.result, outcome, ok=ok, **more, LONCA_LANE=self.name, LONCA_LANE_ID=self.rec["lane_id"], HC_TERMINAL_ID=self.term["address"])

    def goes(self, status, minutes=0):
        """The lane's terminal has this status since so many minutes."""
        since = int((time.time() - minutes * 60) * 1000)
        put([{**t, "status": status, "status_ms": since} if t["name"] == self.name else t for t in terms()])

    def older(self):
        """The lane started two hours ago."""
        self.rec["started"] -= 7200
        Path(f"{self.result}.lane.json").write_text(json.dumps(self.rec))

    def asked(self, minutes):
        self.saves(task_waiting=time.time() - minutes * 60)

    def stop(self):
        put([t for t in terms() if t["name"] != self.name])
        self.saves(paused=True)

    def record(self):
        return f"{self.result}.lane.json"

    def state(self):
        return json.loads(self.state_file.read_text())

    def saves(self, **fields):
        old = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps({**old, **fields}))


def terms():
    return json.loads((home / "terms.json").read_text())


def put(rows):
    (home / "terms.json").write_text(json.dumps(rows))


def watch():
    return run(L / "lane-watch")


marker = root / ".lonca.toml"
marker.write_text('name = "shop"\nboard = "files"\n')
git("init", "-q", "-b", "main", root)
with (root / ".git/info/exclude").open("a") as f:
    f.write("/.lonca\n")
git("add", ".lonca.toml")
git("commit", "-qm", "start")
git("init", "-q", "--bare", home / "origin.git")
git("remote", "add", "origin", home / "origin.git")
git("push", "-q", "origin", "main")
registry("root = Path(sys.argv[1]); r.save(r.REGISTRY / (r.key(root) + '.json'), "
         "{'root': str(root), 'repos': {str(root): {'identity': r.identity(root / '.git'), 'ready': True}}})", root)


# from todo to done, and no agent wrote a status
one = add()
lane = Lane("one", f"# Lane\nTask: {one}")
assert status(one) == "doing" and logged(one) == [f"lane {lane.name}: doing"], logged(one)
prompt = " ".join(lane.term["argv"])
assert f"Your task(s): {one}" in prompt and "Kanzo card" not in prompt and "do not use the Kanzo tools" in prompt, prompt
lane.pr(1)
lane.merge(1)
assert status(one) == "done" and file_of(one).parent.name == "done" and logged(one)[1:] == [f"lane {lane.name}: done, PR 1 merged"], logged(one)

# reopened by hand it stays open: lane-watch knows that PR; a later PR of the lane counts
tasks("set", one, "todo")
before = file_of(one).read_text()
watch()
watch()
assert file_of(one).read_text() == before

# a part of a larger task: the merge does not close it
two = add()
lane = Lane("two", f"Part of: {two}")
assert status(two) == "doing" and f"Your task(s): {two}" in " ".join(lane.term["argv"])
lane.pr(2)
lane.merge(2)
watch()
assert status(two) == "todo" and logged(two)[1:] == [f"lane {lane.name}: todo, PR 2 merged, a part of this task"], logged(two)

# closed without a merge: open again, once; a status set later is newer than that PR
three = add()
lane = Lane("three", f"Card: {three}")   # the old label
lane.pr(3, "CLOSED")
watch()
assert status(three) == "todo" and logged(three)[1:] == [f"lane {lane.name}: todo, PR 3 closed without a merge"], logged(three)
tasks("set", three, "doing")
watch()
assert status(three) == "doing"
# merged on GitHub by hand, for a lane that its lead closed; after that GitHub is not asked again
lane.saves(closed=True)
lane.pr(4, "MERGED")
watch()
assert status(three) == "done" and logged(three)[-1] == f"lane {lane.name}: done, PR 4 merged"
asked = (home / "gh.lists").read_text().count("three\n")
watch()
assert (home / "gh.lists").read_text().count("three\n") == asked

# a second lane took the task over before lane-watch saw the first one's PR closed: its status is newer
four = add()
lane = Lane("four", f"Task: {four}")
file_of(four).write_text(file_of(four).read_text().replace("- 20", "- 19"))   # started long before
lane.older()
lane.pr(5, "CLOSED", ago=30)
other = Lane("four-again", f"Task: {four}")
tasks("set", four, "doing", "--note", "second lane")
watch()
assert status(four) == "doing", logged(four)
# a PR that ended before the lane started says nothing about its task; neither does a closed one next to the open one
other.pr(6, "MERGED", ago=60)
other.pr(7, "CLOSED")
other.pr(8)
watch()
assert logged(four)[-2:] == ["lonca tasks set: doing, second lane", f"lane {other.name}: review, PR 8"], logged(four)
# the base moved (a stacked PR): still the lane's PR
other.pr(8, "MERGED", baseRefName="release")
watch()
assert status(four) == "done", logged(four)

# only a new lane reopens a closed task: not a resume
other.stop()
run(L / "lane", "--resume", other.name)
assert status(four) == "done"
tasks("set", four, "todo")
other.stop()
run(L / "lane", "--resume", other.name)
assert status(four) == "doing"
tasks("set", four, "done")
Lane("four-more", f"Task: {four}")
assert status(four) == "doing"

# a question or a blocker waits; the lead's answer moves it on: to doing, or to review once there is an open PR
ask = add()
lane = Lane("ask", f"Task: {ask}")
assert "BLOCKED: <why>" in " ".join(lane.term["argv"])
lane.says("QUESTION: keep the old orders?\nThey are 3 years old.")
assert status(ask) == "waiting" and logged(ask)[-1] == f"lane {lane.name}: waiting, QUESTION: keep the old orders?", logged(ask)
assert "keep the old orders?" in tasks() and tasks().startswith("waiting")
run(L / "tell", lane.name, "just looking", LONCA_LANE="shop-other")   # another lane is not the lead
run(L / "tell", lane.name, "note", LONCA_TELL_AS="lane-watch")
assert status(ask) == "waiting"
run(L / "tell", lane.name, "yes, keep them")
assert status(ask) == "doing"
run(L / "tell", lane.name, "and one more thing")
assert logged(ask)[-1] == f"lane {lane.name}: doing" and len(logged(ask)) == 3, logged(ask)
lane.pr(30)
watch()   # the lane still runs: lane-watch sees the PR
assert status(ask) == "review" and logged(ask)[-1] == f"lane {lane.name}: review, PR 30", logged(ask)
assert "url: https://github.com/own/shop/pull/30" in file_of(ask).read_text() and "PR 30" in tasks()
lane.says("BLOCKED: the API key is missing")
watch()   # the open PR does not end the wait
assert status(ask) == "waiting"
lane.goes("blocked")
run(L / "tell", lane.name, "it is there now")   # queued: not answered before the lane has it
assert status(ask) == "waiting"
lane.goes("idle")
run(L / "tell", "--flush")
assert status(ask) == "review", logged(ask)
# the answer was typed into the lane's own terminal: seen once the lane has worked again for a full tick
lane.says("QUESTION: and the invoices?")
for status_, minutes in (("idle", 11), ("working", 3), ("working", 11)):
    assert status(ask) == "waiting"
    lane.asked(20)
    lane.goes(status_, minutes)
    watch()
assert status(ask) == "review", logged(ask)
lane.says("QUESTION: sent in the middle of a long turn?")
lane.goes("working", 30)   # working since before the question: no answer
watch()
assert status(ask) == "waiting"
# the lane's DONE: blocked waits, a PR is in review, and so it stays through a resume and later messages
lane.done("blocked on the API key")
assert status(ask) == "waiting" and logged(ask)[-1] == f"lane {lane.name}: waiting, blocked on the API key", logged(ask)
lane.done("PR 30 is ready")
assert status(ask) == "review"
count = len(logged(ask))
lane.done("PR 30 is ready")
watch()
assert len(logged(ask)) == count, logged(ask)
lane.says("QUESTION: merge it?")
lane.stop()
run(L / "lane", "--resume", lane.name)
assert status(ask) == "review", logged(ask)
# a closed PR whose lane got an answer before lane-watch looked: still todo; reopened on GitHub: in review again, and its merge counts
lane.older()
lane.pr(30, "CLOSED", ago=5)
lane.says("QUESTION: why was it closed?")
run(L / "tell", lane.name, "by mistake")
watch()
assert status(ask) == "todo", logged(ask)
lane.pr(30)
watch()
assert status(ask) == "review", logged(ask)
# done by hand: no automatic event opens it again, and the merge that follows is known when it is reopened
tasks("set", ask, "done")
for act in (lambda: lane.says("QUESTION: anything else?"), lambda: run(L / "tell", lane.name, "no"), lambda: lane.done("all done"), watch,
            lambda: lane.merge(30)):
    act()
    assert status(ask) == "done", logged(ask)
tasks("set", ask, "todo")
watch()
assert status(ask) == "todo", logged(ask)

# DONE without a PR: a task that waited is worked on again; with a PR the lane-watch tick is not needed
found = add()
lane = Lane("found", f"Task: {found}")
lane.says("QUESTION: which one?")
lane.done("nothing to change")
assert status(found) == "doing"
lane.pr(31)
lane.done("PR 31 opened")
assert status(found) == "review"
# opened while the lane waits for an answer: the task waits too, and the answer puts it in review
early = add()
lane = Lane("early", f"Task: {early}")
lane.says("QUESTION: merge after the release?")
lane.pr(33)
watch()
assert status(early) == "waiting", logged(early)
run(L / "tell", lane.name, "yes")
assert status(early) == "review"
# a link to something else stays; the PR is in the log
linked = add()
file_of(linked).write_text(file_of(linked).read_text().replace("status: todo", "status: todo\nurl: https://example.com/spec"))
lane = Lane("linked", f"Part of: {linked}")
lane.pr(32)
lane.done("PR 32 opened")
assert status(linked) == "review" and "url: https://example.com/spec" in file_of(linked).read_text() and logged(linked)[-1].endswith("review, PR 32")
# a new lane on a branch whose PR is already open: its work is not in review yet
lane.stop()
lane.saves(closed=True)
lane.pr(32, ago=60)
lane = Lane("linked", f"Part of: {linked}")
watch()
assert status(linked) == "doing", logged(linked)
lane.done("PR 32 fixed")
assert status(linked) == "review"

# one of the lane's tasks cannot be written: the PR is still logged once in the other
fine = add()
lane = Lane("fine", f"Task: {fine} shop#99")
lane.pr(34)
for _ in range(3):
    watch()
assert logged(fine)[1:] == [f"lane {lane.name}: review, PR 34"], logged(fine)

# closed without a PR: open again, once; not while GitHub does not answer or the repo is missing
left = add()
lane = Lane("left", f"Task: {left}")
lane.older()
lane.pr(35, "CLOSED", ago=180)   # earlier work on the branch, not this lane's
watch()
assert status(left) == "doing"   # it still runs
lane.stop()
tree = Path(lane.rec["worktree"])
tree.rename(tree.with_name("tree-away"))
watch()
assert status(left) == "doing", logged(left)   # stopped, not closed: a message resumes it
asked = (home / "gh.lists").read_text().count("left\n")
watch()
assert (home / "gh.lists").read_text().count("left\n") == asked   # GitHub said that there is no PR, and a stopped lane opens none
tree.with_name("tree-away").rename(tree)
lane.saves(closed=True)
(home / "gh.down").touch()
watch()
assert status(left) == "doing", logged(left)
(home / "gh.down").unlink()
(root / ".git").rename(root / "git-away")
watch()
assert status(left) == "doing", logged(left)
(root / "git-away").rename(root / ".git")
watch()
assert status(left) == "todo" and logged(left)[1:] == [f"lane {lane.name}: todo, lane closed without a PR"], logged(left)
tasks("set", left, "doing")
watch()
assert status(left) == "doing"
# its question goes with it
lane = Lane("left-asking", f"Part of: {left}")
lane.says("QUESTION: which one?")
lane.stop()
lane.saves(closed=True)
watch()
assert status(left) == "todo", logged(left)
# another lane or the owner moved the task since: theirs is newer; and a lane that only stopped is not closed
lane = Lane("left-first", f"Task: {left}")
other = Lane("left-second", f"Task: {left}")
other.stop()
lane.stop()
lane.saves(closed=True)
watch()
assert status(left) == "doing", logged(left)
tasks("set", left, "waiting", "--note", "the owner decides")
other.saves(closed=True)
watch()
assert status(left) == "waiting", logged(left)
for lane in (Lane("left-third", f"Task: {left}"), Lane("left-fourth", f"Task: {left}")):   # both are over: open again
    lane.stop()
    lane.saves(closed=True)
watch()
assert status(left) == "todo", logged(left)
# two lanes on one task, closed one after the other in both orders: open again only when no lane works on it
for order in (1, -1):
    both = add()
    tasks("set", both, "doing")   # by the owner, before the lanes
    pair = [Lane(f"pair{order}a", f"Task: {both}"), Lane(f"pair{order}b", f"Task: SHOP#0{both.split('#')[1]}")][::order]
    for lane, then in zip(pair, ("doing", "todo")):
        lane.stop()
        lane.saves(closed=True)
        watch()
        watch()
        assert status(both) == then, (order, logged(both))
    assert sum("closed without a PR" in line for line in logged(both)) == 1, logged(both)
# the lane that wrote the last line lost its record, or stopped and lost its worktree
for n, lost in enumerate((lambda: Path(f"{other.result}.lane.json").unlink(),
                          lambda: Path(other.rec["worktree"]).rename(home / "gone-tree"))):
    lane, other = Lane(f"kept{n}", f"Task: {both}"), Lane(f"gone{n}", f"Task: {both}")
    other.stop()
    lost()
    lane.stop()
    lane.saves(closed=True)
    watch()
    assert status(both) == "todo", (n, logged(both))
# the other lane ends with a merged part: its end reopens nothing by itself
lane = Lane("part-first", f"Part of: {both}")
lane.pr(37, "MERGED")
watch()
other = Lane("part-second", f"Part of: {both}")
other.stop()
other.saves(closed=True)
watch()
assert status(both) == "doing", logged(both)
lane.stop()
lane.saves(closed=True)
watch()
assert status(both) == "todo", logged(both)

# a later PR on the branch of a lane that is over is not that lane's work; its own PR, reopened, still is
for tag, later, then in (("deps", 41, "todo"), ("deps-again", 40, "done")):
    old = add()
    lane = Lane(tag, f"Task: {old}")
    lane.pr(40, "CLOSED")
    lane.stop()
    lane.saves(closed=True)
    watch()
    assert status(old) == "todo" and lane.state()["task_settled"] is True, logged(old)
    lane.pr(later)
    lane.merge(later)
    assert status(old) == then, (later, logged(old))

# the lane's own PR, which lane-watch's list missed before it settled the lane, still moves the task
missed = add()
lane = Lane("missed", f"Task: {missed}")
lane.pr(44)
watch()
lane.stop()
lane.saves(closed=True, task_settled=True)
lane.merge(44)
assert status(missed) == "done", logged(missed)

# two commands see the lane's new PR at the same time: one line in the log
twice = add()
lane = Lane("twice", f"Task: {twice}")
lane.pr(42)
watch()
lane.saves(task_pr="")   # the other one read this before the first wrote it
run(*status_code("s.pr_opened(rec, sys.argv[2])", lane.record(), "https://github.com/own/shop/pull/42"))
assert logged(twice)[1:] == [f"lane {lane.name}: review, PR 42"], logged(twice)
# the same for a task whose url is the owner's link
file_of(twice).write_text(file_of(twice).read_text().replace("url: https://github.com/own/shop/pull/42", "url: https://example.com/spec"))
lane.saves(task_pr="")
run(*status_code("s.pr_opened(rec, sys.argv[2])", lane.record(), "https://github.com/own/shop/pull/42"))
assert logged(twice)[1:] == [f"lane {lane.name}: review, PR 42"], logged(twice)
# a PR with the same number in another repository of the project is another PR
api = Lane("twice-api", f"Part of: {twice}")
tasks("set", twice, "review")
file_of(twice).write_text(file_of(twice).read_text().rstrip("\n") + f"\n- 2026-12-25 10:00 lane {lane.name}: review, PR 42\n")
run(*status_code("s.pr_opened(rec, sys.argv[2])", api.record(), "https://github.com/own/api/pull/42"))
assert logged(twice)[-1] == f"lane {api.name}: review, PR 42", logged(twice)
# merged while GitHub's older answer is on its way to lane-watch: it is not in review again, also not after an answer
late = add()
lane = Lane("late", f"Part of: {late}")
lane.pr(43)
(home / "gh.hook.late").write_text(json.dumps([str(L / "merge-pr"), str(root), "43", str(run_dir), "late"]))
watch()
assert not (home / "gh.hook.late").exists()
assert status(late) == "todo" and not lane.state().get("task_pr"), (logged(late), lane.state())

# a lane starts on the task while lane-watch gives it back for a closed one: it stays with the new lane
handed = add()
lane = Lane("handed", f"Task: {handed}")
lane.stop()
lane.saves(closed=True)
wait = """
real = s.update
def update(*args):
    s.Path("ready").touch()
    end = s.time.monotonic() + 60
    while not s.Path("go").exists():
        assert s.time.monotonic() < end, "the new lane did not start"
        s.time.sleep(0.05)
    return real(*args)
s.update = update
print(s.closed_without_pr(rec))
"""
with subprocess.Popen(status_code(wait, lane.record()), env=env, cwd=home, text=True, stdout=subprocess.PIPE) as closing:
    end = time.monotonic() + 60
    while not (home / "ready").exists():
        assert closing.poll() is None and time.monotonic() < end
        time.sleep(0.05)
    other = Lane("handed-on", f"Task: {handed}")
    (home / "go").touch()
    assert closing.communicate(timeout=60)[0].strip() == "False"
assert status(handed) == "doing", logged(handed)
other.stop()
other.saves(closed=True)
watch()
assert status(handed) == "todo", logged(handed)
# a stopped lane is resumed after lane-watch saw that its worktree is gone, before it writes that: it is followed again
source = (BIN / "lane-watch").read_text()
source = source[source.index("def follow_tasks("):source.index("\ndef log(")]
watched = {}


def resumes_now(rec, prs):
    watched.update(resumed)
    return False


env_of = {"DRY": False, "os": os, "lane_prs": lambda *a: [], "open_prs": lambda prs: prs, "lane_watch_path": lambda rec: None,
          "state_lock": lambda path: nullcontext(), "read_state": lambda path: dict(watched), "save": lambda path, state: watched.update(state),
          "lonca_task_status": SimpleNamespace(tasks_of=lambda rec: [("shop#1", False)], follow=lambda rec, prs: True, had_pr=resumes_now)}
exec(source, env_of)
for before, resumed, then in (({}, {"task_settled": False}, False), ({"task_settled": False, "resumed_at": 1}, {"resumed_at": 2}, False), ({}, {}, "stopped")):
    watched.clear()
    watched.update(before)
    env_of["follow_tasks"]({"repo": str(root), "branch": "back", "worktree": str(home / "missing"), **before})
    assert watched["task_settled"] == then, (before, resumed, watched)

# a question that its lead does not get, or that goes to someone else, holds nothing up
quiet = add()
lane = Lane("quiet", f"Task: {quiet}")
asks = [L / "tell", "t1", "QUESTION: which size?"]
as_lane = {"LONCA_LANE": lane.name, "LONCA_LANE_ID": lane.rec["lane_id"], "HC_TERMINAL_ID": lane.term["address"]}
boss = lambda state: put([{**t, "status": state} if t["name"] == "boss" else t for t in terms()])
boss("blocked")
run(*asks, ok=False, LONCA_TELL_QUEUE="0", **as_lane)
assert status(quiet) == "doing", logged(quiet)
assert "could not send" in lane.done("blocked on the size", ok=False, LONCA_TELL_QUEUE="0").stderr
assert status(quiet) == "doing", logged(quiet)
run(*asks, **as_lane)   # queued: the lead gets it later
assert status(quiet) == "waiting", logged(quiet)
boss("idle")
run(L / "tell", "--flush")
run(L / "tell", lane.name, "XL")
peer = Lane("peer", f"Task: {add()}")
run(L / "tell", peer.name, "QUESTION: do you use this file?", **as_lane)
assert status(quiet) == "doing", logged(quiet)
# the answer is typed before hc told the lane that its question arrived: it still counts as the later one
for ask_now in (asks, [L / "lane-done", lane.result, "blocked on the size"]):
    (home / "hold.send").touch()
    with subprocess.Popen([str(a) for a in ask_now], env={**env, **as_lane}, cwd=root, stdout=subprocess.DEVNULL) as question:
        end = time.monotonic() + 60
        while not (home / "typed").exists():
            assert question.poll() is None and time.monotonic() < end
            time.sleep(0.02)
        reply = subprocess.Popen([str(L / "tell"), lane.name, "XL"], env=env, cwd=root, stdout=subprocess.DEVNULL)
        try:
            reply.wait(timeout=2)
            (home / "answered").touch()
        except subprocess.TimeoutExpired:
            pass
        assert question.wait(timeout=60) == 0 and reply.wait(timeout=60) == 0
    (home / "typed").unlink()
    (home / "answered").unlink(missing_ok=True)
    assert status(quiet) == "doing" and [line.split(": ")[1].split(",")[0] for line in logged(quiet)[-2:]] == ["waiting", "doing"], logged(quiet)
# a lane that got its lead's old address and writes to it does not wait for itself
lane.saves(lead=lane.term["address"])
subprocess.run([str(L / "tell"), lane.term["address"], "QUESTION: is this me?"], env={**env, **as_lane}, cwd=root, check=True, timeout=60)
assert status(quiet) == "doing" and "is this me?" in (home / "sent").read_text(), logged(quiet)
lane.saves(lead="t1")
# trouble with the tasks keeps no message back, and a queued one is typed once
(home / "broken").mkdir()
(home / "broken/sitecustomize.py").write_text(f"""import sys
sys.path.insert(0, {str(BIN)!r})
import lonca_task_status as s
def fails(*args): raise RuntimeError("fixture")
s.answered = s.waiting = fails
""")
broken = {"PYTHONPATH": str(home / "broken")}
lane.goes("blocked")
run(L / "tell", lane.name, "typed once")
lane.goes("idle")
assert "not changed: RuntimeError" in run(L / "tell", "--flush", **broken).stderr
run(L / "tell", "--flush")
assert "not changed: RuntimeError" in run(*asks, **as_lane, **broken).stderr
assert (home / "sent").read_text().count("typed once") == 1 and not list((home / ".cache/ai-runs/setup/tell-queue").iterdir())

# one question to GitHub per lane and tick, also for an idle lane, whose PR is checked for trouble too
once = add()
lane = Lane("once", f"Task: {once}")
lane.pr(44)
lane.goes("idle")
(home / "gh.lists").unlink()
watch()
assert (home / "gh.lists").read_text().splitlines().count("once") == 1, (home / "gh.lists").read_text()

# only the lead or the owner answers: not a lane that lost LONCA_LANE, not another project
who = add()
lane = Lane("who", f"Task: {who}")
lane.says("QUESTION: which colour?")
unset = "import os, subprocess, sys; os.environ.pop('LONCA_LANE'); sys.exit(subprocess.run(sys.argv[1:]).returncode)"
if Path("/proc").is_dir():
    run(sys.executable, "-c", unset, L / "tell", lane.name, "note to self", LONCA_LANE=lane.name)
run(L / "tell", lane.name, "hello from elsewhere", cwd=home, HC_TERMINAL_ID="t77")
assert status(who) == "waiting", logged(who)
run(L / "tell", lane.name, "blue", cwd=home)   # the lane's lead, from any folder
assert status(who) == "doing", logged(who)

# lane-done moves the tasks of the registered lane, whatever the lane wrote into its record; the DONE is sent all the same
far = home / "work/far"
far.mkdir()
(far / ".lonca.toml").write_text('name = "far"\nboard = "files"\n')
registry("root = Path(sys.argv[1]); r.save(r.REGISTRY / (r.key(root) + '.json'), {'root': str(root), 'repos': {}})", far)
run(BIN / "lonca", "tasks", "add", "Theirs", cwd=far)
theirs = next((far / ".lonca/tasks").glob("*.md"))
before, record = theirs.read_text(), Path(f"{lane.result}.lane.json")
for change in ({"project": str(far), "card": "far#1"}, {"card": 5}):
    record.write_text(json.dumps({**lane.rec, **change}))
    (home / "sent").unlink(missing_ok=True)
    lane.done("blocked on the colour")
    assert "DONE: blocked on the colour" in (home / "sent").read_text()
    assert theirs.read_text() == before and status(who) == "doing"
record.write_text(json.dumps(lane.rec))
# GitHub answers something unexpected
(home / "gh.odd").touch()
(home / "sent").unlink()
assert "not changed" in lane.done("finished").stderr and "DONE: finished" in (home / "sent").read_text()
(home / "gh.odd").unlink()

# `lane --follow-up`: new work for a lane whose PR is over, in the same session and worktree, on its own branch and PR
def follow(lane, tag, brief="Do the leftover", *branch, ok=True, **more):
    """Give the lane a new brief. When it is taken, `lane` stands for the new work."""
    result = run_dir / f"{tag}.result.md"
    (run_dir / f"{tag}.brief.md").write_text(brief + "\n")
    r = run(L / "lane", "--follow-up", lane.name, run_dir / f"{tag}.brief.md", result, *branch, ok=ok, **more)
    if ok:
        moved(lane, result)
    return r


def moved(lane, result):
    lane.old, lane.result = lane.result, result
    lane.rec = json.loads(Path(lane.record()).read_bytes())
    lane.tag = lane.rec["branch"]
    lane.term = next((t for t in terms() if t["name"] == lane.name), None)
    lane.state_file = Path(registry("print(r.lane_watch_path(json.load(open(sys.argv[1]))))", lane.record()))
    assert not Path(f"{lane.old}.lane.json").exists()
    assert registry("print([x['result'] for _, x in r.records(r.registered()) if x['name'] == sys.argv[1]])", lane.name) == str([str(result)])
    assert registry("print(next(r.lane_worktree(x) for _, x in r.records(r.registered()) if x['name'] == sys.argv[1]))", lane.name) == "True"
    assert git("-C", lane.rec["worktree"], "branch", "--show-current") == lane.tag


def omp_session(lane, sid):
    """The agent's own log of its session in the lane's worktree."""
    log = home / f".omp/agent/sessions/{sid}/log.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"type": "session", "id": sid, "cwd": lane.rec["worktree"],
                               "timestamp": datetime.now(timezone.utc).isoformat()}) + "\n")


def follow_fails_late(lane):
    """A follow-up whose record cannot be written (its file name is too long) leaves everything as it was."""
    def seen():
        kept = [Path(lane.record()), home / f".local/state/lonca/approve/{lane.name}.json", *map(Path, registry(
            "print('\\n'.join(str(f) for d in ('temp', 'lane') for f in (r.STATE / 'activity' / r.key(sys.argv[1]) / d).iterdir()))", root).splitlines())]
        wt = lane.rec["worktree"]
        state = {k: v for k, v in lane.state().items() if not k.startswith("task_")}   # its merged PR settles the old task all the same
        return ({f: f.read_text() if f.exists() else None for f in kept}, state, git("branch", "--format=%(refname) %(objectname)"), sorted(run_dir.glob("*.json")),
                Path(wt).exists() and (git("-C", wt, "branch", "--show-current"), os.stat(wt).st_ino, (Path(wt) / ".lonca-lane-owner.json").read_text()))
    before = seen()
    r = follow(lane, "l" * 240, ok=False)
    assert "nothing changed" in r.stderr and seen() == before, (r.stderr, before, seen())


git("push", "-q", "origin", "main:trunk")   # the default branch need not be the lane's base
first, second = add(), add("Leftover")
lane = Lane("left", f"Task: {first}", base="trunk")
omp_session(lane, "sid-left")
lane.pr(50)
lane.done("PR 50 opened")
report, wt, old_temp, record = lane.result.read_text(), Path(lane.rec["worktree"]), Path(lane.rec["temp"]), Path(lane.record()).read_text()
lane.goes("idle")
assert "PR #50" in (r := follow(lane, "left2", ok=False)).stderr and "still open" in r.stderr and "after the merge" in r.stderr, r
assert Path(lane.record()).read_text() == record and git("-C", wt, "branch", "--show-current") == "left"
lane.merge(50)
assert not wt.exists() and not old_temp.exists() and status(first) == "done"
follow_fails_late(lane)
assert "not on origin" not in follow(lane, "left2", f"Task: {second}").stdout
assert (lane.tag, lane.rec["base"], lane.rec["brief"]) == ("left-followup", "main", str(run_dir / "left2.brief.md")), lane.rec
assert lane.rec["worktree"] == str(wt) and git("-C", wt, "rev-parse", "HEAD") == git("rev-parse", "origin/main")
assert lane.old.read_text() == report and status(first) == "done" and status(second) == "doing", (logged(first), logged(second))
assert all((Path(lane.rec["temp"]) / f).exists() for f in ("lane.env", "bash_env"))
line = " ".join(lane.term["argv"])
assert "--resume='sid-left'" in line and lane.rec["brief"] in line and f"Your task(s): {second}." in line and "Your lead resumed you" not in line, line
assert "with a Left out on purpose section" in line, line   # its first prompt may be older than the section (lonca#2910)
assert not {"paused", "pending", "round_at", "round_head", "round_items", "ready_head", "ready_held", "done_at"} & set(lane.state()), lane.state()
# its lead closes "the merged lane": not while the follow-up has no report
assert "wait for its DONE" in run(L / "lane", "--close", lane.name, ok=False).stderr and lane.term in terms()
lane.pr(51)
assert "check: OK" in lane.done("PR 51 opened").stdout and lane.old.read_text() == report
assert status(second) == "review" and logged(first)[-1] == f"lane {lane.name}: done, PR 50 merged"
lane.merge(51)
assert status(second) == "done" and not wt.exists()
# a second one, with no session to resume: a new session gets the brief and the last report; the free name counts the merged PR's
for log in (home / ".omp").rglob("*.jsonl"):
    log.unlink()
lane.saves(session=None)
follow(lane, "left3")
line = " ".join(lane.term["argv"])
assert lane.tag == "left-followup-2" and "--resume=" not in line and lane.rec["brief"] in line and f"your last report is {lane.old} (read it)" in line, line
run(L / "lane", "--close", lane.name, "not needed")
assert not wt.exists()

# a live idle lane, merged by hand: typed, and nothing of the old work's rounds, READY and holds stays, also when lane-watch looks meanwhile
third, fourth = add(), add()
lane = Lane("live", f"Task: {third}")
omp_session(lane, "sid-live")
fix = home / "fix.md"
fix.write_text("1. rename it\n")
lane.pr(52, "MERGED")
lane.done("PR 52 opened")
report = lane.result.read_text()
run(L / "tell", "--fix", lane.name, fix)
lane.saves(ready_head="52:x", ready_held="52:x", nw_seen=["a", "b"], done=True, screen_told={"nw": "nw"})
assert lane.state()["round_items"] == ["1. rename it"]
wt = Path(lane.rec["worktree"])
for why, more in (("working", {}), ("not a lane", {"LONCA_LANE": "shop-other"}), ("inside its own project", {"cwd": home})):
    lane.goes("working" if why == "working" else "idle")
    assert why in follow(lane, "live2", ok=False, **more).stderr
(wt / "new.txt").write_text("x")
assert "uncommitted changes" in follow(lane, "live2", ok=False).stderr
(wt / "new.txt").unlink()
(home / "gh.down").touch()
assert "cannot tell whether one is open" in follow(lane, "live2", ok=False).stderr
(home / "gh.down").unlink()
assert "already exists" in follow(lane, "live2", "x", "main", ok=False).stderr
git("switch", "-q", "-c", "side")
git("switch", "-q", "main")
assert "no valid branch name" in follow(lane, "live2", "x", "@{-1}", ok=False).stderr   # git reads it as "side"
prs = json.loads((home / "prs.json").read_text())
(home / "prs.json").write_text(json.dumps([*prs, {**prs[-1], "number": 49, "headRefName": "used", "url": "https://github.com/own/shop/pull/49"}]))
assert "had PR #49" in follow(lane, "live2", "x", "used", ok=False).stderr
follow_fails_late(lane)
r = run(L / "lane", "--follow-up", lane.name, run_dir / "live2.brief.md", lane.result, ok=False)
assert "new result file" in r.stderr and lane.result.read_text() == report and lane.state()["round_items"]
assert git("-C", wt, "branch", "--show-current") == "live"
address = lane.term["address"]
(run_dir / "live2.brief.md").write_text(f"Task: {fourth}\n")
(home / "gh.hook.live").write_text(json.dumps([str(L / "lane"), "--follow-up", lane.name, str(run_dir / "live2.brief.md"), str(run_dir / "live2.result.md"), "own-name"]))
# the lane could change these since its start: `lane --approve` still compares with the first ones, as after `lane --resume`
launch = lambda: json.loads((home / f".local/state/lonca/approve/{lane.name}.json").read_text())
first_launch = launch()
git("remote", "set-url", "origin", f"{home}//origin.git")
(home / ".gitconfig").write_text("[alias]\n\tx = status\n")
watch()
(home / ".gitconfig").unlink()
git("remote", "set-url", "origin", home / "origin.git")
moved(lane, run_dir / "live2.result.md")
assert launch() == {**first_launch, "branch": "own-name", "result": str(lane.result), "base_commit": git("rev-parse", "origin/main")}, (first_launch, launch())
assert lane.tag == "own-name" and lane.term["address"] == address and lane.rec["brief"] in (home / "sent").read_text().splitlines()[-1]
assert set(lane.state()) <= {"follow_up_at", "pending", "session", "hold_at", "task_waiting"} and not lane.state()["pending"], lane.state()
assert lane.state()["session"] == "sid-live" and status(third) == "done" and status(fourth) == "doing", (logged(third), logged(fourth))
watch()
assert "fix round" not in lane.done("nothing to change").stdout and lane.old.read_text() == report

# a lane that opened no PR: its task is open again, with nobody on it
fifth = add()
lane = Lane("bare", f"Task: {fifth}")
git("-C", lane.rec["worktree"], "commit", "-q", "--allow-empty", "-m", "never pushed")
lane.goes("idle")
assert "branch bare keeps 1 commit(s) that are not on origin" in follow(lane, "bare2").stdout
assert status(fifth) == "todo" and logged(fifth)[-1] == f"lane {lane.name}: todo, lane closed without a PR", logged(fifth)

# the start fails: the lane is moved, and `lane --resume` still gives it the brief; its merge by hand was not seen before
sixth = add()
lane = Lane("late", f"Task: {sixth}")
lane.pr(54, "MERGED")
lane.stop()
(home / "run.fails").touch()
follow(lane, "late2", ok=False)
(home / "run.fails").unlink()
run(L / "lane", "--resume", lane.name)
moved(lane, run_dir / "late2.result.md")
assert lane.rec["brief"] in " ".join(lane.term["argv"]) and "pending" not in lane.state(), lane.term
assert status(sixth) == "done", logged(sixth)

# a follow-up cannot start while merge-pr stops the lane's terminals and removes its worktree and temp folder: it waits for the lane's lock
lane = Lane("calm", "x")
lane.pr(55)
lane.goes("idle")
probe = [sys.executable, "-c", f"""import sys
sys.path.insert(0, {str(BIN)!r})
import lonca_registry as r
from lonca_closing import delivery_file
rec = r.read_state(r.Path({lane.record()!r}))
with r.state_lock(delivery_file(rec), blocking=False) as free:
    open({str(home / "held")!r}, "a").write(sys.argv[1] + (" free\\n" if free else " held\\n"))"""]
(home / "hc.ls.hook").write_text(json.dumps([*probe, "terminals"]))
(L / "lane-close").unlink()
(L / "lane-close").write_text(f"""import subprocess, sys
if sys.argv[1] != "--lock-file":
    subprocess.run([*{probe!r}, sys.argv[1]], check=True, stdin=subprocess.DEVNULL)
sys.exit(subprocess.run([sys.executable, {str(BIN / "lane-close")!r}, *sys.argv[1:]]).returncode)
""")
said = lane.merge(55).stdout
(L / "lane-close").unlink()
(L / "lane-close").symlink_to(BIN / "lane-close")
assert (home / "held").read_text().split("\n") == ["terminals held", "--free held", "--merged held", ""], ((home / "held").read_text(), said)
assert not Path(lane.rec["worktree"]).exists() and not Path(lane.rec["temp"]).exists(), said
follow(lane, "calm2")
assert lane.term and lane.tag == "calm-followup"

# the follow-up starts just before merge-pr takes that lock (a fast-forward: both branches at one commit): its worktree stays
lane = Lane("quick", "x")
omp_session(lane, "sid-quick")
lane.pr(53)
git("-C", lane.rec["worktree"], "push", "-q", "origin", "HEAD:main")
lane.stop()
(run_dir / "quick2.brief.md").write_text("x\n")
(stubs / "git").write_text(f"""#!/bin/sh
case " $* " in *" ls-remote "*) rm "$0"; {L}/lane --follow-up {lane.name} {run_dir}/quick2.brief.md {run_dir}/quick2.result.md >/dev/null ;; esac
exec {shutil.which("git", path="/usr/local/bin:/usr/bin:/bin")} "$@"
""")
(stubs / "git").chmod(0o755)
said = lane.merge(53).stdout
assert not (stubs / "git").exists() and "a follow-up uses it" in said, said
moved(lane, run_dir / "quick2.result.md")
assert lane.term and Path(lane.rec["temp"]).is_dir() and git("branch", "--list", "quick-followup"), said

# the merge removed the worktree but not the temp folder yet: `lane-close --merged` leaves the folder to a follow-up that made the worktree
# again meanwhile
lane = Lane("swift", "x")
lane.stop()
git("worktree", "remove", lane.rec["worktree"])
run(sys.executable, "-c", f"""import os, runpy, sys
sys.path.insert(0, {str(BIN)!r})
import lonca_registry
lonca_registry.lane_work = lambda *a, **k: os.makedirs(sys.argv[2], exist_ok=True) or []
runpy.run_path({str(BIN / 'lane-close')!r}, run_name="__main__")""", "--merged", lane.rec["worktree"])
assert Path(lane.rec["temp"]).is_dir()

# nothing here stops a lane or a merge: an unknown task, another project's, a broken file; one line each
five = add()
file_of(five).write_text("broken")
lane = Lane("five", f"Tasks: shop#99, other#1 and {five}")
said = [line for line in lane.start.stderr.splitlines() if "not changed" in line]
assert len(said) == 3 and "no task shop#99" in said[0] and "no task other#1" in said[1] and "broken" in said[2], lane.start.stderr
lane.pr(9)
assert "not changed" in lane.merge(9).stderr
file_of(five).unlink()

# a lane that only reads moves nothing
six = add()
run(L / "lane", "--read", root, "look", "omp:example/small", run_dir / "one.brief.md", run_dir / "look.result.md")
assert status(one) == "todo"

# which references a brief names; `Part of:` wins, a sentence about a task is no reference
brief = home / "brief.md"
brief.write_text("Task: a.b#1, a.b#2 and a#3\nTask: a#4 is not used\n- Part of: a#3; a#5 (design)\nSubTask: a#6\nCard: a#1\n(Cards: a#7)\nTask: fix it\n")
refs = lambda what: run(sys.executable, L / "lonca_task_status.py", what, brief).stdout.split()
assert refs("task") == ["a.b#1", "a.b#2", "a#1", "a#7"] and refs("part-of") == ["a#3", "a#5"], (refs("task"), refs("part-of"))

# Kanzo is never asked about this project
run(L / "kanzo-sync")
assert not (home / "kanzo.calls").exists(), (home / "kanzo.calls").read_text()

# any other board: as before. `Task:` is no label, cards go to Kanzo, and no task moves
for board in ("", 'board = "none"\n'):
    marker.write_text('name = "shop"\n' + board)
    lane = Lane(f"kanzo{len(board)}", f"Task: {six}\nPart of: {six}\nCard: {six}")
    assert f"Your Kanzo card(s): {six} " in " ".join(lane.term["argv"]) and "do not use the Kanzo tools" not in " ".join(lane.term["argv"]) and "part_of" not in lane.rec and lane.rec["card"] == six, lane.rec
    lane.pr(20 + len(board))
    lane.merge(20 + len(board))
    watch()
    assert status(six) == "todo" and "export" in (home / "kanzo.calls").read_text()
    (home / "kanzo.calls").unlink()
run(L / "kanzo-sync")
assert "export" in (home / "kanzo.calls").read_text()
print("task status: ok")
