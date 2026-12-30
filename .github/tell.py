#!/usr/bin/env python3
"""`tell`: a message is never forced into a blocked terminal, never typed twice by two flushers, never silently lost (fake hc)."""
import json
import re
import os
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from lead_shell import lead_shell

BIN = Path(__file__).resolve().parents[1] / "bin"
HC = """#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
a = sys.argv[1:]
ident = (home / "ident").read_text().strip() if (home / "ident").exists() else "1"
if a[0] == "ls":   # one session outside every project: the owner's setup session
    print(json.dumps({"terminals": [{"address": "s1", "state": "live", "agent": "claude-code", "cwd": "/"}]}))
    sys.exit(0)
if a[0] == "get":
    (home / "gets").open("a").write(a[1] + "\\n")
    if (home / "absent").exists() and a[1] == "t1":
        print(json.dumps({"error": {"kind": "not_found", "message": "no terminal"}}), file=sys.stderr)
        sys.exit(3)
    term = {"address": a[1], "status": (home / "status").read_text().strip() if (home / "status").exists() else "idle", "pid": 7, "created_ms": int(ident), "labels": {"lonca.role": "machine"}, "foreground": {"cwd": "/", "pid": 100}}
    if (home / "nofields").exists() and a[1] == "t1":
        del term["created_ms"]
    print(json.dumps(term))
    sys.exit(0)
assert a[0] == "send" and "--force" not in a and a[2] == "--", a   # the text always follows `--`
state = (home / ("state." + a[1])).read_text().strip() if (home / ("state." + a[1])).exists() else (home / "state").read_text().strip()
err = lambda kind, code: (print(json.dumps({"error": {"kind": kind, "message": kind}}), file=sys.stderr), sys.exit(code))
if (home / "hold-send").exists():
    (home / "send-entered").touch()
    deadline = time.monotonic() + 10
    while not (home / "release-send").exists():
        assert time.monotonic() < deadline, "test did not release hc send"
        time.sleep(0.01)
(home / "sends").open("a").write(a[3] + "\\n")
if state == "blocked":
    if (home / "flip").exists():   # while tell waits: a new terminal answers the address, or hc gives no identity
        if (home / "flip").read_text() == "nofields":
            (home / "nofields").write_text("")
        else:
            (home / "ident").write_text("9")
    err("blocked", 9)
if state in ("gone", "needs_target"):
    err(state, 3 if state == "gone" else 7)
(home / "typed").open("a").write(a[3] + "\\n")
if state == "hang":
    time.sleep(5)           # typed, then never answers
"""


def timing(home, env, state, queued):
    """~/.local/state/lonca/tell.log: one line per delivery that ended, without the message; `tell --stats` sums it up."""
    log = home / ".local/state/lonca/tell.log"
    env = dict(env, HC_TERMINAL_ID="t9", LONCA_TELL_WAIT="0")
    for f in queued():
        f.unlink()

    def tell(*a, **extra):
        return subprocess.run([BIN / "tell", *a], env=dict(env, **extra), text=True, capture_output=True)

    def logged(*a, code=0, **extra):
        """The lines this one call wrote."""
        log.unlink(missing_ok=True)
        r = tell(*a, **extra)
        assert r.returncode == code, r
        text = log.read_text() if log.exists() else ""
        assert "SECRETWORD" not in text, text
        rows = [json.loads(l) for l in text.splitlines()]
        for row in rows:
            assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", row.pop("ts")), row
        return rows

    def status(s):
        (home / "status").write_text(s)

    line = lambda **f: {"from": "t9", "to": "t1", "kind": "send", **f}
    status("idle"); state("ok")
    [row] = logged("t1", "DONE: SECRETWORD")
    assert row.pop("waited_s") < 5 and row == line(status_at_start="idle", outcome="typed"), row
    status("working")
    [row] = logged("t1", "DONE: SECRETWORD")
    assert row.pop("waited_s") < 5 and row == line(status_at_start="working", outcome="typed"), row
    status("blocked"); state("blocked")
    [row] = logged("t1", "DONE: SECRETWORD", LONCA_TELL_WAIT="0.5")
    waited = row.pop("waited_s")
    assert 0.5 <= waited == round(waited, 1) and row == line(status_at_start="blocked", outcome="queued"), row
    assert logged("--flush") == [] and len(queued()) == 1   # still blocked: this delivery has not ended
    [item] = queued()
    item.write_text(json.dumps({**json.loads(item.read_text()), "at": time.time() - 600}))
    status("idle"); state("ok")
    [row] = logged("--flush")
    assert 600 <= row.pop("queued_s") < 660 and row.pop("waited_s") < 5 and row == line(kind="flush", status_at_start="idle", outcome="typed"), row
    state("blocked")
    [row] = logged("t1", "DONE: SECRETWORD", code=1, LONCA_TELL_QUEUE="0")
    assert row["outcome"] == "failed:blocked" and not queued(), row
    tell("t1", "DONE: SECRETWORD"); state("gone"); (home / "state.s1").write_text("ok"); (home / "gets").unlink()
    lost, notice = logged("--flush")   # the notice to the setup session has a line of its own
    assert (lost["to"], lost["kind"], lost["outcome"]) == ("t1", "flush", "failed:gone"), lost
    assert (notice["to"], notice["status_at_start"], notice["outcome"]) == ("s1", "idle", "typed"), notice
    assert (home / "gets").read_text().split().count("s1") == 1, "only `leads` asks hc for the setup session, the log does not"
    (home / "state.s1").unlink()
    for f in queued() + queued(".undeliverable"):
        f.unlink()
    state("needs_target")
    [row] = logged("t1", "DONE: SECRETWORD", code=1)
    assert row.pop("waited_s") < 5 and row == line(status_at_start="idle", outcome="failed:needs_target"), row
    # a log that cannot be written changes nothing for the sender, and a pipe nobody reads does not hold it up
    state("ok")
    for block in (log.mkdir, lambda: os.mkfifo(log)):
        log.unlink(missing_ok=True)
        block()
        r = subprocess.run([BIN / "tell", "t1", "DONE: y"], env=env, text=True, capture_output=True, timeout=10)
        assert r.returncode == 0 and not r.stderr and (home / "typed").read_text().endswith("] DONE: y\n"), r
        log.rmdir() if log.is_dir() else log.unlink()
    # over 1 MB the newest half stays, in whole lines
    row = {"ts": "2026-01-01T00:00:00+00:00", "from": "t9", "to": "t1", "kind": "send", "status_at_start": "idle", "waited_s": 0.1, "outcome": "typed"}
    full = "".join(json.dumps({**row, "n": n}) + "\n" for n in range(9000))
    log.write_text(full)
    assert log.stat().st_size > 1_000_000
    other, planted = home / "other", log.with_suffix(".tmp")   # a link where the rewrite could put its copy
    other.write_text("keep"); planted.symlink_to(other)
    names = set(os.listdir(log.parent))
    small = lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (100_000, 100_000))   # the rewrite fails halfway
    failed = subprocess.run([BIN / "tell", "t1", "DONE: z"], env=env, text=True, capture_output=True, preexec_fn=small)
    assert failed.returncode == 0 and not failed.stderr and log.read_text() == full and set(os.listdir(log.parent)) == names, (failed, os.listdir(log.parent))
    assert tell("t1", "DONE: z").returncode == 0
    assert other.read_text() == "keep" and not log.is_symlink() and log.stat().st_mode & 0o777 == 0o600 and set(os.listdir(log.parent)) == names
    planted.unlink()
    kept = [json.loads(l) for l in log.read_text().splitlines()]
    assert 4000 < len(kept) < 5000 and [r["n"] for r in kept[:-1]] == list(range(9001 - len(kept), 9000)) and "n" not in kept[-1], (len(kept), kept[:1], kept[-2:])
    # --stats
    ago = lambda days: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - days * 86400))
    rows = [dict(row, ts=ago(1), waited_s=w, status_at_start=s, outcome=o) for w, s, o in
            ((0.1, "idle", "typed"), (0.3, "idle", "typed"), (20.0, "working", "typed"), (60.0, "working", "typed"), (61.0, "working", "typed"),
             (120.5, "blocked", "queued"), (0.2, None, "failed:not_found"))]
    rows += [dict(row, ts=ago(1), kind="flush", status_at_start="working", waited_s=0.0, queued_s=q) for q in (100.0, 500.0, 300.0)]
    rows += [dict(row, ts=ago(20), waited_s=999.0)]
    good = dict(row, ts=ago(1))
    rows += [{k: v for k, v in good.items() if k != gone} for gone in good]   # rows `tell` did not write like this are left out
    rows += [dict(good, status_at_start={"state": "x"}), dict(good, outcome=["typed"]), dict(good, waited_s="1"), dict(good, kind="flush")]
    log.write_text("".join(json.dumps(r) + "\n" for r in rows) + "{half a li")
    words = lambda *a: [l.split() for l in tell("--stats", *a).stdout.splitlines()]
    out = words()
    for want in ("typed 8", "queued 1", "failed:not_found 1", "idle 2 0.2 0.3", "working 3 60.0 61.0", "blocked 1 120.5 120.5", "unknown 1 0.2 0.2",
                 "flushed 3 300.0 500.0"):
        assert want.split() in out, (want, out)
    assert [l[3] for l in out[-5:]] == ["120.5", "61.0", "60.0", "20.0", "0.3"] and out[-5][1:] == ["t9", "t1", "120.5", "queued"], out
    assert "typed 9".split() in words("30") and words("30")[-5][3] == "999.0"
    assert all(tell("--stats", bad).returncode for bad in ("0", "week"))
    log.unlink()
    none = tell("--stats")
    assert none.returncode == 0 and "no deliveries" in none.stdout, none
    (home / "status").unlink()


def main():
    lead_shell()   # a lead's process tree, also when a lane runs this
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "bin").mkdir()
        (home / "bin/hc").write_text(HC)
        (home / "bin/hc").chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{home / 'bin'}:{os.environ['PATH']}", LONCA_TELL_WAIT="0.3",
                   LONCA_TELL_STEP="0.1", LONCA_HC_TIMEOUT="15",
                   XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"))

        def tell(*a):
            return subprocess.run([BIN / "tell", *a], env=env, text=True, capture_output=True)

        def state(s):
            (home / "state").write_text(s)

        def typed():
            # the sender line every message starts with is checked once (the lane case below), stripped here
            return [re.sub(r"\[LONCA [^\]]*\] ", "", l) for l in (home / "typed").read_text().splitlines()] if (home / "typed").exists() else []

        queue = home / ".cache/ai-runs/setup/tell-queue"

        def queued(suffix=".json"):
            return sorted(queue.glob("*" + suffix)) if queue.exists() else []

        def race_flush(other):
            (home / "hold-send").touch()
            with subprocess.Popen([BIN / "tell", "--flush"], env=env, stderr=subprocess.PIPE, text=True) as first:
                try:
                    end = time.monotonic() + 5
                    while not (home / "send-entered").exists():
                        assert first.poll() is None and time.monotonic() < end, "flusher never entered hc send"
                        time.sleep(0.01)
                    assert len(queued(".sending")) == 1
                    other()
                finally:
                    (home / "release-send").touch()
                _, err = first.communicate(timeout=10)
                assert first.returncode == 0 and "Traceback" not in err, err
            for name in ("hold-send", "send-entered", "release-send"):
                (home / name).unlink()

        state("ok")
        assert tell("t1", "DONE: a").returncode == 0 and tell("t1", "-x starts with a dash").returncode == 0
        assert typed() == ["DONE: a", "-x starts with a dash"], typed()
        assert (home / "typed").read_text().startswith("[LONCA "), (home / "typed").read_text()
        state("blocked")                      # a dialog is open: wait, then queue; never typed, never forced
        done = tell("t1", "DONE: b")
        assert done.returncode == 0 and "queued" in done.stdout and len(typed()) == 2, done
        assert tell("--flush").returncode == 0 and len(queued()) == 1                # still blocked: stays queued
        state("ok")
        def second_flusher():
            second = tell("--flush")
            assert second.returncode == 0, second
        race_flush(second_flusher)   # one claims the file, the other skips it while the claim is held
        assert typed()[2:] == ["DONE: b"] and not list(queue.iterdir()), (typed(), list(queue.iterdir()))
        state("blocked")                      # a caller that asks again itself (lane-watch) is told it was not delivered
        kept = subprocess.run([BIN / "tell", "t1", "READY: x"], env=dict(env, LONCA_TELL_QUEUE="0"), text=True, capture_output=True)
        assert kept.returncode != 0 and "not queued" in kept.stderr and not queued() and typed()[-1] == "DONE: b", kept
        for answer, marked in (("hang", "READY: x"), ("ok", "[repeat?] READY: x"), ("ok", "READY: x")):   # typed but not answered: its next try says so, once
            state(answer)
            again = subprocess.run([BIN / "tell", "t1", "READY: x"], env=dict(env, LONCA_TELL_QUEUE="0", LONCA_HC_TIMEOUT="1.5"), text=True, capture_output=True)
            assert (again.returncode == 0) == (answer == "ok") and typed()[-1] == marked and not queued(), (answer, again, typed())
        sys.path.insert(0, str(BIN))
        import lonca_inbox
        box = home / "expiry.jsonl"
        for age, marked in ((lonca_inbox.KEEP - 60, True), (lonca_inbox.KEEP + 60, False)):   # the mark goes with the inbox notes' age
            box.with_suffix(".json").write_text(json.dumps({"unsure": {lonca_inbox.key("READY: x"): time.time() - age}}))
            assert lonca_inbox.maybe_typed(box, "READY: x") is marked, age
        state("needs_target")                 # any other hc error is reported, not retried, not queued
        bad = tell("t1", "x")
        assert bad.returncode != 0 and "needs_target" in bad.stderr and not queued(), bad
        state("hang")                         # hc typed it but never answered: queued once, marked as a possible repeat
        hung = subprocess.run([BIN / "tell", "t1", "DONE: c"], env=dict(env, LONCA_HC_TIMEOUT="1.5"),
                              text=True, capture_output=True, timeout=10)
        assert hung.returncode == 0 and len(queued()) == 1 and typed()[-1] == "DONE: c"
        state("ok")
        assert tell("--flush").returncode == 0 and typed()[-1] == "[repeat?] DONE: c" and not queued()
        state("blocked")
        tell("t1", "DONE: d")
        (home / "state.s1").write_text("ok")  # the setup session answers
        state("gone")                         # the terminal went away: kept as .undeliverable, said once on stderr, not queued again
        flushed = tell("--flush")
        assert flushed.returncode == 0 and "could not be delivered" in flushed.stderr and not queued(), flushed
        assert len(queued(".undeliverable")) == 1 and typed()[-1].startswith("tell: a queued message could not be delivered"), typed()
        (home / "state.s1").unlink()
        assert "could not be delivered" not in tell("--flush").stderr
        # orphans and old leftovers are pruned with a message; unreadable JSON is kept and reported
        old = time.time() - 40 * 86400
        stale = queue / ".abc.tmp"
        stale.write_text("x")
        os.utime(stale, (time.time() - 7200, time.time() - 7200))
        os.utime(queued(".undeliverable")[0], (old, old))
        (queue / "1-1.json").write_text("{not json")
        pruned = tell("--flush")
        assert not stale.exists() and "removed stale" in pruned.stderr and "removed old" in pruned.stderr, pruned
        assert not (queue / "1-1.json").exists() and "unreadable" in pruned.stderr, pruned
        kept = queued(".undeliverable")   # the 40-day-old one is gone; only the unreadable file remains
        assert len(kept) == 1 and kept[0].read_text() == "{not json", kept
        assert "unreadable" in tell("--list").stdout
        kept[0].unlink()
        # a queued message goes only to the terminal it was meant for: the name is another session now
        state("blocked")
        tell("t1", "DONE: e")
        (home / "ident").write_text("2")
        state("ok")
        state_s1 = home / "state.s1"; state_s1.write_text("blocked")   # the setup session is busy too: the notice is queued, not lost
        replaced = tell("--flush")
        assert "DONE: e" not in typed() and "replaced" in replaced.stderr, (typed(), replaced)
        items = tell("--list").stdout
        assert "undeliverable" in items and "DONE: e" in items and "to s1" in items, items
        state_s1.unlink()
        before = len(typed())
        assert tell("--flush").returncode == 0 and typed()[-1].startswith("tell: a queued message could not be delivered") \
            and "DONE: e" not in typed() and len(typed()) == before + 1, typed()
        # identity unknown (hc gave no created_ms) when queued: never typed, said once; none at queue time: undeliverable
        (home / "ident").write_text("1"); (home / "state.s1").write_text("ok"); state("blocked")
        (home / "nofields").write_text("")
        tell("t1", "DONE: h")
        (home / "nofields").unlink(); state("ok")
        before = len(typed())
        first = tell("--flush"); again = tell("--flush")
        assert "DONE: h" not in typed() and "cannot be matched" in first.stderr and "cannot be matched" not in again.stderr, (first, again)
        assert len(typed()) == before + 1 and "DONE: h" in tell("--list").stdout and "[LONCA" not in tell("--list").stdout
        for f in queued():
            f.unlink()
        (home / "absent").write_text(""); state("blocked")
        tell("t1", "DONE: i")
        (home / "absent").unlink(); state("ok")
        assert "could not be matched" in tell("--flush").stderr and "DONE: i" not in typed()
        # the wait loop stops when the terminal is replaced (or unidentifiable) under it: one send only, the item is queued
        for flip in ("ident", "nofields"):
            (home / "flip").write_text(flip); state("blocked"); (home / "sends").unlink(missing_ok=True)
            flipped = subprocess.run([BIN / "tell", "t1", "DONE: j"], env=dict(env, LONCA_TELL_WAIT="3"), text=True, capture_output=True)
            (home / "flip").unlink(); (home / "ident").write_text("1"); (home / "nofields").unlink(missing_ok=True); state("ok")
            assert flipped.returncode == 0 and "queued" in flipped.stdout and (home / "sends").read_text().endswith("] DONE: j\n") and (home / "sends").read_text().count("\n") == 1, (flip, flipped)
            assert "DONE: j" not in typed()
            for f in queued():
                f.unlink()
        # identity unknown ([] or None) at the first attempt: no waiting for whatever appears under the name
        for mode in ("nofields", "absent"):
            (home / mode).write_text(""); state("blocked")
            slow = subprocess.run([BIN / "tell", "t1", "DONE: k"], env=dict(env, LONCA_TELL_WAIT="3"), text=True, capture_output=True)
            (home / mode).unlink(); state("ok")
            assert "DONE: k" not in typed(), mode
            assert len([f for f in queued() if "DONE: k" in f.read_text()]) <= 1 and slow.returncode in (0, 1) and (slow.returncode or "queued" in slow.stdout)
            for f in queued():
                f.unlink()
        # a terminal that is merely working gets the message at once: only a blocked one makes the sender wait
        state("ok"); (home / "status").write_text("working"); (home / "typed").unlink(missing_ok=True)
        began = time.monotonic()
        busy = subprocess.run([BIN / "tell", "t1", "DONE: w"], env=dict(env, LONCA_TELL_WAIT="15"), text=True, capture_output=True)
        assert busy.returncode == 0 and typed() == ["DONE: w"] and time.monotonic() - began < 8, (busy, typed())
        (home / "status").unlink()
        # one notice per item: a "cannot be matched" item that gives up is not announced a second time
        old = queue / "1-2.json"
        queue.mkdir(parents=True, exist_ok=True)
        old.write_text(json.dumps({"to": "t1", "text": "DONE: l", "who": None, "noticed": True, "at": time.time() - 2 * 86400}))
        before = len(typed())
        given_up = tell("--flush")
        assert len(typed()) == before and "could not be delivered" not in given_up.stderr and queued(".undeliverable"), given_up
        for f in queued(".undeliverable"):
            f.unlink()
        # a flusher whose next item vanishes (another flusher took it) goes on
        (home / "ident").write_text("2"); state("blocked")
        for n in "fg":
            tell("t1", "DONE: " + n)
        state("ok")
        race_flush(lambda: queued()[0].unlink())
        timing(home, env, state, queued)
    print("tell: ok")


main()
