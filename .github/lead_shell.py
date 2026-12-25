"""Give a test the process tree of a lead's shell. Tests that run lead-only commands (`lane --close`, `leads`, `lonca init`)
need no lane above them; when a lane runs the suite, lead_shell() re-runs the test detached (init adopts it), so nothing
of the production lane check is bypassed and no flag exists for it."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from lonca_registry import agent_mark, lane_ancestor  # noqa: E402

# Fork twice and exec sh. Only the detached shell holds the status pipe open.
LAUNCH = """import os, sys
if os.fork(): sys.exit(0)
os.setsid()
if os.fork(): sys.exit(0)
os.execvp("sh", ["sh", "-c", '"$@" >"$0" 2>&1; echo $?'] + sys.argv[1:])
"""


def lead_shell(agents=False):
    """agents=True: the owner's shell, so no agent above either (`lonca status --json --all`)."""
    marked = agent_mark if agents else lambda name: name == "LONCA_LANE"
    if not lane_ancestor(marked=marked) or os.environ.get("LONCA_LEAD_SHELL"):
        return
    env = {k: v for k, v in os.environ.items() if not marked(k)}
    env["LONCA_LEAD_SHELL"] = "1"   # the detached run is the one that runs the test
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "out"
        result = subprocess.run([sys.executable, "-c", LAUNCH, out, sys.executable, *sys.argv],
                                env=env, check=True, stdout=subprocess.PIPE, text=True)
        if out.exists():
            print(out.read_text(), end="")
        code = result.stdout.strip()
        if not code.isdecimal():
            sys.exit("lead_shell: detached test shell exited without its status")
        sys.exit(int(code))
