#!/usr/bin/env python3
"""The questions ledger in throwaway project folders: ids, answer, drop, concurrent adds, hostile text, git refusal."""
import fcntl
import importlib.machinery
import importlib.util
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
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lead's process tree, also when a lane runs this


def q(*args, ok=True, cwd=None, env=None):
    p = subprocess.run([LONCA, "questions", *map(str, args)], capture_output=True, text=True, cwd=cwd, env=env)
    assert (p.returncode == 0) == ok, (args, p.stdout, p.stderr)
    return p.stdout.strip()


def count(listing):
    return sum(line.startswith("## Q-") for line in listing.splitlines())


# Ways a command leaves the tool shell that started it. Each runs `later`: it waits until that shell has ended, as Claude Code's does at once.
DETACH = ("(env -i $later &)", "(env -i sh -c 'sleep 1; exec \"$@\"' sh $later &)", "setsid -f env -i $later", "nohup env -i $later &",
          "((env -i $later &) &)", "unset LONCA_LANE; (nohup setsid $later &)")
LATER = """#!/bin/sh
n=0; while kill -0 "$1" 2>/dev/null && [ $n -lt 200 ]; do sleep 0.05; n=$((n+1)); done; shift
HOME=$1 PATH=/usr/local/bin:/usr/bin:/bin; export HOME PATH; shift
out=$("$@" 2>&1); printf '%s\\n' "$?:$out" | tr '\\n' ' ' >"$0.tmp"; mv "$0.tmp" "$0.out"
"""


def detached(h, unit, lane, way, *command):
    """What `command` said, run detached (`way`) by a tool shell in a real systemd scope whose agent lives on. `unit`: its name, None for systemd's own."""
    later = h / "later"
    later.write_text(LATER)
    later.chmod(0o755)
    out = h / "later.out"
    out.unlink(missing_ok=True)
    agent = """setsid --wait sh -c 'later="$0 $$ $1"; shift; for a; do later="$later $a"; done; '"$way" "$@" </dev/null >/dev/null 2>&1
n=0; while [ ! -e "$1.out" ] && [ $n -lt 400 ]; do sleep 0.05; n=$((n+1)); done; :"""
    env = {**{k: v for k, v in os.environ.items() if k != "LONCA_LANE"}, "way": way, **({"LONCA_LANE": lane} if lane else {})}
    subprocess.run([*SCOPE, *([f"--unit={unit}-{os.urandom(4).hex()}"] if unit else []), "sh", "-c", agent, "agent", later, h, *command], env=env, check=True)
    assert out.exists(), (unit, way, command)
    return out.read_text()


def scopes(h):
    """A lane is known by its systemd scope, however a command left the tool shell; the lead's and the owner's scopes are no lane."""
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        works = subprocess.run([*SCOPE, "true"], capture_output=True).returncode == 0
    except OSError:
        works = False
    if not works:
        print("no user systemd here: real scopes not tested (project-jobs.py has the fake cgroup files)")
        return
    root = h / "scoped"
    root.mkdir()
    (root / ".lonca.toml").write_text("")
    name = f"lonca-lane-{os.urandom(16).hex()}-{os.getpid()}"
    ask = (LONCA, "questions", "add", root, "--by", "lead", "--title", "Away", *WHY)
    for unit in (None, name):   # a lane started before its scope had a name; one with
        for way in DETACH:
            said = detached(h, unit, "shop-fix-page", way, *ask)
            assert said.startswith("0:Q-") and " by “shop-fix-page” · " in q(root).split("Away")[-1], (unit, way, said, q(root))
    said = detached(h, name, None, DETACH[0], *ask)   # the agent has ended: a lane, but whose is not known
    assert not said.startswith("0:") and "cannot tell which lane asks" in said, said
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


SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no")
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
    assert count(q(root, "--all")) == 13
    assert q("add", root, "--by", "lead", "--title", "Last", *WHY) == "Q-23"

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
