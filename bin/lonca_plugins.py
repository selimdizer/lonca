"""Remove Claude Code's plugin records of folders that are gone from installed_plugins.json.

Claude keeps one record per folder a plugin is installed in and never drops one when the folder goes. Its own
`claude plugin uninstall --scope local` cannot reach a folder that is gone, and run in a linked worktree it turns the plugin
off in the main checkout's settings.local.json (Claude Code 2.1.355), so this edits the file, under Claude's own lock.
Cache version folders are left to Claude: at its next start it marks the ones no record names and deletes them 14 days later.
"""
import contextlib
import fcntl
import json
import os
import re
import shutil
import sys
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


def take(lock, stale=LOCK_STALE):
    """An open descriptor of the lock folder when it is ours, else None. A stale folder is taken over in place, never removed:
    every step acts on the folder we opened and judged, so a fresh lock that replaces it meanwhile is not touched."""
    try:
        os.mkdir(lock)
        made = True
    except FileExistsError:
        made = False
    try:
        fd = os.open(lock, os.O_RDONLY)   # while it is open its inode number is not used again
    except FileNotFoundError:   # released meanwhile
        return None
    try:
        if made or os.fstat(fd).st_mtime < time.time() - stale:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)   # one Lonca process at a time; it ends with its holder
            except BlockingIOError:
                raise
            except OSError:
                pass   # shortcut: no flock on folders (NFS), so two takers of one stale lock can meet; when a home on NFS needs it
            os.utime(fd)   # fresh again, for Claude too
            if os.path.samestat(os.fstat(fd), os.stat(lock)):
                return fd
    except (BlockingIOError, FileNotFoundError):
        pass
    except BaseException:
        os.close(fd)
        raise
    os.close(fd)
    return None


@contextlib.contextmanager
def claude_locks(wanted):
    """Several of Claude's locks, [(lock folder, seconds until it is stale)], taken in this order within LOCK_WAIT in all. Yields a
    function to call between steps: it keeps them fresh, and raises when one was lost (we were stopped so long that Claude took it over)."""
    held, end = [], time.monotonic() + LOCK_WAIT

    def ours(lock, fd):
        try:
            return os.path.samestat(os.fstat(fd), os.stat(lock))
        except FileNotFoundError:
            return False

    def fresh():
        for lock, fd in held:
            if not ours(lock, fd):
                raise ValueError(f"Claude's lock {lock} was lost")
            os.utime(fd)

    try:
        for lock, stale in wanted:
            while (fd := take(lock, stale)) is None:
                if time.monotonic() > end:
                    raise ValueError(f"Claude's lock {lock} is held")
                fresh()
                time.sleep(0.05)
            held.append((lock, fd))
        yield fresh
    finally:
        for lock, fd in reversed(held):
            try:
                if ours(lock, fd):
                    os.rmdir(lock)
            except FileNotFoundError:
                pass
            except OSError as error:   # not raised: the other locks have to go too, and the caller's own error stays the one that is seen
                print(f"warning: Claude's lock {lock} could not be released ({error}); Claude takes it over later", file=sys.stderr)
            finally:
                os.close(fd)


def claude_lock(file):
    """Claude's lock for this file, by its rules (measured on Claude Code 2.1.355): the folder `<file>.lock` beside the file's own
    name; one whose mtime is over 10 s old is stale and taken over. A linked file is not resolved, unlike the default of the
    `proper-lockfile` package it resembles: Claude waits for a lock beside the link and ignores one beside the target. The folder
    names no owner. For installed_plugins.json Claude waits about 3 s and then writes without it; for ~/.claude.json about 16 s and
    then does not save: hold it far shorter."""
    return claude_locks([(f"{file}.lock", LOCK_STALE)])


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


def sweep(file):
    """Remove the temporary files of `rewrite` for this file that a killed run left behind. Claude's own are `<file>.tmp.<pid>.<hex>`."""
    for path in file.parent.iterdir():
        if re.fullmatch(re.escape(file.name) + r"\.lonca-tmp-[a-z0-9_]{8}", path.name):   # the names mkstemp makes below
            with contextlib.suppress(OSError):
                if path.lstat().st_mtime < time.time() - 60:   # a live run writes it in far less
                    path.unlink()


def rewrite(link, change, backup=None):
    """Replace a file Claude also writes by change(its bytes, None when there is no file). Returns the backup file or None; a change
    that returns None writes nothing. ValueError or OSError: nothing changed. The backup and the new file are made before the
    lock is taken; under it the file is only compared and replaced."""
    file = link.resolve()

    def signature():
        try:
            st = file.stat()
        except FileNotFoundError:
            return None
        return st.st_ino, st.st_mtime_ns, st.st_size

    sweep(file)
    for _ in range(20):
        seen = signature()
        old = file.read_bytes() if seen else None
        new = change(old)
        if new is None:
            return None
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".lonca-tmp-")
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(new)
                out.flush()
                os.fsync(out.fileno())
            if seen:
                shutil.copymode(file, tmp)
            saved = None
            if backup and seen:
                saved = link.with_name(f"{link.name}.{backup}")
                saved.write_bytes(old)
                shutil.copymode(file, saved)
            with claude_lock(link):
                if signature() == seen:
                    os.replace(tmp, file)
                    return saved
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
    raise ValueError("other processes keep writing it")


def prune(below=None, dry=False, backup="lonca.bak"):
    """Drop the records of gone folders. Returns (their folders, the backup file or None). ValueError or OSError: nothing changed."""
    link = records_file()
    if not link.exists():
        return [], None
    if dry:
        return split(json.loads(link.read_bytes()), below)[1], None
    dropped = []

    def change(old):
        nonlocal dropped
        data, dropped = split(json.loads(old), below)
        return json.dumps(data, indent=2, ensure_ascii=False).encode() if dropped else None

    saved = rewrite(link, change, backup)
    return dropped, saved


def forget(worktree):
    """After a worktree was removed: drop its plugin records. Returns a log line, or None when it had none. Never raises:
    a record that stays is harmless and `lonca prune-plugins` takes it later."""
    try:
        dropped, _ = prune(below=str(worktree))
    except (OSError, ValueError) as error:
        return f"kept the plugin records of {worktree}: {error}"
    return f"dropped {len(dropped)} plugin record(s) of {worktree}" if dropped else None   # "removed" lines are counted by ai-cleanup
