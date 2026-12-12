#!/usr/bin/env python3
"""`tell`: a message to a lead is never forced into a blocked terminal and never lost (fake hc with a blocked state)."""
import os
import subprocess
import tempfile
from pathlib import Path

BIN = Path(__file__).resolve().parents[1] / "bin"
HC = """#!/usr/bin/env python3
import os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
(home / "hc.calls").open("a").write(" ".join(sys.argv[1:]) + "\\n")
state = (home / "state").read_text().strip()
if sys.argv[1] == "send":
    assert "--force" not in sys.argv, "forced"
    if state == "blocked":
        sys.exit(9)       # hc: exit 9 = blocked, nothing typed
    if state == "gone":
        sys.exit(3)       # hc: exit 3 = not_found
    (home / "typed").open("a").write(sys.argv[3] + "\\n")
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        (home / "bin").mkdir()
        (home / "bin/hc").write_text(HC)
        (home / "bin/hc").chmod(0o755)
        env = dict(os.environ, HOME=str(home), PATH=f"{home / 'bin'}:{os.environ['PATH']}", LONCA_TELL_WAIT="0.3", LONCA_TELL_STEP="0.1")

        def tell(*a):
            return subprocess.run([BIN / "tell", *a], env=env, text=True, capture_output=True)

        def state(s):
            (home / "state").write_text(s)

        typed, queue = home / "typed", home / ".cache/ai-runs/setup/tell-queue"
        state("ok")
        assert tell("t1", "DONE: a").returncode == 0 and typed.read_text() == "DONE: a\n"
        state("blocked")                      # a dialog is open: wait, then queue; never typed, never forced
        done = tell("t1", "DONE: b")
        assert done.returncode == 0 and "queued" in done.stdout and typed.read_text() == "DONE: a\n", done
        assert len(list(queue.iterdir())) == 1
        assert tell("--flush").returncode == 0 and len(list(queue.iterdir())) == 1   # still blocked: stays queued
        state("ok")
        assert tell("--flush").returncode == 0 and typed.read_text() == "DONE: a\nDONE: b\n" and not list(queue.iterdir())
        state("gone")                         # no such terminal: an error, not a queued message
        gone = tell("t9", "x")
        assert gone.returncode != 0 and not queue.exists() or not list(queue.iterdir()), gone
    print("tell: ok")


main()
