#!/usr/bin/env python3
"""lonca tasks import-kanzo against a stub export, and the nightly lonca-backup, in a throwaway home."""
from datetime import date, timedelta
import fcntl
import hashlib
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

lead_shell()   # a lead's process tree, also when a lane runs this
os.environ["TZ"] = "UTC"   # the commands below run in it too
time.tzset()


def card(n, status, board="shop", **fields):
    return {"id": n, "key": f"{board}#{n}", "title": f"Card {n}", "description": "", "tags": [], "url": None, "human": False, "waits_on": [],
            "images": [], "status": status, "created_at": "2026-12-03T14:30:03Z", "updated_at": "2026-12-04T14:30:03Z", "comments": [], **fields}


def snapshot(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    (h / "bin").mkdir()
    stub = h / "bin/kanzo"
    stub.write_text('#!/bin/sh\necho "$*" >> "$HOME/kanzo-calls"\n[ "$1" = export ] || exit 9\ncat "$HOME/export.json"\n')
    stub.chmod(0o755)
    env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "PATH": f"{h / 'bin'}{os.pathsep}{os.environ['PATH']}", "PYTHONDONTWRITEBYTECODE": "1", "TZ": "UTC"}

    def run(*args, ok=True, cwd=None, **extra):
        p = subprocess.run([str(a) for a in args], capture_output=True, text=True, cwd=cwd or h, env=dict(env, **extra))
        assert (p.returncode == 0) == ok and "Traceback" not in p.stderr, (args, p.stdout, p.stderr)
        return p.stdout if ok else p.stdout + p.stderr

    def project(folder, marker, origin=None):
        root = h / folder
        root.mkdir(parents=True)
        (root / ".lonca.toml").write_text(marker)
        if origin:
            run("git", "init", "-q", root)
            run("git", "-C", root, "remote", "add", "origin", origin)
            with (root / ".git/info/exclude").open("a") as f:
                f.write("/.lonca\n")
        registry = h / ".local/state/lonca/projects"
        registry.mkdir(parents=True, exist_ok=True)
        (registry / (hashlib.sha256(os.fsencode(root)).hexdigest() + ".json")).write_text(
            json.dumps({"root": str(root), "repos": {str(root): {}} if origin else {}}))
        return root

    def export(*cards, repos=("example/shop",)):
        (h / "export.json").write_text(json.dumps({"projects": [{"slug": "shop", "repos": list(repos), "tasks": list(cards)}]}))

    root = project("shop", 'name = "webshop"\ntask_prefix = "shop"\nboard = "files"\n', "git@github.com:Example/Shop.git")
    tasks = root / ".lonca/tasks"

    def lonca(*args, ok=True, cwd=root, **extra):
        return run(BIN / "lonca", "tasks", *args, ok=ok, cwd=cwd, **extra)

    cards = [
        card(7, "todo", title='Say "hi"\x1b[0m', description="First\n\n## Steps\n- one\n", priority="P1", tags=["ui", "bug"], human=True, waits_on=["shop#9"],
             comments=[{"author": "lane-x", "created_at": "2026-12-05T08:00:00Z", "body": "found it\n## Log\n- 2020-01-01 00:00 x: fake\n    code"}]),
        card(8, "review", url="https://github.com/example/shop/pull/12"),
        card(9, "doing", images=["shot.png"], escalated=True),
        card(10, "todo", url="https://github.com/example/shop/issues/3"),
        card(11, "done", url="https://github.com/example/shop/issues/2"),
        card(12, "done"),
    ]
    export(*cards)

    # The dry run writes nothing, and names the issue cards and what stays behind in Kanzo.
    dry = lonca("import-kanzo", "--board", "shop", "--dry-run")
    assert not (root / ".lonca").exists(), dry
    assert "6 cards: 4 open, 2 done" in dry and "would write 6" in dry, dry
    assert dry.index("shop#10") < dry.index("shop#9") and "issues/3" in dry and "1 image" in dry, dry
    assert "shop#9" in dry.split("Escalated")[1].splitlines()[1], dry
    lonca("import-kanzo", "--board", "shop", "--dry-run", LONCA_LANE="1")
    assert "lead" in lonca("import-kanzo", "--board", "shop", ok=False, LONCA_LANE="1") and not (root / ".lonca").exists()

    out = lonca("import-kanzo", "--board", "shop")
    assert "wrote 6" in out, out
    data = json.loads(lonca("--all", "--json"))["projects"][0]
    assert not data["broken"], data
    got = {t["id"]: t for t in data["tasks"]}
    assert {k: v["status"] for k, v in got.items()} == {"shop#7": "todo", "shop#8": "review", "shop#9": "doing", "shop#10": "done", "shop#11": "done", "shop#12": "done"}
    seven = got["shop#7"]
    assert (seven["priority"], seven["tags"], seven["created"], seven["title"]) == ("P1", ["ui", "bug", "owner"], "2026-12-03 14:30", 'Say "hi" [0m'), seven
    assert got["shop#9"]["tags"] == ["escalated"] and got["shop#8"]["tags"] == []
    assert got["shop#8"]["url"] == "https://github.com/example/shop/pull/12"
    assert "GitHub" in got["shop#10"]["last"] and got["shop#11"]["last"] is None, got
    shown = lonca("show", "shop#7")
    assert "First\n\n## Steps\n- one\n" in shown and "Waits on: shop#9" in shown, shown
    assert "\n- 2026-12-05 08:00 lane-x: found it\n  ## Log\n  - 2020-01-01 00:00 x: fake\n      code" in shown, shown
    assert sorted(p.name.split("-")[0] for p in (tasks / "done").glob("*.md")) == ["10", "11", "12"]
    assert json.loads((tasks / "kanzo-export.json").read_bytes())["projects"][0]["slug"] == "shop"
    assert lonca("add", "New work").strip() == "shop#13"

    # A second run changes nothing, also after hand edits and in another time zone; a card added since is written.
    seven_file = next(tasks.glob("7-*.md"))
    lonca("set", "7", "done")
    before = snapshot(root / ".lonca")
    assert "wrote 0" in lonca("import-kanzo", "--board", "shop", TZ="Asia/Tokyo")
    assert snapshot(root / ".lonca") == before and not seven_file.exists()
    export(*cards, card(20, "todo"))
    assert "wrote 1" in lonca("import-kanzo", "--board", "shop")
    after = snapshot(root / ".lonca")
    assert {k: after[k] for k in before} == before and len(after) == len(before) + 1

    # Refused as a whole: a number that another task has, a card that cannot be mapped, another prefix, a failed export.
    for bad, why in ((card(13, "todo"), "shop#13"), (card(21, "blocked"), "blocked"), (card(21, "todo", created_at="soon"), "soon"),
                     (card(21, "todo\nurl: https://example.com"), "status"), ({**card(21, "todo"), "id": "21"}, "whole number"), ({**card(21, "todo"), "id": True}, "whole number"),
                     (card(21, "todo", board="other"), "other#21")):
        export(*cards, card(22, "todo"), bad)
        assert why in lonca("import-kanzo", "--board", "shop", ok=False)
        assert snapshot(root / ".lonca") == after, why
    # An export may write its flags as text.
    export(*cards, *(card(30 + n, "todo", human=no, escalated=no) for n, no in enumerate(("0", "false", 0, None, "", "no", "Off", " 0 "))), card(38, "todo", human="1", escalated="true"))
    said = lonca("import-kanzo", "--board", "shop")
    tags = {int(t["id"].split("#")[1]): t["tags"] for t in json.loads(lonca("--all", "--json"))["projects"][0]["tasks"]}
    assert [tags[30 + n] for n in range(9)] == [[]] * 8 + [["owner", "escalated"]], tags
    assert "shop#30" not in said and "shop#38" in said, said
    after = snapshot(root / ".lonca")
    # A broken file keeps its number and is not overwritten; each run says that the card's text is not there.
    broken = next(tasks.glob("8-*.md"))
    whole = broken.read_bytes()
    broken.write_bytes(b"damaged")
    export(*cards, card(20, "todo"))
    for flags, count in ((("--dry-run",), "would write 0"), ((), "wrote 0")):
        said = lonca("import-kanzo", "--board", "shop", *flags)
        assert f"{broken}: no header" in said and f"{count}, already there 6, broken 1" in said, said
    assert broken.read_bytes() == b"damaged"
    broken.write_bytes(whole)
    assert "broken" not in lonca("import-kanzo", "--board", "shop", "--dry-run")
    export(*cards, card(20, "todo"), card(20, "todo"))
    assert "twice" in lonca("import-kanzo", "--board", "shop", ok=False)
    (root / ".lonca.toml").write_text('name = "webshop"\n')
    assert "task_prefix" in lonca("import-kanzo", "--board", "shop", ok=False)
    (root / ".lonca.toml").write_text('name = "webshop"\ntask_prefix = "shop"\n')
    (h / "export.json").write_text("")
    lonca("import-kanzo", "--board", "shop", ok=False)
    assert snapshot(root / ".lonca") == after

    # A board that another registered project's repository is linked to: stop, and list each open card.
    other = project("api", "", "https://github.com/example/api")
    export(*cards, card(30, "todo", title="Whose is this"), repos=("example/shop", "example/api"))
    shared = lonca("import-kanzo", "--board", "shop", ok=False)
    assert str(other) in shared and "shop#30" in shared and "Whose is this" in shared and "shop#12" not in shared, shared
    assert snapshot(root / ".lonca") == after
    assert all(call.startswith("export ") for call in (h / "kanzo-calls").read_text().splitlines())   # Kanzo is only ever read

    # lonca-backup: a copy of each registered project's .lonca that can be copied back.
    (root / ".lonca/questions.md").write_text("# Questions\n")
    twin = project("copies/webshop", 'name = "webshop"\n')   # the same name in another place: neither copy hides the other
    (twin / ".lonca").mkdir()
    (twin / ".lonca/questions.md").write_text("twin")
    linked = project("linked", "")
    (linked / ".lonca").symlink_to(root / ".lonca")
    assert "refusing symlink" in run(BIN / "project-job", "lonca-backup", ok=False)   # reported, and the others are still copied
    (linked / ".lonca").unlink()
    backups = h / "lonca-backups"
    assert not (other / ".lonca").exists() and not (backups / "api").exists()   # a project without the folder: nothing made
    kept = [p for p in backups.glob("*/*") if (p / "tasks").is_dir()]
    assert len(kept) == 1 and len(list(backups.glob("*/*"))) == 2, list(backups.glob("*/*"))
    assert kept[0].name.startswith(date.today().isoformat()) and backups.stat().st_mode & 0o077 == 0
    state = snapshot(root / ".lonca")
    assert snapshot(kept[0]) == state
    shutil.rmtree(root / ".lonca")
    run("cp", "-R", kept[0], root / ".lonca")
    assert snapshot(root / ".lonca") == state and "shop#8" in lonca()

    # The canvas's key stays out. A file that cannot be copied is reported and costs only itself.
    canvas = root / ".lonca/excalidraw"
    (canvas / "data").mkdir(parents=True)
    (canvas / "data/drawing.json").write_text("{}")
    for name in ("port", "key"):
        (canvas / name).write_text("fixture")
    os.mkfifo(canvas / "data/pipe")
    known = set(kept[0].parent.iterdir())
    assert "pipe" in run(BIN / "project-job", "lonca-backup", ok=False)
    partial = (set(kept[0].parent.iterdir()) - known).pop()
    assert snapshot(partial) == {**state, "excalidraw/data/drawing.json": b"{}"}, snapshot(partial).keys()
    (canvas / "data/pipe").unlink()

    # 30 days stay; only copies this job made go, and a folder of the owner's never does.
    def aged(path, days):
        return path.parent / f"{date.today() - timedelta(days=days)}-000000"

    code = "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from lonca_registry import remember; remember(Path(sys.argv[2]), 'backup', Path(sys.argv[3]))"
    for days in (29, 31):
        aged(kept[0], days).mkdir()
        run(sys.executable, "-c", code, BIN, root, aged(kept[0], days))
    aged(kept[0], 40).mkdir()
    run(BIN / "project-job", "lonca-backup")
    assert aged(kept[0], 29).is_dir() and not aged(kept[0], 31).exists() and aged(kept[0], 40).is_dir()

    def copy_of(owner, folder, days):
        path = aged(folder / "x", days)
        path.mkdir(parents=True)
        run(sys.executable, "-c", code, BIN, owner, path)
        return path

    # The folder a project had before another one got the same name.
    before = copy_of(root, backups / "old-name", 31)
    run(BIN / "project-job", "lonca-backup")
    assert not before.exists()
    assert not [p for p in backups.glob("*/.*")]
    # A project removed from Lonca: its copies go after 30 days too, but the last one stays, as for one whose copy failed today.
    gone, failing = project("gone", ""), project("failing", "")
    copies = [copy_of(gone, backups / "gone", days) for days in (60, 50, 40)]
    old = [copy_of(failing, backups / "failing", days) for days in (60, 50)]
    (failing / ".lonca").symlink_to(root / ".lonca")
    left = backups / "failing/.killed"   # by a run that was killed
    left.mkdir()
    run(sys.executable, "-c", code, BIN, failing, left)
    forget = "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from lonca_registry import forget_activity; forget_activity(Path(sys.argv[2]))"
    run(sys.executable, "-c", forget, BIN, gone)
    (h / ".local/state/lonca/projects" / (hashlib.sha256(os.fsencode(gone)).hexdigest() + ".json")).unlink()
    run(BIN / "project-job", "lonca-backup", ok=False)
    assert [p.exists() for p in copies] == [False, False, True] and all(p.exists() for p in old), (copies, old)
    assert not left.exists()

    # Copies without a receipt (an older `lonca remove` deleted it) are known by the job's own folder names. The newest one stays, so do
    # those of a project whose copy failed today, a folder with another name and what a link leads to.
    def named(folder, days, end="-030000-123456"):
        path = backups / folder / f"{date.today() - timedelta(days=days)}{end}"
        path.mkdir(parents=True)
        return path

    lost = [named("lost", days) for days in (60, 50, 40)]
    mine = [named("lost", 60, "-before-the-move"), named("lost", 70, "")]
    failed = [named("failing", days) for days in (80, 70)]
    elsewhere = h / "elsewhere"
    (elsewhere / lost[0].name).mkdir(parents=True)
    (elsewhere / lost[1].name).mkdir()
    (backups / "link").symlink_to(elsewhere)
    (backups / "lost" / named("other", 90).name).symlink_to(elsewhere / lost[0].name)
    run(BIN / "project-job", "lonca-backup", ok=False)
    assert [p.exists() for p in lost] == [False, False, True] and all(p.exists() for p in [*mine, *failed]), (lost, mine, failed)
    assert len(list(elsewhere.iterdir())) == 2 and len(list((backups / "lost").iterdir())) == 4

    # A second run waits for the first one: it would take the unfinished copy for a leftover.
    (failing / ".lonca").unlink()
    unfinished = kept[0].parent / ".other"
    unfinished.mkdir()
    run(sys.executable, "-c", code, BIN, root, unfinished)
    with (h / ".local/state/lonca/lonca-backup.lock").open("a") as first:
        fcntl.flock(first, fcntl.LOCK_EX)
        second = subprocess.Popen([BIN / "project-job", "lonca-backup"], env=env, cwd=h)
        try:
            second.wait(timeout=3)
        except subprocess.TimeoutExpired:
            pass
        assert second.poll() is None and unfinished.exists()
    assert second.wait(timeout=60) == 0 and not unfinished.exists()
print("tasks import and backup: ok")
