"""Measure and trim Go build caches without keeping an inventory of their entries."""
from collections import Counter
from contextlib import nullcontext
import errno
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

from lonca_registry import STATE, read_state, save, state_lock
from lonca_walk import remove_tree, tree_entries

BIN = Path(__file__).resolve().parent
GIB = 2**30
HOUR = 3600
SECOND_NS = 10**9
HOUR_NS = HOUR * SECOND_NS

# Go's build cache has no size limit (it drops only entries unused for 5 days), so parallel lanes can fill the disk.
# Trim it towards a cap: remove only cache entries (<hex>-a / <hex>-d in the 256 two-hex subdirs, the files Go's own trim
# removes), least recently used first. Go's trim.txt is left alone.
# A go command resolves entries to paths and hands them to compile, vet and link, which open them minutes later, so a
# deleted entry is a failed build and not a cache miss. mtime is the only sign of use, and Go refreshes it at most once an
# hour (mtimeInterval in cmd/go/internal/cache/cache.go). Each floor therefore adds that hour, as Go's own cutoff does:
# an entry past a floor of N hours has been unused for at least N hours, so a go command shorter than that cannot need it.
# No check for running go commands: on a busy machine one always runs, and the floor already protects it.
# (Go cannot refresh a file another user owns, so such a file can look unused; Go's own trim has the same limit.)
MTIME_INTERVAL = HOUR
ENTRY = re.compile(r"[0-9a-f]{64}-[ad]")   # exactly Go's entry names


def command(*args):
    return subprocess.run(args, capture_output=True, text=True)


def foreign(st):
    """A directory of another user (`sudo go run` leaves one) can only be emptied by its owner."""
    return stat.S_ISDIR(st.st_mode) and os.geteuid() not in (0, st.st_uid)


def cache_entries(root, device, skipped, window=None):
    """Yield each entry of the cache open at descriptor `root` with the descriptor of its open shard, valid until the next one: a shard
    is reached only through the one and an entry only through the other, so a folder put in the place of either leads nowhere."""
    for i in range(256):
        prefix = f"{i:02x}"
        try:
            shard = os.open(prefix, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
        except OSError as error:
            if error.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):   # absent, or not a directory
                skipped["shards"] += 1
            continue
        try:
            if os.fstat(shard).st_dev != device:
                skipped["shards"] += 1
                continue
            with os.scandir(shard) as entries:
                for entry in entries:
                    if not (entry.name.startswith(prefix) and ENTRY.fullmatch(entry.name)):
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if st.st_dev != device:
                            skipped["entries"] += 1
                        elif stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode):
                            if window is None or window[0] <= st.st_mtime_ns <= window[1]:
                                size, can_remove = allocated(entry, st, skipped, shard)
                                yield entry, st, size, can_remove, shard
                    except (OSError, RecursionError):
                        skipped["entries"] += 1
        except OSError:
            skipped["shards"] += 1
        finally:
            os.close(shard)


def allocated(entry, st, skipped, shard):
    blocks, can_remove = st.st_blocks, True
    if stat.S_ISDIR(st.st_mode):
        if foreign(st):
            skipped["entries owned by another user"] += 1
            can_remove = False
        for _, child in tree_entries(entry.name, st, parent=shard):
            if child.st_dev != st.st_dev:
                skipped["cross-device children"] += 1
                can_remove = False   # include the local bytes but keep the whole mounted entry
                continue
            if foreign(child):   # a delete would stop halfway
                skipped["entries owned by another user"] += 1
                can_remove = False
            blocks += child.st_blocks
    return blocks * 512, can_remove


def number(key, default):
    result = command(BIN / "lonca-config", key, default)
    raw = result.stdout.strip()
    try:
        value = float(raw)
        if result.returncode == 0 and 0 <= value < float("inf"):
            return value
    except ValueError:
        pass
    raise ValueError(f"{key} in ~/.config/lonca/config.toml is not a number: {raw!r}")


def open_cache(raw):
    """The real path of the Go cache at `raw` and its open folder. That folder itself has to hold Go's README: what the path names
    can change until it is open."""
    if not os.path.isabs(raw):
        raise FileNotFoundError(raw)
    cache = Path(os.path.realpath(raw))
    root = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not stat.S_ISREG(os.stat("README", dir_fd=root).st_mode):
            raise FileNotFoundError(raw)
    except OSError:
        os.close(root)
        raise
    return cache, root


def go_cache_trim(say, dry, *, cache_only=False):
    try:
        cap_gb = number("go_cache_max_gb", "50")
        if cap_gb == 0:
            return "off"
        floors = number("go_cache_floor_hours", "24"), number("go_cache_safe_floor_hours", "2")
    except ValueError as error:
        say(f"Go build cache not trimmed: {error}")
        return "error"

    setting = command(BIN / "lonca-config", "gocache")
    configured = setting.stdout.strip()
    if not configured and not shutil.which("go"):
        return "skipped (no go)"
    raw = configured or command("go", "env", "GOCACHE").stdout.strip()
    try:
        cache, root = open_cache(raw)
    except (FileNotFoundError, NotADirectoryError):
        say(f"Go build cache not trimmed: {raw!r} ({'gocache config key' if configured else 'go env GOCACHE'}) is not an existing Go cache")
        return "none"
    except (OSError, ValueError) as error:   # ValueError: a NUL in the path
        say(f"Go build cache not trimmed: cannot open {raw!r}: {error}")
        return "error"
    try:
        lock = nullcontext(True) if dry else state_lock(STATE / "go-cache.json", blocking=False)
        with lock as acquired:
            if not acquired:
                return "skipped (cache check already running)"
            return measure_and_trim(cache, root, cap_gb, floors, say, dry, cache_only)
    finally:
        os.close(root)


def notice_due(key, now, interval):
    # Cache ticks already hold the trim lock, so only one process can claim a notice.
    receipt = STATE / "go-cache-age-floor.json"
    previous = read_state(receipt)
    sent = {k: at for k, at in (previous if isinstance(previous, dict) else {}).items()
            if isinstance(at, (int, float)) and 0 <= now - at < 24 * HOUR}
    if key in sent and now - sent[key] < interval:
        return False
    save(receipt, {**sent, key: now})
    return True


def lru_cutoff(root, device, lower, upper, remaining):
    """Find the last timestamp needed in the boundary hour, without sorting entries in memory."""
    # Each scan narrows the time window by up to 1024, with a fixed-size histogram.
    while lower < upper:
        bins = [0] * 1024
        width = (upper - lower) // len(bins) + 1
        for _, st, size, can_remove, _ in cache_entries(root, device, Counter(), (lower, upper)):
            if can_remove:
                bins[(st.st_mtime_ns - lower) // width] += size
        for index, size in enumerate(bins):
            if size >= remaining:
                lower += index * width
                upper = min(upper, lower + width - 1)
                break
            remaining -= size
        else:
            # Go trimmed or refreshed part of this window while we were measuring.
            return upper
    return upper


def measure_and_trim(cache, root, cap_gb, floors, say, dry, cache_only):
    """Every read and delete goes through the open folder `root`; `cache` is its path, for the messages."""
    device = os.fstat(root).st_dev
    os.nice(10)
    # Lower I/O priority as well where Linux ionice is available.
    if shutil.which("ionice"):
        command("ionice", "-c3", "-p", str(os.getpid()))

    cap = cap_gb * GIB
    now = time.time()
    now_ns = int(now * SECOND_NS)
    regular_floor, short_floor = (int(now_ns - (hours * HOUR + MTIME_INTERVAL) * SECOND_NS) for hours in floors)
    regular_floor = min(regular_floor, short_floor)
    # Keep 30 days of hour buckets, with one bucket for the older tail.
    first_bucket = now_ns // HOUR_NS - 30 * 24
    oldest = short_floor
    by_hour, total, regular_bytes = {}, 0, 0
    skipped = Counter()
    for _, st, size, can_remove, _ in cache_entries(root, device, skipped):
        total += size
        if can_remove and st.st_mtime_ns <= short_floor:
            oldest = min(oldest, st.st_mtime_ns)
            bucket = max(first_bucket, st.st_mtime_ns // HOUR_NS)
            by_hour[bucket] = by_hour.get(bucket, 0) + size
            if st.st_mtime_ns <= regular_floor:
                regular_bytes += size
    if skipped:
        text = ("could not scan or trim all of the Go build cache: skipped "
                + ", ".join(f"{n} {what}" for what, n in sorted(skipped.items())))
        if skipped["entries owned by another user"]:
            text += f"; list those with: find {cache} -mindepth 2 -type d ! -user {os.geteuid()}"
        if dry or notice_due("skipped " + ", ".join(sorted(skipped)), now, 24 * HOUR):
            say(text)

    before = f"{total / GIB:.1f}"
    if total <= cap:
        return f"{before} -> {before} GB"

    use_short_floor = total - regular_bytes > cap
    floor = short_floor if use_short_floor else regular_floor
    available = sum(by_hour.values()) if use_short_floor else regular_bytes
    if not available:
        if not cache_only or dry or notice_due("age floor", now, HOUR):
            say(f"Go build cache {cache}: {before} GB is over the {cap_gb:g} GB cap but no removable entries are unused for {floors[1]:g} h; left alone")
        return f"{before} -> {before} GB (age floor)"

    # Entries past the preferred floor make room for the next hours; younger ones go only as far as the cap needs.
    goal = total - (cap if use_short_floor else cap * 0.8)
    windows = [(oldest, floor)]
    if available > goal:
        remaining = goal
        for bucket in sorted(by_hour):
            if by_hour[bucket] >= remaining:
                lower = oldest if bucket == first_bucket else bucket * HOUR_NS
                upper = min(floor, (bucket + 1) * HOUR_NS - 1)
                cutoff = lru_cutoff(root, device, lower, upper, remaining)
                # Always exhaust older entries before any ties at the cutoff timestamp.
                windows = [(oldest, cutoff - 1), (cutoff, cutoff)]
                break
            remaining -= by_hour[bucket]

    freed, files, failed, first_error = 0, 0, 0, None
    deadline = time.monotonic() + 600    # existing per-run deletion budget
    for window in windows:
        if window[0] > window[1] or freed >= goal or time.monotonic() > deadline:
            continue
        for entry, st, size, can_remove, shard in cache_entries(root, device, Counter(), window):
            if freed >= goal or time.monotonic() > deadline:
                break
            if not can_remove:
                continue
            if not dry:
                try:
                    again = os.stat(entry.name, dir_fd=shard, follow_symlinks=False)  # Go could have refreshed or replaced the entry
                    if (again.st_mtime_ns != st.st_mtime_ns or again.st_ino != st.st_ino or again.st_dev != st.st_dev
                            or again.st_mode != st.st_mode):
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        remove_tree(entry.name, st, parent=shard)
                    else:
                        os.unlink(entry.name, dir_fd=shard)
                except FileNotFoundError:
                    continue
                except OSError as error:
                    failed, first_error = failed + 1, first_error or f"{cache / entry.name[:2] / entry.name}: {error}"
                    continue
            freed, files = freed + size, files + 1
    if failed and notice_due("not removed", now, 24 * HOUR):
        say(f"could not remove {failed} Go build cache entries, first {first_error}")

    if files or not cache_only or dry:
        say(f"{'would trim' if dry else 'trimmed'} Go build cache {cache}: {before} GB over the {cap_gb:g} GB cap, "
            f"{'would remove' if dry else 'removed'} {files} least recently used entries, {freed / GIB:.1f} GB"
            + (f"; {floors[1]:g} h floor because the {floors[0]:g} h pass could not meet the cap" if use_short_floor else ""))
    return f"{before} -> {(total - freed) / GIB:.1f} GB"
