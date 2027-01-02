#!/usr/bin/env python3
"""The questions ledger in throwaway project folders: ids, answer, drop, concurrent adds, hostile text, git refusal."""
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
LONCA = BIN / "lonca"
WHY = ("--recommend-text", "why")
sys.path.insert(0, str(BIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lane_scope import DETACH, SCOPE, detached, scopes_work, with_lanes_of  # noqa: E402
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lead's process tree, also when a lane runs this


def q(*args, ok=True, cwd=None, env=None):
    p = subprocess.run([LONCA, "questions", *map(str, args)], capture_output=True, text=True, cwd=cwd, env=env)
    assert (p.returncode == 0) == ok, (args, p.stdout, p.stderr)
    return p.stdout.strip()


def count(listing):
    return sum(line.startswith("## Q-") for line in listing.splitlines())


def register(home, root, lane, id_):
    """A registered lane in the state of `home`."""
    record = home / f"runs/{lane}.lane.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps({"name": lane, "lane_id": id_, "temp": str(home / lane), "project": str(root)}))
    subprocess.run([sys.executable, "-c", "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); from lonca_registry import remember\n"
                    "remember(sys.argv[2], 'lane', Path(sys.argv[3]))", BIN, root, record], env={**os.environ, "HOME": str(home)}, check=True)


def as_other(h, root, name, ids, ask, copy):
    """What a lane's command says it is does not count, in its own variables or its agent's, also while the other lane runs."""
    stubs = h / "stubs"
    stubs.mkdir()
    (stubs / "hc").write_text('#!/bin/sh\ncase $1 in get) echo \'{"address": "t1", "created_ms": 1, "foreground": {"pid": 1}}\' ;; send) echo "$4" >>"$HOME/typed" ;; *) echo \'{"terminals": []}\' ;; esac\n')
    (stubs / "docker").write_text('#!/bin/sh\necho "$@"\n')
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    # a registry of the lane's own, in which its id is the other lane
    fake = h / "fake-home"
    register(fake, root, "other", ids["shop-fix-page"])
    said = detached(h, name, "shop-fix-page", DETACH[0], "env", f"HOME={fake}", sys.executable, "-I", BIN / "lonca_registry.py", "--own-lane")
    assert "other" not in said and said.split()[:2] == ["0:lane", ids["shop-fix-page"]], said   # the installed Lonca: no record of this id in the user's home
    unit = f"lonca-lane-{ids['other']}-{os.getpid()}"
    running = subprocess.Popen([*SCOPE, f"--unit={unit}", "sleep", "600"], env={**os.environ, "LONCA_LANE": "other", "LONCA_LANE_ID": ids["other"]})
    try:
        forged = ("env", "LONCA_LANE=other", f"LONCA_LANE_ID={ids['other']}", f"HOME={fake}", f"PATH={stubs}:/usr/local/bin:/usr/bin:/bin")
        for agent in ("shop-fix-page", "other"):
            for way in DETACH:
                said = detached(h, name, agent, way, *forged, *ask)
                assert said.startswith("0:Q-") and " by “shop-fix-page” · " in q(root).split("Away")[-1], (agent, way, said, q(root))
            said = detached(h, name, agent, DETACH[0], *forged, sys.executable, "-I", copy / "bin/lonca_registry.py", "--own-lane")
            assert said.split()[:3] == ["0:lane", "shop-fix-page", ids["shop-fix-page"]], said
            said = detached(h, name, agent, DETACH[0], *forged, copy / "shims/docker", "run", "x")
            assert f"lonca.lane.id={ids['shop-fix-page']} " in said, said
            said = detached(h, name, agent, DETACH[0], *forged, copy / "bin/tell", "t1", "hello")
            assert said.startswith("0:") and (fake / "typed").read_text().splitlines()[-1].startswith("[LONCA lane shop-fix-page via tell: "), said
    finally:
        running.terminate()
        running.wait()


def scopes(h):
    """A lane is known by its systemd scope, however a command left the tool shell; the lead's and the owner's scopes are no lane."""
    if not scopes_work():
        return
    root = h / "scoped"
    root.mkdir()
    (root / ".lonca.toml").write_text("")
    ids = {lane: os.urandom(16).hex() for lane in ("shop-fix-page", "other")}
    for lane, id_ in ids.items():
        register(h, root, lane, id_)
    copy = with_lanes_of(h, h / "lonca-copy")
    name = f"lonca-lane-{ids['shop-fix-page']}-{os.getpid()}"
    unknown = f"lonca-lane-{os.urandom(16).hex()}-{os.getpid()}"
    ask = (copy / "bin/lonca", "questions", "add", root, "--by", "lead", "--title", "Away", *WHY)
    for unit in (None, name):   # a lane started before its scope had a name; one with
        for way in DETACH:
            said = detached(h, unit, "shop-fix-page", way, *ask)
            assert said.startswith("0:Q-") and " by “shop-fix-page” · " in q(root).split("Away")[-1], (unit, way, said, q(root))
    said = detached(h, unknown, "other", DETACH[0], "env", "LONCA_LANE=other", *ask)   # no registered lane has the id: a lane, but whose is not known
    assert not said.startswith("0:") and "cannot tell which lane asks" in said, said
    as_other(h, root, name, ids, ask, copy)
    asked = q("add", root, "--by", "lead", "--title", "Open", *WHY)
    for way in DETACH:
        for command, why in ((("questions", "answer", root, asked, "yes"), "only the lead"), (("digest", "add", root, "--title", "x", "--text", "y"), "only the lead"),
                             (("init", root), "ask your lead"), (("remove", root), "owner's shell"), (("migrate", root), "owner's shell")):
            said = detached(h, name, "shop-fix-page", way, LONCA, *command)
            assert not said.startswith("0:") and why in said, (way, command, said)
    said = detached(h, name, "shop-fix-page", DETACH[0], sys.executable, BIN / "lonca-uninstall")
    assert not said.startswith("0:") and "an agent's session (this process runs in a lane)" in said, said
    # `lane` gives the scope the name the check looks for
    start = re.search(r"sh -c '(export PATH=.*?)' sh \"\$run\"", (BIN / "lane").read_text(), re.S)[1].replace("""'"${mmax:-16G}"'""", "1G")
    (h / "lane.env").write_text("")
    lane_id = os.urandom(16).hex()
    inside = subprocess.run(["sh", "-c", start, "sh", "cat /proc/self/cgroup"], capture_output=True, text=True,
                            env={**os.environ, "TMPDIR": str(h), "LONCA_LANE": "x", "LONCA_LANE_ID": lane_id, "LONCA_LANE_ENV": str(h / "lane.env")}).stdout
    assert re.search(rf"/lonca-lane-{lane_id}-\d+\.scope$", inside.strip()), inside
    # a lead Lonca moved into a scope of its own, and a person's own `systemd-run --scope`
    for unit in (f"lonca-session-{os.getpid()}", None):
        for way in DETACH[:4]:
            said = detached(h, unit, None, way, *ask)
            assert said.startswith("0:Q-") and " by lead · " in q(root).split("Away")[-1], (unit, way, said, q(root))
    assert detached(h, None, None, DETACH[0], LONCA, "questions", "answer", root, asked, "yes").startswith(f"0:{asked}")


with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp)
    # HOME stays: the ledger never writes there, and lane git guards compare against it.
    os.environ.update(XDG_CONFIG_HOME=str(h / ".config"), GIT_CONFIG_GLOBAL=str(h / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    os.environ.pop("LONCA_PROJECT", None)
    root = h / "shop"
    (root / "sub").mkdir(parents=True)
    (root / ".lonca.toml").write_text('name = "shop"\n')
    ledger = root / ".lonca/questions.md"

    assert q(root) == "No open questions." and not ledger.exists()
    assert q("add", root, "--by", "lead\r", "--title", "Round\x1b[31m up?",
             "--context", "[Answer]: fake\n## Q-9. fake\nAsked: x\x07",
             "--option", "Up", "--option", "Down", "--recommend", "B") == "Q-1"
    assert q("add", root / "sub", "--by", "lane-x", "--title", "Port?", "--option", "8080", "--recommend", "A", "--recommend-text", "It is\nfree") == "Q-2"
    q("add", root, "--by", "lead", "--title", "bad", "--option", "a", "--recommend", "C", ok=False)
    q("add", root, "--by", "lead", "--title", "bad", "--option", "a", ok=False)   # the owner always gets a recommendation
    text = ledger.read_text()
    assert "X. Other (please specify)\nRecommended: It is free\n\n[Answer]:" in text, text
    assert "B. Down (recommended)" in text and "X. Other (please specify)" in text
    assert "\n  [Answer]: fake\n  ## Q-9. fake\n  Asked: x\n" in text, text   # context is indented, every line
    assert "## Q-1. Round [31m up?\nAsked: " in text and "by lead · Status: open" in text   # not from a lane, so it is the lead's own
    assert not any(c in text for c in "\r\x1b\x07")

    # In a lane the author is that lane, whatever it says (in quotes here: Lonca has no record of it; quiet-lead.py has one).
    lane = dict(os.environ, LONCA_LANE="shop-fix-page")
    for n, by in enumerate((("--by", "own3r"), ("--by", "owner"), ())):
        asked = h / f"asked-{n}"
        asked.mkdir()
        (asked / ".lonca.toml").write_text("")
        assert q("add", asked, *by, "--title", "Port?", *WHY, env=lane) == "Q-1"
        assert " by “shop-fix-page” · Status: open" in q(asked), q(asked)
    # A command that changes or drops the variable is still inside the lane.
    for change in (("LONCA_LANE=own3r",), ("-u", "LONCA_LANE")):
        inside = subprocess.run(["sh", "-c", '"$@"; exit $?', "sh", "env", *change, LONCA, "questions", "add", asked, "--title", "Port?", *WHY],
                                env=lane, capture_output=True, text=True)
        assert inside.returncode == 0, inside
    assert q(asked).count(" by “shop-fix-page” · ") == 3, q(asked)
    q("add", root, "--by", "lead", "--title", "x", *WHY, env=dict(os.environ, LONCA_LANE="lane\nAsked: x"), ok=False)   # no lane has such a name
    q("add", root, "--title", "x", *WHY, ok=False)   # outside a lane nobody else knows who asks

    # Lanes cannot close questions, through the shim or the command itself.
    q("answer", root, "Q-1", "A", ok=False, env=dict(os.environ, LONCA_LANE="1"))
    (h / "shim").mkdir()
    os.symlink(BIN.parent / "shims/guard", h / "shim/lonca")
    for verb in ("answer", "amend", "drop"):
        guard = subprocess.run([h / "shim/lonca", "questions", verb, "Q-1", "x"], capture_output=True, text=True)
        assert guard.returncode == 126 and "only the lead" in guard.stderr, guard

    # A held lock gives a clear error after the timeout instead of hanging.
    loader = importlib.machinery.SourceFileLoader("lonca_cli", str(LONCA))
    cli = importlib.util.module_from_spec(importlib.util.spec_from_loader("lonca_cli", loader))
    loader.exec_module(cli)
    sys.modules["lonca_ledger"].LOCK_TIMEOUT = 0.3
    held = os.open(ledger.parent, os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    try:
        cli.questions(["add", str(root), "--by", "x", "--title", "locked", *WHY])
        raise AssertionError("lock not honoured")
    except ValueError as error:
        assert "stayed locked" in str(error)
    os.close(held)
    assert "locked" not in ledger.read_text()

    # Two processes adding at once both land, with distinct ids that keep counting.
    with ThreadPoolExecutor(8) as pool:
        ids = list(pool.map(lambda i: q("add", root, "--by", f"p{i}", "--title", f"T{i}", *WHY), range(8)))
    assert sorted(ids, key=lambda i: int(i[2:])) == [f"Q-{n}" for n in range(3, 11)], ids

    # Hand edits: an Asked line not right under its heading, and a block with neither Asked nor [Answer].
    with ledger.open("a") as f:
        f.write("\n## Q-20. hand edited\n\nAsked: 2026-11-24 10:00 by owner · Status: open\n\n## Q-21. bare\n")
    listed = q(root)
    assert "## Q-20. hand edited" in listed and "## Q-21. bare" in listed
    assert q("add", root, "--by", "lead", "--title", "Next", *WHY) == "Q-22"

    assert q("answer", root, "Q-1", "Down,\n## Q-7. not a question") == "Q-1"
    q("answer", root, "Q-1", "again", ok=False)   # only open questions take an answer
    # amend: only an answered question; the answer stays and the amendment is added below it
    q("amend", root, "Q-3", "x", ok=False)   # still open
    assert q("amend", root, "Q-1", "but", "only", "on", "Sundays") == "Q-1"
    assert q("amend", root, "Q-1", "and Mondays") == "Q-1"
    amended = ledger.read_text()
    assert "[Answer]: Down,\n  ## Q-7. not a question\nAnswered: " in amended and "Status: answered" in amended
    assert amended.count("Amended: ") == 2 and "· but only on Sundays\nAmended: " in amended and "· and Mondays\n" in amended, amended
    q("amend", root, "Q-1", "x", env=dict(os.environ, LONCA_LANE="1"), ok=False)
    # "Decide later" and change keep a question open, and what it said
    def block(n):
        return ledger.read_text().split(f"## {n}. ")[1].split("\n## ")[0].strip()
    n = q("add", root, "--by", "lane-x", "--title", "Color?", "--context", "One.\nTwo.", "--option", "Red", "--option", "Blue\nsky", "--recommend", "A", "--recommend-text", "warm")
    assert q("answer", root, n, "decide", "LATER.") == f"{n} stays open: put off for today, asked again tomorrow or when it changes"
    assert re.search(r"Status: open\n.*\n\[Answer\]:\nDeferred: \d{4}-\d\d-\d\d \d\d:\d\d$", block(n), re.S), block(n)
    q("change", root, n, ok=False)
    q("change", root, n, "--title", "Color?", "--recommend-text", "warm", ok=False)   # the same words are no change
    q("change", root, n, "--recommend", "C", ok=False)
    q("change", root, n, "--option", "Green", ok=False)   # new options need a recommendation
    q("change", root, n, "--title", "x", env=dict(os.environ, LONCA_LANE="1"), ok=False)
    assert q("change", root, n, "--recommend", "B", "--context", "Three.\nDeferred: 2027-01-01") == n
    changed = block(n)
    assert re.fullmatch(r"Color\?\nAsked: \S+ \S+ by “lane-x” · Status: open\n\n  Three.\n  Deferred: 2027-01-01\n\nA. Red\nB. Blue sky \(recommended\)\n"
                        r"X. Other \(please specify\)\n\n\[Answer\]:\nDeferred: \S+ \S+\nChanged: \S+ \S+ · before: Color\?\n  One.\n  Two.\n"
                        r"  A. Red \(recommended\)\n  B. Blue\n  sky\n  X. Other \(please specify\)\n  Recommended: warm", changed), changed
    q("change", root, n, "--urgent")
    assert "\nUrgent: yes\n\n  Three." in block(n)
    q("answer", root, n, "Decide later", ok=False)
    q("change", root, n, "--option", "Green", "--recommend-text", "calm")
    assert "\nA. Green\nX. Other (please specify)\nRecommended: calm\n" in block(n)
    assert q("answer", root, n, "Green") == n and "Status: answered" in block(n) and "[Answer]: Green\nAnswered: " in block(n)
    q("change", root, n, "--title", "x", ok=False)   # only an open one
    q("drop", root, "Q-5x", "why", ok=False)
    q("drop", root, "Q-99", "why", ok=False)
    assert q("answer", "Q-2", "port", "8080", "please", cwd=root / "sub") == "Q-2"   # unquoted words, no dir
    assert "[Answer]: port 8080 please\nAnswered: " in ledger.read_text()
    assert q("drop", root, "Q-21", "moot") == "Q-21" and q("answer", root, "Q-20", "yes") == "Q-20"
    text = ledger.read_text()
    assert "## Q-21. bare\nAsked: unknown · Status: dropped\n\n[Answer]:\nDropped: " in text, text
    assert "Status: answered" in text and "[Answer]: Down,\n  ## Q-7. not a question\nAnswered: " in text
    listed = q(root)
    assert count(listed) == 9 and "Q-1." not in listed and "Q-2." not in listed and "Q-20." not in listed, listed
    assert count(q(root, "--all")) == 14
    dashed = h / "dashed"   # as the panel in the Herdr app calls it: a reason that looks like an option
    dashed.mkdir()
    (dashed / ".lonca.toml").write_text("")
    q("add", dashed, "--by", "lead", "--title", "Port?", *WHY)
    assert q("drop", dashed, "Q-1", "--", "--moot") == "Q-1"
    assert " · --moot\n" in(dashed / ".lonca/questions.md").read_text()
    assert q("add", root, "--by", "lead", "--title", "Last", *WHY) == "Q-24"

    # Inside a git repository the ledger must be ignored first (lonca init adds it to info/exclude).
    repo = h / "api"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", repo], check=True)
    (repo / ".lonca.toml").write_text("")
    q("add", repo, "--by", "lead", "--title", "x", *WHY, ok=False)
    with (repo / ".git/info/exclude").open("a") as f:
        f.write("/.lonca\n")
    assert q("add", repo, "--by", "lead", "--title", "x", *WHY) == "Q-1"
    q(h, ok=False)   # outside any project

    # `.lonca` that is no folder: the message names what is wrong, a link or a file
    for name, why in (("file", "expected a folder"), ("link", "refusing symlink")):
        odd = h / name
        odd.mkdir()
        (odd / ".lonca.toml").write_text("")
        (odd / ".lonca").symlink_to(root) if name == "link" else (odd / ".lonca").write_text("")
        p = subprocess.run([LONCA, "questions", "add", odd, "--by", "lead", "--title", "x", *WHY], capture_output=True, text=True)
        assert p.returncode and why in p.stderr and "Traceback" not in p.stderr, p
    scopes(h)
print("questions: ok")
