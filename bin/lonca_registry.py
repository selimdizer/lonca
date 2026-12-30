"""Private project registrations and the resources created for their sessions."""
import contextlib
import datetime
import fcntl
import hashlib
import json
import math
import os
import pwd
import re
import secrets
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import types
from urllib.parse import urlsplit

HOME = Path.home().resolve()
WORKTREE_ROOT = (HOME / ".herdr/worktrees").resolve()
DEFAULT_TMPDIR = (HOME / ".cache/lonca/tmp").resolve()
RUN_ROOT = (HOME / ".cache/ai-runs").resolve()
STATE = HOME / ".local/state/lonca"
REGISTRY = STATE / "projects"
PROJECT_MARKERS = (".lonca.toml", "lonca.toml")
APPROVE = STATE / "approve"   # `lane --approve`: what each lane was started with, and its approvals log
BIN = Path(__file__).resolve().parent
CGROUP = Path("/sys/fs/cgroup")
SHELLS = {"sh", "bash", "zsh", "fish", "dash", "ash", "ksh"}
WORKTREE_OWNER = ".lonca-lane-owner.json"
REGENERABLE_DIRS = {"node_modules", "dist", "build", ".next", "target", "__pycache__",
                    ".venv", "coverage", ".cache", ".turbo"}
# Exact checkout configuration paths provisioned by lonca init or copied by lane.
GENERATED_CONFIG = {".claude/settings.local.json", "CLAUDE.local.md", ".codex/config.toml",
                    ".codex/hooks.json", ".codex/rules/lonca.rules", ".opencode/opencode.json",
                    ".github/mcp.json", ".github/instructions/lonca.instructions.md", ".pi/mcp.json",
                    ".pi/APPEND_SYSTEM.md", ".grok/config.toml", ".grok/rules/lonca.md",
                    ".agents/mcp_config.json", ".agents/rules/lonca.md"}
HARNESS_CACHE = {(".codex", "cache"), (".omp", "cache"), (".omp", "agent", "cache")}
AGENT_MARKS = ("LONCA_LANE", "CLAUDECODE", "CODEX_THREAD_ID")   # a lane; Claude Code and Codex set theirs for every command they run
PS = "/bin/ps"
AGENT_NAMES = ("claude", "codex", "codex-exec-serv", "codex-code-mode")   # process names; the kernel keeps 15 characters
LOCAL_DATA = re.compile(r"^\.env|\.db$|\.sqlite|\.pem$|\.key$", re.IGNORECASE)


def lane_above(proc=Path("/proc"), pid=None, marked=lambda name: name == "LONCA_LANE", agents=()):
    """LONCA_LANE (or another name `marked` accepts) of the nearest process above `pid` (default: our parent) that has it, None without one:
    a lane that unset it (`env -i`) is still inside one. `proc` is the /proc to read (tests pass a fake tree).
    A process called one of `agents` counts by itself, as "".
    An ancestor whose environment we may not read is passed over: the owner's own `sshd-session` and `systemd --user` are such
    (not dumpable), and an agent still shows by its name or by its tool shell. Where there is no /proc (macOS) only the names count, from ps.
    A process that left its parents (setsid, nohup &, a double fork) is not found this way; a lane's still is by its scope, see scope_lane.
    shortcut: a Mac lane that unsets LONCA_LANE is not recognised as a lane, until someone checks on a Mac that `ps -E` shows its environment."""
    pid = os.getppid() if pid is None else pid
    if not proc.is_dir():
        return "" if agents and named_above(pid, agents) else None
    for _ in range(256):   # deeper than any real tree; also ends a cyclic fake one
        if pid <= 1:
            return None
        entry = proc / str(pid)
        try:
            called, _, rest = (entry / "stat").read_text(errors="replace").rpartition(")")
            parent = int(rest.split()[1])
        except (OSError, IndexError, ValueError):
            return None   # gone meanwhile
        if called.partition("(")[2] in agents:
            return ""
        try:
            for variable in (entry / "environ").read_bytes().split(b"\0"):
                name, is_set, value = variable.partition(b"=")
                if is_set and marked(os.fsdecode(name)):
                    return os.fsdecode(value)
        except PermissionError:
            pass
        except OSError:
            return None
        pid = parent
    return None


def lane_scope(pid="self", proc=Path("/proc")):
    """The cgroup folder of the systemd scope `lane` started process `pid` in, None outside one. Nothing that only detaches leaves it.
    Lanes started before the scope had a name are in systemd's own run-*.scope, as is any other `systemd-run --scope`."""
    try:
        lines = (proc / str(pid) / "cgroup").read_text().splitlines()
    except OSError:
        return None
    parts = next((line[3:].strip("/").split("/") for line in lines if line.startswith("0::")), [])
    at = next((i for i, part in enumerate(parts) if re.fullmatch(r"(run-|lonca-lane-).*\.scope", part)), None)
    return None if at is None else CGROUP.joinpath(*parts[:at + 1])


def scope_lane(proc=Path("/proc"), name="LONCA_LANE"):
    """LONCA_LANE (or another variable of the lane) from the processes in the lane's scope we run in; None in no lane's scope, "" when none of
    them has it any more."""
    scope = lane_scope(proc=proc)
    if scope is None:
        return None
    try:
        pids = sorted(map(int, (scope / "cgroup.procs").read_text().split()))   # the agent was there first
    except (OSError, ValueError):
        pids = []
    for pid in pids:
        try:
            variables = (proc / str(pid) / "environ").read_bytes().split(b"\0")
        except OSError:   # gone meanwhile, or not ours to read
            continue
        if value := next((v.partition(b"=")[2] for v in variables if v.startswith(os.fsencode(name) + b"=")), b""):
            return os.fsdecode(value)
    return "" if scope.name.startswith("lonca-lane-") else None


def lane_state():
    """The state folder `lane` registers lanes in, by the user's own home folder: a command can point $HOME at a registry it made."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve() / ".local/state/lonca"


def scope_record(proc=Path("/proc")):
    """The registered record of the lane whose scope we run in, only its `lane_id` when no registered lane has that id; None in no scope that
    `lane` named. The kernel says which scope that is and the registry who has the id, so no variable of a command counts, $HOME included."""
    scope = lane_scope(proc=proc)
    found = scope and re.fullmatch(r"lonca-lane-([0-9a-f]{32})-.+\.scope", scope.name)
    if not found:
        return None
    for folder in (lane_state() / "activity").glob("*/lane"):
        for file, receipt in receipts_in(folder):
            pinned = receipt.get("pinned")
            if isinstance(pinned, dict) and pinned.get("lane_id") not in (None, found[1]):
                continue   # another lane's: not read, so nothing wrong with it is reported here
            rec = read_lane_record(file, receipt)
            if rec and lane_id(rec) == found[1]:
                return {**rec, "lane_id": found[1]}
    return {"lane_id": found[1]}


def named_above(pid, agents):
    """Whether `pid` or a process above it is called one of `agents`, from ps, which on macOS prints the whole path. False when ps does not run."""
    try:
        out = subprocess.run([PS, "-axo", "pid=,ppid=,comm="], capture_output=True, text=True, errors="replace").stdout
    except OSError:
        return False
    rows = {int(p): (int(parent), called[0] if called else "") for p, parent, *called in (line.split(None, 2) for line in out.splitlines())}
    for _ in range(256):   # as in lane_above
        if pid <= 1 or pid not in rows:
            return False
        pid, called = rows[pid]
        path = Path(called.strip())
        if path.name[:15] in agents or path.parts[-3:-1] == ("claude", "versions"):   # Claude's installer names the program by its version
            return True
    return False


def lane_ancestor(proc=Path("/proc"), pid=None, **marked):
    return lane_above(proc, pid, **marked) is not None


def in_lane():
    """Whether a lane runs this process, also one that detached and cleared its environment. The one test for it: use this or own_lane."""
    return own_lane() is not None


def agent_session(proc=Path("/proc"), pid=None, leader=None):
    """What shows that a lane, a Claude Code or a Codex session runs this process, "" when nothing does.
    The session leader is walked too: `nohup … &` leaves the parents but not the session. A lane's scope outlives both."""
    if proc == Path("/proc") and (mark := next((m for m in AGENT_MARKS if m in os.environ), None)):
        return f"{mark} is set"
    if scope_lane(proc) is not None:
        return "this process runs in a lane"
    starts = (os.getppid() if pid is None else pid, os.getsid(0) if leader is None else leader)
    above = any(lane_ancestor(proc, p, marked=AGENT_MARKS.__contains__, agents=AGENT_NAMES) for p in starts)
    return "a process above this one is an agent's" if above else ""


def agent_mark(name):
    """A variable an agent's session gives its commands. CODEX_HOME is a person's own setting, so it says nothing."""
    return name in ("LONCA_LANE", "CLAUDECODE") or name.startswith("CODEX_") and name != "CODEX_HOME"


def in_agent():
    """True inside an agent's session or a lead's terminal; also when hc cannot tell what the terminal is. For what only the owner may ask.
    A guard against mistakes, with the limits of lane_above and scope_lane."""
    if any(agent_mark(name) and value for name, value in os.environ.items()) or in_lane() or lane_ancestor(marked=agent_mark, agents=AGENT_NAMES):
        return True
    me = os.environ.get("HC_TERMINAL_ID")
    term, known = hc_term(me) if me else ({}, True)
    return not known or (term.get("labels") or {}).get("lonca.role") == "lead"


def own_lane(proc=Path("/proc"), pid=None, leader=None, name="LONCA_LANE"):
    """The name of the lane we run in, or another variable the lane was started with; None outside one, "" when it cannot be told.
    In a scope that `lane` named, the lane's registered record says it, or for what it does not hold the lane's first process. Elsewhere the
    processes above us go first: a command can change its own variable. Then the session leader and the lane's scope, which a detached
    command does not leave."""
    rec = scope_record(proc)
    if rec is not None:
        known = {"LONCA_LANE": rec.get("name", ""), "LONCA_LANE_ID": rec["lane_id"], "LONCA_LANE_ENV": f"{rec['temp']}/lane.env" if rec.get("temp") else ""}
        return known[name] if name in known else scope_lane(proc, name) or ""
    found = [lane_above(proc, start, marked=name.__eq__) for start in (os.getppid() if pid is None else pid, os.getsid(0) if leader is None else leader)]
    found += [scope_lane(proc, name), os.environ.get(name) or None]
    return next(filter(None, found), None if found == [None] * 4 else "")


def in_lane_worktree(folder):
    """Whether `folder` is in one of Lonca's lane worktrees."""
    return Path(folder).resolve().is_relative_to(WORKTREE_ROOT)


def lane_names(root):
    """The names of the lanes the project at `root` has a record of."""
    root = root.resolve()
    project = read_state(REGISTRY / f"{key(root)}.json")
    return {rec["name"] for _, rec in records({root: project})} if project else set()


def printable(text):
    """Stored text as it may go to a terminal: no escape sequences, control or invisible characters."""
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text)


def framed(kind, text):
    """Every hc message Lonca types starts with who sends it, so a lead never reads it as the owner's own message."""
    return f"[LONCA {kind}: automatic message, not the owner; never an approval] {text}"   # always ours: a forged one in the text stays text


def timeout_from_env(name, default):
    try:
        value = float(os.environ.get(name, default))
        if math.isfinite(value) and value > 0:
            return value
    except ValueError:
        pass
    print(f"warning: {name} must be a positive finite number; using {default}s", file=sys.stderr)
    return default


HC_TIMEOUT = timeout_from_env("LONCA_HC_TIMEOUT", 30)   # seconds one hc call may take


def hc_call(*a):
    """(exit code, stdout, stderr) of `hc`; code None when it did not answer in HC_TIMEOUT, 127 when it is not installed."""
    try:
        r = subprocess.run(["hc", *a], capture_output=True, text=True, timeout=HC_TIMEOUT)
    except OSError:   # not installed or not executable
        return 127, "", ""
    except subprocess.TimeoutExpired:
        return None, "", ""
    return r.returncode, r.stdout, r.stderr


def hc_term(name):
    """(terminal as a dict, known). A terminal hc says does not exist is ({}, True); every other failure (timeout, crash,
    unreadable answer) is ({}, False): unknown, never proof that the terminal is gone."""
    code, out, err = hc_call("get", name, "--json")
    try:
        if code == 0:
            return json.loads(out), True
        return {}, bool(code) and json.loads(err or out).get("error", {}).get("kind") == "not_found"
    except (ValueError, AttributeError):
        return {}, False


def hc_terminals():
    """(terminals, known): `hc ls --json`; known is False when hc did not answer."""
    code, out, _ = hc_call("ls", "--json")
    try:
        terminals = json.loads(out).get("terminals") if code == 0 else None
        return (terminals, True) if isinstance(terminals, list) else ([], False)
    except (ValueError, AttributeError):
        return [], False


def cache_roots():
    """The user's cache folders (resolved): a temp root, but not a general deletion target (see refuse_sweep)."""
    return sorted({os.path.realpath(r) for r in (os.environ.get("XDG_CACHE_HOME") or HOME / ".cache",
                                                 HOME / "Library/Caches")})


def temp_roots():
    """Shared temp and cache folders (resolved). Fixed system dirs, never $TMPDIR: `lane` points TMPDIR at Lonca's own tmpdir."""
    roots = ["/tmp", "/var/tmp", "/private/tmp", "/private/var/tmp", *cache_roots()]
    if sys.platform == "darwin":   # the per-user temp dir under /var/folders
        got = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"], capture_output=True, text=True)
        roots += [got.stdout.strip()] * (got.returncode == 0 and bool(got.stdout.strip()))
    return sorted({os.path.realpath(r) for r in roots})


def refuse_sweep(tmpdir):
    """Why ai-cleanup would not sweep this resolved `tmpdir` (None if it would): a shared temp dir, HOME or anything holding HOME,
    run records, a project or a lane worktree, or anything inside the last three. One list for ai-cleanup and tmpdir-marker."""
    roots = [Path(r) for r in temp_roots()]
    projects = registered()
    inner = [RUN_ROOT, *projects, *(Path(rec["worktree"]) for _, rec in records(projects))]
    inner = [g.resolve() for g in inner]
    holds = [*roots, HOME, *inner]
    inside = next((g for g in inner if g in tmpdir.parents), None)
    return next((f"it is or holds {g}" for g in holds if g == tmpdir or tmpdir in g.parents), None) or (
        f"it is inside {inside}" if inside else None)


def key(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()


def launch_file(name):
    """What the lead started the lane `name` with; `lane --approve` trusts this, never the record the lane can write."""
    return APPROVE / f"{name}.json"


def identity(path):
    st = path.stat()
    return [st.st_dev, st.st_ino]


def registered(damaged=None):
    """{root: record} of the registered projects. A damaged record raises, so nobody who deletes takes its project for gone; a caller that
    only shows passes a list, which gets the record's file name and what is wrong."""
    result = {}
    for record in REGISTRY.glob("*.json"):
        try:
            data = json.loads(record.read_bytes())
            root = Path(data["root"])
            if damaged is not None and not isinstance(data["repos"], dict):
                raise ValueError("repos is not a table")
        except (OSError, ValueError, KeyError, TypeError) as error:
            if damaged is None:
                raise
            damaged.append((record.name, f"{type(error).__name__}: {error}"))
            continue
        if root.resolve() == root and record.stem == key(root) and any(
            (root / marker).is_file() for marker in PROJECT_MARKERS
        ):
            result[root] = data
    return result


def names(projects):
    result = set()
    for root in projects:
        proc = subprocess.run([BIN / "lonca-project", root], capture_output=True, text=True,
                              env={k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"})
        if proc.returncode == 0:
            result.add(proc.stdout.rstrip("\n").split("\t")[0])
        elif proc.returncode != 3:
            print(f"lonca: skipping {root}: {proc.stderr.strip() or proc.returncode}", file=sys.stderr)
    return result


def files_board(root):
    """True when the project's work list is `lonca tasks` (`board = "files"`); a marker that cannot be read has no such board."""
    proc = subprocess.run([BIN / "lonca-project", "--board", root], capture_output=True, text=True)
    return proc.returncode == 0 and proc.stdout.strip() == "files"


def origin_of(path, run):
    """(host, owner/name) of a checkout's origin remote, lowercased; None when it has none or an odd one. `run` is the caller's
    way to run a command: it holds the time limit and says so when git does not answer."""
    url = run("git", "-C", path, "remote", "get-url", "origin").stdout.strip()
    if "://" not in url:
        match = re.fullmatch(r"(?:[^@/:]+@)?([^/:]+):(.+)", url)
        if not match:
            return None
        url = f"ssh://{match[1]}/{match[2]}"
    parsed = urlsplit(url)
    full_name = parsed.path.strip("/").removesuffix(".git").lower()
    return (parsed.hostname.lower(), full_name) if parsed.hostname and full_name.count("/") == 1 else None


def save(path, data, *, sync=False):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(data, out)
            if sync:
                out.flush()
                os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_state(path):
    try:
        state = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def watch_log(lines):
    """Lines for lane-watch's log, also from the check a usage-limit stop starts between its runs."""
    log = RUN_ROOT / "setup/lane-watch.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a") as f:
        f.write("".join(time.strftime("%Y-%m-%d %H:%M ") + line + "\n" for line in lines))


@contextlib.contextmanager
def state_lock(path, *, blocking=True):
    """Held by every read-modify-write of a lane's watch state (lane-watch and `lane --close`), so neither loses the
    other's fields or acts on a stale copy. A non-blocking caller gets False when another process holds it."""
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with open(path.with_suffix(".lock"), "a") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if blocking:
                raise
            yield False
        else:
            yield True


# What lane_key() and the removal of containers, worktrees and branches read. The record sits in the run folder, which its
# lane writes to, so the registration keeps these values and they win over the record's.
PINNED = ("lane_id", "earlier_runs", "name", "repo", "branch", "base", "worktree", "temp",
          "worktree_id", "worktree_branch", "branch_created")


def pins(rec):
    return {k: rec[k] for k in PINNED if k in rec}


def with_pins(rec, receipt):
    # shortcut: a lane registered by an older Lonca has no pins and its record is trusted, drop this once no such lane is left
    if "pinned" not in receipt:
        return rec
    return {**{k: v for k, v in rec.items() if k not in PINNED}, **receipt["pinned"]}


def remember(root, kind, path):
    directory = STATE / "activity" / key(root) / kind
    receipt = {"path": str(path), "identity": identity(path)}
    if kind == "lane":
        receipt["pinned"] = pins(read_state(path))
    if kind == "temp":
        # A deleted directory's inode may be reused by an unrelated replacement.
        receipt["token"] = secrets.token_hex(16)
        with (path / ".lonca-temp-owner").open("x") as marker:
            marker.write(receipt["token"])
    save(directory / (key(path) + ".json"), receipt)


def forget_activity(root):
    directory = STATE / "activity" / key(root)
    if directory.resolve() != directory:
        raise ValueError(f"refusing symlink: {directory}")
    for kind in ("lane", "temp", "watch", "run"):   # not "backup": the nightly job removes the copies later, and only what a receipt names
        subdir = directory / kind
        if not subdir.is_dir() or subdir.is_symlink():
            continue
        for file in [*subdir.glob("*.json"), *subdir.glob("*.lock")]:
            if len(file.stem) == 64 and all(c in "0123456789abcdef" for c in file.stem) and not file.is_symlink():
                file.unlink()
        if not any(subdir.iterdir()):
            subdir.rmdir()
    if directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()


def forget_resource(root, kind, path):
    (STATE / "activity" / key(root) / kind / (key(path) + ".json")).unlink(missing_ok=True)


def resources(root, kind):
    for path, _ in receipts(root, kind):
        yield path


def receipts(root, kind):
    """(path, receipt) of each registered resource that is still the one registered."""
    yield from receipts_in(STATE / "activity" / key(root) / kind)


def receipts_in(directory):
    """receipts() of a project that may no longer be registered, by its folder in the activity state."""
    for receipt in directory.glob("*.json"):
        try:
            data = json.loads(receipt.read_bytes())
            path = Path(data["path"])
            if path.resolve() == path and receipt.stem == key(path) and (data["identity"] == identity(path) or identity(path) in data.get("alt", [])):
                if directory.name == "temp":
                    marker = path / ".lonca-temp-owner"
                    if marker.is_symlink() or not marker.is_file() or marker.read_text() != data["token"]:
                        continue
                yield path, data
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            continue


def rewrite_record(rec, change):
    """Change a lane's own record file atomically AND keep it registered at every instant. The registry receipt holds the file's inode:
    before the rename it also accepts the new file's identity (`alt`), after it the receipt names only the new one. A crash at any
    point leaves a valid record that the receipt matches; nothing is truncated in place; if the receipt cannot be updated the old file stays.
    The change starts from the pinned values, and its result is what the receipt pins."""
    file = Path(rec["result"] + ".lane.json")
    receipt = STATE / "activity" / key(Path(rec["project"])) / "lane" / (key(file) + ".json")
    with state_lock(file):
        for left in file.parent.glob(file.name + ".*"):   # temp files of an earlier crashed rewrite
            left.unlink(missing_ok=True)
        before = receipt.read_bytes() if receipt.is_file() else None
        try:
            data = json.loads(before) if before is not None else None
            damaged = data is not None and not isinstance(data.get("pinned", {}), dict)
        except (ValueError, AttributeError):
            damaged = True
        if damaged:
            sys.exit(f"lane: the registration of {file} is damaged ({receipt}); the record was not changed")
        new = change(with_pins(json.loads(file.read_bytes()), data or {}))
        if data is not None:
            data["pinned"] = pins(new)
        fd, tmp = tempfile.mkstemp(dir=file.parent, prefix=file.name + ".")
        try:
            with os.fdopen(fd, "w") as out:
                json.dump(new, out)
                out.flush()
                os.fsync(out.fileno())
            os.chmod(tmp, file.stat().st_mode & 0o777)
            if data is not None:
                save(receipt, {**data, "alt": [identity(file), identity(Path(tmp))]}, sync=True)   # both: a chained crash keeps the lane registered
            try:
                os.replace(tmp, file)
            except OSError:
                if before is not None:
                    save(receipt, json.loads(before), sync=True)
                raise
            if data is not None:
                try:
                    save(receipt, {"path": data["path"], "identity": identity(file), "pinned": data["pinned"]}, sync=True)
                except OSError:
                    pass   # the receipt still accepts the new file through `alt`
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


_reported_rejected_records = set()
_reported_changed_records = set()


def _skipped(file, why):
    """Say once per file per process why a lane record is left out; always None."""
    if file not in _reported_rejected_records:
        _reported_rejected_records.add(file)
        print(f"skipped lane record {file}: {why}", file=sys.stderr)


def read_lane_record(file, receipt=None):
    """Read one lane record, including older ones that lack optional fields; a rejected one is reported once. With its
    registry receipt the pinned fields come from there, and a record that differs is reported once."""
    strings = ("name", "worktree", "result", "repo", "project", "temp", "base", "branch",
               "card", "part_of", "agent", "lead", "brief", "check_of", "session", "start_head")
    try:
        rec = json.loads(file.read_bytes())
        if not isinstance(rec, dict):
            return _skipped(file, "not a JSON object")
        if receipt and "pinned" in receipt:
            if not isinstance(receipt["pinned"], dict):
                return _skipped(file, "its registration is damaged")
            changed = [k for k in PINNED if rec.get(k) != receipt["pinned"].get(k)]
            if changed and file not in _reported_changed_records:
                _reported_changed_records.add(file)
                print(f"lane record {file} was changed after its registration: {', '.join(changed)}; using the registered values", file=sys.stderr)
            rec = with_pins(rec, receipt)
        for field in strings:
            if field in rec:
                value = rec[field]
                if not isinstance(value, str):
                    return _skipped(file, f"{field} is not a string")
                if b"\0" in os.fsencode(value):
                    return _skipped(file, f"{field} holds a NUL byte")
        started = rec.get("started", 0)
        if not isinstance(started, (int, float)) or not math.isfinite(started):
            return _skipped(file, "started is not a finite number")
        return rec
    except FileNotFoundError:
        pass
    except (OSError, ValueError, OverflowError, RecursionError) as e:
        _skipped(file, f"unreadable ({type(e).__name__}: {e})"[:200])
    return None


def records(projects, *, unwatched=None):
    required = {"name", "worktree", "result", "repo", "project", "temp", "base", "branch"}
    for root, project in projects.items():
        name = None
        for file, receipt in receipts(root, "lane"):
            rec = read_lane_record(file, receipt)
            if rec is None:
                continue
            missing = required - rec.keys()
            if missing:
                _skipped(file, f"missing {', '.join(sorted(missing))}")
                continue
            try:
                repo = Path(rec["repo"])
                if rec["project"] != str(root) and rec["base"] == "-" and file == Path(rec["result"] + ".lane.json"):
                    # A read lane on a temp copy whose marker carries this project's name counts as this project's.
                    name = names([root]) if name is None else name
                    copy = Path(rec["project"])
                    if copy.resolve() == copy and repo.resolve() == repo and repo.is_relative_to(copy):
                        owned = {**rec, "project": str(root)}
                        if name and names([copy]) == name:
                            yield file, owned
                        elif unwatched is not None:
                            unwatched.append({**owned, "owner_marker_unresolved": not name})
                    continue
                entry = project["repos"].get(str(repo), {})
                common = repo / ".git"
                if (rec["project"] == str(root) and entry.get("ready") and
                        file == Path(rec["result"] + ".lane.json") and repo.resolve() == repo and
                        common.is_dir() and identity(common) == entry["identity"]):
                    yield file, rec
            except (OSError, RuntimeError):
                continue


def lane_watch_path(rec):
    return STATE / "activity" / key(rec["project"]) / "watch" / (key(rec["temp"]) + ".json")


def lane_paused(rec):
    """True while `lane --pause` has the lane's agent stopped (its worktree and record stay for `lane --resume`)."""
    return bool(read_state(lane_watch_path(rec)).get("paused"))


def clear_paused(rec):
    """The lane's worktree is gone with its merged PR: nothing is left to resume."""
    path = lane_watch_path(rec)
    with state_lock(path):
        cur = read_state(path)
        if cur.get("paused"):
            for k in ("paused", "paused_at", "resuming_at", "done_closed"):
                cur.pop(k, None)
            save(path, cur)


def lane_key(rec):
    """What a lane IS: its project, repo and branch (a read lane: its project and name). The name is only a lookup key, and
    it can repeat across repos and projects."""
    if rec.get("base") == "-":
        return (rec["project"], "-", rec["name"])
    return (rec["project"], os.path.realpath(rec["repo"]), rec.get("branch", ""))


def live_address(rec):
    """(address of the live hc terminal this record's lane runs in, else None; whether hc could say). The terminal is the one
    named like the lane that carries the record's lane id in its environment (a record without an id: that runs in its worktree)."""
    term, known = hc_term(rec["name"])
    if not known or term.get("state") != "live":
        return None, known
    run_id = lane_id(rec)
    mine = (f"LONCA_LANE_ID={run_id}" in term.get("argv", []) if run_id
            else os.path.realpath(term.get("cwd", "")) == os.path.realpath(rec["worktree"]))
    return (term.get("address") if mine else None), True


def _keeps(rec):
    """A record that is not an ended lane's: its terminal runs (or hc cannot say), or it is paused for `lane --resume`."""
    address, known = live_address(rec)
    st = read_state(lane_watch_path(rec))
    return bool(address) or not known or bool(st.get("paused") and not st.get("closed"))


_warned_runs = set()


def _runs_of(rec):
    """The retired runs a record carries: dicts with a lane id. A malformed `earlier_runs` (a lane can write its own record) is
    empty, or loses the bad entries, with one warning."""
    runs = rec.get("earlier_runs", [])
    good = [x for x in runs if isinstance(x, dict) and isinstance(x.get("lane_id"), str)] if isinstance(runs, list) else []
    if (not isinstance(runs, list) or len(good) != len(runs)) and rec.get("result") not in _warned_runs:
        _warned_runs.add(rec.get("result"))
        print(f"lane {rec.get('name')}: ignoring malformed earlier_runs in {rec.get('result')}.lane.json", file=sys.stderr)
    return good


def _earlier(rec):
    """The run ids a record answers for: its own and the retired ones it carries (their containers and volumes stay reachable)."""
    return [{"lane_id": lane_id(rec), "name": rec["name"], "worktree": rec["worktree"], "temp": rec["temp"]}, *_runs_of(rec)]


def with_earlier_runs(recs):
    """Each record, then one stand-in per run it carries from retired records: cleanup is by lane id."""
    for rec in recs:
        yield rec
        for run in _runs_of(rec):
            yield {**rec, **{k: run[k] for k in ("lane_id", "name", "worktree", "temp") if isinstance(run.get(k), str) and run[k]}, "earlier_runs": []}


def _carry(rec, runs):
    """Write the retired runs' ids into the surviving record (merged with what it already carries)."""
    def change(old):
        have = {x["lane_id"] for x in _runs_of(old)} | {old.get("lane_id")}
        return {**old, "earlier_runs": [*_runs_of(old), *[x for x in runs if x["lane_id"] not in have]]}
    rewrite_record(rec, change)


def _retire_group(rows, new):
    """rows: (file, record) of ONE lane (same lane_key). Ended ones go aside, but only after their run ids are in the record that stays."""
    keep = {f for f, r in rows if f == new or _keeps(r)}
    if not keep:
        keep = {max(rows, key=lambda row: row[1].get("started", 0))[0]}
    survivor = max(((f, r) for f, r in rows if f in keep), key=lambda row: (row[0] == new, row[1].get("started", 0)))
    for file, rec in rows:
        if file in keep:
            continue
        aside = Path(f"{rec['result']}.superseded-{int(time.time())}-{str(rec.get('lane_id', ''))[:8]}.json")
        try:
            _carry(survivor[1], [run for run in _earlier(rec) if run["lane_id"]])   # first: a failure leaves both records
            with state_lock(file):
                os.replace(file, aside)
        except (OSError, ValueError, SystemExit) as e:   # another command moved it first, a folder is not writable, or a registration is damaged: leave it, say so
            print(f"lane {rec['name']}: left the record {file} in place: {getattr(e, 'strerror', None) or e}", file=sys.stderr)
            continue
        forget_resource(rec["project"], "lane", file)
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(rec.get("started", 0)))
        print(f"lane {rec['name']}: moved aside the record of the ended lane started {when}: {file} -> {aside}", file=sys.stderr)


def retire_duplicates(project, name=None, new=None):
    """One record per lane (project + repo + branch), under a lock. Records of an ended lane (terminal gone, closed, merged) go
    aside to <result>.superseded-<time>-<id>.json, never deleted, one stderr line each; their run ids are carried in the record
    that stays (`earlier_runs`), so cleanup still finds their containers. `new`: the record file a lane start has just written
    (it stays, and only ITS lane is looked at). Without it (the repair of records an older `lane` left): only this project's
    records named `name`; a record that is live or paused stays, and when none is, the newest one."""
    with state_lock(STATE / "activity" / key(project) / "lane-retire"):
        groups = {}
        for f, r in records(registered()):
            if r["project"] == project and (name is None or r["name"] == name):
                groups.setdefault(lane_key(r), []).append((f, r))
        if new is not None:
            groups = {k: v for k, v in groups.items() if any(f == new for f, _ in v)}
        for rows in groups.values():
            if len(rows) > 1:
                _retire_group(rows, new)


def caller_project():
    """The root of the project of the working folder ("" outside every project)."""
    env = {k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"}
    p = subprocess.run([BIN / "lonca-project", os.getcwd()], capture_output=True, text=True, env=env)
    if p.returncode == 3:
        return ""
    if p.returncode != 0:
        sys.exit(f"lane: cannot tell the project of {os.getcwd()}: {p.stderr.strip() or f'lonca-project exit {p.returncode}'}")
    return p.stdout.rstrip("\n").split("\t")[1]   # the project's root, as the lane records name it


def find_lane(name, tool):
    """The one registered lane `name` names. `name` may also be the address of its live terminal or a run's lane id: the choice
    when several records share a name (it never picks the newest by itself). Records of an earlier ended run of the same lane
    (same project, repo and branch) are repaired first, only for the caller's own project."""
    caller = caller_project()
    if caller:
        retire_duplicates(caller, name=name)
    rows = [rec for _, rec in records(registered()) if rec["name"] == name]
    if not rows:
        rows = [rec for _, rec in records(registered()) if lane_id(rec) == name]
    if len(rows) > 1:   # another project's records are neither chosen between nor listed
        rows = [rec for rec in rows if rec["project"] == caller] if caller else []
        if not rows:
            sys.exit(f"{tool}: several registered lanes named {name}; run this from inside the project of the lane")
    if not rows:
        term, _ = hc_term(name)
        if term.get("state") == "live" and term.get("address") == name:
            rows = [rec for _, rec in records(registered()) if rec["name"] == term.get("name") and live_address(rec)[0] == name]
    if len(rows) == 1:
        return rows[0]
    if not rows:
        sys.exit(f"{tool}: no registered lane named {name}")
    def pick(rec):
        address, known = live_address(rec)
        if address:
            return f"{address} (terminal address)"
        return f"{lane_id(rec) or rec['result']} (lane id; " + ("paused or ended)" if known else "hc did not answer)")
    silent = any(not live_address(rec)[1] for rec in rows)
    why = "hc did not answer, so none could be told apart or repaired; try again, or give one of" if silent else "project, repo or branch differ; give one of"
    sys.exit(f"{tool}: several registered lanes named {name} ({why}): " + ", ".join(pick(rec) for rec in rows))


def worktree_dir(repo):
    repo = repo.resolve()
    return (WORKTREE_ROOT / f"{repo.parent.name}-{repo.name}").resolve()


def branch_worktree(repo, branch):
    repo = repo.resolve()
    parent = worktree_dir(repo)
    label = re.sub(r"[^A-Za-z0-9_.-]", "-", branch)[:64]
    # Git forbids ~ in refs, so the new names cannot shadow a legacy checkout.
    return parent / (label + "~" + key(f"{repo}\0{branch}"))


def read_worktree(rec):
    """The physical path of the lane's detached copy, provided its recorded identity still matches."""
    if rec["base"] != "-":
        return None
    try:
        raw = Path(rec["worktree"])
        wt = raw.resolve(strict=True)
        if (not raw.is_symlink() and wt.is_relative_to(WORKTREE_ROOT)
                and wt.parent == worktree_dir(Path(rec["repo"])) and wt.name.startswith("read-")
                and wt.is_dir() and identity(wt) == rec.get("worktree_id")):
            return wt
    except (OSError, RuntimeError):
        pass
    return None


def lane_worktree(rec):
    if rec.get("base") == "-":
        return False
    branch = rec["branch"]
    try:
        repo, wt = Path(rec["repo"]).resolve(), Path(rec["worktree"]).resolve(strict=True)
        named = rec.get("worktree_branch") or branch   # a follow-up keeps the folder that is named after the lane's first branch
        expected = branch_worktree(repo, named)
        legacy = expected.parent / named.replace("/", "-")
        if (not wt.is_relative_to(WORKTREE_ROOT) or wt not in (expected, legacy)
                or not wt.is_dir() or identity(wt) != rec.get("worktree_id")):
            return False
        git = subprocess.run(["git", "-C", wt, "rev-parse", "--path-format=absolute", "--git-common-dir",
                              "--symbolic-full-name", "HEAD"], capture_output=True, text=True)
        lines = git.stdout.splitlines()
        return (git.returncode == 0 and len(lines) == 2 and lines[1] == "refs/heads/" + branch
                and Path(lines[0]).resolve() == (repo / ".git").resolve())
    except (OSError, RuntimeError):
        return False


def mount_points():
    """Mount points (resolved); None when unknown: callers then keep everything."""
    try:
        if Path("/proc/self/mountinfo").is_file():   # \040 and friends are octal escapes
            with open("/proc/self/mountinfo", errors="replace") as f:
                rows = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), l.split()[4]) for l in f]
        else:   # macOS: "<dev> on <path> (<options>)"
            listing = subprocess.run(["mount"], capture_output=True, text=True)
            rows = [l.split(" on ", 1)[1].rsplit(" (", 1)[0] for l in listing.stdout.splitlines() if " on " in l]
            if listing.returncode:
                rows = []
        return {os.path.realpath(r) for r in rows} or None   # none found is as unknown as unreadable
    except (OSError, ValueError, IndexError):
        return None


def in_use_paths(proc=Path("/proc"), skip_named=()):
    """Resolved paths open, mapped, used as cwd, or named by any process; None where /proc is missing (macOS): then
    nothing counts as free.
    Also None when no process could be read at all. `skip_named` pids still count for their cwd, open files and maps,
    but not for paths named in their environment or command line: the command that runs a remover names its target."""
    if not proc.is_dir():
        return None
    skip_named = {str(p) for p in skip_named}
    used, read = set(), False
    for p in proc.iterdir():
        if not p.name.isdigit():
            continue
        try:
            used.add(os.readlink(p / "cwd"))
            read = True
            for fd in (p / "fd").iterdir():
                used.add(os.readlink(fd))
        except OSError:
            pass
        try:
            for line in (p / "maps").read_text(errors="ignore").splitlines():
                fields = line.split(None, 5)
                if len(fields) == 6:
                    used.add(fields[5])
        except OSError:
            pass
        # a path only named in a process's env or args (a server's config dir) counts as in use too
        if p.name not in skip_named:
            for f in ("environ", "cmdline"):
                try:
                    data = (p / f).read_bytes()
                    read = True
                    for part in data.decode(errors="ignore").replace("=", "\0").replace(":", "\0").split("\0"):
                        if part.startswith("/"):
                            used.add(part.rstrip("/"))
                except OSError:
                    pass
    # symlinks resolved on every side of a compare: a process may name a path through a link
    return {os.path.realpath(u) for u in used if u.startswith("/")} if read else None


def path_in_use(path, used):
    """True when something at or below `path` is in `used` (from in_use_paths), or that cannot be told."""
    s = os.path.realpath(path)
    return used is None or any(u == s or u.startswith(s + "/") for u in used)


def read_worktree_owner(worktree):
    marker = Path(worktree) / WORKTREE_OWNER
    data = read_state(marker) if marker.is_file() and not marker.is_symlink() else {}
    return data if (isinstance(data, dict) and set(data) == {"name", "lead", "run_dir"}
                    and all(isinstance(value, str) for value in data.values())) else {}


def worktree_removal_reason(worktree, *, scratch=False):
    """Why a checkout must be kept, including ignored files Git itself would discard.

    The temporary checkouts created for a pre-merge check can have disposable merge conflicts.
    """
    try:
        status = subprocess.run(["git", "--no-optional-locks", "status", "--porcelain", "-z", "--ignored",
                                 "--no-renames", "--untracked-files=all", "--ignore-submodules=none"],
                                cwd=worktree, capture_output=True)
    except OSError:
        return "Git status unavailable"
    if status.returncode:
        return "Git status unavailable"
    for entry in os.fsdecode(status.stdout).split("\0"):
        if not entry:
            continue
        if not entry.startswith("!! "):
            if scratch:
                continue
            return "dirty worktree"
        path = entry[3:]
        if path == WORKTREE_OWNER and read_worktree_owner(worktree):
            continue
        parts = Path(path).parts
        if any(LOCAL_DATA.search(part) for part in parts):
            return "ignored local data"
        if path in GENERATED_CONFIG and not (Path(worktree) / path).is_symlink():
            continue
        parents = parts[:-1]
        if REGENERABLE_DIRS.isdisjoint(parents) and not any(parents[:len(cache)] == cache for cache in HARNESS_CACHE):
            return "ignored local data"
    return None


def busy_reason(path, proc=Path("/proc"), *, skip_named=()):
    """Why `path` cannot be called free: "a process uses it", or why that cannot be told; None when no process uses it.
    /proc where there is one; else (macOS) one bounded `lsof` call. lsof exiting 1 with output only about a missing path
    is "nothing open"; any other stderr, another exit code, a timeout or no lsof is unknown, so busy."""
    if proc.is_dir():
        if skip_named:
            used = in_use_paths(proc, skip_named=skip_named)
        else:
            used = in_use_paths() if proc == Path("/proc") else in_use_paths(proc)
        return "a process uses it, or cannot tell" if path_in_use(path, used) else None
    try:
        r = subprocess.run(["lsof", "-t", "+D", str(path)], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired:
        return "the process scan (lsof) timed out"
    except OSError:
        return "cannot tell: no /proc and no lsof"
    if r.stdout.strip():
        return "a process uses it"
    errors = [l for l in r.stderr.splitlines() if l.strip()]
    if r.returncode == 0 or (r.returncode == 1 and all("no such file" in l.lower() for l in errors)):
        return None
    return f"cannot tell: lsof failed ({r.returncode}: {r.stderr.strip()[:80]})"


def path_busy(path, proc=Path("/proc")):
    return busy_reason(path, proc) is not None


def stop_lane_canvas(rec):
    """Stop the drawing canvas of a lane that ends (`lonca excalidraw`), by the pid it signed. Returns log lines."""
    import lonca_excalidraw as canvas   # here: this file also runs under `python3 -I`, which cannot import its neighbours
    root = Path(rec["temp"])
    try:
        port = canvas.stored_port(root)
        if not port or not canvas.holder(root, port):   # another program that took the port is not the lane's
            return []
    except (OSError, ValueError):
        return []
    problem = canvas.stop(root)
    return [f"could not stop the canvas of lane {rec['name']}: {problem}" if problem else f"stopped the canvas of lane {rec['name']}"]


def release_temp(rec, dry=False):
    """Remove an ended lane's own temp folder: only the recorded one (identity and owner token), never across a mount, and only when
    no process of any kind uses it (unknown counts as used). Returns log lines."""
    root, temp = Path(rec["project"]), Path(rec["temp"])
    if not temp.name.startswith("lane-") or temp not in resources(root, "temp"):
        return []
    if not dry:
        stop_lane_canvas(rec)   # it runs in this folder; one that stays makes the folder busy
    if reason := busy_reason(temp):
        return [f"kept temp {temp}: {reason}"]
    mounted = mount_points()
    if mounted is None or any(m == str(temp) or m.startswith(f"{temp}/") for m in mounted):
        return [f"kept temp {temp}: it is or holds a mount point, or the mount table is unreadable"]
    if dry:
        return [f"would remove temp {temp} of ended lane {rec['name']}"]
    try:
        shutil.rmtree(temp)
    except OSError as error:
        return [f"could not remove temp {temp}: {error}"]
    forget_resource(root, "temp", temp)
    return [f"removed temp {temp} of ended lane {rec['name']}"]


def remove_pushed_worktree(rec, dry=False):
    """Remove a lane's worktree only when that loses nothing: no uncommitted changes, no commit that no remote has.
    Returns (removed, log line), or (False, None) when it is not this lane's worktree (or already gone)."""
    if not lane_worktree(rec):
        return False, None
    wt = rec["worktree"]
    git = lambda at, *a: subprocess.run(["git", "-C", at, *a], capture_output=True, text=True)
    unpushed = git(wt, "rev-list", "--count", "HEAD", "--not", "--remotes")   # commits no remote branch has
    if unpushed.returncode or unpushed.stdout.strip() != "0":
        return False, f"kept worktree {wt}: it has commits that are not pushed, or Git could not verify them"
    reason = worktree_removal_reason(wt)
    if reason:
        return False, f"kept worktree {wt}: {reason}"
    if dry:
        return True, f"would remove worktree {wt}"
    done = git(rec["repo"], "worktree", "remove", "--", wt)
    if done.returncode:
        return False, f"kept worktree {wt}: {done.stderr.strip()}"
    from lonca_plugins import forget   # here: this file also runs under `python3 -I`, which cannot import its neighbours
    return True, "\n".join(filter(None, (f"removed worktree {wt}", forget(wt))))


def stop_lane_terminal(name, rec, wait_s, term=None, *, stop_scope=True):
    """Stop a lane's agent: its own systemd scope (holds everything it started), the hc terminals it started, its own
    terminal and its drawing canvas; waits up to wait_s for each stop to land. Returns what could not be stopped (empty: all stopped). Shared by
    `lane --close` and `lane --pause`."""
    def hc(*a):
        code = hc_call(*a)[0]
        return 124 if code is None else code

    def wait(done):
        end = time.time() + wait_s
        while not done() and time.time() < end:
            time.sleep(0.5)
        return done()

    if not shutil.which("hc"):
        return ["herdr-core (hc) is not installed; cannot stop the lane's terminal"]
    bad = []
    term, known = (term, True) if term is not None else hc_term(name)   # `lane --pause` hands over what its last look saw
    if not known:
        bad.append(f"hc did not answer about terminal {name} (timeout or unreadable): cannot tell whether it runs")
    elif term:
        if (term.get("labels") or {}).get("lonca.run") != rec["temp"]:
            why = "its lonca.run label differs" if (term.get("labels") or {}).get("lonca.run") else "it is unlabelled: started before labels existed"
            print(f"terminal {name} is not this lane's ({why}): left alone")
        else:
            pid = (term.get("foreground") or {}).get("pid") if stop_scope else None
            scope = lane_scope(pid)   # holds everything the lane started, detached jobs too
            try:
                if scope and subprocess.run(["systemctl", "--user", "stop", scope.name], capture_output=True, timeout=HC_TIMEOUT).returncode:
                    bad.append(f"could not stop {scope.name}")
            except subprocess.TimeoutExpired:
                bad.append(f"systemctl did not stop {scope.name} in {HC_TIMEOUT:g}s")
            except OSError:
                pass
            def children():   # (live terminals the lane started, known)
                rows, ok = hc_terminals()
                return [t for t in rows if term.get("address") and t.get("parent") == term["address"] and t.get("state") == "live"], ok
            kids, ok = children()
            if not ok:
                bad.append("hc did not answer about its terminals: cannot tell which the lane started")
            for t in kids:
                if hc("kill", t["address"]):
                    bad.append(f"could not stop terminal {t.get('name') or t['address']} (hc failed or timed out)")
            if term.get("state") != "finished" and hc("kill", name):
                bad.append(f"could not stop terminal {name} (hc failed or timed out)")
            seen = {}   # the terminal as the last poll saw it
            def stopped():   # `hc kill` only asks: wait until the terminal and its children are really gone; unknown is not gone
                seen.clear()
                term_now, known = hc_term(name)
                seen.update(term_now)
                kids_now, ok_now = children()
                return known and seen.get("state", "finished") == "finished" and ok_now and not kids_now
            if not wait(stopped):
                bad.append(f"terminal {name} or its terminals still run or hc did not answer, {wait_s:g}s after the stop")
            elif seen and hc("rm", name):
                bad.append(f"could not remove terminal {name}")
    # After the terminal: its agent could start the canvas again.
    return bad + [line for line in stop_lane_canvas(rec) if line.startswith("could not")]


def remove_check_copies(lane, project, dry=False, recs=None):
    """Remove the checkers' detached worktrees (`lane --check`) of a lane that ends, each only while no process uses it
    (unknown counts as used), of that lane of that project, with the temp folder of its record. Returns log lines.
    A caller with many lanes passes the records to look at (`recs`), so that they are not all read again for each lane."""
    out = []
    for rec in (rec for _, rec in records(registered())) if recs is None else recs:
        if rec.get("check_of") != lane or rec["project"] != project:
            continue
        wt = read_worktree(rec)
        if wt is None or not wt.name.startswith("read-check-"):
            continue
        if reason := busy_reason(wt) or worktree_removal_reason(wt, scratch=True):
            out.append(f"kept check copy {wt}: {reason}")
        elif dry:
            out.append(f"would remove check copy {wt}")
        else:
            done = subprocess.run(["git", "-C", rec["repo"], "worktree", "remove", "--force", str(wt)], capture_output=True, text=True)
            out.append(f"removed check copy {wt}" if done.returncode == 0 else f"kept check copy {wt}: {done.stderr.strip()}")
            if done.returncode == 0:
                from lonca_plugins import forget
                out += filter(None, [forget(wt)])
                out += release_temp(rec)
    return out


def docker_sockets():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    return ["/var/run/docker.sock", os.path.expanduser("~/.docker/run/docker.sock"),
            *([os.path.join(runtime, "docker.sock")] if runtime else [])]


def docker_absent():
    """No sign of a daemon (DOCKER_HOST, a socket) and no docker binary on PATH other than Lonca's shim (a link to
    shims/guard). This PATH is not the lane's: a daemon without a client here is unknown, never absent."""
    if os.environ.get("DOCKER_HOST") or any(os.path.exists(s) for s in docker_sockets()):
        return False
    for folder in os.get_exec_path():
        exe = os.path.join(folder, "docker")
        if os.path.isfile(exe) and os.access(exe, os.X_OK) and os.path.basename(os.path.realpath(exe)) != "guard":
            return False
    return True


DOCKER_TIMEOUT = timeout_from_env("LONCA_DOCKER_TIMEOUT", 30)


def _docker(*args):
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=DOCKER_TIMEOUT)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"docker did not answer in {DOCKER_TIMEOUT:g}s")


def stop_lane_containers(rec):
    """Stop (keep) a lane's running containers. Returns log lines; "could not ..." ones mean some may still run."""
    name = rec["name"]
    containers, error = running_lane_containers(rec, earlier=True)
    if error:
        return [f"could not list containers ({error}) for lane {name}"]
    out = []
    for cid, cname in containers:
        stopped = _docker("stop", cid)
        detail = f": {stopped.stderr}" if stopped.returncode == 124 else ""
        out.append(f"{'stopped' if stopped.returncode == 0 else 'could not stop'} container {cname} of lane {name}{detail}")
    return out


COMPOSE_RUN_PREFIX = "lonca-run-"
LEGACY_COMPOSE_PREFIX = "lonca-lane-"
CONTAINER_FORMAT = '{{.ID}}\t{{.Names}}\t{{.Label "lonca.lane.id"}}\t{{.Label "com.docker.compose.project"}}\t{{.Label "com.docker.compose.project.working_dir"}}'
COMPOSE_RESOURCE_FORMAT = '{{.Name}}\t{{.Label "com.docker.compose.project"}}'


def lane_id(rec):
    value = rec.get("lane_id")
    if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value):
        return value
    if rec.get("project") and rec.get("temp"):
        # A pre-upgrade run gets its ID on resume. Its launch record is pinned by inode.
        value = read_state(lane_watch_path(rec)).get("resumed_lane_id")
    return value if isinstance(value, str) and re.fullmatch(r"[0-9a-f]{32}", value) else None


COMPOSE_RECORDS = STATE / "compose-projects"
COMPOSE_TARGETS = STATE / "compose-targets"   # `<run id>.<n>`: a daemon other than the default one that holds a stack of the run


RECORD_DAYS = 14   # a record that still lists resources nothing can remove (in use by a kept container) expires


def recorded_projects():
    """{project name: {run id: record}}, from the files the docker shim writes (`<project>@<run id>`: lane, folder,
    name-from-file flag, time in ns, the daemon (tab-separated docker flags: `--context <name>` or `-H <host>`, after `--config <dir>` when one is named), then one line per thing the run's own up/run/create calls created: `c <container id>`,
    `v <volume> <CreatedAt>`, `n <network id>`; `w <container id> <its project folder>`; `m <container id> v <volume>|n <network id>`
    when that container mounts or attaches it). A volume or network is the run's only if a container of the same
    call, in the lane's folders, uses it."""
    found = {}
    try:
        names = os.listdir(COMPOSE_RECORDS)
    except OSError:
        return found
    for entry in names:
        project, _, run_id = entry.rpartition("@")
        if not project or not re.fullmatch(r"[0-9a-f]{32}", run_id):
            continue
        try:
            lines = (COMPOSE_RECORDS / entry).read_text().splitlines()
            when = int(lines[3]) / 1e9
            target = tuple(lines[4].split("\t"))
        except (OSError, IndexError, ValueError):
            continue
        # the daemon the run's calls used: () for the default one, else the docker flags that select it
        if len(target) % 2 or any(flag not in ("--config", "--context", "-H") or not value for flag, value in zip(target[::2], target[1::2])):
            continue
        if target == ("--context", "default"):
            target = ()
        rec = types.SimpleNamespace(when=when, target=target, tokens=set(), links=set(), folders={})
        for line in lines[5:]:
            kind, _, rest = line.partition(" ")
            if kind in ("c", "v", "n"):
                rec.tokens.add(line)
            elif kind == "w":
                cid, _, folder = rest.partition(" ")
                rec.folders[cid] = folder
            elif kind == "m":
                cid, _, resource = rest.partition(" ")
                rec.links.add((cid, resource))
        found.setdefault(project, {})[run_id] = rec
    return found


def inside(path, roots):
    return any(os.path.commonpath([os.path.realpath(path), r]) == r for r in roots)


def used_in_lane(rec, resource, roots):
    """A container created in the same call as the volume or network (`v <name>` / `n <id>`) uses it, and its project
    folder is inside the lane's folders (when the lane's folders are known)."""
    return any(r == resource and (not roots or rec.folders.get(cid) and inside(rec.folders[cid], roots)) for cid, r in rec.links)


def lane_project(project, recorded):
    """A project of a lane: the one Lonca names (lonca-run-<id>) or one a lane named and the shim recorded."""
    return project in recorded or re.fullmatch(re.escape(COMPOSE_RUN_PREFIX) + r"[0-9a-f]{32}", project) is not None


def resource_owners(project, token, recorded):
    """The runs a resource of a Compose project belongs to: all of lonca-run-<id>'s are its run's; in a project the lane
    named only the ids a run's own compose calls created (`c <id>`, `v <name>`, `n <id>`) are."""
    m = re.fullmatch(re.escape(COMPOSE_RUN_PREFIX) + r"([0-9a-f]{32})", project)
    if m:
        return {m.group(1)}
    return {run_id for run_id, rec in recorded.get(project, {}).items() if token in rec.tokens}


def container_rows(result, recorded):
    """(id, name, owning run ids, Compose project, its working folder): the lane label wins over the project's owners."""
    for row in result.stdout.splitlines():
        cid, name, label, project, folder = (row.split("\t") + ["", "", "", ""])[:5]
        yield cid, name, {label} if label else resource_owners(project, f"c {cid}", recorded), project, folder


def legacy_lane_resources(names):
    """Report name-only resources as manual cleanup candidates, without attributing them to an individual run."""
    if not names or docker_absent():
        return []
    found = {name: set() for name in names}
    recorded = recorded_projects()
    projects = {LEGACY_COMPOSE_PREFIX + name: name for name in names}
    try:
        ps = _docker("ps", "-a", "--format",
                     '{{.Names}}\t{{.Label "lonca.lane"}}\t{{.Label "lonca.lane.id"}}\t{{.Label "com.docker.compose.project"}}')
        if not ps.returncode:
            for row in ps.stdout.splitlines():
                name, label, run_id, project = (row.split("\t") + ["", "", ""])[:4]
                if not run_id and not lane_project(project, recorded):
                    for lane in {label, projects.get(project)} & found.keys():
                        found[lane].add(f"container {name}")
        for kind in ("volume", "network"):
            ls = _docker(kind, "ls", "--format", COMPOSE_RESOURCE_FORMAT)
            if not ls.returncode:
                for row in ls.stdout.splitlines():
                    name, _, project = row.partition("\t")
                    if project in projects:
                        found[projects[project]].add(f"{kind} {name}")
    except FileNotFoundError:
        pass
    return [f"legacy resources of {lane} left for manual cleanup: {', '.join(sorted(items))}"
            for lane, items in sorted(found.items()) if items]


def remove_lane_containers(closed, dry=False):
    """Remove closed runs' containers and their Compose volumes and networks. Legacy name-only resources stay:
    Docker has no information that can tell two runs with the same name apart. Each recorded stack is cleaned on the daemon
    its run's calls used. Returns log lines."""
    closed = list(with_earlier_runs(closed))   # a retired run of the same lane is cleaned with it
    roots = {run_id: [os.path.realpath(rec[k]) for k in ("worktree", "temp") if rec.get(k)] for rec in closed if (run_id := lane_id(rec))}
    closed = {run_id: rec["name"] for rec in closed if (run_id := lane_id(rec))}
    if not closed or docker_absent():
        return []
    everything = recorded_projects()
    visits = {}   # daemon -> the target files of closed runs that name it
    try:
        files = [f for f in os.listdir(COMPOSE_TARGETS) if f.partition(".")[0] in closed]
    except OSError:
        files = []
    for f in files:
        with contextlib.suppress(OSError):
            target = tuple((COMPOSE_TARGETS / f).read_text().rstrip("\n").split("\t"))
            if not len(target) % 2 and all(flag in ("--config", "--context", "-H") and value for flag, value in zip(target[::2], target[1::2])):
                visits.setdefault(target, []).append(f)
    targets = [()] + sorted({rec.target for runs in everything.values() for run_id, rec in runs.items() if run_id in closed and rec.target} | visits.keys())
    out = []
    for target in targets:
        # The default daemon also contains the lane's labelled docker run containers.
        recorded = {p: {r: rec for r, rec in runs.items() if rec.target == target} for p, runs in everything.items()}
        lines = _remove_on(target, closed, roots, {p: runs for p, runs in recorded.items() if runs}, dry)
        if not dry and not any(line.startswith("could not") for line in lines):
            for f in visits.get(target, ()):
                with contextlib.suppress(OSError):
                    (COMPOSE_TARGETS / f).unlink()
        out += lines
    return out


def _remove_on(target, closed, roots, recorded, dry):
    where = f" on docker {' '.join(target)}" if target else ""
    try:
        ps = _docker(*target, "ps", "-a", "--no-trunc", "--format", CONTAINER_FORMAT)
    except FileNotFoundError:
        return [f"could not list containers (a docker daemon, but no docker command) for lane {', '.join(sorted(closed.values()))}"]
    if ps.returncode:   # an unreachable daemon: the records stay (until they expire)
        reason = ps.stderr if ps.returncode == 124 else "docker ps failed"
        return [f"could not list containers{where} ({reason}) for lane {', '.join(sorted(closed.values()))}"] + \
            _expire(recorded, closed, True, dry)
    # Only what the closed run's own compose calls created goes (see resource_owners); a resource with a live owner stays.
    def lane_of(owners):
        return closed[min(owners)] if owners and owners <= closed.keys() else None
    out = []
    for cid, cname, owners, project, folder in container_rows(ps, recorded):
        lane = lane_of(owners)
        if not lane:
            continue
        # fail closed: a recorded stack's container is the lane's only with a project folder inside the lane's folders
        if project in recorded and (not folder or roots[min(owners)] and not inside(folder, roots[min(owners)])):
            out.append(f"kept container {cname} of closed lane {lane}: its project folder {folder} is not inside the lane's folders" if folder else f"kept container {cname} of closed lane {lane}: it has no project folder label")
            continue
        own = lane_project(project, recorded)   # its compose volumes go below, its anonymous ones with `rm -v`
        volumes = []
        if not own:
            inspect = _docker(*target, "inspect", "-f", '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}', cid)
            volumes = inspect.stdout.split()
        kept = f"; kept volumes: {' '.join(volumes)}" if volumes else ""
        if dry:
            out.append(f"would remove container {cname} of closed lane {lane}{kept}")
        elif _docker(*target, "rm", "-f", *(["-v"] if own else []), cid).returncode == 0:
            out.append(f"removed container {cname} of closed lane {lane}{kept}")
        else:
            out.append(f"could not remove container {cname} of closed lane {lane}")
    # compose volumes hold data, networks only an address pool (docker has few)
    for kind, fmt in (("volume", '{{.Name}}\t{{.Label "com.docker.compose.project"}}\t{{.Name}}'),
                      ("network", '{{.Name}}\t{{.Label "com.docker.compose.project"}}\t{{.ID}}')):
        ls = _docker(*target, kind, "ls", *(["--no-trunc"] if kind == "network" else []), "--format", fmt)
        if ls.returncode:
            out.append(f"could not list {kind}s for lane {', '.join(sorted(closed.values()))}")
        for row in ls.stdout.splitlines():
            name, project, key = (row.split("\t") + ["", ""])[:3]
            if project in recorded:
                # a volume's identity is its name and CreatedAt: a volume recreated under the same name is not the lane's
                created = ""
                if kind == "volume":
                    inspect = _docker(*target, "volume", "inspect", "-f", "{{.CreatedAt}}", name)
                    if inspect.returncode:
                        out.append(f"could not inspect volume {name}")
                        continue
                    created = " " + inspect.stdout.strip()
                owners = {run_id for run_id in resource_owners(project, f"{kind[0]} {key}{created}", recorded)
                          if used_in_lane(recorded[project][run_id], f"{kind[0]} {key}", roots.get(run_id))}
            else:
                owners = resource_owners(project, f"{kind[0]} {key}", recorded)
            lane = lane_of(owners)
            if not lane:
                continue
            if dry:
                out.append(f"would remove {kind} {name} of closed lane {lane}")
            elif _docker(*target, kind, "rm", name).returncode == 0:
                out.append(f"removed {kind} {name} of closed lane {lane}")
            else:
                out.append(f"could not remove {kind} {name} of closed lane {lane}")
    return out + _expire(recorded, closed, any(line.startswith("could not") for line in out), dry)


def _expire(recorded, closed, failed, dry):
    """Delete the closed runs' records once their resources are removed; with something left (`failed`) a record stays until
    it is RECORD_DAYS old, then it is dropped with one log line."""
    out = []
    if not dry:
        for project, runs in recorded.items():
            for run_id, rec in runs.items():
                if run_id not in closed:
                    continue
                if failed and time.time() - rec.when < RECORD_DAYS * 86400:
                    continue   # something is still there: the record is the only way to find it
                if failed:
                    out.append(f"dropped the record of compose project {project} of closed lane {closed[run_id]}: still in use after {RECORD_DAYS} days")
                with contextlib.suppress(OSError):
                    (COMPOSE_RECORDS / f"{project}@{run_id}").unlink()
    return out


def network_age(created, now):
    """Seconds since a network's `Created` (an RFC 3339 string with up to 9 fractional digits, as JSON), None if unreadable."""
    try:
        text = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), json.loads(created)).replace("Z", "+00:00")
        return now - datetime.datetime.fromisoformat(text).timestamp()
    except (ValueError, TypeError):
        return None


def stale_networks(live_ids, hours, now=time.time):
    """Report (never remove) Docker networks with no container, older than `hours`, that no live lane run created: each takes
    one of docker's few address pools. Returns log lines; a failed inventory is said, not skipped."""
    if docker_absent():
        return []
    recorded = recorded_projects()
    try:
        ls = subprocess.run(["docker", "network", "ls", "-q", "--filter", "type=custom"], capture_output=True, text=True)
        if ls.returncode:
            return [f"could not list docker networks: {ls.stderr.strip()}"]
        if not ls.stdout.split():
            return []
        info = subprocess.run(["docker", "network", "inspect", "-f",
                               '{{.Name}}\t{{json .Created}}\t{{len .Containers}}\t{{index .Labels "com.docker.compose.project"}}\t{{.ID}}',
                               *ls.stdout.split()], capture_output=True, text=True)
    except FileNotFoundError:
        return []
    out = []
    if info.returncode:   # e.g. a network removed since the listing: the rows that did come back are still checked
        out.append(f"could not inspect all docker networks: {info.stderr.strip()}")
    old = []
    for row in info.stdout.splitlines():
        name, created, used, project, net_id = (row.split("\t") + [""] * 5)[:5]
        age = network_age(created, now())
        if used == "0" and age is not None and age > hours * 3600 \
                and not resource_owners(project, f"n {net_id}", recorded) & set(live_ids):
            old.append(name)
    if old:
        out.append(f"docker networks unused for {hours:g} h or more and not created by a Lonca lane run (report only, not removed): {', '.join(sorted(old))}")
    return out


HELPER_GRACE_S = 120   # a direct child that started this soon after the agent is its helper (agents that run tool commands as children)
OMP_BROKER = b"__omp_worker_daemon_broker"   # omp's own worker daemon: `omp __omp_worker_daemon_broker`, a direct child of an idle omp agent


def empty_shell(term):
    """PID of a restored terminal's bare shell. An unreadable process tree cannot prove it is empty."""
    pid = (term.get("foreground") or {}).get("pid") or term.get("pid")
    if not isinstance(pid, int) or term.get("pid", pid) != pid:
        return None
    proc = Path("/proc") / str(pid)
    try:
        if Path(os.readlink(proc / "exe")).name not in SHELLS:
            return None
        argv = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
        if any(arg not in (b"-l", b"--login", b"-i", b"-il", b"-li") for arg in argv[1:]):
            return None   # a shell running a script or -c command is work
        tasks = list((proc / "task").iterdir())
        if tasks and all(not (task / "children").read_bytes().strip() for task in tasks):
            return pid
    except OSError:
        pass
    return None


def lane_work(rec, fg_pid, shell_tools=True):
    """What a lane still runs besides its idle agent: short labels (program names and container names, never command
    lines: they may hold tokens), or None where /proc is missing (macOS).

    Root cause of the earlier misses: "is the lane working?" was asked of one trace (an environment variable), and then
    helpers were told from work by name. The lane's work is everything its own records and process structure tie to it:
    - host processes carrying LONCA_LANE_ID (including detached ones) or in the verified terminal's own systemd scope,
      so `env -i`, tmux or setsid started from the lane are found too. Older launches carry their private lane.env path.
    - running containers labelled lonca.lane.id or in the matching lonca-run-<id> Compose project.
    Not work: the agent, and its helpers. The agent starts its helpers (MCP and language servers) itself, as direct children
    that are not shells; work comes from the shell it runs tool commands in (shell_tools, e.g. Claude's bash), so
    a shell child of the agent is not work by itself, whatever its descendants run. An agent that runs tool commands as direct
    children (omp) cannot be told apart that way: there, direct children that started with the agent are helpers.
    Nor is the lane's drawing canvas (`lonca excalidraw`): it waits for the next command and stops with the lane.
    Hc terminals the lane started are the caller's to add (they need hc).
    shortcut: `systemd-run --user` units (with or without --scope) live outside the lane's scope and carry no marker, so they
    are not seen, and neither is a job a tool shell exec'd into directly (`bash -c 'one command'`); when a lane relies on
    one, have it start the job with `docker` or from its own shell."""
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    run_id = lane_id(rec)
    marks = [b"\0" + os.fsencode(f"LONCA_LANE_ID={run_id}") + b"\0"] if run_id else []
    if not run_id or not rec.get("lane_id"):
        marks.append(b"\0" + os.fsencode(f"LONCA_LANE_ENV={rec['temp']}/lane.env") + b"\0")
    canvas_mark = b"\0" + os.fsencode(f"LONCA_CANVAS_KEY_FILE={rec['temp']}/")
    pids, canvas = set(), set()
    try:   # a shared unit such as Herdr's own is not the lane's
        if scope := lane_scope(fg_pid):
            pids |= {int(x) for x in (scope / "cgroup.procs").read_text().split()}
    except (OSError, ValueError):
        pass
    for p in proc.iterdir():
        try:
            if p.name.isdigit():
                environ = b"\0" + (p / "environ").read_bytes() + b"\0"
                if any(mark in environ for mark in marks):
                    pids.add(int(p.name))
                if canvas_mark in environ:
                    canvas.add(int(p.name))
        except OSError:
            pass   # gone meanwhile, or not ours to read
    info, brokers = {}, set()   # pid -> (ppid, start tick, program name); omp's broker daemons
    for pid in pids - canvas - {fg_pid}:
        try:
            rest = (proc / str(pid) / "stat").read_text(errors="replace").rpartition(")")[2].split()
            argv = (proc / str(pid) / "cmdline").read_bytes().split(b"\0")
            argv0 = argv[0].decode(errors="replace")
            if OMP_BROKER in argv[1:]:
                brokers.add(pid)
            if rest[0] not in "ZX" and argv0:
                info[pid] = (int(rest[1]), int(rest[19]), os.path.basename(argv0).lstrip("-"))
        except (OSError, IndexError, ValueError):
            continue
    try:
        fg_start = int((proc / str(fg_pid) / "stat").read_text().rpartition(")")[2].split()[19])
    except (OSError, IndexError, ValueError):
        fg_start = None
    grace = HELPER_GRACE_S * os.sysconf("SC_CLK_TCK")
    helpers, grew = set(), True
    while grew:   # the agent's helpers, and what they start
        grew = False
        for pid, (ppid, start, prog) in info.items():
            if pid in helpers:
                continue
            direct = ppid == fg_pid and (pid in brokers or (prog not in SHELLS if shell_tools else fg_start is not None and start - fg_start < grace))
            if direct or ppid in helpers:
                helpers.add(pid)
                grew = True
    # an idle tool shell is not work by itself: only what runs below it or beside it
    found = sorted({prog for pid, (ppid, start, prog) in info.items()
                    if pid not in helpers and not (shell_tools and ppid == fg_pid and prog in SHELLS)})
    return found + lane_containers(rec)


def ps_work(rec, fg_pid, shell_tools=True):
    """lane_work() of an idle lane from `ps`, for where there is no /proc (macOS): what runs below the agent's tool shells, without
    shell_tools what it started after its helpers, and the lane's containers. None when `ps` cannot tell.
    shortcut: a job that left the agent's process tree (`nohup … &`, setsid) is not seen: ps shows no environment to tie it to
    the lane; when a Mac lane relies on one, have it start the job with `docker` or as a background command of its agent."""
    r = subprocess.run(["ps", "-axo", "pid=,ppid=,etime=,comm="], capture_output=True, text=True)
    rows = {}
    for line in r.stdout.splitlines():
        pid, ppid, age, prog = (line.split(None, 3) + [""])[:4]
        days, _, clock = age.rpartition("-")
        rows[int(pid)] = (int(ppid), os.path.basename(prog).lstrip("-"),
                          int(days or 0) * 86400 + sum(int(n) * 60 ** i for i, n in enumerate(reversed(clock.split(":")))))   # [[dd-]hh:]mm:ss
    if r.returncode or fg_pid not in rows:
        return None
    found = set()
    for pid, (_, prog, _) in rows.items():
        child, at = None, pid   # child: the agent's direct child above this process
        while at in rows and at not in (0, 1, fg_pid):
            child, at = at, rows[at][0]
        if at == fg_pid and child is not None and (child != pid and rows[child][1] in SHELLS if shell_tools else rows[fg_pid][2] - rows[child][2] >= HELPER_GRACE_S):
            found.add(prog)
    return sorted(found) + lane_containers(rec)


def stale_shells(agent_pids, min_age, proc=Path("/proc")):
    """{agent pid: (root shells [(pid, start tick)], program names of the roots and of what runs below them)} for the tool
    shells each agent started min_age seconds ago or earlier, from one scan of /proc; None where /proc is missing (macOS)
    or unreadable. An agent without such a shell is left out.
    Claude Code runs each background command in its own shell child of the agent, so a shell child that old is a forgotten
    background job. The roots identify it (what runs below them changes: a `while sleep` loop starts a new child each
    round). Never command lines (they may hold tokens). The agent's non-shell children are its helpers (MCP and language
    servers) and may live for days: not reported.
    shortcut: a background command the shell exec'd into directly looks like a helper and is missed; fix when Claude Code tags its jobs."""
    if not proc.is_dir():
        return None
    try:
        btime = next(int(l.split()[1]) for l in (proc / "stat").read_text().splitlines() if l.startswith("btime "))
    except (OSError, StopIteration, ValueError, IndexError):
        return None
    tick, info, children = os.sysconf("SC_CLK_TCK"), {}, {}
    for p in proc.iterdir():
        try:
            rest = (p / "stat").read_text(errors="replace").rpartition(")")[2].split()
            argv0 = (p / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
            if p.name.isdigit() and rest[0] not in "ZX" and argv0:
                info[int(p.name)] = (int(rest[1]), int(rest[19]), os.path.basename(argv0).lstrip("-"))
                children.setdefault(int(rest[1]), []).append(int(p.name))
        except (OSError, IndexError, ValueError):
            continue
    shells, out, now = {"sh", "bash", "zsh", "fish", "dash", "ash", "ksh"}, {}, time.time()
    for agent in set(agent_pids):
        roots = [pid for pid in children.get(agent, []) if info[pid][2] in shells and now - (btime + info[pid][1] / tick) >= min_age]
        found, todo = set(roots), list(roots)
        while todo:   # what runs below those shells
            for kid in children.get(todo.pop(), []):
                if kid not in found:
                    found.add(kid)
                    todo.append(kid)
        if roots:
            out[agent] = ([(pid, info[pid][1]) for pid in sorted(roots)], sorted({info[pid][2] for pid in found}))
    return out


def running_lane_containers(rec, earlier=False):
    """The lane's running containers. earlier: also those of its retired runs (only `lane --close` stops them; the busy check
    must not count an ended run's leftovers as the lane's work)."""
    run_ids = {run_id for run in (with_earlier_runs([rec]) if earlier else [rec]) if (run_id := lane_id(run))}
    if not run_ids or docker_absent():
        return [], None
    try:
        ps = _docker("ps", "--no-trunc", "--format", CONTAINER_FORMAT)
    except FileNotFoundError:
        return [], "docker command not found: containers unknown"
    if ps.returncode:
        reason = ps.stderr if ps.returncode == 124 else "docker ps failed"
        return [], f"{reason}: containers unknown"   # the caller must not close on it
    return [(cid, name) for cid, name, owners, _, _ in container_rows(ps, recorded_projects()) if run_ids & set(owners)], None


def lane_containers(rec):
    """Names of a lane's running containers or the reason the Docker inventory was unavailable."""
    containers, error = running_lane_containers(rec)
    return [error] if error else [f"container {name}" for _, name in containers]


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check whether Git can safely remove a checkout")
    parser.add_argument("path", nargs="?")
    parser.add_argument("branch", nargs="?")
    parser.add_argument("--scratch", action="store_true")
    parser.add_argument("--path", dest="kind", choices=("worktrees", "tmpdir"))
    parser.add_argument("--branch-path", action="store_true", help="print the checkout path for --branch-path -- REPO BRANCH")
    parser.add_argument("--own-lane", action="store_true", help="for shell scripts: `none`, or `lane` and its name, id and terminal, a line each")
    args = parser.parse_args()
    if args.own_lane:
        print("\n".join(["lane", *((own_lane(name=n) or "").partition("\n")[0] for n in ("LONCA_LANE", "LONCA_LANE_ID", "HC_TERMINAL_ID"))]) if in_lane() else "none")
        sys.exit(0)
    if args.kind:
        if args.branch is not None or (args.path is not None and args.kind != "worktrees"):
            parser.error("--path worktrees accepts only an optional repository")
        if args.path is not None:
            print(worktree_dir(Path(args.path)))
        else:
            print(WORKTREE_ROOT if args.kind == "worktrees" else DEFAULT_TMPDIR)
        sys.exit(0)
    if args.branch_path:
        if args.branch is None:
            parser.error("--branch-path requires REPO and BRANCH")
        print(branch_worktree(Path(args.path), args.branch))
        sys.exit(0)
    if args.path is None or args.branch is not None:
        parser.error("expected a single worktree path")
    reason = worktree_removal_reason(args.path, scratch=args.scratch)
    if reason:
        print(reason)
        sys.exit(1)
