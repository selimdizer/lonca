"""Named locks shared by test-slot and the lane resource guard."""
import fcntl
import os
import re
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
