"""Measure and trim Go build caches without keeping an inventory of their entries."""
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

from lonca_walk import tree_entries

BIN = Path(__file__).resolve().parent
GIB = 2**30
HOUR = 3600

# Go's build cache has no size limit (it drops only entries unused for 5 days), so parallel lanes can fill the disk.
# Trim it to a cap: remove only cache entries (<hex>-a / <hex>-d in the 256 two-hex subdirs, the files Go's own trim
# removes), least recently used first; mtime is the recency signal (Go refreshes it when it uses an entry older than 1 h).
# Go's contract is "do not trim what was used in the last day", so entries newer than 24 h stay, unless the cache is
# still above twice the cap: then this run drops to a 2 h floor (an emergency trim; disk safety beats a rebuild).
# A running build copes: a missing entry is a cache miss and is rebuilt, an opened file survives unlink, and writes are
# temp file + rename. Go's trim.txt is left alone.
ENTRY = re.compile(r"[0-9a-f]{64}-[ad]")   # exactly Go's entry names



def command(*args):
    return subprocess.run(args, capture_output=True, text=True)


def cache_entries(cache):
    for i in range(256):
        prefix = f"{i:02x}"
        sub = cache / prefix
        try:
            if not stat.S_ISDIR(sub.lstat().st_mode):
                continue
            with os.scandir(sub) as entries:
                for entry in entries:
                    if entry.name.startswith(prefix) and ENTRY.fullmatch(entry.name):
                        try:
                            st = entry.stat(follow_symlinks=False)
                            if stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode):
                                yield entry, st, allocated(entry, st)
                        except FileNotFoundError:
                            continue  # Go also trims this cache
        except FileNotFoundError:
            continue


def allocated(entry, st):
    blocks = st.st_blocks
    if stat.S_ISDIR(st.st_mode):
        for _, child in tree_entries(entry.path, st):
            if child.st_dev != st.st_dev:
                raise OSError("cache entry crosses filesystems")
            blocks += child.st_blocks
    return blocks * 512


def go_cache_trim(say, dry):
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
    os.nice(10)
    # Lower I/O priority as well where Linux ionice is available.
    if shutil.which("ionice"):
        command("ionice", "-c3", "-p", str(os.getpid()))

    cap = cap_gb * GIB
    now = time.time()
    # Keep the whole recent age range, with one bucket for anything more than 30 days old.
    # This is independent of cache size and measures all shards, including a cache with skewed entry sizes.
    newest = int(now // HOUR)
    oldest = newest - 30 * 24
    by_hour, total = {}, 0
    try:
        for _, st, size in cache_entries(cache):
            bucket = min(newest, max(oldest, int(st.st_mtime // HOUR)))
            by_hour[bucket] = by_hour.get(bucket, 0) + size
            total += size
    except (OSError, RecursionError) as error:
        say(f"Go build cache not trimmed: cannot measure {cache}: {error}")
        return "error"

    before = f"{total / GIB:.1f}"
    if total <= cap:
        return f"{before} -> {before} GB"
    target = cap * 0.8

    def cutoff_for(floor):
        remaining, cutoff = total, None
        # Only remove whole hours that end at or before the age floor.
        latest = int((now - floor * HOUR) // HOUR) - 1
        for bucket in sorted(by_hour):
            if remaining <= target or bucket > latest:
                break
            remaining -= by_hour[bucket]
            cutoff = (bucket + 1) * HOUR
        return cutoff, remaining

    cutoff, remaining = cutoff_for(24)
    emergency = remaining > cap * 2
    if emergency:
        cutoff, _ = cutoff_for(2)
    if cutoff is None:
        floor = 2 if emergency else 24
        say(f"Go build cache {cache}: {before} GB is over the {cap_gb:g} GB cap but nothing is older than {floor} h; left alone")
        return f"{before} -> {before} GB (age floor)"

    freed, files = 0, 0
    deadline = time.monotonic() + 600    # existing per-run deletion budget
    try:
        for entry, st, size in cache_entries(cache):
            if time.monotonic() > deadline:
                break
            if st.st_mtime >= cutoff:
                continue
            if not dry:
                try:
                    again = os.lstat(entry.path)  # a fresh stat: Go could have refreshed or replaced the entry
                    if (again.st_mtime >= cutoff or again.st_ino != st.st_ino or again.st_dev != st.st_dev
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
    except (OSError, RecursionError) as error:
        say(f"could not finish trimming Go build cache {cache}: {error}")

    say(f"{'would trim' if dry else 'trimmed'} Go build cache {cache}: {before} GB over the {cap_gb:g} GB cap, "
        f"{'would remove' if dry else 'removed'} {files} least recently used entries, {freed / GIB:.1f} GB"
        + ("; EMERGENCY trim: the cache stayed above twice the cap (floor 2 h)" if emergency else ""))
    return f"{before} -> {(total - freed) / GIB:.1f} GB"
