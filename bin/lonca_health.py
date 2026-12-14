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

from lonca_disk import GIB, _btrfs_mount, disk_space
from lonca_registry import DEFAULT_TMPDIR, STATE, WORKTREE_ROOT, read_state, save, state_lock
from lonca_settings import read_settings

BIN = Path(__file__).resolve().parent

# A zero threshold turns off that alert while keeping the measurement visible.
LIMITS = {
    "health_memory_pct": 90,
    "health_swap_pct": 90,
    "health_load_per_core": 1.5,
    "health_io_pct": 10,
    "health_io_ms": 50,
    "health_disk_pct": 90,
    "min_unallocated_gb": 20,
    "health_metadata_pct": 90,
    "health_container_count": 40,
    "health_container_age_hours": 168,
    "health_orphan_browsers": 3,
    "health_orphan_mcps": 3,
}


class Metric(NamedTuple):
    name: str
    value: Optional[float]
    unit: str
    setting: str
    low: bool = False

    def display(self):
        return f"{self.name} {self.value:.3g}{self.unit}" if self.value is not None else f"{self.name} unavailable"

    def exceeded(self, limits):
        limit = limits[self.setting]
        if limit == 0:
            return False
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
    try:
        values = read_settings([*LIMITS, "tmpdir"])
    except (OSError, SyntaxError, ValueError):
        values = {}
        invalid.append("config.toml")
    for key, default in LIMITS.items():
        try:
            value = float(str(values.get(key, default)))
            if not math.isfinite(value) or value < 0 or key.endswith("_pct") and value > 100:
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
                             " GiB", "min_unallocated_gb", low=True)
                yield Metric(name + " btrfs metadata", percent(space.metadata_used, space.metadata_total) if space else None,
                             "%", "health_metadata_pct")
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


def sample(tmpdir):
    if sys.platform == "darwin":
        memory, swap = mac_memory(command("vm_stat") or "", command("sysctl", "-n", "hw.memsize"),
                                  command("sysctl", "-n", "vm.swapusage"))
        io = Metric("I/O latency (max disk)", mac_io(command("iostat", "-od", "-w", "1", "-c", "2") or ""),
                    " ms", "health_io_ms")
    else:
        memory, swap = linux_memory(read_text("/proc/meminfo"))
        psi = re.search(r"^some avg10=([\d.]+)", read_text("/proc/pressure/io"), re.M)
        io = Metric("I/O pressure (10s)", float(psi[1]) if psi else None, "%", "health_io_pct")
    cores = os.cpu_count() or 1
    try:
        load = os.getloadavg()[0]
    except OSError:
        load = None
    count, age = containers(command("docker", "ps", "-a", "--format", "{{.CreatedAt}}"), time.time())
    browsers, mcps = orphans(command("ps", "-ww", "-axo", "uid=,ppid=,stat=,args="), os.getuid())
    return [
        Metric("memory", memory, "%", "health_memory_pct"),
        Metric("swap", swap, "%", "health_swap_pct"),
        Metric(f"load/core (1m, {cores} CPUs)", load / cores if load is not None else None, "", "health_load_per_core"),
        io, *disks(tmpdir),
        Metric("containers", count, "", "health_container_count"),
        Metric("oldest container", age, " h", "health_container_age_hours"),
        Metric("orphan browsers", browsers, "", "health_orphan_browsers"),
        Metric("orphan MCP servers", mcps, "", "health_orphan_mcps"),
    ]


def report():
    limits, invalid, tmpdir = config()
    metrics = sample(tmpdir)
    summary = " | ".join(metric.display() for metric in metrics)
    if invalid:
        summary += " | invalid config (defaults used): " + ", ".join(invalid)
    return summary, metrics, limits


def send_notice(breaches):
    return command(BIN / "leads", "--notice", "Machine health threshold reached: " + ", ".join(breaches),
                   "--affects", "machine", "--from-health", "--id", "lonca-health", timeout=20) is not None


def check():
    state = STATE / "health.json"
    with state_lock(state, blocking=False) as acquired:
        if not acquired:
            return 0
        summary, metrics, limits = report()
        previous = read_state(state)
        episodes = previous.get("active") if isinstance(previous, dict) else None
        active = {key for key in episodes if isinstance(key, str)} if isinstance(episodes, list) else set()
        pending = []
        breached_now = []
        for metric in metrics:
            # The setting identifies an episode independently of displayed values and host labels.
            key = f"{metric.setting}:{metric.name.split(' (')[0]}"
            breached = metric.exceeded(limits)
            if breached:
                breached_now.append(metric.name)
                if key not in active:
                    pending.append((key, metric.display()))
            elif breached is False:
                active.discard(key)
        if breached_now:
            summary += " | thresholds reached: " + ", ".join(breached_now)
        if pending:
            if send_notice([description for _, description in pending]):
                active.update(key for key, _ in pending)
                summary += " | notice sent"
            else:
                summary += " | notice pending (leads unavailable)"
        save(state, {"active": sorted(active)})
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
