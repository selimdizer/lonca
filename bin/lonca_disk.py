"""Space on the filesystems that hold Lonca's lane files."""
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from typing import NamedTuple

BIN = Path(__file__).resolve().parent
GIB = 2**30


class BtrfsSpace(NamedTuple):
    mount: Path
    unallocated: int
    metadata_used: int
    metadata_total: int
    mixed: bool


def _btrfs_mount(path):
    """Use the kernel's mount ID so bind mounts and overmounts select the actual filesystem."""
    if not hasattr(os, "O_PATH"):
        return None
    try:
        fd = os.open(path, os.O_PATH)
        try:
            info = Path(f"/proc/self/fdinfo/{fd}").read_text()
            mount_id = next((line.split()[1] for line in info.splitlines() if line.startswith("mnt_id:")), None)
            with open("/proc/self/mountinfo", errors="surrogateescape") as mounts:
                for row in mounts:
                    if row.split(" ", 1)[0] == mount_id:
                        fields, _, filesystem = row.partition(" - ")
                        if filesystem.startswith("btrfs "):
                            target = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields.split()[4])
                            return Path(target)
                        return None
        finally:
            os.close(fd)
    except (OSError, IndexError):
        return None


def _btrfs_usage(command, mount, timeout):
    try:
        usage = subprocess.check_output([command, "filesystem", "usage", "-b", mount], text=True,
                                        stderr=subprocess.DEVNULL, env=dict(os.environ, LC_ALL="C"), timeout=timeout)
        unallocated = None
        used, total, mixed = 0, 0, False
        for line in usage.splitlines():
            line = line.strip()
            if line.startswith("Device unallocated:"):
                raw = line.partition(":")[2].strip()
                if unallocated is not None or not raw.isdecimal():
                    return None
                unallocated = int(raw)
            if line.startswith(("Metadata,", "Data+Metadata,")):
                group = re.fullmatch(r"[^:]+:\s*Size:\s*([0-9]+),\s*Used:\s*([0-9]+)(?:\s+\([^()]*\))?", line)
                if group is None:
                    return None
                size, consumed = map(int, group.groups())
                if consumed > size:
                    return None
                used += consumed
                total += size
                mixed |= line.startswith("Data+Metadata,")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    if unallocated is not None and total:
        return BtrfsSpace(mount, unallocated, used, total, mixed)
    return None


def disk_space(path, *, check_btrfs=True, btrfs_cache=None, timeout=None):
    """Return (statfs free bytes, optional BtrfsSpace) for an existing path."""
    free = shutil.disk_usage(path).free
    if not check_btrfs or not (command := shutil.which("btrfs")) or (mount := _btrfs_mount(path)) is None:
        return free, None
    if btrfs_cache is None:
        return free, _btrfs_usage(command, mount, timeout)
    if mount not in btrfs_cache:
        btrfs_cache[mount] = _btrfs_usage(command, mount, timeout)
    return free, btrfs_cache[mount]


def _config(key, default):
    return subprocess.check_output([BIN / "lonca-config", key, str(default)], stderr=subprocess.PIPE, text=True).strip()


def _min_unallocated():
    raw = _config("min_unallocated_gb", 20)
    try:
        minimum = float(raw)
        if math.isfinite(minimum) and minimum >= 0:
            return minimum
    except ValueError:
        pass
    raise ValueError(f"min_unallocated_gb in Lonca's config.toml must be a non-negative number: {raw!r}")


def btrfs_pressured(usage, minimum):
    """Check the unallocated and metadata limits together, or report unavailable usage."""
    if usage is None:
        return None
    return usage.unallocated < minimum * GIB and 10 * usage.metadata_used > 9 * usage.metadata_total


def _pressure(usage, minimum):
    if not btrfs_pressured(usage, minimum):
        return None
    mount = shlex.quote(str(usage.mount))
    data_usage = 5 if usage.mixed else 10  # mixed data and metadata balance filters must match
    return (f"btrfs disk pressure on {mount}: {usage.unallocated / GIB:.1f} GiB unallocated "
            f"(min_unallocated_gb {minimum:g}), metadata {usage.metadata_used / usage.metadata_total:.1%} used. "
            f"Run a filtered balance as root (`btrfs balance start -dusage={data_usage} -musage=5 {mount}`). "
            "See https://github.com/kdave/btrfsmaintenance for periodic filtered balances.")


def btrfs_warning(tmpdir=None):
    """One warning about any pressured lane filesystems, including before those folders exist."""
    if not hasattr(os, "O_PATH") or not shutil.which("btrfs"):
        return None
    from lonca_registry import DEFAULT_TMPDIR, WORKTREE_ROOT
    try:
        minimum = _min_unallocated()
        if minimum == 0:
            return None
        if tmpdir is None:
            tmpdir = _config("tmpdir", DEFAULT_TMPDIR)
    except ValueError as error:   # the same complaint check_lane refuses with
        return str(error)
    except (OSError, subprocess.CalledProcessError):
        return None
    messages, usages = [], {}
    for target in (Path(tmpdir), WORKTREE_ROOT):
        if not target.is_absolute():
            continue
        try:
            # Check the enclosing filesystem before lane creates the directory.
            target = target.resolve()
            path = next(p for p in (target, *target.parents) if p.exists())
            _, usage = disk_space(path, btrfs_cache=usages)
        except (OSError, RuntimeError, StopIteration):
            continue
        message = _pressure(usage, minimum)
        if message and message not in messages:
            messages.append(message)
    return " ".join(messages) or None


def check_lane(min_free, paths):
    try:
        need = float(min_free)
    except ValueError:
        sys.exit(f"lane: min_free_gb in ~/.config/lonca/config.toml is not a number: {min_free!r}")
    try:
        minimum = _min_unallocated()
    except (OSError, ValueError) as error:
        sys.exit(f"lane: {error}")
    except subprocess.CalledProcessError as error:
        sys.exit(error.stderr.strip() or str(error))
    usages = {}
    for path in paths:
        free, usage = disk_space(path, check_btrfs=minimum > 0, btrfs_cache=usages)
        free /= 1e9
        if free < need:
            sys.exit(f"lane: only {free:.1f} GB free on the disk of {path}, need {need:g} GB (min_free_gb); not starting a lane.\n"
                     "Free space: close finished lanes (lane --close <name>), run ai-cleanup, remove old worktrees under "
                     "~/.herdr/worktrees, check `docker system df`.")
        message = _pressure(usage, minimum)
        if message:
            sys.exit(f"lane: {message}\nNot starting a lane.")


if __name__ == "__main__":
    check_lane(sys.argv[1], sys.argv[2:])
