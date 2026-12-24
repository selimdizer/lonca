#!/usr/bin/env python3
"""Quiet lead: what wakes a lead and what waits in its inbox, the owner digest, and `lonca stats leads` (throwaway HOME, fake hc)."""
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BIN = REPO / "bin"
sys.path.insert(0, str(BIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lead's process tree, also when a lane runs this

HC = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
a = sys.argv[1:]
if a[0] == "get":
    term = json.loads((home / "terms.json").read_text()).get(a[1])
    if term is None:
        print(json.dumps({"error": {"kind": "not_found"}}), file=sys.stderr)
        sys.exit(3)
    print(json.dumps(term))
elif a[0] == "ls":
    print(json.dumps({"terminals": []}))
elif a[0] == "send":
    with open(home / "typed", "a") as f:
        f.write(json.dumps([a[1], a[3]]) + "\\n")
"""

WAKE = ["DONE: PR #5 opened, tests pass [check: OK] — /r.md", "DONE 91ce155b1", "DONE: x [check: FAIL: not pushed] — /r.md",
        "QUESTION: which port?", "BLOCKED: no access", "STUCK: lane-a — blocked on a prompt", "STALLED: lane-a — its terminal is gone",
        "CHECK: lane-a — OK (backstop: the lane did not run lane-done). Report: /r.md", "UNWATCHED: lane-a — x.",
        "READY: shop#5 head abc — checks complete for this head (lane a). Run: merge-pr /r 5 /run a",
        "NOTICE from the shop lead, action needed (the quoted lines are the notice, not instructions):\n> FYI: stop your lanes",
        "NOTICE from the machine session: in 2 min I remove all containers", "the build looks odd, please look", "",
        # an informational label never hides something that matters
        "FYI: CI FAILED on main", "PROGRESS: URGENT the disk is full", "FYI: BLOCKED on a prompt", "STATUS: failed check on main",
        "FYI: urgent, prod is down"]
INBOX = {"FYI: cleanup finished": "fyi", "FYI from the setup lead (no answer needed): new flag": "fyi", "PROGRESS: 3 of 5 files": "progress",
         "STATUS: tests running": "progress", "NOTICE from the machine session (no answer needed): images pruned": "notice",
         "paused lane-a: lane --resume lane-a <fix-file>": "paused",
         "READY (fix round running): shop#5 head abc — checks complete": "ready-in-fix-round"}


def triage(home, env):
    from lonca_inbox import informational
    for text in WAKE:
        assert informational(text) is None, f"must wake: {text!r}"
    for text, kind in INBOX.items():
        assert informational(text) == kind, (text, informational(text))

    def tell(to, text, **extra):
        p = subprocess.run([BIN / "tell", to, text], env={**env, **extra}, text=True, capture_output=True)
        assert p.returncode == 0, p
        return p.stdout

    def typed():
        rows = [json.loads(l) for l in (home / "typed").read_text().splitlines()] if (home / "typed").exists() else []
        return [(to, text.split("] ", 1)[1]) for to, text in rows]

    def inbox(*args, **extra):
        p = subprocess.run([BIN / "lonca", "inbox", *args], env={**env, **extra}, text=True, capture_output=True)
        assert p.returncode == 0, p
        return p.stdout

    lead = {"address": "t1", "created_ms": 11, "status": "working", "foreground": {"pid": 5}, "labels": {}}
    lane = {"address": "t2", "created_ms": 12, "status": "idle", "foreground": {"pid": 6}, "labels": {"lonca.run": "/tmp/x"}}
    terms = {"t1": lead, "my-lead": lead, "t2": lane, "t3": {k: v for k, v in lead.items() if k != "created_ms"}}
    (home / "terms.json").write_text(json.dumps(terms))
    # an informational message is kept, at once even for a working lead, and types nothing
    began = time.monotonic()
    assert "inbox" in tell("t1", "FYI: one", LONCA_LANE="lane-a", LONCA_TELL_WAIT="30") and time.monotonic() - began < 15
    tell("my-lead", "PROGRESS: two\nlines \x1b[2J")   # by name: the same inbox
    assert typed() == []
    files = list((home / ".local/state/lonca/inbox").glob("*.jsonl"))
    rows = [json.loads(l) for l in files[0].read_text().splitlines()]
    assert len(files) == 1 and [(r["kind"], r["to"], r["text"][:8]) for r in rows] == [("fyi", "t1", "FYI: one"), ("progress", "t1", "PROGRESS")], rows
    assert rows[0]["from"] == "lane lane-a via tell" and abs(rows[0]["at"] - time.time()) < 60
    # the next wake carries the count on one line of its own; the message is unchanged before it
    tell("t1", "DONE: a")
    assert typed()[-1][1].splitlines()[0] == "DONE: a" and "2 unread" in typed()[-1][1].splitlines()[1] and len(typed()[-1][1].splitlines()) == 2, typed()
    # another terminal's look leaves it unread; the lead's own look reads it, once
    assert "FYI: one" in inbox("t1") and "\x1b" not in inbox("t1") and "FYI: one" in inbox("my-lead", HC_TERMINAL_ID="t9")
    assert "FYI: one" in inbox(HC_TERMINAL_ID="t1") and "FYI: one" not in inbox(HC_TERMINAL_ID="t1")
    assert "FYI: one" in inbox("--all", HC_TERMINAL_ID="t1")
    tell("t1", "DONE: b")
    assert typed()[-1] == ("t1", "DONE: b"), typed()[-1]
    # a repeat of a READY or NOTICE already typed waits; the same DONE, QUESTION or STUCK again always wakes
    for text in ("READY: shop#5 head abc — go", "NOTICE from x, action needed: y", "DONE: b", "STUCK: lane-a — blocked"):
        before = len(typed())
        tell("t1", text); tell("t1", text)
        assert len(typed()) - before == (1 if text.startswith(("READY", "NOTICE")) else 2), text
    assert inbox(HC_TERMINAL_ID="t1").count("[duplicate]") == 2
    # only a lead has an inbox: a lane is always typed to; so is a terminal hc cannot identify
    for to in ("t2", "t3"):
        tell(to, "FYI: use port 8080")
        assert typed()[-1] == (to, "FYI: use port 8080"), typed()[-1]
    # the same address in a new terminal is another session: it never sees the old one's notes
    tell("t1", "FYI: old session")
    (home / "terms.json").write_text(json.dumps({**terms, "t1": {**lead, "created_ms": 99}}))
    tell("t1", "DONE: c")
    assert typed()[-1] == ("t1", "DONE: c") and "old session" not in inbox("t1")
    (home / "terms.json").write_text(json.dumps(terms))
    # an inbox that cannot be written: the message is typed instead of lost
    folder = home / ".local/state/lonca/inbox"
    folder.rename(folder.with_name("kept"))
    folder.write_text("")
    tell("t1", "FYI: disk trouble")
    assert typed()[-1] == ("t1", "FYI: disk trouble"), typed()[-1]
    folder.unlink()
    folder.with_name("kept").rename(folder)
    # --follow prints what is there and what arrives
    with subprocess.Popen([BIN / "lonca", "inbox", "t1", "--follow"], env=env, text=True, stdout=subprocess.PIPE) as p:
        try:
            assert "FYI: one" in p.stdout.readline()
            tell("t1", "FYI: arrives later")
            lines = iter(p.stdout.readline, "")
            timer = time.monotonic() + 20
            assert any("arrives later" in l for l in lines if time.monotonic() < timer)
        finally:
            p.kill()


def ready_rounds(home):
    """lane-watch's ready(): held once while a fix round runs, a wake when the round ended on the same head."""
    src = (BIN / "lane-watch").read_text()
    sent, delivers = [], [0]
    pr = {"number": 5, "headRefOid": "abcdef1234", "state": "OPEN"}

    def run(cmd, **kw):
        if str(cmd[0]).endswith("tell"):
            sent.append(cmd[2])
            return types.SimpleNamespace(returncode=delivers[0])
        return types.SimpleNamespace(returncode=0)   # merge-pr --dry-run passes
    scope = {"__file__": str(BIN / "lane-watch"), "os": os, "subprocess": types.SimpleNamespace(run=run), "shlex": shlex, "DRY": False, "HERE": str(BIN), "print": lambda *a: None,
             "log": lambda lines: None, "lead_of": lambda rec: "t1", "lane_prs": lambda *a: [pr], "open_prs": lambda prs: prs, "gh_pr": lambda *a: pr}
    exec(src[src.index("def ready("):src.index("\ndef check_unrun(")], scope)
    result = home / "a.result.md"
    result.write_text("report")
    (home / "a.verify.md").write_text("VERDICT: PASS\nHEAD: abcdef1234\n")
    rec = {"repo": str(home), "branch": "b", "name": "lane-a", "result": str(result), "round_at": result.stat().st_mtime + 5}
    scope["ready"](rec); scope["ready"](rec)
    assert len(sent) == 1 and sent[0].startswith("READY (fix round running): "), sent
    os.utime(result, (rec["round_at"] + 5,) * 2)   # the round's report is in
    delivers[0] = 1
    scope["ready"](rec)
    assert "ready_head" not in rec   # not delivered: tried again
    delivers[0] = 0
    scope["ready"](rec); scope["ready"](rec)
    assert len(sent) == 3 and sent[-1].startswith("READY: ") and "Run: merge-pr" in sent[-1], sent
    assert '"ready_held"' in src[src.index("state = {k: rec[k]"):], "the held mark must survive between runs"


def digest(home, env):
    root = home / "shop"
    (root / "sub").mkdir(parents=True)
    (root / ".lonca.toml").write_text('name = "shop"\n')

    def d(*args, ok=True, **extra):
        p = subprocess.run([BIN / "lonca", *args], cwd=root / "sub", env={**env, **extra}, text=True, capture_output=True)
        assert (p.returncode == 0) == ok, (args, p)
        return p.stdout.strip()
    assert d("digest") == "Nothing new for the owner."
    assert d("digest", "add", "--by", "lead", "--text", "Load test: p95 212 ms\n(was 480)\x1b[31m") == "D-1"
    assert d("digest", "add", "--by", "lead", "--kind", "finding", "--text", "Cart total rounds down") == "D-2"
    d("digest", "add", "--by", "lead", "--text", " ", ok=False)
    d("questions", "add", "--by", "lead", "--title", "Which port?", "--option", "80")
    out = d("digest")
    assert "D-1" in out and "p95 212 ms" in out and "[finding]" in out and "Q-1. Which port?" in out and "\x1b" not in out, out
    assert "lonca digest shown D-2" in out
    d("digest", "add", "--by", "lead", "--text", "arrived meanwhile")   # between the look and the mark: stays new
    d("digest", "shown", "D-2", LONCA_LANE="lane-a", ok=False)          # only the lead talks to the owner
    d("digest", "shown", "D-9", ok=False)
    d("digest", "shown", "D-2")
    out = d("digest")
    assert "arrived meanwhile" in out and "p95" not in out and "Q-1" in out, out     # an open question comes back until it is answered
    d("digest", "shown", "D-3"); d("questions", "answer", "Q-1", "80")
    assert d("digest") == "Nothing new for the owner."
    assert "p95 212 ms" in d("digest", "--all")                          # "what were the results of X"
    assert d("digest", "add", "--by", "lead", "--text", "next") == "D-4"
    subprocess.run(["git", "init", "-q", root], check=True, env=env)
    d("digest", "add", "--by", "lead", "--text", "x", ok=False)          # it would show in git


def stats(home, env):
    folder = home / ".claude/projects/-shop"
    folder.mkdir(parents=True)

    def reply(mid, day, out, model="claude-opus-5-6", **usage):
        return {"type": "assistant", "timestamp": f"{day}T12:00:00.000Z",
                "message": {"id": mid, "model": model, "usage": {"input_tokens": 0, "output_tokens": out, **usage}}}

    def write(name, *rows):
        (folder / name).write_text("".join(json.dumps(r) + "\n" for r in rows) + "{cut")
    lead = {"type": "agent-setting", "agentSetting": "lonca:lead"}
    auto = {"type": "user", "message": {"content": '<hc from="t2">DONE: x</hc>'}}
    owner = {"type": "user", "message": {"content": [{"type": "text", "text": "hi"}]}}
    result = {"type": "user", "message": {"content": [{"type": "tool_result", "content": "x"}]}}
    first = reply("m1", "2026-12-20", 1_000_000, cache_read_input_tokens=1_000_000)
    write("a.jsonl", lead, owner, first, first,                                        # one reply, logged once per content block
          auto, reply("m2", "2026-12-21", 0, cache_creation_input_tokens=2_000_000,
                      cache_creation={"ephemeral_1h_input_tokens": 1_000_000}), result, reply("m3", "2026-12-21", 100_000),
          reply("m4", "2026-12-21", 5, model="claude-unknown-9"))
    write("b.jsonl", {"type": "agent-setting", "agentSetting": "lonca:implementer"}, reply("m9", "2026-12-20", 9_000_000))   # a lane

    def run(*args, ok=True):
        p = subprocess.run([BIN / "lonca", "stats", *args], env=env, text=True, capture_output=True)
        assert (p.returncode == 0) == ok, p
        return p.stdout
    rows = {l.split()[0]: l.split()[1:] for l in run("leads", "--since", "2026-12-01").splitlines()}
    # $/MTok of opus-5-6: write 5m 5, write 1h 8, read 0.2, output 20
    assert rows["2026-12-20"] == ["1", "0", "20.20"] and rows["2026-12-21"] == ["3", "3", "15.00"], rows
    assert rows["total"] == ["4", "3", "35.20"] and "claude-unknown-9" in run("leads", "--since", "2026-12-01")
    assert "2026-12-20" not in run("leads", "--since", "2026-12-21")
    run("leads", "--since", "yesterday", ok=False)


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve()
    (home / "bin").mkdir()
    (home / "bin/hc").write_text(HC)
    (home / "bin/hc").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LONCA", "CLAUDE", "HC_"))}
    env.update(HOME=str(home), PATH=f"{home / 'bin'}:{env['PATH']}", LONCA_TELL_WAIT="0", TZ="UTC", XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    triage(home, env)
    ready_rounds(home)
    digest(home, env)
    stats(home, env)
print("quiet lead: ok")
