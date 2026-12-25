#!/usr/bin/env python3
"""lonca status --json: every project's questions, ready PRs, leads, lanes, digest and tasks in one read (throwaway HOME, fake hc and kanzo)."""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lead's process tree, also when a lane runs this

HC = """#!/usr/bin/env python3
import json, os, sys
state = json.load(open(os.environ["HOME"] + "/hc.json"))
if state.get("down"):
    sys.exit("hc: no core")
if sys.argv[1] == "ls":
    print(json.dumps({"terminals": state["terminals"]}))
elif sys.argv[1] == "get":
    print(json.dumps(next(t for t in state["terminals"] if t["address"] == sys.argv[2])))
else:
    sys.exit(9)
"""
KANZO = '#!/bin/sh\necho "$*" >> "$HOME/kanzo-calls"\n[ "$1" = export ] || exit 9\ncat "$HOME/export.json"\n'


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.name != "kanzo-calls"}


with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    (h / "bin").mkdir()
    for name, text in (("hc", HC), ("kanzo", KANZO)):
        (h / "bin" / name).write_text(text)
        (h / "bin" / name).chmod(0o755)
    path = [d for d in os.environ["PATH"].split(":") if not d.endswith("/shims")]
    env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "PATH": ":".join([str(h / "bin"), *path]), "PYTHONDONTWRITEBYTECODE": "1"}
    now = time.time()

    def run(*args, ok=True, **extra):
        p = subprocess.run([BIN / args[0], *map(str, args[1:])], capture_output=True, text=True, cwd=h, env=dict(env, **extra))
        assert (p.returncode == 0) == ok, (args, p.stdout, p.stderr)
        assert "Traceback" not in p.stderr, p.stderr
        return p.stdout if ok else p.stderr

    def git(folder, *args):
        return subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", *map(str, args)], env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    os.environ["HOME"] = str(h)
    registry = importlib.reload(sys.modules["lonca_registry"])   # lead_shell read it with the real HOME
    assert registry.HOME == h

    def project(name, marker="", origin=None):
        folder = h / "work" / name
        folder.mkdir(parents=True)
        (folder / ".lonca.toml").write_text(marker)
        git(folder, "init", "-q")
        git(folder, "commit", "-q", "--allow-empty", "-m", "start")
        (folder / ".git/info/exclude").write_text(".lonca\n")
        if origin:
            git(folder, "remote", "add", "origin", origin)
        registry.save(registry.REGISTRY / (registry.key(folder) + ".json"),
                      {"root": str(folder), "repos": {str(folder): {"ready": True, "identity": registry.identity(folder / ".git")}}})
        return folder

    terminals = []

    def lane(folder, name, agent="claude:implementer:opus:high", status=None, state="live", report=False, watch=None, worktree=None, **fields):
        run_dir = h / ".cache/ai-runs" / folder.name
        run_dir.mkdir(parents=True, exist_ok=True)
        result = run_dir / f"{name}.result.md"
        if report:
            result.write_text("Done.\n")
        rec = {"name": name, "agent": agent, "result": str(result), "repo": str(folder), "project": str(folder), "branch": name, "base": "main",
               "worktree": str(worktree or h / "gone" / name), "temp": str(h / "temp" / name), "lead": "t1", "started": now - 600, "card": "", **fields}
        Path(f"{result}.lane.json").write_text(json.dumps(rec))
        if watch:
            registry.save(registry.lane_watch_path(rec), watch)
        if status or state == "finished":
            terminals.append({"address": f"t{len(terminals) + 10}", "name": name, "state": state, "status": status, "agent": "claude-code",
                              "cwd": str(registry.WORKTREE_ROOT / name)})

    shop = project("shop", 'board = "files"\n')
    garden = project("garden", origin="git@github.com:example/garden.git")
    quiet = project("quiet", 'board = "files"\n')
    terminals += [{"address": "t1", "state": "live", "agent": "claude-code", "status": {"state": "working", "msg": "Planning"}, "cwd": str(shop),
                   "labels": {"lonca.role": "lead", "lonca.does": "Release 2.1"}},
                  {"address": "t2", "state": "live", "agent": "codex", "status": "idle", "cwd": str(garden)}]
    lane(shop, "cart", status="working", card="shop#2", plan={"effort": "high"})
    lane(shop, "search", agent="codex:gpt-6:xhigh", status="blocked", started=now - 60)
    lane(shop, "stock", agent="omp:example/deep-1", status="idle", watch={"screen_told": {"blocked": "old", "limit": "usage limit"}})
    lane(shop, "paused", watch={"paused": True})
    lane(shop, "old", report=True, state="finished")
    ready = h / "wt" / "ready"
    git(shop, "worktree", "add", "-q", "-b", "ready", ready)
    head = git(ready, "rev-parse", "HEAD")
    lane(shop, "ready", report=True, worktree=ready, watch={"closed": True, "ready_head": f"118:{head}"})
    lane(shop, "stale", report=True, worktree=ready, watch={"closed": True, "ready_head": f"119:{'0' * 40}"})   # pushed to since
    lane(shop, "merged", report=True, watch={"closed": True, "ready_head": f"117:{head}"})   # its worktree went with the merge
    lane(shop, "merged-kept", report=True, worktree=ready, watch={"closed": True, "ready_head": f"116:{head}"})
    (registry.STATE / "merge.log").write_text(f"2026-12-25 10:00:00 merged [auto:yes] {shop} #116 -> main (lane merged-kept, tier low)\n")
    lane(garden, "beds", agent="claude:implementer", status="working", card="garden#3")
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))

    def lonca(folder, *args):
        p = subprocess.run([BIN / "lonca", *args], cwd=folder, env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr

    lonca(shop, "questions", "add", "--by", "cart", "--title", "Which currency first?", "--option", "EUR", "--option", "USD")
    lonca(shop, "questions", "add", "--by", "lead", "--title", "Old one")
    lonca(shop, "questions", "answer", "Q-2", "yes")
    lonca(shop, "digest", "add", "--by", "lead", "--text", "Seen before")
    lonca(shop, "digest", "shown", "D-1")
    lonca(shop, "digest", "add", "--by", "load-test", "--text", "p95 212 ms\n(was 480)")
    lonca(shop, "digest", "add", "--by", "lead", "--kind", "finding", "--urgent", "--text", "Checkout is down")
    for title in ("Import old orders", "Round prices once", "Coupon field", "Gone"):
        lonca(shop, "tasks", "add", title)
    lonca(shop, "tasks", "set", "1", "waiting", "--note", "keep cancelled ones?")
    lonca(shop, "tasks", "set", "2", "doing")
    lonca(shop, "tasks", "set", "4", "done")

    def card(n, status, **fields):
        return {"id": n, "key": f"plants#{n}", "title": f"Card {n}", "status": status, "human": False, "url": "", "comments": [], **fields}

    (h / "export.json").write_text(json.dumps({"projects": [
        {"slug": "plants", "repos": ["Example/Garden"], "tasks": [card(1, "todo"), card(2, "todo", human=True), card(3, "review", escalated=True, priority="P1"),
                                                                card(4, "doing", url="https://github.com/example/garden/pull/7"), card(5, "done", human=True)]},
        {"slug": "secret", "repos": ["example/other"], "tasks": [card(1, "doing", title="Not ours")]}]}))

    before = snapshot(h)
    text = run("lonca", "status", "--json")
    data = json.loads(text)
    assert snapshot(h) == before, "a read changed a file"
    assert (h / "kanzo-calls").read_text() == "export --format json\n"   # one read for all boards, no write
    assert data["problems"] == [], data["problems"]
    assert data["version"] == json.loads((BIN.parent / ".claude-plugin/plugin.json").read_text())["version"]
    assert data["language"] == "en" and abs(data["at"] - now) < 60
    assert data["machine"]["disk_free_gb"] > 0 and data["machine"]["load"] >= 0 and 0 <= data["machine"]["memory_pct"] <= 100
    by_name = {p["name"]: p for p in data["projects"]}
    assert [p["name"] for p in data["projects"]] == ["garden", "quiet", "shop"]
    s, g = by_name["shop"], by_name["garden"]

    assert [(q["id"], q["title"], q["by"]) for q in s["questions"]] == [("Q-1", "Which currency first?", "cart")]
    assert [(r["pr"], r["lane"]) for r in s["ready"]] == [(118, "ready")] and s["ready"][0]["report"].endswith("ready.result.md"), s["ready"]
    assert [(d["id"], d["by"], d["text"], d["urgent"]) for d in s["digest"]] == [
        ("D-2", "load-test", "p95 212 ms (was 480)", False), ("D-3", "lead", "Checkout is down", True)]
    assert [(t["id"], t["status"], t["note"]) for t in s["tasks"]] == [
        ("shop#1", "waiting", "keep cancelled ones?"), ("shop#2", "doing", None)] and s["todo"] == 1, s["tasks"]
    assert s["leads"] == [{"address": "t1", "agent": "claude-code", "status": "working", "doing": "Release 2.1"}]
    lanes = {row["name"]: row for row in s["lanes"]}
    assert [row["name"] for row in s["lanes"]][0] == "search" and set(lanes) == {"cart", "search", "stock", "paused"}, lanes   # newest first
    assert (lanes["cart"]["state"], lanes["cart"]["model"], lanes["cart"]["title"]) == ("working", "opus high", "Round prices once")
    assert (lanes["search"]["state"], lanes["search"]["model"]) == ("blocked", "gpt-6 xhigh")
    assert (lanes["stock"]["stuck"], lanes["stock"]["model"]) == (["limit"], "deep-1")
    assert (lanes["paused"]["state"], lanes["paused"]["address"]) == ("paused", None)

    # A board belongs to the project whose repository it links, whatever its name; other boards stay out.
    assert [(t["id"], t["status"]) for t in g["tasks"]] == [("plants#2", "waiting"), ("plants#3", "waiting"), ("plants#4", "doing")] and g["todo"] == 1, g
    assert g["leads"] == [] and [(row["name"], row["model"]) for row in g["lanes"]] == [("beds", "implementer")]
    assert "Not ours" not in text and by_name["quiet"]["lanes"] == by_name["quiet"]["tasks"] == []

    # `lanes` and `leads` say the same.
    table = run("lanes")
    assert all(name in table for name in ("cart", "search", "stock", "paused", "beds")) and "ready" not in table.replace("ready.result", "")

    # A lane outside every registered project still shows, under its folder's name; so does one whose record names no project.
    lane(h / "work" / "unregistered", "guest", status="working")
    lane(shop, "loose", status="working", project="", repo="", worktree=h / "scratch")
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))
    by_name = {p["name"]: p for p in json.loads(run("lonca", "status", "--json"))["projects"]}
    assert [row["name"] for row in by_name["unregistered"]["lanes"]] == ["guest"]
    assert [row["name"] for row in by_name["scratch"]["lanes"]] == ["loose"], by_name

    # A source that fails is named; it never looks like "nothing there".
    (shop / ".lonca/tasks/9-broken.md").write_text("no header\n")
    (h / "export.json").write_text("not json")
    (h / "hc.json").write_text(json.dumps({"down": True}))
    data = json.loads(run("lonca", "status", "--json"))
    by_name = {p["name"]: p for p in data["projects"]}
    assert any("lanes" in p for p in data["problems"]) and any("leads" in p for p in data["problems"]), data["problems"]
    assert any("kanzo" in p for p in data["problems"]) and any("9-broken.md" in p for p in data["problems"]), data["problems"]
    assert by_name["shop"]["questions"] and by_name["shop"]["tasks"], "the sources that work are still there"

    (h / ".config/lonca").mkdir(parents=True)
    (h / ".config/lonca/config.toml").write_text('language = "tr"\n')
    assert json.loads(run("lonca", "status", "--json"))["language"] == "tr"

    assert "lead" in run("lonca", "status", "--json", ok=False, LONCA_LANE="1")   # a lane sees its own project only
    assert "--json" in run("lonca", "status", "--json", shop, ok=False)           # it is about every project

print("status json: ok")
