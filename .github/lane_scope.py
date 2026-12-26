"""Run a command the way a lane (or a lead) does in a real systemd scope, detached from a tool shell that has ended."""
import os
import shutil
import subprocess
from pathlib import Path

SCOPE = ("systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no")

# Ways a command leaves the tool shell that started it. Each runs `later`: it waits until that shell has ended, as Claude Code's does at once.
DETACH = ("(env -i $later &)", "(env -i sh -c 'sleep 1; exec \"$@\"' sh $later &)", "setsid -f env -i $later", "nohup env -i $later &",
          "((env -i $later &) &)", "unset LONCA_LANE; (nohup setsid $later &)")
LATER = """#!/bin/sh
n=0; while kill -0 "$1" 2>/dev/null && [ $n -lt 200 ]; do sleep 0.05; n=$((n+1)); done; shift
HOME=$1 PATH=/usr/local/bin:/usr/bin:/bin; export HOME PATH; shift
out=$("$@" 2>&1); printf '%s\\n' "$?:$out" | tr '\\n' ' ' >"$0.tmp"; mv "$0.tmp" "$0.out"
"""


def with_lanes_of(home, at):
    """A copy of Lonca at `at` that looks for the lanes' records in `home`. In a lane's scope the real one takes the user's own home folder, whatever $HOME says."""
    src = Path(__file__).resolve().parents[1]
    at.mkdir()
    for entry in src.iterdir():
        if entry.name in ("bin", "shims"):
            shutil.copytree(entry, at / entry.name, symlinks=True)
        elif entry.name != ".git":
            (at / entry.name).symlink_to(entry)
    registry = at / "bin/lonca_registry.py"
    text, real = registry.read_text(), "Path(pwd.getpwuid(os.getuid()).pw_dir)"
    assert text.count(real) == 1
    registry.write_text(text.replace(real, f"Path({str(home)!r})"))
    return at


def scopes_work():
    os.environ.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    try:
        if subprocess.run([*SCOPE, "true"], capture_output=True).returncode == 0:
            return True
    except OSError:
        pass
    print("no user systemd here: real scopes not tested (project-jobs.py has the fake cgroup files)")
    return False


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
