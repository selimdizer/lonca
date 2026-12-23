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

LOCK_WAIT = float(os.environ.get("LONCA_PLUGIN_LOCK_WAIT", 15))   # seconds; longer than LOCK_STALE, so a killed holder is waited out
LOCK_STALE = 10   # seconds; Claude's own bound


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
    """Claude's lock for this file, by its rules (the `proper-lockfile` package, measured on Claude Code 2.1.355): the folder
    `<file>.lock` beside the file's own name, links not followed; one whose mtime is over 10 s old is stale and taken over.
    It names no owner. Claude waits about 3 s for it and then writes without it: hold it far shorter than that."""
    lock = f"{file}.lock"
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            os.mkdir(lock)
            break
        except FileExistsError:
            with contextlib.suppress(FileNotFoundError):   # released meanwhile
                if os.stat(lock).st_mtime < time.time() - LOCK_STALE:
                    os.rmdir(lock)
                    continue
            if time.monotonic() > end:
                raise ValueError(f"Claude's lock {lock} is held") from None
            time.sleep(0.05)
    mine = os.stat(lock).st_ino
    try:
        yield
    finally:
        with contextlib.suppress(FileNotFoundError):
            if os.stat(lock).st_ino == mine:   # else we were stopped for over 10 s and another process took it over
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
    """Drop the records of gone folders. Returns (their folders, the backup file or None). ValueError or OSError: nothing changed.
    The backup and the new file are made before the lock is taken; under it the file is only compared and replaced."""
    link = records_file()
    if not link.exists():
        return [], None
    file = link.resolve()
    signature = lambda: (lambda st: (st.st_ino, st.st_mtime_ns, st.st_size))(file.stat())
    for _ in range(20):
        seen = signature()
        old = file.read_bytes()
        data, dropped = split(json.loads(old), below)
        if dry or not dropped:
            return dropped, None
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".lonca-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                json.dump(data, out, indent=2, ensure_ascii=False)
                out.flush()
                os.fsync(out.fileno())
            shutil.copymode(file, tmp)
            saved = link.with_name(f"{link.name}.{backup}")
            saved.write_bytes(old)
            shutil.copymode(file, saved)
            with claude_lock(link):
                if signature() == seen:
                    os.replace(tmp, file)
                    return dropped, saved
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    raise ValueError("other processes keep writing it")


def forget(worktree):
    """After a worktree was removed: drop its plugin records. Returns a log line, or None when it had none. Never raises:
    a record that stays is harmless and `lonca prune-plugins` takes it later."""
    try:
        dropped, _ = prune(below=str(worktree))
    except (OSError, ValueError) as error:
        return f"kept the plugin records of {worktree}: {error}"
    return f"dropped {len(dropped)} plugin record(s) of {worktree}" if dropped else None   # "removed" lines are counted by ai-cleanup
