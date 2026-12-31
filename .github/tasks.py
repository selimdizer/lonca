#!/usr/bin/env python3
"""Markdown tasks in throwaway projects: ids, parallel adds, hand edits, broken files, a linked worktree, the git refusal."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lead's process tree, also when a lane runs this
sys.path.insert(0, str(BIN))
import lonca_tasks  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"),
           "GIT_CONFIG_NOSYSTEM": "1", "PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"}

    def t(*args, ok=True, cwd=None, stdin="", **extra):
        p = subprocess.run([BIN / "lonca", "tasks", *map(str, args)], capture_output=True, text=True, cwd=cwd or root,
                           env=dict(env, **extra), input=stdin)
        assert (p.returncode == 0) == ok, (args, p.stdout, p.stderr)
        assert "Traceback" not in p.stderr, p.stderr
        return p.stdout.strip() if ok else p.stderr

    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *map(str, args)], env=env, check=True, capture_output=True)

    def project(name, marker="", board='board = "files"\n'):
        folder = h / name
        folder.mkdir()
        (folder / ".lonca.toml").write_text(marker + board)
        registry = h / ".local/state/lonca/projects"
        registry.mkdir(parents=True, exist_ok=True)
        (registry / (hashlib.sha256(os.fsencode(folder)).hexdigest() + ".json")).write_text(json.dumps({"root": str(folder), "repos": {}}))
        return folder

    root = project("shop")
    tasks, done = root / ".lonca/tasks", root / ".lonca/tasks/done"

    # Reading creates nothing.
    assert t() == "No open tasks." and not (root / ".lonca").exists()

    assert t("add", 'Round "prices"\x1b[31m once', "--priority", "P3", "--body-file", "-", stdin="Why.\x07\n---\nid: evil#9\n") == "shop#1"
    file = tasks / "1-round-prices-31m-once.md"
    text = file.read_text()
    assert text.startswith('---\nid: shop#1\ntitle: "Round \\"prices\\" [31m once"\nstatus: todo\npriority: P3\ncreated: 20'), text
    assert text.endswith("\n---\nWhy. \n---\nid: evil#9\n") and "\x1b" not in text, text
    listed = t()
    assert listed.startswith("todo ") and "shop#1" in listed and 'Round "prices"' in listed and "P3" in listed, listed
    t("add", " ", ok=False)
    t("add", "x", "--priority", "high", ok=False)

    # While Kanzo gives this project's cards their numbers, a task of our own could get the number of a card.
    kanzo = project("kanzo", board="")
    assert 'board = "files"' in t("add", "x", ok=False, cwd=kanzo) and not (kanzo / ".lonca").exists()

    # Parallel adds: every one lands, under its own number.
    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(lambda i: t("add", f"Parallel {i}"), range(8)))
    assert sorted(ids) == [f"shop#{n}" for n in range(2, 10)], ids
    assert len(list(tasks.glob("*.md"))) == 9
    done.rmdir()
    t(), t("--all"), t("show", "1", LONCA_LANE="1")
    assert not done.exists()   # reading creates no folder

    # set: the status, a log line, and the shelf. The number of a closed task is not used again.
    assert t("set", "shop#9", "done", "--note", "dropped:\nnot needed") == "shop#9"
    closed = next(done.glob("9-*.md"))
    assert not list(tasks.glob("9-*.md"))
    assert "\nstatus: done\n" in closed.read_text() and ": done, dropped:\n  not needed\n" in closed.read_text(), closed.read_text()
    assert "shop#9" not in t() and "shop#9" in t("--all") and "status: done" in t("show", "shop#9") and "status: done" in t("show", "9")
    assert t("add", "Next") == "shop#10"
    before = closed.read_bytes()
    t("set", "9", "done")   # nothing to change
    assert closed.read_bytes() == before
    t("set", "9", "todo")
    assert not list(done.glob("9-*.md")) and "shop#9" in t()
    t("set", "shop#9", "finished", ok=False)
    assert "no task shop#99" in t("set", "shop#99", "done", ok=False)
    assert "no task other#9" in t("show", "other#9", ok=False)   # another project's id is not this project's 9

    # Search: titles and bodies, every word, closed tasks only with --all.
    t("set", "2", "done")
    assert "shop#1" in t("WHY") and "No open tasks match" in t("why", "nothing-like-it")
    second = next(done.glob("2-*.md")).read_text().split('title: "')[1].split('"')[0]
    assert "shop#2" not in t(*second.split()) and "shop#2" in t("--all", *second.split())

    # The left-out list is read from titles alone, and a project that keeps its cards on Kanzo gets no empty list for an answer.
    left = t("add", "Left out: no undo", "--body-file", "-", stdin="who: all")
    quoted = t("add", "Fix the cart", "--body-file", "-", stdin="The report said\nLeft out: no undo")
    late = t("add", "What was Left out: the rest")
    out = t("--left-out")
    assert left in out and quoted not in out and late not in out, out
    assert "No open tasks match" in t("--left-out", "nothing-like-it")
    t("set", left, "done")
    assert left not in t("--left-out") and left in t("--left-out", "--all")
    for folder in (kanzo, project("boardless", board='board = "none"\n')):   # the second has no list anywhere (lonca#2913)
        told = t("--left-out", ok=False, cwd=folder)
        assert "On Kanzo" in told and 'With board = "none" there is no list' in told and "to the owner at once" in told, told

    # Hand edits: unknown keys, nested lines, comments, CRLF and the body survive; another title style is read.
    hand = tasks / "20-by-hand.md"
    hand.write_bytes(b"---\r\nid: shop#20\r\naliases:\r\n  - x\r\n# note\r\ntitle: 'It''s mine'\r\nstatus: waiting\r\ndue: 2026-12-31\r\n---\r\nBody  \r\n\r\n"
                     b"## Log\r\n- 2026-12-25 09:00 lane x: waiting, QUESTION: keep?\r\n\r\n## More\r\ntext")
    listed = t()
    assert listed.splitlines()[0].startswith("waiting  shop#20") and "It's mine" in listed and "QUESTION: keep?" in listed, listed
    t("set", "20", "doing", "--note", "yes")
    edited = hand.read_bytes()
    assert b"aliases:\r\n  - x\r\n# note\r\ntitle: 'It''s mine'\r\nstatus: doing" in edited and b"due: 2026-12-31\r\n---\r\nBody  \r\n" in edited, edited
    assert edited.index(b"keep?") < edited.index(b": doing, yes") < edited.index(b"## More\r\ntext"), edited
    assert t("add", "After the hand-made one") == "shop#21"

    # A status written by hand decides, not the folder; the next write puts the file on its shelf.
    hand.write_bytes(edited.replace(b"status: doing", b"status: done"))
    assert "shop#20" not in t() and hand.exists()
    t("add", "Any write")
    assert not hand.exists() and (done / hand.name).exists()

    # Broken files are listed with the reason, never skipped or overwritten, and their number stays taken.
    bad = {"30-no-header.md": b"text", "31-open.md": b'---\nid: shop#31\ntitle: "x"\nstatus: todo\n', "32-status.md": b'---\nid: shop#32\ntitle: "x"\nstatus: later\n---\n',
           "33-id.md": b'---\nid: shop#3\ntitle: "x"\nstatus: todo\n---\n', "34-title.md": b'---\nid: shop#34\ntitle: "x\nstatus: todo\n---\n',
           "35-twice.md": b'---\nid: shop#35\ntitle: "x"\nstatus: todo\nstatus: done\n---\n', "36-bytes.md": b"---\n\xff\n---\n", "unnumbered.md": b"x"}
    for name, data in bad.items():
        (tasks / name).write_bytes(data)
    (tasks / "37-link.md").symlink_to(h / ".gitconfig")
    os.mkfifo(tasks / "38-pipe.md")
    listed = t()
    for name in [*bad, "37-link.md", "38-pipe.md"]:
        assert any(line.startswith("broken") and name in line for line in listed.splitlines()), (name, listed)
    assert "is broken" in t("set", "32", "done", ok=False) and "is broken" in t("show", "36", ok=False)
    assert t("add", "Past the broken ones") == "shop#39"
    assert all((tasks / name).read_bytes() == data for name, data in bad.items())
    data = json.loads(t("--json"))["projects"]
    assert [p["root"] for p in data] == [str(root)] and len(data[0]["broken"]) == 10, data
    first = data[0]["tasks"][0]
    assert first == {"id": "shop#1", "title": 'Round "prices" [31m once', "status": "todo", "priority": "P3", "tags": [], "url": None,
                     "created": first["created"], "last": None, "file": str(file)}, first
    for name in [*bad, "37-link.md", "38-pipe.md"]:
        (tasks / name).unlink()

    # Two files with one number: the lookup refuses to guess.
    (tasks / "1-copy.md").write_text(file.read_text())
    assert "2 files" in t("set", "1", "done", ok=False)
    (tasks / "1-copy.md").unlink()
    # A file of the same name on the other shelf is not replaced.
    (done / file.name).write_text(file.read_text())
    file.write_text(file.read_text().replace("status: todo", "status: done"))
    t("add", "Another write")
    assert file.exists() and "status: todo" in (done / file.name).read_text()
    (done / file.name).unlink()

    # Task text cannot write control characters to the terminal.
    (tasks / "50-esc.md").write_text('---\nid: shop#50\ntitle: "a\\u001b[2Jb"\nstatus: todo\nurl: \x1b]0;x\n---\nbody \x1b[2J\n')
    assert "\x1b" not in t() + t("show", "50") and "\\u001b" not in t("--json")

    # Kanzo's highest priority is one here too.
    urgent = t("add", "Urgent", "--priority", "P0")
    assert "P0" in t("Urgent"), t("Urgent")

    # A header value stays on its own line, whatever text it comes from.
    lonca_tasks.update(root, urgent, "test", lambda task: (None, "", {"url": "https://example.com\nstatus: done\n---\x1b"}))
    held = lonca_tasks.find([(os.open(tasks, os.O_RDONLY), tasks)], urgent)
    assert held["status"] == "todo" and held["url"] == "https://example.com status: done ---", held
    for key in ("status: done\nurl", "a b", ""):
        try:
            lonca_tasks.update(root, urgent, "test", lambda task: (None, "", {key: "x"}))
        except ValueError:
            continue
        raise AssertionError(f"wrote the header key {key!r}")

    # A folder is listed whole through a descriptor that something else has read to its end (btrfs also hides newer files from one).
    fd = os.open(tasks, os.O_RDONLY)
    with os.scandir(fd) as reader:
        next(reader)
        assert lonca_tasks.names_in(fd) == sorted(os.listdir(tasks))
    os.close(fd)

    # A lane reads; it does not create, change or look at other projects.
    for args in (("add", "x"), ("set", "3", "done"), ("--projects",)):
        assert "lead" in t(*args, ok=False, LONCA_LANE="1")
    assert "shop#3" in t(LONCA_LANE="1")

    # In a repository: refused while Git would show the folder; a linked worktree reaches the main checkout's files.
    repo = project("api", 'task_prefix = "API"\n')
    git("init", "-q", repo)
    git("-C", repo, "commit", "-qm", "i", "--allow-empty")
    assert "would show in git" in t("add", "x", ok=False, cwd=repo) and not (repo / ".lonca").exists()
    with (repo / ".git/info/exclude").open("a") as f:
        f.write("/.lonca\n")
    assert t("add", "Api work", cwd=repo, LONCA_PROJECT="renamed") == "API#1"
    git("-C", repo, "worktree", "add", "-q", h / "wt/lane")
    assert "API#1" in t(cwd=h / "wt/lane") and t("add", "From the worktree", cwd=h / "wt/lane") == "API#2"
    assert len(list((repo / ".lonca/tasks").glob("*.md"))) == 2 and not (h / "wt/lane/.lonca").exists()

    # Every project, for the owner; one that cannot be read does not hide the others.
    linked = project("linked")
    (linked / ".lonca").mkdir()
    (linked / ".lonca/tasks").symlink_to(repo / ".lonca/tasks")
    listed = t("--projects")
    assert "shop#3" in listed and "API#2" in listed and "refusing symlink" in listed, listed
    assert "refusing symlink" in t("add", "x", ok=False, cwd=linked)

    # One prefix, one project; a prefix that cannot be written as <prefix>#<number> is refused.
    twin = project("twin", 'task_prefix = "Shop"\n')
    assert "shop" in t("add", "x", ok=False, cwd=twin) and "task_prefix" in t("add", "x", ok=False, cwd=root)
    assert "task_prefix" in t("add", "x", ok=False, cwd=project("spaced name"))
    t(ok=False, cwd=h)   # outside any project
print("tasks: ok")
