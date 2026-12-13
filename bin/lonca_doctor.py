"""lonca doctor: read-only report of this installation, with one fix line per problem.

Checks the required tools and versions, the command links install.sh makes, the plugin hooks and each
registered project's Codex hooks, the timer manager's jobs (lane-watch, ai-cleanup, kanzo-sync), the state of
the ~/lonca checkout (clean, on main, equal to origin/main) and each project folder's installed plugin
version against ~/lonca/.claude-plugin/plugin.json. Exit 0 when healthy, 1 when anything is wrong.

Never changes anything: no fetch, no plugin command that writes, no timer command that is not a read.
"""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path.home().resolve()
LIVE = HOME / "lonca"          # the installed checkout: install.sh links and the timers point here
REGISTRY = HOME / ".local/state/lonca/projects"
TIMERS = ("lane-watch", "ai-cleanup", "kanzo-sync")
OPTIONAL = ("docker", "claude", "codex", "omp")
problems = 0


def ok(message):
    print(f"ok     {message}")


def info(message):
    print(f"info   {message}")


def fail(message, fix):
    global problems
    problems += 1
    print(f"FAIL   {message}")
    print(f"       fix: {fix}")


def run(*args, cwd=None, timeout=10):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def stdout(*args, cwd=None):
    p = run(*args, cwd=cwd)
    return p.stdout.strip() if p and p.returncode == 0 else None


def version(text):
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(n or 0) for n in m.groups()) if m else None


def tool(name):
    return shutil.which(name)


def tools_check():
    print("tools")
    p = run("git", "--version")
    if not tool("git"):
        fail("git is not installed", "install Git 2.38 or newer (https://git-scm.com/downloads)")
    elif p is None or p.returncode:
        fail("git does not run", "reinstall Git (https://git-scm.com/downloads)")
    elif (version(p.stdout) or (0, 0)) < (2, 38):
        fail(f"git {p.stdout.strip()} is older than 2.38", "upgrade Git to 2.38 or newer (https://git-scm.com/downloads)")
    else:
        ok(f"git {p.stdout.split()[-1]} (>= 2.38)")
    p = run("python3", "--version")
    if not tool("python3"):
        fail("python3 is not installed", "install Python 3.9 or newer")
    elif p is None or p.returncode:
        fail("python3 does not run", "reinstall Python 3.9 or newer")
    elif (version(p.stdout) or (0, 0)) < (3, 9):
        fail(f"{p.stdout.strip()} is older than Python 3.9", "install Python 3.9 or newer")
    else:
        ok(f"python3 {p.stdout.split()[-1]} (>= 3.9)")
    p = run("gh", "--version")
    if not tool("gh") or p is None or p.returncode:
        fail("gh (GitHub CLI) is not installed", "install gh (https://cli.github.com) and run gh auth login")
    else:
        found = version(p.stdout)
        ok(f"gh {'.'.join(map(str, found))}" if found else "gh installed")
    p = run("hc", "--version")
    if not tool("hc") or p is None or p.returncode:
        fail("hc (herdr-core) is not installed: lane refuses to start without it",
             "install Herdr and herdr-core (https://herdr.dev), then run ~/lonca/install.sh --yes")
    else:
        ok(f"hc {p.stdout.split()[-1]}")
    for name in OPTIONAL:
        if not tool(name):
            info(f"{name}: not installed (optional)")
            continue
        p = run(name, "--version")
        shown = p.stdout.splitlines()[0].strip() if p and p.returncode == 0 and p.stdout.strip() else ""
        ok(f"{name} {shown} (optional)" if shown else f"{name} (optional)")


def links():
    try:
        text = (LIVE / "install.sh").read_text()
    except OSError:
        fail(f"{LIVE}/install.sh is missing", "clone Lonca into ~/lonca and run ~/lonca/install.sh --yes")
        return None
    m = re.search(r"links\(\) \{\s*for c in ([^;]+); do", text)
    if not m:
        fail(f"cannot read the command list from {LIVE}/install.sh", "reinstall Lonca from origin/main")
        return None
    return m.group(1).split()


def links_check():
    print("commands")
    names = links()
    if names is None:
        return
    bin = HOME / ".local/bin"
    bad = 0
    for name in names:
        link, target = bin / name, LIVE / "bin" / name
        if not link.is_symlink():
            fail(f"command {name} is not linked in {bin}", "run ~/lonca/install.sh --yes")
            bad += 1
        elif (link.parent / os.readlink(link)).resolve() != target.resolve():
            fail(f"command {name} points to {os.readlink(link)}, not {target}", f"rm {link} and run ~/lonca/install.sh --yes")
            bad += 1
        elif not target.exists():
            fail(f"command {name} links to a missing file: {target}", "clone Lonca into ~/lonca from origin/main")
            bad += 1
    if not bad:
        ok(f"{len(names)} commands linked in {bin}")


def hooks_check():
    print("hooks")
    path = LIVE / "hooks/hooks.json"
    try:
        data = json.loads(path.read_bytes())
        groups = [h for event in data.get("hooks", {}).values() for group in event for h in group.get("hooks", [])]
    except (OSError, ValueError) as error:
        fail(f"cannot read {path}: {error}", "clone Lonca into ~/lonca from origin/main")
        groups = []
    bad = 0
    for hook in groups:
        for name in re.findall(r"\$HOME/lonca/(bin/[\w-]+)", hook.get("command", "")):
            script = LIVE / name
            if not script.is_file() or not os.access(script, os.X_OK):
                fail(f"plugin hook runs a missing or non-executable file: {script}", "clone Lonca into ~/lonca from origin/main")
                bad += 1
    if groups and not bad:
        ok(f"plugin hooks ({len(groups)} commands) point at installed files")
    if not groups and path.is_file():
        fail(f"{path} declares no hooks", "clone Lonca into ~/lonca from origin/main")
    for record in sorted(REGISTRY.glob("*.json")):
        try:
            rec = json.loads(record.read_bytes())
        except (OSError, ValueError):
            fail(f"cannot read the project record {record}", "ask the lead to run lonca init again for that project")
            continue
        if "codex" not in rec.get("agents", []):
            continue
        for repo in rec.get("repos", {}):
            if not (Path(repo) / ".codex/hooks.json").is_file():
                fail(f"Codex hooks are missing in {repo}", f"run lonca init {rec.get('root', repo)}")
                break


def timers_check():
    print("timers")
    if sys.platform == "darwin":
        agents, uid = HOME / "Library/LaunchAgents", str(os.getuid())
        for name in TIMERS:
            label = f"dev.lonca.{name}"
            if not (agents / f"{label}.plist").is_file():
                fail(f"launchd job {label} is not installed", "run ~/lonca/install.sh --yes --timers")
            else:
                loaded = run("launchctl", "print", f"gui/{uid}/{label}")
                if loaded is None or loaded.returncode:
                    fail(f"launchd job {label} is not loaded", f"launchctl bootstrap gui/{uid} {agents / (label + '.plist')}")
                else:
                    ok(f"launchd job {label} loaded")
        return
    manager = run("systemctl", "--user", "show-environment")
    if manager is None or manager.returncode:
        info("no systemd user manager: timers are not available on this machine")
        return
    units = HOME / ".config/systemd/user"
    for name in TIMERS:
        unit = units / f"{name}.timer"
        state = stdout("systemctl", "--user", "is-enabled", f"{name}.timer")
        if not unit.is_symlink() or Path(os.readlink(unit)) != LIVE / f"config/systemd/{name}.timer":
            fail(f"timer {name} is not installed", "run ~/lonca/install.sh --yes --timers")
        elif state != "enabled":
            fail(f"timer {name} is {state or 'not enabled'}", f"systemctl --user enable --now {name}.timer")
        else:
            ok(f"timer {name} enabled")


def checkout_check():
    print("~/lonca checkout")
    if not LIVE.exists():
        fail(f"{LIVE} does not exist", "clone Lonca: git clone https://github.com/selimdizer/lonca ~/lonca && ~/lonca/install.sh --yes")
        return
    if stdout("git", "-C", LIVE, "rev-parse", "--is-inside-work-tree") != "true":
        fail(f"{LIVE} is not a Git checkout", "clone Lonca into ~/lonca from origin/main")
        return
    dirty = stdout("git", "-C", LIVE, "status", "--porcelain")
    branch = stdout("git", "-C", LIVE, "symbolic-ref", "--short", "HEAD")
    head = stdout("git", "-C", LIVE, "rev-parse", "HEAD")
    origin = stdout("git", "-C", LIVE, "rev-parse", "--verify", "origin/main")
    if dirty is None or branch is None or head is None:
        fail(f"cannot read the state of {LIVE}", "check the checkout by hand: git -C ~/lonca status")
        return
    count = len(dirty.splitlines())
    if count:
        fail(f"~/lonca has {count} uncommitted change(s): agents load its rules from here",
             "commit or discard them in ~/lonca so every agent reads the same rules")
    if branch != "main":
        fail(f"~/lonca is on {branch or 'a detached HEAD'}, not main", "git -C ~/lonca switch main")
    if origin is None:
        fail("~/lonca has no origin/main", "git -C ~/lonca remote add origin https://github.com/selimdizer/lonca && git -C ~/lonca fetch origin")
    elif head != origin:
        counts = stdout("git", "-C", LIVE, "rev-list", "--left-right", "--count", "origin/main...HEAD")
        behind, ahead = (counts or "0\t0").split()
        state = ", ".join(part for part in (f"{behind} behind" if behind != "0" else "",
                                            f"{ahead} ahead of" if ahead != "0" else "") if part) or "differs from"
        fail(f"~/lonca is {state} origin/main", "git -C ~/lonca pull --ff-only" if ahead == "0" else
             "push or drop the local commits, then git -C ~/lonca pull --ff-only")
    if not count and branch == "main" and head == origin:
        ok("~/lonca is clean, on main and equal to origin/main")


def plugin_check():
    print("plugin")
    manifest = LIVE / ".claude-plugin/plugin.json"
    try:
        want = json.loads(manifest.read_bytes())["version"]
    except (OSError, ValueError, KeyError) as error:
        fail(f"cannot read the plugin version from {manifest}: {error}", "clone Lonca into ~/lonca from origin/main")
        return
    if not tool("claude"):
        info(f"plugin version {want}: claude is not installed, nothing to compare")
        return
    checked = 0
    for record in sorted(REGISTRY.glob("*.json")):
        try:
            rec = json.loads(record.read_bytes())
        except (OSError, ValueError):
            continue   # hooks_check already names an unreadable record
        for repo, entry in rec.get("repos", {}).items():
            if not entry.get("plugin") or not Path(repo).is_dir():
                continue
            p = run("claude", "plugin", "list", "--json", cwd=repo)
            try:
                found = [x for x in json.loads(p.stdout if p and p.returncode == 0 else "[]")
                         if x.get("id") == "lonca@lonca" and x.get("scope") == "local"
                         and Path(x.get("projectPath") or "/").resolve() == Path(repo).resolve()]
            except ValueError:
                fail(f"cannot read the plugin list in {repo}", f"run claude plugin list in {repo} and check lonca@lonca")
                continue
            checked += 1
            if not found:
                fail(f"Lonca plugin is not installed in {repo}", f"cd {repo} && claude plugin install lonca@lonca --scope local")
            elif found[0].get("version") != want:
                fail(f"plugin {found[0].get('version')} in {repo} is not {want} (the checkout's version)",
                     f"cd {repo} && claude plugin marketplace update lonca && claude plugin update lonca@lonca --scope local")
            else:
                ok(f"plugin {want} in {repo}")
    if not checked:
        info(f"plugin {want}: no registered project uses it")


def doctor():
    tools_check()
    links_check()
    hooks_check()
    timers_check()
    checkout_check()
    plugin_check()
    print()
    if problems:
        print(f"{problems} problem(s): each FAIL line has its fix above.")
        return 1
    print("No problems found.")
    return 0
