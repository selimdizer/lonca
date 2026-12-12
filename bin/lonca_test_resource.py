"""Path and name shared by test-slot and the lane resource guard."""
import re
from pathlib import Path

RESOURCE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
COMMAND_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]*")


def slots_dir():
    return Path.home() / ".local/state/lonca/test-slots"


def resource_dir(name):
    # Preserve distinct names on case-insensitive macOS filesystems.
    return slots_dir() / "resources" / name.encode("ascii").hex()
