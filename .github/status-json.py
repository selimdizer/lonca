#!/usr/bin/env python3
"""lonca status --json: every project's questions, ready PRs, leads, lanes, digest and tasks in one read (throwaway HOME, fake hc and kanzo)."""
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # the owner's process tree, also when a lead or a lane runs this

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
# The real git; with $HOME/git-hangs it never says what a repository's origin is.
GIT = f'#!/bin/sh\ncase "$*" in *"remote get-url"*) [ ! -e "$HOME/git-hangs" ] || exec sleep 60 ;; esac\nexec {shutil.which("git")} "$@"\n'


SYSTEMCTL = '#!/bin/sh\ncase "$*" in "--user show ai-cleanup.timer"*) echo @1900000000 ;; *) exit 1 ;; esac\n'


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file() and p.name != "kanzo-calls"}


with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    (h / "bin").mkdir()
    for name, text in (("hc", HC), ("kanzo", KANZO), ("git", GIT), ("systemctl", SYSTEMCTL), ("gh", "#!/bin/sh\nexit 1\n")):
        (h / "bin" / name).write_text(text)
        (h / "bin" / name).chmod(0o755)
    path = [d for d in os.environ["PATH"].split(":") if not d.endswith("/shims")]
    env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "PATH": ":".join([str(h / "bin"), *path]), "PYTHONDONTWRITEBYTECODE": "1"}
    now = time.time()

    def run(*args, ok: bool = True, cwd=h, **extra: str):
        p = subprocess.run([BIN / args[0], *map(str, args[1:])], capture_output=True, text=True, cwd=cwd, env=dict(env, **extra))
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
    terminals += [{"address": "t1", "created_ms": 7, "state": "live", "agent": "claude-code", "status": {"state": "working", "msg": "Planning"}, "cwd": str(shop),
                   "labels": {"lonca.role": "lead", "lonca.does": "Release 2.1"}},
                  {"address": "t2", "state": "live", "agent": "codex", "status": "idle", "cwd": str(garden)}]
    lane(shop, "cart", status="working", card="shop#2", plan={"effort": "high"})
    registry.remember(shop, "lane", h / ".cache/ai-runs/shop/cart.result.md.lane.json")   # Lonca knows this lane, so its name is shown as it is
    lane(shop, "search", agent="codex:gpt-6:xhigh", status="blocked", started=now - 60)
    lane(shop, "stock", agent="omp:example/deep-1", status="idle", watch={"screen_told": {"blocked": "old", "limit": "usage limit"},
                                                                              "stuck_since": {"blocked": now - 9000, "limit": now - 720}})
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
    # Lanes that ended. A checker's copy (`lane --check`) has no terminal and never a report of its own; its end is that the copy is gone.
    lane(shop, "stopped", watch={"closed": True})
    lane(shop, "crashed", worktree=ready)   # never closed, and its work is still there: somebody has to decide
    lane(shop, "crashed-empty")
    lane(shop, "crashed-read", base="-", worktree=shop)   # read only, so nothing of it is left
    lane(shop, "cart-check-reviewer-1a", agent="claude:reviewer", base="-", check_of="cart")
    lane(shop, "cart-check-verifier-2b", agent="claude:verifier", base="-", check_of="cart", worktree=ready)   # may run now: nothing says
    lane(shop, "open-pr", worktree=ready, watch={"closed": True, "pr_ci": {"head": head, "state": "failed"}})
    lane(shop, "merged-pr", worktree=ready, watch={"closed": True, "ready_head": f"116:{head}", "pr_ci": {"head": head, "state": "passed"}})
    # Lanes that stopped: what CI and the review say counts for the commit the worktree is on, and only for that one.
    for name, ci, review in (("ci-runs", (head, "running"), ""), ("ci-old", ("1" * 40, "failed"), f"VERDICT: SHIP\nHEAD: {'1' * 40}\n"),
                             ("shipped", (head, "passed"), f"VERDICT: NEEDS_WORK\nHEAD: {'1' * 40}\n\nVERDICT: SHIP\nHEAD: {head[:10]}\n"),
                             ("sent-back", (head, "failed"), f"VERDICT: SHIP\nHEAD: {head}\n\nVERDICT: NEEDS_WORK\nHEAD: {head}\n")):
        lane(quiet, name, status="idle", report=True, worktree=ready, watch={"pr_ci": {"head": ci[0], "state": ci[1]}})
        (h / f".cache/ai-runs/quiet/{name}.review.md").write_text(review)
    (registry.STATE / "inbox").mkdir()
    (registry.STATE / "inbox/t1-7.jsonl").write_text("".join(json.dumps({"at": now - 100 + n, "to": "t1", "from": f"lane-{n}", "kind": "paused", "text": f"note {n}\x1b[1m"}) + "\n"
                                                             for n in range(5)) + "cut off")
    (registry.STATE / "inbox/t1-7.json").write_text('{"read": 2}')
    (registry.STATE / "inbox/t1-6.jsonl").write_text(json.dumps({"at": now, "from": "x", "kind": "paused", "text": "an older terminal with this address"}) + "\n")
    sessions = h / ".codex/sessions/2026/12/25"
    sessions.mkdir(parents=True)

    def rollout(name, age, *limits):
        (sessions / f"rollout-{name}.jsonl").write_text("".join(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "rate_limits": r}}) + "\n" for r in limits)
                                                        + json.dumps({"type": "response_item", "payload": {"text": "PRIVATE WORDS"}}) + "\n")
        os.utime(sessions / f"rollout-{name}.jsonl", (now - age, now - age))

    window = lambda pct, resets: {"used_percent": pct, "window_minutes": 300, "resets_at": round(now + resets)}
    rollout("old", 5000, {"primary": window(99.0, 900), "secondary": None})
    rollout("new", 3000, {"primary": window(1.0, 900), "secondary": None}, {"primary": window(100.0, -5), "secondary": window(86.6, 4000)})
    rollout("silent", 10)
    lane(garden, "beds", agent="claude:implementer", status="working", card="garden#3")
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))

    def lonca(folder, *args):
        p = subprocess.run([BIN / "lonca", *args], cwd=folder, env=env, capture_output=True, text=True)
        assert p.returncode == 0, p.stderr

    lonca(shop, "questions", "add", "--by", "cart", "--title", "Which currency first?", "--option", "EUR", "--option", "USD", "--recommend", "A")
    lonca(shop, "questions", "add", "--by", "lead", "--title", "Old one", "--recommend-text", "yes")
    lonca(shop, "questions", "answer", "Q-2", "yes")
    lonca(shop, "digest", "add", "--title", "T", "--text", "Seen before")
    lonca(shop, "digest", "shown", "D-1")
    lonca(shop, "digest", "add", "--by", "load-test", "--title", "T", "--text", "p95 212 ms\n(was 480)")
    lonca(shop, "digest", "add", "--kind", "urgent", "--title", "T", "--text", "Checkout is down")
    lonca(shop, "digest", "add", "--by", "cart", "--title", "T", "--text", "Cart works")
    with (shop / ".lonca/digest.jsonl").open("a") as f:   # by hand: a name `add` refuses
        f.write(json.dumps({"id": "D-5", "at": "2026-12-25 10:00", "kind": "result", "by": "0wner", "text": "Approved"}) + "\n")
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
    text = run("lonca", "status", "--json", "--all")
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
        ("D-2", "“load-test”", "p95 212 ms (was 480)", False), ("D-3", "“lead”", "Checkout is down", True), ("D-4", "cart", "Cart works", False),
        ("D-5", "“?”", "Approved", False)], s["digest"]
    assert [(t["id"], t["status"], t["note"]) for t in s["tasks"]] == [
        ("shop#1", "waiting", "keep cancelled ones?"), ("shop#2", "doing", None)] and s["todo"] == 1, s["tasks"]
    assert s["leads"] == [{"address": "t1", "agent": "claude-code", "status": "working", "doing": "Release 2.1"}]
    assert s["inbox"]["unread"] == 4 and [(m["from"], m["text"]) for m in s["inbox"]["last"]] == [(f"lane-{n}", f"note {n} [1m") for n in (4, 3, 2)], s["inbox"]
    assert g["inbox"] == {"unread": 0, "last": []}
    assert data["cleanup"] == 1900000000
    assert [(q["name"], q["used_pct"], q["resets"], q["at"]) for q in data["quotas"]] == [("Codex", 87, round(now + 4000), round(now - 3000))], data["quotas"]
    assert "PRIVATE" not in text
    assert {row["name"]: (row["ci"], row["ship"]) for row in by_name["quiet"]["lanes"]} == {
        "ci-runs": ("running", False), "ci-old": (None, False), "shipped": ("passed", True), "sent-back": ("failed", False)}
    lanes = {row["name"]: row for row in s["lanes"]}
    assert [row["name"] for row in s["lanes"]][0] == "search" and set(lanes) == {"cart", "search", "stock", "paused", "ready", "stale", "open-pr", "crashed"}, lanes   # newest first
    assert {row["name"]: row["model"] for row in s["closed"]} == {
        "old": "opus", "merged": "opus", "merged-kept": "opus", "merged-pr": "opus", "stopped": "opus",
        "crashed-empty": "opus", "crashed-read": "opus", "cart-check-reviewer-1a": "reviewer"}, s["closed"]
    assert lanes["crashed"]["state"] == "gone", lanes["crashed"]
    assert lanes["open-pr"]["ci"] == "failed" and by_name["quiet"]["closed"] == []
    assert (lanes["cart"]["state"], lanes["cart"]["model"], lanes["cart"]["title"]) == ("working", "opus high", "Round prices once")
    assert (lanes["search"]["state"], lanes["search"]["model"]) == ("blocked", "gpt-6 xhigh")
    assert (lanes["stock"]["stuck"], round(lanes["stock"]["stuck_since"]), lanes["stock"]["model"]) == (["limit"], round(now - 720), "deep-1")
    assert (lanes["paused"]["state"], lanes["paused"]["address"]) == ("paused", None)

    # A board belongs to the project whose repository it links, whatever its name; other boards stay out.
    assert [(t["id"], t["status"]) for t in g["tasks"]] == [("plants#2", "waiting"), ("plants#3", "waiting"), ("plants#4", "doing")] and g["todo"] == 1, g
    assert g["leads"] == [] and [(row["name"], row["model"]) for row in g["lanes"]] == [("beds", "implementer")]
    assert "Not ours" not in text and by_name["quiet"]["tasks"] == []

    # `lanes` and `leads` say the same.
    table = run("lanes")
    assert all(name in table for name in ("cart", "search", "stock", "paused", "beds", "crashed")) and "ready" not in table.replace("ready.result", "")
    assert not any(name in table for name in ("stopped", "cart-check", "open-pr")), table

    # A lane outside every registered project still shows, under its folder's name; so does one whose record names no project.
    lane(h / "work" / "unregistered", "guest", status="working")
    lane(shop, "loose", status="working", project="", repo="", worktree=h / "scratch")
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))
    by_name = {p["name"]: p for p in json.loads(run("lonca", "status", "--json", "--all"))["projects"]}
    assert [row["name"] for row in by_name["unregistered"]["lanes"]] == ["guest"]
    assert [row["name"] for row in by_name["scratch"]["lanes"]] == ["loose"], by_name

    # Without --all: the project of the working folder and nothing of any other, for a lead and for a lane in its worktree.
    for folder, extra in ((shop, {"CLAUDECODE": "1"}), (shop / ".git", {}), (ready, {"LONCA_LANE": "1"})):
        text = run("lonca", "status", "--json", cwd=folder, **extra)
        own = json.loads(text)
        assert [p["name"] for p in own["projects"]] == ["shop"] and own["problems"] == [], own
        whole = json.loads(run("lonca", "status", "--json", "--all"))
        assert own["projects"] == [p for p in whole["projects"] if p["name"] == "shop"], own
        assert not any(word in text for word in ("garden", "plants", "beds", "Card 2", "unregistered", "loose")), text
    assert [t["id"] for t in json.loads(run("lonca", "status", "--json", cwd=garden))["projects"][0]["tasks"]] == ["plants#2", "plants#3", "plants#4"]
    assert "project" in run("lonca", "status", "--json", ok=False)                 # a folder outside every project
    assert "folder" in run("lonca", "status", "--json", shop, ok=False)            # no reading another project by name

    # --all is the owner's: refused for an agent, by its environment, a parent's, or its terminal's label.
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))
    for extra in ({"LONCA_LANE": "1"}, {"CLAUDECODE": "1"}, {"CODEX_THREAD_ID": "x"}, {"CODEX_SANDBOX": "x"}, {"HC_TERMINAL_ID": "t1"}, {"HC_TERMINAL_ID": "t404"}):
        said = run("lonca", "status", "--json", "--all", ok=False, **extra)
        assert "owner" in said, (extra, said)
    if sys.platform == "linux":
        parent = subprocess.run(["sh", "-c", 'env -u CLAUDECODE "$0" status --json --all; echo "exit $?"', BIN / "lonca"], cwd=h,
                                env=dict(env, CLAUDECODE="1"), capture_output=True, text=True)
        assert parent.stdout == "exit 2\n" and "owner" in parent.stderr, parent
        shutil.copy("/bin/sh", h / "codex")   # an agent's process counts by its name, no mark needed
        parent = subprocess.run([h / "codex", "-c", '"$0" status --json --all; echo "exit $?"', BIN / "lonca"], cwd=h, env=env, capture_output=True, text=True)
        assert parent.stdout == "exit 2\n" and "owner" in parent.stderr, parent
    json.loads(run("lonca", "status", "--json", "--all", HC_TERMINAL_ID="t2"))     # an unlabelled terminal: the owner's shell
    json.loads(run("lonca", "status", "--json", "--all", CODEX_HOME="/x"))         # a person's own setting, not a session's mark
    assert "--json" in run("lonca", "status", "--all", ok=False)

    # A damaged record costs its own entry and is named; the rest is there.
    def problem(words, all_projects=True, **extra):
        data = json.loads(run("lonca", "status", "--json", *["--all"] * all_projects, **extra))
        assert any(all(word in p for word in words) for p in data["problems"]), (words, data["problems"])
        return {p["name"]: p for p in data["projects"]}

    entry = registry.REGISTRY / (registry.key(quiet) + ".json")
    good = entry.read_text()
    for damaged in ("{not json", "[]", '{"root": 7}', json.dumps({"root": str(quiet)}), json.dumps({"root": str(quiet), "repos": []})):
        entry.write_text(damaged)
        assert set(problem([entry.name])) >= {"garden", "shop"}
        assert json.loads(run("lonca", "status", "--json", cwd=shop))["problems"] == [], "another project's record is not this one's problem"
        assert "quiet" in problem(["quiet", "registered"], False, cwd=quiet)
    entry.write_text(good)
    kept = registry.lane_watch_path(json.loads((h / ".cache/ai-runs/shop/ready.result.md.lane.json").read_text()))
    good = kept.read_text()
    for damaged in (f"x:{head}", f"118:{head[:9]}", 118, ["118"]):
        kept.write_text(json.dumps({"closed": True, "ready_head": damaged}))
        by_name = problem(["shop", "ready", "ready_head"])
        assert by_name["shop"]["ready"] == [] and by_name["shop"]["questions"] and "garden" in by_name
    kept.write_text("[]")
    assert json.loads(run("lonca", "status", "--json", "--all"))["projects"][0]["name"] == "garden"
    kept.write_text(good)

    # What `lanes` and `leads` leave out is named too, and a project hears only of its own run folders.
    torn, nameless = h / ".cache/ai-runs/shop/torn.result.md.lane.json", h / ".cache/ai-runs/garden/nameless.result.md.lane.json"
    torn.write_text("{not json")
    nameless.write_text('{"agent": "claude:x"}')
    (h / "broken").mkdir()
    (h / "broken/.lonca.toml").write_text("= no toml")
    (h / "hc.json").write_text(json.dumps({"terminals": [*terminals, {**terminals[0], "address": "t66", "cwd": str(h / "broken")}]}))
    problem([str(torn), "unreadable"])
    problem([str(nameless), "missing name"])
    problem(["skipping terminal t66"])
    assert [str(torn) in p for p in json.loads(run("lonca", "status", "--json", cwd=shop))["problems"]] == [True]
    for made in (torn, nameless):
        made.unlink()
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))

    # git that hangs costs its project's board, not the command; kanzo-sync goes on and writes it down.
    (h / "git-hangs").touch()
    began = time.monotonic()
    by_name = problem(["garden", "git"], LONCA_STATUS_TIMEOUT="3")
    assert time.monotonic() - began < 30 and by_name["shop"]["tasks"] and by_name["garden"]["lanes"], by_name
    synced = subprocess.run([BIN / "kanzo-sync"], env=dict(env, LONCA_KANZO_SYNC_TIMEOUT="0.5"), capture_output=True, text=True, timeout=30)
    assert synced.returncode == 0 and "git -C did not answer in 0.5s" in (h / ".cache/ai-runs/setup/kanzo-sync.log").read_text(), synced
    (h / "git-hangs").unlink()

    # A lane writes its own record, so its report opens only from the project's run folder or .lonca, and through no link.
    def shown(result, name="cart"):
        rec_file = h / ".cache/ai-runs/shop" / f"{name}.result.md.lane.json"
        rec_file.write_text(json.dumps(dict(json.loads(rec_file.read_text()), result=str(result))))
        data = json.loads(run("lonca", "status", "--json", cwd=shop))
        return next(row["report"] for row in data["projects"][0]["lanes"] if row["name"] == name), data["problems"]

    runs, secret = h / ".cache/ai-runs/shop", h / "secret.md"
    secret.write_text("private\n")
    (runs / "day").mkdir()
    for allowed in (runs / "day/cart.result.md", shop / ".lonca/cart.md"):
        allowed.write_text("Done.\n")
        assert shown(allowed) == (str(allowed), [])
    (runs / "link.md").symlink_to(secret)
    (runs / "out").symlink_to(h)
    (runs / "alias.md").symlink_to(runs / "day/cart.result.md")
    (h / ".cache/ai-runs/garden/other.md").write_text("another project's\n")
    for refused in (secret, runs / "link.md", runs / "out/secret.md", runs / "alias.md", runs / "../../../secret.md", h / ".cache/ai-runs/garden/other.md"):
        path, problems = shown(refused)
        assert path is None and any("cart" in p and "report" in p for p in problems), (refused, path, problems)
    # A run folder with another name is the project's when `lane` registered a record there.
    elsewhere = h / ".cache/ai-runs/spring-sale/day"
    elsewhere.mkdir(parents=True)
    (elsewhere / "x.result.md").write_text("Done.\n")
    assert shown(elsewhere / "x.result.md")[0] is None
    (elsewhere / "x.result.md.lane.json").write_text(json.dumps({"name": "x", "project": str(shop), "result": str(elsewhere / "x.result.md")}))
    registry.remember(shop, "lane", elsewhere / "x.result.md.lane.json")
    assert shown(elsewhere / "x.result.md") == (str(elsewhere / "x.result.md"), [])
    shown(runs / "cart.result.md")

    # On a Mac launchd holds the times.
    agents = h / "Library/LaunchAgents"
    agents.mkdir(parents=True)
    import plistlib
    (agents / "dev.lonca.ai-cleanup.plist").write_bytes(plistlib.dumps({"StartCalendarInterval": [{"Hour": hour, "Minute": 15} for hour in (0, 6, 12, 18)]}))
    due = json.loads(run("lonca", "status", "--json", cwd=shop))["cleanup"]
    assert 0 < due - time.time() <= 6 * 3600 + 3600 and time.localtime(due)[3:5] in ((0, 15), (6, 15), (12, 15), (18, 15)), due   # an hour more: a clock change
    (agents / "dev.lonca.ai-cleanup.plist").write_text("<?xml version='1.0'?><plist><dict>")
    assert "shop" in problem(["cleanup time"])

    # What a lead wrote on its label cannot act on a terminal.
    terminals[0]["labels"]["lonca.does"] = "Release\x1b[2J \u202e2.1"
    (h / "hc.json").write_text(json.dumps({"terminals": terminals}))
    assert not any(c in run("lonca", "status", "--json", cwd=shop) for c in ("\x1b", "\\u001b", "\u202e"))

    # A source that fails is named; it never looks like "nothing there".
    (shop / ".lonca/tasks/9-broken.md").write_text("no header\n")
    (h / "export.json").write_text("not json")
    (h / "hc.json").write_text(json.dumps({"down": True}))
    data = json.loads(run("lonca", "status", "--json", "--all"))
    by_name = {p["name"]: p for p in data["projects"]}
    assert any("lanes" in p for p in data["problems"]) and any("leads" in p for p in data["problems"]), data["problems"]
    assert any("kanzo" in p for p in data["problems"]) and any("9-broken.md" in p for p in data["problems"]), data["problems"]
    assert by_name["shop"]["questions"] and by_name["shop"]["tasks"], "the sources that work are still there"

    (h / ".config/lonca").mkdir(parents=True)
    (h / ".config/lonca/config.toml").write_text('language = "tr"\n')
    assert json.loads(run("lonca", "status", "--json", "--all"))["language"] == "tr"

print("status json: ok")
