#!/usr/bin/env python3
"""Read-only host metrics shared by the health timer and lonca doctor."""
from collections import deque
from datetime import datetime
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
from typing import NamedTuple, Optional

from lonca_disk import BtrfsSpace, GIB, _btrfs_mount, btrfs_pressured, disk_space
from lonca_registry import DEFAULT_TMPDIR, STATE, WORKTREE_ROOT, read_state, save, state_lock
from lonca_settings import read_settings

BIN = Path(__file__).resolve().parent

# A zero threshold turns off that alert while keeping the measurement visible.
LIMITS = {
    "health_min_available_pct": 10,
    "health_swap_pct": 90,
    "health_memory_some_pct": 20,
    "health_memory_full_pct": 10,
    "health_io_some_pct": 30,
    "health_io_full_pct": 15,
    "health_io_ms": 0,
    "health_disk_pct": 90,
    "min_unallocated_gb": 20,
}
TICKS = {"health_bad_ticks": 2, "health_good_ticks": 2}


class Metric(NamedTuple):
    name: str
    value: Optional[float]
    unit: str
    setting: Optional[str] = None
    low: bool = False
    btrfs_usage: Optional[BtrfsSpace] = None

    def display(self):
        return f"{self.name} {self.value:.3g}{self.unit}" if self.value is not None else f"{self.name} unavailable"

    def exceeded(self, limits):
        limit = limits.get(self.setting, 0)
        if limit == 0:
            return False
        if self.setting == "min_unallocated_gb":
            return btrfs_pressured(self.btrfs_usage, limit)
        if self.value is None:
            return None
        return self.value < limit if self.low else self.value >= limit


def command(*args, timeout=5):
    try:
        result = subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout,
                                env=dict(os.environ, LC_ALL="C"))
        return result.stdout if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def config():
    limits = {}
    invalid = []
    defaults = {**LIMITS, **TICKS}
    try:
        values = read_settings([*defaults, "tmpdir"])
    except (OSError, SyntaxError, ValueError):
        values = {}
        invalid.append("config.toml")
    for key, default in defaults.items():
        try:
            value = float(str(values.get(key, default)))
            if not math.isfinite(value) or value < 0 or key.endswith("_pct") and value > 100:
                raise ValueError
            if key in TICKS and (value < 1 or not value.is_integer()):
                raise ValueError
            limits[key] = value
        except ValueError:
            limits[key] = default
            invalid.append(key)
    tmpdir = os.path.expanduser(str(values.get("tmpdir", DEFAULT_TMPDIR)))
    return limits, invalid, tmpdir


def read_text(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ""


def percent(used, total):
    if total:
        return min(100, max(0, 100 * used / total))
    return 0


def linux_memory(text):
    sizes = {key: int(value) for key, value in re.findall(r"^(\w+):\s+(\d+)\s+kB$", text, re.M)}
    mem, available = sizes.get("MemTotal"), sizes.get("MemAvailable")
    swap, free = sizes.get("SwapTotal"), sizes.get("SwapFree")
    return (None if not mem or available is None else percent(mem - available, mem),
            None if swap is None or free is None else percent(swap - free, swap))


def mac_memory(vm, ram, swap_usage):
    # In-use memory as in Activity Monitor: anonymous less purgeable, wired and the physical compressor.
    page_size = re.search(r"page size of (\d+) bytes", vm)
    counts = {key: int(value) for key, value in re.findall(r"^([^:\n]+):\s*(\d+)\.$", vm, re.M)}
    ram = (ram or "").strip()
    fields = ("Anonymous pages", "Pages purgeable", "Pages wired down", "Pages occupied by compressor")
    memory = None
    if page_size and ram.isdecimal() and int(ram) and all(key in counts for key in fields):
        anonymous, purgeable, wired, compressor = (counts[key] for key in fields)
        memory = percent((max(0, anonymous - purgeable) + wired + compressor) * int(page_size[1]), int(ram))
    values = re.search(r"total = ([\d.]+)([KMG])\s+used = ([\d.]+)([KMG])", swap_usage or "")
    units = {"K": 2**10, "M": 2**20, "G": GIB}
    swap = percent(float(values[3]) * units[values[4]], float(values[1]) * units[values[2]]) if values else None
    return memory, swap


def mac_io(text):
    # The last row is the recent interval. Each device contributes (sectors/s, transfers/s, ms/transaction).
    rows = [row.split() for row in text.splitlines() if re.fullmatch(r"\s*[\d.]+(?:\s+[\d.]+)+\s*", row)]
    if len(rows) < 2 or len(rows[-1]) % 3:
        return None
    return max(map(float, rows[-1][2::3]))


def disks(tmpdir):
    btrfs_cache, devices, mounts = {}, set(), set()
    paths = [("root", Path("/")), ("home", Path.home()), ("worktrees", WORKTREE_ROOT)]
    if os.path.isabs(tmpdir):
        paths.append(("tmp", Path(tmpdir)))
    else:
        yield Metric("disk tmp", None, "%", "health_disk_pct")
    for label, path in paths:
        name = f"disk {label}"
        try:
            while not path.exists() and path != path.parent:
                path = path.parent
            device = path.stat().st_dev
            if device in devices:
                continue
            usage = shutil.disk_usage(path)
            devices.add(device)
            yield Metric(name, percent(usage.used, usage.used + usage.free), "%", "health_disk_pct")
            mount = _btrfs_mount(path)
            if mount is not None and mount not in mounts:
                mounts.add(mount)
                _, space = disk_space(path, btrfs_cache=btrfs_cache, timeout=5)
                yield Metric(name + " btrfs unallocated", space.unallocated / GIB if space else None,
                             " GiB", "min_unallocated_gb", low=True, btrfs_usage=space)
                yield Metric(name + " btrfs metadata", percent(space.metadata_used, space.metadata_total) if space else None, "%")
        except OSError:
            yield Metric(name, None, "%", "health_disk_pct")


def containers(text, now):
    if text is None:
        return None, None
    rows = text.splitlines()
    oldest = 0
    for row in rows:
        try:
            created = datetime.strptime(" ".join(row.split()[:3]), "%Y-%m-%d %H:%M:%S %z").timestamp()
        except ValueError:
            return len(rows), None
        oldest = max(oldest, (now - created) / 3600)
    return len(rows), oldest


BROWSER = re.compile(r"(?:^|/)(?:chrome(?:-headless-shell)?|chromium(?:-browser)?|headless_shell|Google Chrome|firefox|firefox-bin)(?=\s|$)", re.I)
MCP = re.compile(r"(?<![\w.-])(?:mcp-server(?:-[\w.-]+)?|[\w.-]+-mcp(?:-server)?|@playwright/mcp|@modelcontextprotocol/server-[\w.-]+)(?![\w.-])")


def orphans(text, uid):
    if text is None:
        return None, None
    browsers = mcps = 0
    for row in text.splitlines():
        fields = row.split(None, 3)
        if len(fields) != 4 or fields[0] != str(uid) or fields[1] != "1" or "Z" in fields[2]:
            continue
        args = fields[3]
        # Normal desktop browsers and Chromium's subprocesses do not count as orphan browser roots.
        browser = BROWSER.search(args.partition(" --")[0])
        if browser and "--type=" not in args and (browser[0].endswith(("chrome-headless-shell", "headless_shell")) or re.search(
                r"(?:^|\s)(?:--headless(?:=\S+)?|-headless|-juggler-pipe|--remote-debugging-(?:pipe|port)(?:=\S+)?)(?:\s|$)", args)):
            browsers += 1
        elif any(MCP.search(arg) for arg in args.split()[:4] if not arg.startswith("-")) or re.match(
                r"^(?:\S*/)?(?:deja|kanzo) mcp(?:\s|$)", args):
            mcps += 1
    return browsers, mcps


def linux_pressure():
    for kind, name in (("memory", "memory"), ("io", "I/O")):
        periods = dict(re.findall(r"^(some|full) [^\n]*\bavg60=(\d+(?:\.\d+)?)", read_text(f"/proc/pressure/{kind}"), re.M))
        for group in ("some", "full"):
            value = float(periods[group]) if group in periods else None
            yield Metric(f"{name} PSI {group} (60s)", value, "%", f"health_{kind}_{group}_pct")


def memory_use():
    """(memory, swap) in use, in percent; None for what cannot be read."""
    if sys.platform == "darwin":
        return mac_memory(command("vm_stat") or "", command("sysctl", "-n", "hw.memsize"), command("sysctl", "-n", "vm.swapusage"))
    return linux_memory(read_text("/proc/meminfo"))


def sample(tmpdir):
    memory, swap = memory_use()
    if sys.platform == "darwin":
        pressure = [Metric("I/O latency (max disk)", mac_io(command("iostat", "-od", "-w", "1", "-c", "2") or ""),
                           " ms", "health_io_ms")]
    else:
        pressure = linux_pressure()
    cores = os.cpu_count() or 1
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = None
    count, age = containers(command("docker", "ps", "-a", "--format", "{{.CreatedAt}}"), time.time())
    browsers, mcps = orphans(command("ps", "-ww", "-axo", "uid=,ppid=,stat=,args="), os.getuid())
    return [
        Metric("RAM available", None if memory is None else 100 - memory, "%", "health_min_available_pct", low=True),
        Metric("swap", swap, "%", "health_swap_pct"),
        Metric(f"load/core (1m, {cores} CPUs)", load / cores if load is not None else None, ""),
        *pressure, *disks(tmpdir),
        Metric("containers", count, ""),
        Metric("oldest container", age, " h"),
        Metric("orphan browsers", browsers, ""),
        Metric("orphan MCP servers", mcps, ""),
    ]


def report():
    limits, invalid, tmpdir = config()
    metrics = sample(tmpdir)
    summary = " | ".join(metric.display() for metric in metrics)
    if invalid:
        summary += " | invalid config (defaults used): " + ", ".join(invalid)
    return summary, metrics, limits


def send_notice(episode, breaches):
    return command(BIN / "leads", "--notice", "Machine health threshold reached: " + ", ".join(breaches),
                   "--affects", "machine", "--from-health", "--id", f"lonca-health-{episode}", timeout=60) is not None


def episodes_for_sample(previous, metrics, limits, now):
    previous = previous if isinstance(previous, dict) else {}
    episodes = previous.get("episodes")
    if not isinstance(episodes, dict):
        # An alert issued before the persisted hysteresis counters is already delivered.
        active = previous.get("active")
        episodes = {key: {"since": 0, "sent": True} for key in active if isinstance(key, str)} if isinstance(active, list) else {}
    # An absent reading breaks a streak without counting as a healthy tick.
    updated = {key: {**episode, "bad": 0, "good": 0} for key, episode in episodes.items()
               if isinstance(key, str) and key.partition(":")[0] in LIMITS
               and limits.get(key.partition(":")[0]) and isinstance(episode, dict) and "since" in episode}
    pending = {}
    breached = []
    for metric in metrics:
        if not metric.setting or not limits[metric.setting]:
            continue
        key = f"{metric.setting}:{metric.name.split(' (')[0]}"
        state = episodes.get(key, {})
        if not isinstance(state, dict):
            state = {}
        reading = metric.exceeded(limits)
        if reading:
            breached.append(metric.name)
            state["good"] = 0
            if "since" not in state:
                state["bad"] = state.get("bad", 0) + 1
                if state["bad"] >= limits["health_bad_ticks"]:
                    state = {"since": int(now * 1000)}
            updated[key] = state
            if "since" in state and not state.get("sent") and state.get("retry_at", 0) <= now:
                pending.setdefault(state["since"], []).append((state, metric.display()))
        elif reading is False and "since" in state:
            state["good"] = state.get("good", 0) + 1
            if state["good"] < limits["health_good_ticks"]:
                updated[key] = state
            else:
                updated.pop(key, None)
    return updated, pending, breached


def check():
    state = STATE / "health.json"
    with state_lock(state, blocking=False) as acquired:
        if not acquired:
            return 0
        summary, metrics, limits = report()
        now = time.time()
        episodes, pending, breached = episodes_for_sample(read_state(state), metrics, limits, now)
        if breached:
            summary += " | thresholds reached: " + ", ".join(breached)
        for episode, notices in pending.items():
            first_attempt = all(not status.get("attempts") for status, _ in notices)
            for status, _ in notices:
                attempts = status.get("attempts", 0)
                status["retry_at"] = now + 30 * 60 * 2**min(attempts, 2)
                status["attempts"] = attempts + 1
            # Keep the notice ID and next attempt even if the job is interrupted during delivery.
            save(state, {"episodes": episodes})
            if send_notice(episode, [description for _, description in notices]):
                for status, _ in notices:
                    status["sent"] = True
                summary += " | notice sent"
            elif first_attempt:
                summary += " | notice pending (leads unavailable)"
        save(state, {"episodes": episodes})
        log = STATE / "health.log"
        lines = deque(maxlen=500)
        if log.exists():
            with log.open() as stream:
                lines.extend(stream)
        lines.append(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {summary}\n")
        temp = log.with_suffix(".tmp")
        temp.write_text("".join(lines))
        temp.replace(log)
    return 0


if __name__ == "__main__":
    sys.exit(check())
