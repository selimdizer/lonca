#!/usr/bin/env python3
"""One registry record per lane name (lonca#1949): a start retires the record of an ended lane, refuses a live one; a resume adds
none; two records of one name are repaired on the next lane command; an explicit terminal address picks between live ones (stub hc)."""
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(BIN))
from lead_shell import lead_shell  # noqa: E402

lead_shell()

tmp = tempfile.TemporaryDirectory()
base = Path(tmp.name).resolve()
home = base / "home"
home.mkdir()
os.environ.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
                  STUB=str(base / "stub"), PATH=f"{base / 'stub'}:{os.environ['PATH']}")
os.environ.pop("LONCA_PROJECT", None)
import importlib, lonca_registry  # noqa: E402
r = importlib.reload(lonca_registry)   # lead_shell imported it with the real HOME
assert r.STATE.is_relative_to(base), r.STATE


def git(where, *args):
    return subprocess.run(["git", "-C", where, "-c", "user.email=t@e", "-c", "user.name=t", *args], check=True, capture_output=True, text=True).stdout


project = base / "project"
repo = project / "repo"
wt = base / "wt"
repo.mkdir(parents=True)
git(repo, "init", "-q", "-b", "main")
(repo / "a").write_text("1\n")
git(repo, "add", "a")
git(repo, "commit", "-qm", "start")
git(repo, "worktree", "add", "-q", "-b", "feat-x", wt)
(project / ".lonca.toml").write_text('name = "demo"\n')
r.save(r.REGISTRY / (r.key(project) + ".json"), {"root": str(project), "repos": {str(repo): {"identity": r.identity(repo / ".git"), "ready": True}}})

stub = base / "stub"
stub.mkdir()
# hc get <name or address> --json: the terminals in $STUB/terms.json, first match
(stub / "hc").write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
a = sys.argv[1:]
(Path(os.environ["STUB"]) / "calls").open("a").write(" ".join(a) + "\\n")
if (Path(os.environ["STUB"]) / "down").exists():
    sys.exit(1)
terms = json.loads((Path(os.environ["STUB"]) / "terms.json").read_text())
if a[0] != "get":   # kill and the like: no such terminal
    print(json.dumps({"error": {"kind": "not_found", "message": "no terminal"}}), file=sys.stderr)
    sys.exit(3)
for t in terms:
    if a[1] in (t["name"], t["address"]):
        print(json.dumps(t))
        sys.exit(0)
print(json.dumps({"error": {"kind": "not_found", "message": "no terminal"}}), file=sys.stderr)
sys.exit(3)
''')
(stub / "hc").chmod(0o755)
NAME = "demo-feat-x"
runs = base / "runs"
runs.mkdir()


def terminals(*live):
    """live: (address, lane id) pairs; each is a live terminal named NAME running that lane."""
    (stub / "terms.json").write_text(json.dumps([
        {"name": NAME, "address": addr, "state": "live", "cwd": str(wt), "argv": ["env", f"LONCA_LANE_ID={lid}", "sh"]} for addr, lid in live]))


def start(tag, where=wt, in_repo=repo, in_project=project, branch="feat-x"):
    """What `lane` does at the start: the record of a new run; returns (lane id, stderr)."""
    temp = base / f"temp-{tag}"
    temp.mkdir()
    p = subprocess.run([BIN / "lane-record", NAME, str(where), "t0", "claude:implementer", "main", str(runs / f"{tag}.result.md"), "", branch,
                        str(in_repo), str(in_project), str(temp)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip(), p.stderr


def named():
    return sorted(Path(rec["result"]).name for _, rec in r.records(r.registered()) if rec["name"] == NAME)


def cmd(*argv, cwd=None):
    """A lead's command, run from inside the project (lane commands scope their repair to the caller's project)."""
    return subprocess.run(argv, capture_output=True, text=True, cwd=cwd or project, env={**os.environ, "LONCA_CLOSE_WAIT": "1"})


# 1. the same branch again after an ended lane (its terminal is gone): the old record is moved aside, not deleted
terminals()
start("a")
assert named() == ["a.result.md"], named()
_, err = start("b")
assert named() == ["b.result.md"], named()
assert list(runs.glob("a.result.md.superseded-*.json")), "the old record is kept aside"
assert "a.result.md" in err and "moved aside" in err, err
assert not list(r.resources(project, "lane")) or all(Path(f).name != "a.result.md.lane.json" for f in r.resources(project, "lane"))

# 2. a start against a live lane is refused, naming the terminal and what to do
terminals(("t4xy", "x"))
p = cmd(BIN / "lane-pause", "live", NAME)
assert p.returncode == 1 and "t4xy" in p.stderr and f"lane --close {NAME}" in p.stderr, (p.returncode, p.stderr)
terminals()
assert cmd(BIN / "lane-pause", "live", NAME).returncode == 0

# 3. resume and handoff update the one record: no second one
before = named()
p = cmd(BIN / "lane-pause", "plan", NAME, "claude:implementer", "", "", "", "medium")
assert p.returncode == 0, p.stderr
assert named() == before == ["b.result.md"], named()

# 4. two records of one name (made before this fix): the next lane command keeps the live one and moves the other aside
ida, _ = start("c")   # c retires b
idb, _ = start("d")   # d retires c
assert named() == ["d.result.md"], named()
# rebuild the old state by hand: put c back next to d, as the old `lane` left them
sup = next(runs.glob("c.result.md.superseded-*.json"))
sup.rename(runs / "c.result.md.lane.json")
r.remember(project, "lane", runs / "c.result.md.lane.json")
assert named() == ["c.result.md", "d.result.md"], named()
terminals(("t9", ida))   # c's lane still runs; d was started later but is gone
p = cmd(BIN / "lane-pause", "info", NAME)
assert "moved aside" in p.stderr and "d.result.md" in p.stderr, p.stderr
assert named() == ["c.result.md"], named()
# no live one: the newest stays
terminals()
for f in runs.glob("*.superseded-*.json"):
    if f.name.startswith("d."):
        f.rename(runs / "d.result.md.lane.json")
        r.remember(project, "lane", runs / "d.result.md.lane.json")
assert named() == ["c.result.md", "d.result.md"], named()
p = cmd(BIN / "lane-pause", "info", NAME)
assert named() == ["d.result.md"], (named(), p.stderr)

# 5. two records that must both stay (one live, one paused): a name is refused with the addresses, an address picks
for f in runs.glob("*.superseded-*.json"):
    if f.name.startswith("c."):
        f.rename(runs / "c.result.md.lane.json")
        r.remember(project, "lane", runs / "c.result.md.lane.json")
rows = {rec["result"].rsplit("/", 1)[1]: rec for _, rec in r.records(r.registered())}
r.save(r.lane_watch_path(rows["d.result.md"]), {"paused": True})
terminals(("t4xy", rows["c.result.md"]["lane_id"]))
assert named() == ["c.result.md", "d.result.md"], named()
p = cmd(BIN / "lane-pause", "info", NAME)
assert p.returncode == 1 and "several" in p.stderr and "t4xy" in p.stderr, p.stderr
fix = base / "fix.md"
fix.write_text("1. x\n")
p = cmd(BIN / "tell", "--fix", NAME, str(fix))
assert p.returncode != 0 and "several" in p.stderr and "t4xy" in p.stderr, p.stderr
pick = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; print(r.find_lane(sys.argv[2], 'x')['result'])",
                       str(BIN), "t4xy"], capture_output=True, text=True, cwd=project)
assert pick.returncode == 0 and pick.stdout.strip() == rows["c.result.md"]["result"], pick.stderr


def record_ids(project_root, repo_dir):
    return {"identity": r.identity(repo_dir / ".git"), "ready": True}


def new_project(tag):
    """A second project with one repo and one worktree on branch feat-x."""
    proj = base / tag
    rp = proj / "repo"
    rp.mkdir(parents=True)
    git(rp, "init", "-q", "-b", "main")
    (rp / "a").write_text("1\n")
    git(rp, "add", "a")
    git(rp, "commit", "-qm", "start")
    w = base / f"wt-{tag}"
    git(rp, "worktree", "add", "-q", "-b", "feat-x", w)
    (proj / ".lonca.toml").write_text(f'name = "{tag}"\n')
    r.save(r.REGISTRY / (r.key(proj) + ".json"), {"root": str(proj), "repos": {str(rp): record_ids(proj, rp)}})
    return proj, rp, w


def find(name, where):
    """find_lane as a lane command run in `where` would call it: (exit code, result path or message)."""
    q = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; print(r.find_lane(sys.argv[2], 'x')['result'])",
                        str(BIN), name], capture_output=True, text=True, cwd=where)
    return q.returncode, q.stdout.strip() or q.stderr


# 6. the same name in another repo of the project: not the reused branch, so no record is retired, and the start takes another name
terminals()
repo2 = project / "repo2"
repo2.mkdir()
git(repo2, "init", "-q", "-b", "main")
(repo2 / "a").write_text("1\n")
git(repo2, "add", "a")
git(repo2, "commit", "-qm", "start")
wt2 = base / "wt2"
git(repo2, "worktree", "add", "-q", "-b", "feat-x", wt2)
r.save(r.REGISTRY / (r.key(project) + ".json"), {"root": str(project), "repos": {str(repo): record_ids(project, repo), str(repo2): record_ids(project, repo2)}})
lp = BIN / "lane-pause"
assert cmd(lp, "taken", NAME, str(project), str(repo2), "feat-x", "0").stdout.strip() == "taken"   # repo's lane has the name: repo2 takes the hashed one
assert cmd(lp, "taken", NAME, str(project), str(repo), "feat-x", "0").stdout.strip() == "free"     # the same lane again: the same name
before = named()
start("e", wt2, repo2)
assert named() == sorted([*before, "e.result.md"]), named()   # nothing of the first repo's lane moved

# 7. the same name in another project: its start and its repair never touch (or show) this project's records
proj2, repo3, wt3 = new_project("demo2")
before = named()
start("f", wt3, repo3, proj2)
assert named() == sorted([*before, "f.result.md"]), named()
code, out = find(NAME, proj2)
assert code == 0 and out.endswith("f.result.md"), (code, out)   # the caller's own lane, not "several"
assert named() == sorted([*before, "f.result.md"]), named()

# 8. a later run of that lane: the ended record goes aside and its run id stays reachable for cleanup
fid = json.loads((runs / "f.result.md.lane.json").read_text())["lane_id"]
start("g", wt3, repo3, proj2)
grec = json.loads((runs / "g.result.md.lane.json").read_text())
assert [x["lane_id"] for x in grec["earlier_runs"]] == [fid], grec.get("earlier_runs")
assert [x["lane_id"] for x in r.with_earlier_runs([grec])] == [grec["lane_id"], fid]
assert not (runs / "f.result.md.lane.json").exists() and list(runs.glob("f.result.md.superseded-*.json"))

# 9. hc not answering: nothing is moved, nothing says "no live terminal", and a start is refused
next(runs.glob("f.result.md.superseded-*.json")).rename(runs / "f.result.md.lane.json")
r.remember(proj2, "lane", runs / "f.result.md.lane.json")
(stub / "down").write_text("")
p = cmd(lp, "info", NAME, cwd=proj2)
assert p.returncode == 1 and "hc did not answer" in p.stderr and "no live terminal" not in p.stderr, p.stderr
assert (runs / "f.result.md.lane.json").exists() and (runs / "g.result.md.lane.json").exists()
p = cmd(lp, "live", NAME)
assert p.returncode == 1 and "did not answer" in p.stderr, p.stderr
(stub / "down").unlink()

# 11. pause and tell by lane id or address reach hc under the record's NAME, never under what was typed
gid = grec["lane_id"]
(stub / "calls").write_text("")
cmd(lp, "prepare", gid, cwd=proj2)   # the pause path itself stops earlier here: a fixture worktree is not one of the lane worktrees
assert f"get {NAME} --json" in (stub / "calls").read_text() and f"get {gid}" not in (stub / "calls").read_text(), (stub / "calls").read_text()
fix2 = base / "fix2.md"
fix2.write_text("1. x\n")
(stub / "calls").write_text("")
env = {**os.environ, "LONCA_TELL_WAIT": "0", "LONCA_TELL_STEP": "0", "LONCA_TELL_WORKING_WAIT": "0"}
subprocess.run([BIN / "tell", "--fix", gid, str(fix2)], capture_output=True, text=True, cwd=proj2, env=env)
calls = (stub / "calls").read_text()
assert NAME in calls and gid not in calls, calls


# 12. a malformed earlier_runs does not crash a lookup; ids go into the survivor BEFORE a record moves aside
rf = runs / "g.result.md.lane.json"
good = json.loads(rf.read_text())
for bad in ("x", [1, {"a": 1}, {"lane_id": 5}]):
    rf.write_text(json.dumps({**good, "earlier_runs": bad}))
    code, out = find(NAME, proj2)
    assert code == 0 and out.endswith("g.result.md"), (bad, code, out)
    assert [x["lane_id"] for x in r.with_earlier_runs([json.loads(rf.read_text())])][0] == good["lane_id"]   # no crash; bad entries are dropped
rf.write_text(json.dumps({k: v for k, v in good.items() if k != "earlier_runs"}))
fside = next(runs.glob("f.result.md.superseded-*.json"))
fside.rename(runs / "f.result.md.lane.json")
r.remember(proj2, "lane", runs / "f.result.md.lane.json")
os.chmod(runs, 0o500)   # the survivor cannot be rewritten: the old record must stay, and nothing is lost
try:
    code, out = find(NAME, proj2)
finally:
    os.chmod(runs, 0o700)
assert code == 1 and "left the record" in out, (code, out)
assert (runs / "f.result.md.lane.json").exists() and not json.loads(rf.read_text()).get("earlier_runs"), "ids written or record moved despite the failure"
code, out = find(NAME, proj2)   # writable again: carried, then moved
assert code == 0 and fid in [x["lane_id"] for x in json.loads(rf.read_text())["earlier_runs"]], (code, out)
assert not (runs / "f.result.md.lane.json").exists()

# 13. an earlier run's leftover container: not the lane's work for the busy check, but `lane --close` stops it
gnow = json.loads((runs / "g.result.md.lane.json").read_text())
assert [x["lane_id"] for x in gnow["earlier_runs"]] == [fid], gnow.get("earlier_runs")
(stub / "docker").write_text(f"#!/bin/sh\ncase \"$1\" in ps) printf 'c-old\\tleft-over\\t{fid}\\t\\t\\n' ;; stop) echo \"$2\" >> \"$STUB/stopped\" ;; esac\nexit 0\n")
(stub / "docker").chmod(0o755)
probe = ("import sys, json; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; rec = json.load(open(sys.argv[2])); "
         "print(r.running_lane_containers(rec)[0], r.lane_containers(rec)); print(r.stop_lane_containers(rec))")
out = subprocess.run([sys.executable, "-c", probe, str(BIN), str(runs / "g.result.md.lane.json")], capture_output=True, text=True, cwd=proj2)
busy, stopped = out.stdout.splitlines()
assert busy == "[] []", (busy, out.stderr)   # the busy check does not see it
assert "stopped container left-over" in stopped and (stub / "stopped").read_text().strip() == "c-old", (stopped, out.stderr)
(stub / "docker").unlink()

# 10. a real `lane --close` on the duplicated name repairs it first, then closes the one lane
next(runs.glob("f.result.md.superseded-*.json")).rename(runs / "f.result.md.lane.json")
r.remember(proj2, "lane", runs / "f.result.md.lane.json")
p = cmd(BIN / "lane-close", NAME, cwd=proj2)
assert p.returncode == 0 and f"closed {NAME}" in p.stdout, (p.returncode, p.stdout, p.stderr)
assert "moved aside" in p.stderr and "f.result.md" in p.stderr, p.stderr
assert not (runs / "f.result.md.lane.json").exists() and (runs / "g.result.md.lane.json").exists()

# 14. lonca#1956: a lane that edits its own record cannot steer the removal at another lane's containers or records
hid, _ = start("h", wt3, repo3, proj2)   # the lane that edits its record; "victim" is another lane of the project
git(repo3, "worktree", "add", "-q", "-b", "feat-v", base / "wt-v")
vid, _ = start("v", base / "wt-v", repo3, proj2, branch="feat-v")
hf = runs / "h.result.md.lane.json"
clean = json.loads(hf.read_text())
(stub / "docker").write_text(f"""#!/bin/sh
case "$1" in
  ps) printf 'c-own\\town\\t{hid}\\t\\t\\nc-old\\told\\t{gid}\\t\\t\\nc-victim\\tvictim\\t{vid}\\t\\t\\n' ;;
  rm) for a; do :; done; echo "$a" >> "$STUB/removed" ;;
esac
exit 0
""")
(stub / "docker").chmod(0o755)
cleanup = ("import sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; "
           "r.remove_lane_containers([rec for _, rec in r.records(r.registered()) if rec['result'] == sys.argv[2]])")


def removed():
    (stub / "removed").write_text("")
    q = subprocess.run([sys.executable, "-c", cleanup, str(BIN), clean["result"]], capture_output=True, text=True, cwd=proj2)
    assert q.returncode == 0, q.stderr
    return sorted((stub / "removed").read_text().split()), q.stderr


assert gid in [x["lane_id"] for x in clean["earlier_runs"]] and removed() == (["c-old", "c-own"], ""), removed()
for forged in ({"lane_id": vid}, {"earlier_runs": [{"lane_id": vid}]}, {"earlier_runs": "x"}, {"lane_id": 5}, {"worktree_id": [1, 2]}, {"branch_created": 1}):
    hf.write_text(json.dumps({**clean, **forged}))
    gone, err = removed()
    assert gone == ["c-old", "c-own"] and f"changed after its registration: {next(iter(forged))}" in err, (forged, gone, err)
# taking the victim's branch does not make its ended record "the same lane": it is not retired into this one
hf.write_text(json.dumps({**clean, "branch": "feat-v"}))
find(NAME, proj2)
assert (runs / "v.result.md.lane.json").exists() and (runs / "h.result.md.lane.json").exists()
# a rewrite by Lonca puts the registered values back, and the next one keeps them
hf.write_text(json.dumps({**clean, "earlier_runs": [{"lane_id": vid}]}))
for n in (1, 2):
    r.rewrite_record(clean, lambda old: {**old, "n": n})
    assert json.loads(hf.read_text()) == {**clean, "n": n} and removed() == (["c-old", "c-own"], ""), (n, hf.read_text())
# a damaged registration removes nothing
receipt = r.STATE / "activity" / r.key(proj2) / "lane" / (r.key(hf) + ".json")
sound = receipt.read_text()
for damaged in (json.dumps({**json.loads(sound), "pinned": "x"}), sound[:-5]):
    receipt.write_text(damaged)
    assert removed()[0] == [], damaged
    before = hf.read_text()
    q = subprocess.run([sys.executable, "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; "
                        "r.rewrite_record(json.load(open(sys.argv[2])), lambda old: {**old, 'n': 9})", str(BIN), str(hf)], capture_output=True, text=True)
    assert q.returncode == 1 and q.stderr.startswith("lane: the registration of ") and "Traceback" not in q.stderr, q.stderr
    assert hf.read_text() == before and receipt.read_text() == damaged, "a refused rewrite changes nothing"
# a lane registered before the pins existed is still cleaned
receipt.write_text(json.dumps({k: v for k, v in json.loads(sound).items() if k != "pinned"}))
assert removed() == (["c-old", "c-own"], ""), removed()
(stub / "docker").unlink()

print("lane names: ok")
