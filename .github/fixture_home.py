"""Scratch directories for tests that need a path outside the system temp folders."""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from pwd import getpwuid


def temporary_home():
    try:
        return tempfile.TemporaryDirectory(dir=getpwuid(os.getuid()).pw_dir)
    except (KeyError, OSError):
        return tempfile.TemporaryDirectory()


def outside_temp_command(home, script, *args):
    """For an account whose scratch home is itself temporary, use cache roots as the test's temp roots."""
    code = """
import runpy, sys
from pathlib import Path
fixture, script, *args = sys.argv[1:]
sys.path.insert(0, str(Path(script).resolve().parent))
import lonca_registry
if any(Path(fixture).is_relative_to(root) for root in lonca_registry.temp_roots()):
    lonca_registry.temp_roots = lonca_registry.cache_roots
sys.argv = [script, *args]
runpy.run_path(script, run_name="__main__")
"""
    return sys.executable, "-c", code, home, script, *args


def cache_env(home):
    """Every folder a cache can resolve to, inside the test's home."""
    return dict(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), XDG_CACHE_HOME=str(home / ".cache"),
                GOCACHE=str(home / ".cache/go-build"), GOENV="off", GOFLAGS="")


def refuse_real_cache(env, root):
    """Stop the test before `ai-cleanup` can reach a cache outside root."""
    root = Path(root).resolve()
    found = {key: env.get(key, "") for key in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "GOCACHE")}
    config = Path(__file__).resolve().parents[1] / "bin/lonca-config"
    asked = {"gocache config key": [sys.executable, str(config), "gocache"]}
    if go := shutil.which("go", path=env["PATH"]):
        asked["go env GOCACHE"] = [go, "env", "GOCACHE"]
    for what, command in asked.items():
        path = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True).stdout.strip()
        if os.path.exists(path):   # a fake go may name no folder at all
            found[what] = path
    for what, path in found.items():
        if not path or not Path(path).resolve().is_relative_to(root):
            sys.exit(f"refusing to run ai-cleanup: {what} is {path!r}, outside the test folder {root}")
