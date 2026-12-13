"""Named locks shared by test-slot and the lane resource guard."""
import fcntl
import os
import re
import stat
import time
from pathlib import Path

RESOURCE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
COMMAND_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")


def slots_dir():
    return Path.home() / ".local/state/lonca/test-slots"


def resource_dir(name):
    # Preserve distinct names on case-insensitive macOS filesystems.
    return slots_dir() / "resources" / name.encode("ascii").hex()


def resource_held(name):
    markers = os.environ.get("LONCA_TEST_RESOURCE", "").split(",")
    own = {marker.encode() for marker in markers if marker.startswith(name + ":")}
    if not own:
        return False
    try:
        fd = os.open(resource_dir(name) / "slot-0", os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return os.read(fd, 256).partition(b"\n")[0] in own
        finally:
            os.close(fd)
    except OSError:
        pass
    return False


WAIT_FRESH = 15   # seconds: a waiter refreshes its queue entry every poll (2 s); a stopped or hung one stops counting


def probe(path):
    """(holder text, mtime) of a lock held right now, else None (free, missing or unreadable). Probing creates nothing."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None   # a stray directory or FIFO is not a lock
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        return None
    except BlockingIOError:
        return os.read(fd, 4096).decode(errors="replace"), os.fstat(fd).st_mtime
    finally:
        os.close(fd)


def held_slots(folder=None):
    """Heavy slots held now, as (known, unknown): known is (class, project, text). A holder registers a complete, locked entry under holders/
    (renamed into place, so it is never half written); a held slot with no entry yet counts as `unknown`, which
    callers charge to their own project."""
    folder = folder or slots_dir()
    known, locked = [], {"long": 0, "short": 0}
    for cls, pattern in (("long", "slot-*"), ("short", "short-*")):
        locked[cls] = sum(1 for path in folder.glob(pattern) if probe(path))
    try:
        entries = sorted(p for p in (folder / "holders").iterdir() if not p.name.startswith("."))
    except OSError:
        entries = []
    for entry in entries:
        info = probe(entry)
        if info is None:
            entry.unlink(missing_ok=True)   # its holder and every descendant are gone
            continue
        cls, _, rest = info[0].partition("\n")   # "<class>\n<project>\n<since ... command>"
        project, _, text = rest.partition("\n")
        known.append((cls, project, text.strip()))
    unknown = {c: max(0, locked[c] - sum(1 for k in known if k[0] == c)) for c in locked}
    return known, unknown


def waiting_projects(queue):
    """The projects of the live waiters in a queue folder: entry locked by its waiter and refreshed recently."""
    found = []
    try:
        entries = sorted(queue.iterdir())
    except OSError:
        return found
    now = time.time()
    for entry in entries:
        info = probe(entry)
        if info is not None and now - info[1] < WAIT_FRESH:
            found.append(info[0])
    return found
