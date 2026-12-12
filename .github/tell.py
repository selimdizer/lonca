#!/usr/bin/env python3
"""`tell`: a message is never forced into a blocked terminal, never typed twice by two flushers, never silently lost (fake hc)."""
import os
import subprocess
import tempfile
import time
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
HC = """#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
a = sys.argv[1:]
if a[0] == "ls":
    print(json.dumps({"terminals": []}))
    sys.exit(0)
assert a[0] == "send" and "--force" not in a and a[2] == "--", a   # the text always follows `--`
state = (home / "state").read_text().strip()
err = lambda kind, code: (print(json.dumps({"error": {"kind": kind, "message": kind}}), file=sys.stderr), sys.exit(code))
if (home / "slow").exists():
    time.sleep(float((home / "slow").read_text()))
if state == "blocked":
    err("blocked", 9)
if state in ("gone", "needs_target"):
    err(state, 3 if state == "gone" else 7)
(home / "typed").open("a").write(a[3] + "\\n")
if state == "hang":
    time.sleep(5)           # typed, then never answers
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "bin").mkdir()
        (home / "bin/hc").write_text(HC)
        (home / "bin/hc").chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{home / 'bin'}:{os.environ['PATH']}", LONCA_TELL_WAIT="0.3",
                   LONCA_TELL_STEP="0.1", LONCA_HC_TIMEOUT="0.5")

        def tell(*a):
            return subprocess.run([BIN / "tell", *a], env=env, text=True, capture_output=True)

        def state(s):
            (home / "state").write_text(s)

        def typed():
            return (home / "typed").read_text().splitlines() if (home / "typed").exists() else []

        queue = home / ".cache/ai-runs/setup/tell-queue"

        def queued(suffix=".json"):
            return sorted(queue.glob("*" + suffix)) if queue.exists() else []

        state("ok")
        assert tell("t1", "DONE: a").returncode == 0 and tell("t1", "-x starts with a dash").returncode == 0
        assert typed() == ["DONE: a", "-x starts with a dash"], typed()
        state("blocked")                      # a dialog is open: wait, then queue; never typed, never forced
        done = tell("t1", "DONE: b")
        assert done.returncode == 0 and "queued" in done.stdout and len(typed()) == 2, done
        assert tell("--flush").returncode == 0 and len(queued()) == 1                # still blocked: stays queued
        state("ok")
        (home / "slow").write_text("0.3")     # two flushers at once: one claims the file, the other skips it
        flushers = [subprocess.Popen([BIN / "tell", "--flush"], env=env) for _ in range(2)]
        assert [p.wait() for p in flushers] == [0, 0]
        assert typed()[2:] == ["DONE: b"] and not list(queue.iterdir()), (typed(), list(queue.iterdir()))
        (home / "slow").unlink()
        state("needs_target")                 # any other hc error is reported, not retried, not queued
        bad = tell("t1", "x")
        assert bad.returncode != 0 and "needs_target" in bad.stderr and not queued(), bad
        state("hang")                         # hc typed it but never answered: queued once, marked as a possible repeat
        assert tell("t1", "DONE: c").returncode == 0 and len(queued()) == 1 and typed()[-1] == "DONE: c"
        state("ok")
        assert tell("--flush").returncode == 0 and typed()[-1] == "[repeat?] DONE: c" and not queued()
        state("blocked")
        tell("t1", "DONE: d")
        state("gone")                         # the terminal went away: kept as .undeliverable, said once on stderr, not queued again
        flushed = tell("--flush")
        assert flushed.returncode == 0 and "could not be delivered" in flushed.stderr and not queued(), flushed
        assert len(queued(".undeliverable")) == 1
        assert "could not be delivered" not in tell("--flush").stderr
        # orphans and old leftovers are pruned with a message; unreadable JSON is kept and reported
        old = time.time() - 40 * 86400
        stale = queue / ".abc.tmp"
        stale.write_text("x")
        os.utime(stale, (time.time() - 7200, time.time() - 7200))
        os.utime(queued(".undeliverable")[0], (old, old))
        (queue / "1-1.json").write_text("{not json")
        pruned = tell("--flush")
        assert not stale.exists() and not queued(".undeliverable")[1:] and "removed stale" in pruned.stderr \
            and "removed old" in pruned.stderr and "unreadable" in pruned.stderr and len(queued(".undeliverable")) == 1, pruned
    print("tell: ok")


main()
