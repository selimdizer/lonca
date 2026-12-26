"""Give a test the process tree of a lead's or the owner's shell. Tests that run lead-only commands (`lane --close`, `leads`,
`lonca init`) need no lane above them, owner-only ones (`lonca remove`) no agent; when one runs the suite, lead_shell() re-runs the
test detached (init adopts it), so nothing of the production checks is bypassed and no flag exists for it."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
from lonca_registry import agent_mark, agent_session, lane_ancestor, lane_scope  # noqa: E402

# Fork twice and exec sh. Only the detached shell holds the status pipe open.
LAUNCH = """import os, sys
if os.fork(): sys.exit(0)
os.setsid()
if os.fork(): sys.exit(0)
os.execvp("sh", ["sh", "-c", '"$@" >"$0" 2>&1; echo $?'] + sys.argv[1:])
"""


def lead_shell():
    if os.environ.get("LONCA_LEAD_SHELL") or not (agent_session() or lane_ancestor(marked=agent_mark)):
        return
    env = {k: v for k, v in os.environ.items() if not agent_mark(k) and not k.startswith("LONCA_LANE_")}
    env["LONCA_LEAD_SHELL"] = "1"   # the detached run is the one that runs the test
    with tempfile.TemporaryDirectory() as work:
        out = Path(work) / "out"
        leave = []
        if lane_scope():   # detaching does not leave a lane's scope: the test runs in one of its own, with a lane's memory cap
            bus = env.get("XDG_RUNTIME_DIR")
            env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
            leave = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no", "-p", "MemoryMax=16G", "-p", "MemorySwapMax=4G",
                     f"--unit=lonca-test-{os.getpid()}", "--", *([] if bus else ["env", "-u", "XDG_RUNTIME_DIR"])]
        result = subprocess.run([*leave, sys.executable, "-c", LAUNCH, out, sys.executable, *sys.argv],
                                env=env, check=True, stdout=subprocess.PIPE, text=True)
        if out.exists():
            print(out.read_text(), end="")
        code = result.stdout.strip()
        if not code.isdecimal():
            sys.exit("lead_shell: detached test shell exited without its status")
        sys.exit(int(code))
