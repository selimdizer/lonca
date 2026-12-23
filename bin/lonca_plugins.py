"""Remove Claude Code's plugin records of folders that are gone from installed_plugins.json.

Claude keeps one record per folder a plugin is installed in and never drops one when the folder goes. Its own
`claude plugin uninstall --scope local` cannot reach a folder that is gone, and run in a linked worktree it turns the plugin
off in the main checkout's settings.local.json (Claude Code 2.1.355), so this edits the file, under Claude's own lock.
Cache version folders are left to Claude: at its next start it marks the ones no record names and deletes them 14 days later.
"""
import contextlib
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

LOCK_WAIT = float(os.environ.get("LONCA_PLUGIN_LOCK_WAIT", 15))   # seconds


def records_file():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "plugins/installed_plugins.json"


def gone(path):
    """True only when the folder certainly does not exist: one that cannot be looked at counts as there."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return os.path.isabs(path)
    except OSError:
        pass
    return False


@contextlib.contextmanager
def claude_lock(file):
    """The lock Claude takes for each write of this file: the folder `<file>.lock`. Claude waits about 3 s for it: hold it briefly."""
    lock = f"{file}.lock"
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            if time.monotonic() > end:
                raise ValueError(f"the lock {lock} is held; if no Claude session is writing it, remove that folder") from None
            time.sleep(0.05)
    try:
        yield
    finally:
        os.rmdir(lock)


def split(data, below):
    """(the data without the records of gone folders, those folders); with `below`, only that folder and the ones in it."""
    if not isinstance(data, dict) or data.get("version") != 2 or not isinstance(data.get("plugins"), dict):
        raise ValueError("not the version 2 format this Lonca knows")
    plugins, dropped = {}, []
    for name, rows in data["plugins"].items():
        if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("projectPath", ""), str) for r in rows):
            raise ValueError(f"the records of {name} are not in the format this Lonca knows")
        kept = []
        for row in rows:
            path = row.get("projectPath")
            if path and (below is None or path == below or path.startswith(below + os.sep)) and gone(path):
                dropped.append(path)
            else:
                kept.append(row)
        if kept or not rows:
            plugins[name] = kept
    return {**data, "plugins": plugins}, dropped


def prune(below=None, dry=False, backup="lonca.bak"):
    """Drop the records of gone folders. Returns (their folders, the backup file or None). ValueError or OSError: nothing changed."""
    file = records_file()
    if not file.exists():
        return [], None
    file = file.resolve()
    dropped = split(json.loads(file.read_bytes()), below)[1]
    if dry or not dropped:   # nothing to write: no lock
        return dropped, None
    with claude_lock(file):
        data, dropped = split(json.loads(file.read_bytes()), below)
        saved = file.with_name(f"{file.name}.{backup}")
        shutil.copy2(file, saved)
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".lonca-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out, indent=2, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            shutil.copymode(file, tmp)
            os.replace(tmp, file)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    return dropped, saved


def forget(worktree):
    """After a worktree was removed: drop its plugin records. Returns a log line, or None when it had none. Never raises:
    a record that stays is harmless and `lonca prune-plugins` takes it later."""
    try:
        dropped, _ = prune(below=str(worktree))
    except (OSError, ValueError) as error:
        return f"kept the plugin records of {worktree}: {error}"
    return f"dropped {len(dropped)} plugin record(s) of {worktree}" if dropped else None   # "removed" lines are counted by ai-cleanup
