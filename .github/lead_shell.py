"""Give a test the process tree of a lead's shell. Tests that run lead-only commands (`lane --close`, `leads`, `lonca init`)
need no lane above them; when a lane runs the suite, lead_shell() re-runs the test detached (init adopts it), so nothing
of the production lane check is bypassed and no flag exists for it."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from lonca_registry import lane_ancestor  # noqa: E402

# fork twice and exec sh: argv = [sh script, output file, exit file, command...]
LAUNCH = """import os, sys
if os.fork(): sys.exit(0)
os.setsid()
if os.fork(): sys.exit(0)
os.execvp("sh", ["sh", "-c", 'o=$0; r=$1; shift; "$@" >"$o" 2>&1; echo $? >"$r.tmp"; mv "$r.tmp" "$r"'] + sys.argv[1:])
"""


def lead_shell():
    if not lane_ancestor() or os.environ.get("LONCA_LEAD_SHELL"):
        return
    work = tempfile.mkdtemp()
    out, rc = os.path.join(work, "out"), os.path.join(work, "rc")
    env = {k: v for k, v in os.environ.items() if k != "LONCA_LANE"}
    env["LONCA_LEAD_SHELL"] = "1"   # the detached run is the one that runs the test
    subprocess.run([sys.executable, "-c", LAUNCH, out, rc, sys.executable, *sys.argv], env=env, check=True)
    while not os.path.exists(rc):
        time.sleep(0.5)
    print(Path(out).read_text(), end="")
    code = int(Path(rc).read_text())
    shutil.rmtree(work)
    sys.exit(code)
