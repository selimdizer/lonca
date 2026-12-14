"""Measure and trim Go build caches without keeping an inventory of their entries."""
from collections import Counter
from contextlib import nullcontext
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

from lonca_registry import STATE, read_state, save, state_lock
from lonca_walk import tree_entries

BIN = Path(__file__).resolve().parent
GIB = 2**30
HOUR = 3600
SECOND_NS = 10**9
HOUR_NS = HOUR * SECOND_NS

# Go's build cache has no size limit (it drops only entries unused for 5 days), so parallel lanes can fill the disk.
# Trim it to a cap: remove only cache entries (<hex>-a / <hex>-d in the 256 two-hex subdirs, the files Go's own trim
# removes), least recently used first; mtime is the recency signal (Go refreshes it when it uses an entry older than 1 h).
# Prefer entries unused for 24 h. If those cannot bring the cache under its cap, also evict entries unused for at
# least an hour. The one-hour floor protects fresh build outputs even when the cap cannot be met.
# A running build copes: a missing entry is a cache miss and is rebuilt, an opened file survives unlink, and writes are
# temp file + rename. Go's trim.txt is left alone.
ENTRY = re.compile(r"[0-9a-f]{64}-[ad]")   # exactly Go's entry names



def command(*args):
    return subprocess.run(args, capture_output=True, text=True)


def cache_entries(cache, device, skipped, window=None):
    for i in range(256):
        prefix = f"{i:02x}"
        sub = cache / prefix
        try:
            shard = sub.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            skipped["shards"] += 1
            continue
        if not stat.S_ISDIR(shard.st_mode):
            continue
        if shard.st_dev != device:
            skipped["shards"] += 1
            continue
        try:
            with os.scandir(sub) as entries:
                for entry in entries:
                    if not (entry.name.startswith(prefix) and ENTRY.fullmatch(entry.name)):
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                        if st.st_dev != device:
                            skipped["entries"] += 1
                        elif stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode):
                            if window is None or window[0] <= st.st_mtime_ns <= window[1]:
                                size, can_remove = allocated(entry, st, skipped)
                                yield entry, st, size, can_remove
                    except (OSError, RecursionError):
                        skipped["entries"] += 1
        except OSError:
            skipped["shards"] += 1


def allocated(entry, st, skipped):
    blocks, can_remove = st.st_blocks, True
    if stat.S_ISDIR(st.st_mode):
        for _, child in tree_entries(entry.path, st):
            if child.st_dev != st.st_dev:
                skipped["cross-device children"] += 1
                can_remove = False   # include the local bytes but keep the whole mounted entry
                continue
            blocks += child.st_blocks
    return blocks * 512, can_remove


def log_skips(say, phase, skipped):
    if skipped:
        counts = ", ".join(f"{n} {what}" for what, n in sorted(skipped.items()))
        say(f"could not scan all of the Go build cache during {phase}: skipped {counts}")


def go_cache_trim(say, dry, *, cache_only=False):
    cap_result = command(BIN / "lonca-config", "go_cache_max_gb", "50")
    raw_cap = cap_result.stdout.strip()
    try:
        cap_gb = float(raw_cap)
        if cap_result.returncode or not 0 <= cap_gb < float("inf"):
            raise ValueError
    except ValueError:
        say(f"Go build cache not trimmed: go_cache_max_gb in ~/.config/lonca/config.toml is not a number: {raw_cap!r}")
        return "error"
    if cap_gb == 0:
        return "off"

    setting = command(BIN / "lonca-config", "gocache")
    configured = setting.stdout.strip()
    if not configured and not shutil.which("go"):
        return "skipped (no go)"
    raw = configured or command("go", "env", "GOCACHE").stdout.strip()
    if not os.path.isabs(raw) or not os.path.isfile(os.path.join(raw, "README")):
        say(f"Go build cache not trimmed: {raw!r} ({'gocache config key' if configured else 'go env GOCACHE'}) is not an existing Go cache")
        return "none"
    cache = Path(os.path.realpath(raw))
    lock = nullcontext(True) if dry else state_lock(STATE / "go-cache.json", blocking=False)
    with lock as acquired:
        if not acquired:
            return "skipped (cache check already running)"
        return measure_and_trim(cache, cap_gb, say, dry, cache_only)


def age_floor_log_due(now):
    # Cache ticks already hold the trim lock, so only one process can claim this hour.
    receipt = STATE / "go-cache-age-floor.json"
    previous = read_state(receipt)
    last = previous.get("at") if isinstance(previous, dict) else None
    if isinstance(last, (int, float)) and 0 <= now - last < HOUR:
        return False
    save(receipt, {"at": now})
    return True


def lru_cutoff(cache, device, lower, upper, remaining):
    """Find the last timestamp needed in the boundary hour, without sorting entries in memory."""
    # Each scan narrows the time window by up to 1024, with a fixed-size histogram.
    while lower < upper:
        bins = [0] * 1024
        width = (upper - lower) // len(bins) + 1
        for _, st, size, can_remove in cache_entries(cache, device, Counter(), (lower, upper)):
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


def measure_and_trim(cache, cap_gb, say, dry, cache_only):
    try:
        device = cache.stat().st_dev
    except OSError as error:
        say(f"Go build cache not trimmed: cannot open {cache}: {error}")
        return "error"
    os.nice(10)
    # Lower I/O priority as well where Linux ionice is available.
    if shutil.which("ionice"):
        command("ionice", "-c3", "-p", str(os.getpid()))

    cap = cap_gb * GIB
    now = time.time()
    now_ns = int(now * SECOND_NS)
    regular_floor, short_floor = now_ns - 24 * HOUR_NS, now_ns - HOUR_NS
    # Keep 30 days of hour buckets, with one bucket for the older tail.
    first_bucket = now_ns // HOUR_NS - 30 * 24
    oldest = short_floor
    by_hour, total, regular_bytes = {}, 0, 0
    skipped = Counter()
    for _, st, size, can_remove in cache_entries(cache, device, skipped):
        total += size
        if can_remove and st.st_mtime_ns <= short_floor:
            oldest = min(oldest, st.st_mtime_ns)
            bucket = max(first_bucket, st.st_mtime_ns // HOUR_NS)
            by_hour[bucket] = by_hour.get(bucket, 0) + size
            if st.st_mtime_ns <= regular_floor:
                regular_bytes += size
    log_skips(say, "measurement", skipped)

    before = f"{total / GIB:.1f}"
    if total <= cap:
        return f"{before} -> {before} GB"

    use_short_floor = total - regular_bytes > cap
    floor = short_floor if use_short_floor else regular_floor
    available = sum(by_hour.values()) if use_short_floor else regular_bytes
    if not available:
        if not cache_only or dry or age_floor_log_due(now):
            say(f"Go build cache {cache}: {before} GB is over the {cap_gb:g} GB cap but no removable entries are older than 1 h; left alone")
        return f"{before} -> {before} GB (age floor)"

    goal = total - cap * 0.8
    windows = [(oldest, floor)]
    if available > goal:
        remaining = goal
        for bucket in sorted(by_hour):
            if by_hour[bucket] >= remaining:
                lower = oldest if bucket == first_bucket else bucket * HOUR_NS
                upper = min(floor, (bucket + 1) * HOUR_NS - 1)
                cutoff = lru_cutoff(cache, device, lower, upper, remaining)
                # Always exhaust older entries before any ties at the cutoff timestamp.
                windows = [(oldest, cutoff - 1), (cutoff, cutoff)]
                break
            remaining -= by_hour[bucket]

    freed, files = 0, 0
    deadline = time.monotonic() + 600    # existing per-run deletion budget
    skipped = Counter()
    for window in windows:
        if window[0] > window[1] or freed >= goal or time.monotonic() > deadline:
            continue
        for entry, st, size, can_remove in cache_entries(cache, device, skipped, window):
            if freed >= goal or time.monotonic() > deadline:
                break
            if not can_remove:
                continue
            if not dry:
                try:
                    again = os.lstat(entry.path)  # Go could have refreshed or replaced the entry
                    if (again.st_mtime_ns != st.st_mtime_ns or again.st_ino != st.st_ino or again.st_dev != st.st_dev
                            or again.st_mode != st.st_mode):
                        continue
                    if stat.S_ISDIR(st.st_mode):
                        shutil.rmtree(entry.path)
                    else:
                        os.unlink(entry.path)
                except FileNotFoundError:
                    continue
                except OSError as error:
                    say(f"could not remove Go build cache entry {entry.path}: {error}")
                    continue
            freed, files = freed + size, files + 1
    log_skips(say, "trim", skipped)

    if files or not cache_only or dry:
        say(f"{'would trim' if dry else 'trimmed'} Go build cache {cache}: {before} GB over the {cap_gb:g} GB cap, "
            f"{'would remove' if dry else 'removed'} {files} least recently used entries, {freed / GIB:.1f} GB"
            + ("; 1 h floor because the 24 h pass could not meet the cap" if use_short_floor else ""))
    return f"{before} -> {(total - freed) / GIB:.1f} GB"
