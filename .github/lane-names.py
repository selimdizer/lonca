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
terms = json.loads((Path(os.environ["STUB"]) / "terms.json").read_text())
assert a[0] == "get", a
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


def start(tag):
    """What `lane` does at the start: the record of a new run; returns (lane id, stderr)."""
    temp = base / f"temp-{tag}"
    temp.mkdir()
    p = subprocess.run([BIN / "lane-record", NAME, str(wt), "t0", "claude:implementer", "main", str(runs / f"{tag}.result.md"), "", "feat-x",
                        str(repo), str(project), str(temp)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip(), p.stderr


def named():
    return sorted(Path(rec["result"]).name for _, rec in r.records(r.registered()) if rec["name"] == NAME)


def cmd(*argv):
    return subprocess.run(argv, capture_output=True, text=True, cwd=base)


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
p = cmd(BIN / "lane-pause", "plan", NAME, "claude:implementer", "", "", "")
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
                       str(BIN), "t4xy"], capture_output=True, text=True)
assert pick.returncode == 0 and pick.stdout.strip() == rows["c.result.md"]["result"], pick.stderr

print("lane names: ok")
