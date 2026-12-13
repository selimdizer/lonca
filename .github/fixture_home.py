"""Scratch directories for tests that need a path outside the system temp folders."""
import os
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
