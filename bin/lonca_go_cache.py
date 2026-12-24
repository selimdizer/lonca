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
# Trim it towards a cap: remove only cache entries (<hex>-a / <hex>-d in the 256 two-hex subdirs, the files Go's own trim
# removes), least recently used first. Go's trim.txt is left alone.
# A go command resolves entries to paths and hands them to compile, vet and link, which open them minutes later, so a
# deleted entry is a failed build and not a cache miss. mtime is the only sign of use, and Go refreshes it at most once an
# hour (mtimeInterval in cmd/go/internal/cache/cache.go). So the trim never runs next to a go command, and like Go's own
# cutoff each floor adds that hour. The cap is a soft target: the floors win over it.
MTIME_INTERVAL = HOUR
FLOOR_H = 48
PRESSURE_FLOOR_H = 6    # only while the disk has less than min_free_gb free
PROC = Path("/proc")
# golangci-lint and staticcheck open the cache paths themselves after their `go list` child has ended.
GO_COMMANDS = {"go", "golangci-lint", "staticcheck"}
ENTRY = re.compile(r"[0-9a-f]{64}-[ad]")   # exactly Go's entry names


def command(*args):
    return subprocess.run(args, capture_output=True, text=True)


def go_running():
    """Whether this user, or root (sudo, a container that mounts the cache), runs a go command. Unknown counts as yes."""
    users = {os.geteuid(), 0}
    if PROC.is_dir():
        for proc in PROC.glob("[0-9]*"):
            try:
                if proc.stat().st_uid in users and (proc / "comm").read_text(errors="replace").strip() in GO_COMMANDS:
                    return True
            except OSError:   # the process ended
                continue
        return False
    table = command("ps", "-A", "-o", "uid=", "-o", "comm=")
    if table.returncode:
        return True
    for row in table.stdout.splitlines():
        uid, _, comm = row.strip().partition(" ")
        if int(uid) in users and os.path.basename(comm.strip()) in GO_COMMANDS:
            return True
    return False


def free_gb(cache):
    return shutil.disk_usage(cache).free / 1e9    # the unit `lane` compares min_free_gb with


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
        if os.geteuid() not in (0, st.st_uid):   # as `sudo go run` leaves it: only its owner can empty it
            skipped["entries owned by another user"] += 1
            can_remove = False
        for _, child in tree_entries(entry.path, st):
            if child.st_dev != st.st_dev:
                skipped["cross-device children"] += 1
                can_remove = False   # include the local bytes but keep the whole mounted entry
                continue
            blocks += child.st_blocks
    return blocks * 512, can_remove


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


def min_free_gb():
    try:
        return float(command(BIN / "lonca-config", "min_free_gb", "20").stdout)
    except ValueError:    # `lane` reports the bad value; here it must not lower the floor
        return 0.0


def notice_due(key, now, interval):
    # Cache ticks already hold the trim lock, so only one process can claim a notice.
    receipt = STATE / "go-cache-notices.json"
    previous = read_state(receipt)
    sent = {k: at for k, at in (previous if isinstance(previous, dict) else {}).items()
            if isinstance(at, (int, float)) and 0 <= now - at < 24 * HOUR}
    if key in sent and now - sent[key] < interval:
        return False
    save(receipt, {**sent, key: now})
    return True


def clean_cache(cache, before, free, say, dry):
    """The last resort on a nearly full disk. Go's own command also removes entries in use, so only with no go command."""
    if go_running():
        return False
    text = f"Go build cache {cache} ({before} GB) with `go clean -cache`: only {free:.1f} GB free on its disk"
    if dry:
        say(f"would clear {text}")
        return False
    try:
        done = subprocess.run(["go", "clean", "-cache"], cwd=cache, env=dict(os.environ, GOCACHE=str(cache)),
                              capture_output=True, text=True)
    except OSError as error:
        say(f"could not clear {text}: {error}")
        return False
    if done.returncode:
        say(f"could not clear all of the {text}: {done.stderr.strip()[:300]}")
    else:
        say(f"cleared the {text}")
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
    regular_floor, short_floor = (now_ns - (hours * HOUR + MTIME_INTERVAL) * SECOND_NS for hours in (FLOOR_H, PRESSURE_FLOOR_H))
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
    if skipped:
        text = ("could not scan or trim all of the Go build cache: skipped "
                + ", ".join(f"{n} {what}" for what, n in sorted(skipped.items())))
        if skipped["entries owned by another user"]:
            text += f"; list those with: find {cache} -mindepth 2 -maxdepth 2 -type d ! -user {os.geteuid()}"
        if dry or notice_due("skipped " + ", ".join(sorted(skipped)), now, 24 * HOUR):
            say(text)

    before = f"{total / GIB:.1f}"
    if total <= cap:
        return f"{before} -> {before} GB"

    if go_running():
        if not cache_only or dry or notice_due("go running", now, HOUR):
            say(f"Go build cache {cache}: {before} GB is over the {cap_gb:g} GB cap but a go command is running; left alone")
        return f"{before} -> {before} GB (go is running)"

    free, min_free = free_gb(cache), min_free_gb()
    use_short_floor = free < min_free and total - regular_bytes > cap
    floor = short_floor if use_short_floor else regular_floor
    available = sum(by_hour.values()) if use_short_floor else regular_bytes
    if not available:
        if free < min_free / 2 and clean_cache(cache, before, free, say, dry):
            return f"{before} GB, then go clean -cache"
        if not cache_only or dry or notice_due("age floor", now, HOUR):
            hours = PRESSURE_FLOOR_H if use_short_floor else FLOOR_H
            say(f"Go build cache {cache}: {before} GB is over the {cap_gb:g} GB cap but no removable entries are unused for {hours} h; left alone")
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

    freed, files, failed, first_error = 0, 0, 0, None
    next_check, stopped = 0, False
    deadline = time.monotonic() + 600    # existing per-run deletion budget
    for window in windows:
        if window[0] > window[1] or stopped or freed >= goal or time.monotonic() > deadline:
            continue
        for entry, st, size, can_remove in cache_entries(cache, device, Counter(), window):
            if freed >= goal or time.monotonic() > deadline:
                break
            if time.monotonic() >= next_check:
                if stopped := go_running():
                    break
                next_check = time.monotonic() + 1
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
                    failed, first_error = failed + 1, first_error or f"{entry.path}: {error}"
                    continue
            freed, files = freed + size, files + 1
    if failed and notice_due("not removed", now, 24 * HOUR):
        say(f"could not remove {failed} Go build cache entries, first {first_error}")

    if files or stopped or not cache_only or dry:
        say(f"{'would trim' if dry else 'trimmed'} Go build cache {cache}: {before} GB over the {cap_gb:g} GB cap, "
            f"{'would remove' if dry else 'removed'} {files} least recently used entries, {freed / GIB:.1f} GB"
            + (f"; {PRESSURE_FLOOR_H} h floor because the disk has only {free:.1f} GB free" if use_short_floor else "")
            + ("; stopped because a go command started" if stopped else ""))
    after = f"{(total - freed) / GIB:.1f}"
    # Add up the freed bytes: some filesystems report them as free only later.
    if not stopped and free + freed / 1e9 < min_free / 2 and clean_cache(cache, after, free + freed / 1e9, say, dry):
        after += " GB, then go clean -cache"
        return f"{before} -> {after}"
    return f"{before} -> {after} GB"
