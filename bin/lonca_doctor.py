"""lonca doctor: read-only report of this installation, with one fix line per problem.

Checks the required tools and versions, the command links install.sh makes, the plugin hooks and each
registered project's Codex hooks, the timer manager's jobs (lane-watch, ai-cleanup, kanzo-sync), the state of
the ~/lonca checkout (clean, on main, equal to origin/main) and each project folder's installed plugin
version against ~/lonca/.claude-plugin/plugin.json. It also lists which agent providers are logged in and the last quota notice
lane-watch recorded per provider (information only, asked of the CLIs' own status commands: no quota is spent). Exit 0 when healthy, 1 when anything is wrong.

Never changes anything: no fetch, no plugin command that writes, no timer command that is not a read.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home().resolve()
LIVE = HOME / "lonca"          # the installed checkout: install.sh links and the timers point here
REGISTRY = HOME / ".local/state/lonca/projects"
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


def q(path):
    return shlex.quote(str(path))


INSTALL = q(LIVE / "install.sh")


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
             f"install Herdr and herdr-core (https://herdr.dev), then run {INSTALL} --yes")
    else:
        ok(f"hc {p.stdout.split()[-1]}")
    for name in OPTIONAL:
        if not tool(name):
            info(f"{name}: not installed (optional)")
            continue
        p = run(name, "--version")
        shown = p.stdout.splitlines()[0].strip() if p and p.returncode == 0 and p.stdout.strip() else ""
        ok(f"{name} {shown} (optional)" if shown else f"{name} (optional)")


def installer_list(option):
    """install.sh --list-links / --list-timers: the names doctor checks, without parsing its source."""
    p = run("sh", str(LIVE / "install.sh"), option)
    return p.stdout.split() if p is not None and p.returncode == 0 and p.stdout.strip() else None


def listed(option, what):
    names = installer_list(option)
    if names is None:
        if (LIVE / "install.sh").is_file():
            fail(f"cannot read the {what} list from {LIVE}/install.sh {option}",
                 f"the checkout is older than this doctor: git -C {q(LIVE)} pull --ff-only, then {INSTALL} --yes")
        else:
            fail(f"{LIVE}/install.sh is missing",
                 f"git clone https://github.com/selimdizer/lonca {q(LIVE)} && {q(LIVE / 'install.sh')} --yes")
    return names


def links_check():
    print("commands")
    names = listed("--list-links", "command")
    if names is None:
        return
    bin = HOME / ".local/bin"
    bad = 0
    for name in names:
        link, target = bin / name, LIVE / "bin" / name
        if link.is_symlink():
            if (link.parent / os.readlink(link)).resolve() != target.resolve():
                fail(f"command {name} points to {os.readlink(link)}, not {target}",
                     f"rm {q(link)} && {INSTALL} --yes")
                bad += 1
            elif not target.exists():
                fail(f"command {name} links to a missing file: {target}", "clone Lonca into ~/lonca from origin/main")
                bad += 1
        elif link.is_dir():
            fail(f"command {name} at {link} is a folder, not Lonca's link", f"rm -r {q(link)} && {INSTALL} --yes")
            bad += 1
        elif link.exists():
            fail(f"command {name} at {link} is a file, not Lonca's link", f"rm {q(link)} && {INSTALL} --yes")
            bad += 1
        else:
            fail(f"command {name} is not linked in {bin}", f"{INSTALL} --yes")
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
        for name in re.findall(r"(?:\$HOME|\$\{HOME\}|~)/lonca/(bin/[\w-]+)", hook.get("command", "")):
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
                fail(f"Codex hooks are missing in {repo}", f"run lonca init {q(rec.get('root', repo))}")
                break


def timers_check():
    print("timers")
    names = listed("--list-timers", "timer")
    if names is None:
        return
    needs = {"kanzo-sync": "kanzo", "kanzo-backup": "kanzo", "monthly-card": "kanzo",
             "lane-watch": "hc", "deja-index": "deja"}

    def skipped():
        for timer in sorted((LIVE / "config/systemd").glob("*.timer")):
            name = timer.name[:-6]
            if name in names or name not in needs:
                continue
            info(f"timer {name} skipped (needs {needs[name]})")

    if sys.platform == "darwin":
        import plistlib
        agents, uid = HOME / "Library/LaunchAgents", str(os.getuid())

        def program(name):
            service = LIVE / f"config/systemd/{name}.service"
            try:
                line = next(x for x in service.read_text().splitlines() if x.startswith("ExecStart="))
            except (OSError, StopIteration):
                return None
            return [str(Path(x).resolve()) if x.startswith("/") else x
                    for x in shlex.split(line.split("=", 1)[1].replace("%h", str(HOME)).replace("%%", "%"))]

        for name in names:
            label = f"dev.lonca.{name}"
            plist = agents / f"{label}.plist"
            if not plist.is_file():
                fail(f"launchd job {label} is not installed", f"{INSTALL} --yes --timers")
                continue
            try:
                args = plistlib.loads(plist.read_bytes()).get("ProgramArguments", [])
            except Exception:   # any unreadable plist: reported as pointing nowhere
                args = []
            args = [str(Path(x).resolve()) if x.startswith("/") else x for x in args]   # macOS /var -> /private/var
            wanted = program(name)
            if not wanted or args != wanted:
                fail(f"launchd job {label} runs {args or 'nothing'}, not the installer's {wanted}",
                     f"rm {q(plist)} && {INSTALL} --yes --timers")
                continue
            loaded = run("launchctl", "print", f"gui/{uid}/{label}")
            if loaded is None or loaded.returncode:
                fail(f"launchd job {label} is not loaded", f"launchctl bootstrap gui/{uid} {q(plist)}")
            else:
                ok(f"launchd job {label} loaded")
        skipped()
        return
    manager = run("systemctl", "--user", "show-environment")
    if manager is None or manager.returncode:
        info("no systemd user manager: timers are not available on this machine")
        return
    units = HOME / ".config/systemd/user"

    def linked(unit, target, label):
        if unit.is_symlink():
            if (unit.parent / os.readlink(unit)).resolve() == target.resolve():
                return True
            fail(f"{label} points to {os.readlink(unit)}, not {target}", f"rm {q(unit)} && {INSTALL} --yes --timers")
        elif unit.is_dir():
            fail(f"{label} at {unit} is a folder, not Lonca's link", f"rm -r {q(unit)} && {INSTALL} --yes --timers")
        elif unit.exists():
            fail(f"{label} at {unit} is a file, not Lonca's link", f"rm {q(unit)} && {INSTALL} --yes --timers")
        else:
            fail(f"{label} is not installed", f"{INSTALL} --yes --timers")
        return False

    for name in names:
        unit, target = units / f"{name}.timer", LIVE / f"config/systemd/{name}.timer"
        service, service_target = units / f"{name}.service", LIVE / f"config/systemd/{name}.service"
        service_ok = linked(service, service_target, f"unit {name}.service")
        timer_ok = linked(unit, target, f"timer {name}")
        if not timer_ok:
            continue
        state = stdout("systemctl", "--user", "is-enabled", f"{name}.timer")
        if state != "enabled":
            fail(f"timer {name} is {state or 'not enabled'}", f"systemctl --user enable --now {name}.timer")
        elif service_ok:
            ok(f"timer {name} enabled")
    skipped()


def checkout_check():
    print("~/lonca checkout")
    if not LIVE.exists():
        fail(f"{LIVE} does not exist", f"git clone https://github.com/selimdizer/lonca {q(LIVE)} && {q(LIVE / 'install.sh')} --yes")
        return
    if stdout("git", "-C", LIVE, "rev-parse", "--is-inside-work-tree") != "true":
        fail(f"{LIVE} is not a Git checkout", "clone Lonca into ~/lonca from origin/main")
        return
    dirty = stdout("git", "--no-optional-locks", "-C", LIVE, "status", "--porcelain")
    branch = stdout("git", "-C", LIVE, "rev-parse", "--abbrev-ref", "HEAD")
    head = stdout("git", "-C", LIVE, "rev-parse", "HEAD")
    origin = stdout("git", "-C", LIVE, "rev-parse", "--verify", "origin/main")
    if dirty is None or branch is None or head is None:
        fail(f"cannot read the state of {LIVE}", f"check the checkout by hand: git -C {q(LIVE)} status")
        return
    count = len(dirty.splitlines())
    if count:
        fail(f"~/lonca has {count} uncommitted change(s): agents load its rules from here",
             "commit or discard them in ~/lonca so every agent reads the same rules")
    counts = stdout("git", "-C", LIVE, "rev-list", "--left-right", "--count", "origin/main...HEAD") if origin else None
    behind, ahead = counts.split() if counts and len(counts.split()) == 2 else (None, None)   # None: unknown, never "0"
    saved = f"local-install-{time.strftime('%Y-%m-%d')}-{head[:7]}"
    if branch == "HEAD" and ahead == "0":
        fail("~/lonca is on a detached HEAD, not main", f"git -C {q(LIVE)} switch main")
    # a detached HEAD that may be ahead of origin/main (or whose count is unknown) is reported below: its remedy saves the commits first
    elif branch not in ("main", "HEAD"):
        fail(f"~/lonca is on branch {branch}, not main", f"git -C {q(LIVE)} switch main")
    gitdir = stdout("git", "-C", LIVE, "rev-parse", "--absolute-git-dir")
    fetched = Path(gitdir) / "FETCH_HEAD" if gitdir else None
    if fetched and fetched.is_file():
        days = int((time.time() - fetched.stat().st_mtime) // 86400)
        info(f"last fetch {f'{days} day(s) ago' if days else 'today'}; run git fetch to compare with origin/main")
    else:
        info("no fetch recorded; run git fetch to compare with origin/main")
    if origin is None:
        add = f"git -C {q(LIVE)} remote add origin https://github.com/selimdizer/lonca && git -C {q(LIVE)} fetch origin"
        fail(f"~/lonca {'is on a detached HEAD and ' if branch == 'HEAD' else ''}has no origin/main",
             f"git -C {q(LIVE)} switch -c {saved} && {add}" if branch == "HEAD" else add)
    elif head != origin:
        state = ("cannot compare with" if ahead is None else
                 ", ".join(part for part in (f"{behind} behind" if behind != "0" else "",
                                             f"{ahead} ahead of" if ahead != "0" else "") if part) or "differs from")
        if ahead == "0":
            fix = f"git -C {q(LIVE)} pull --ff-only"
        elif ahead is None and branch != "HEAD":
            fix = f"git -C {q(LIVE)} fetch origin"
        else:
            main = stdout("git", "-C", LIVE, "rev-parse", "--verify", "refs/heads/main")
            # `branch -f main` would drop commits only local main holds, so a detached HEAD saves main as well
            keep_main = (f"git -C {q(LIVE)} branch local-main-{time.strftime('%Y-%m-%d')}-{main[:7]} main && "
                         if branch == "HEAD" and main and main not in (head, origin) else "")
            fix = (f"git -C {q(LIVE)} switch -c {saved} && {keep_main}git -C {q(LIVE)} branch -f main origin/main "
                   f"&& git -C {q(LIVE)} switch main")
        fail(f"~/lonca {'is on a detached HEAD, ' if branch == 'HEAD' else 'is ' if ahead is not None else ''}{state} origin/main", fix)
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
            if p is None:
                fail(f"claude plugin list timed out in {repo}",
                     "retry; if it keeps failing update Claude Code, which must support `claude plugin list --json`")
                continue
            if p.returncode:
                error = (p.stderr or p.stdout).strip().splitlines()
                fail(f"claude plugin list failed in {repo}" + (f": {error[0]}" if error else " (no output)"),
                     "update Claude Code (`claude plugin list --json` must work), then rerun lonca doctor")
                continue
            try:
                found = [x for x in json.loads(p.stdout)
                         if x.get("id") == "lonca@lonca" and x.get("scope") == "local"
                         and Path(x.get("projectPath") or "/").resolve() == Path(repo).resolve()]
            except ValueError:
                fail(f"cannot read the claude plugin list output in {repo}",
                     "update Claude Code (`claude plugin list --json` must work), then rerun lonca doctor")
                continue
            checked += 1
            if not found:
                fail(f"Lonca plugin is not installed in {repo}", f"cd {q(repo)} && claude plugin install lonca@lonca --scope local")
            elif found[0].get("version") != want:
                fail(f"plugin {found[0].get('version')} in {repo} is not {want} (the checkout's version)",
                     f"cd {q(repo)} && claude plugin marketplace update lonca && claude plugin update lonca@lonca --scope local")
            else:
                ok(f"plugin {want} in {repo}")
    if not checked:
        info(f"plugin {want}: no registered project uses it")


def providers_check():
    """Provider availability for routing a lane (lane --resume --agent): login status and the last limit notice; never a FAIL."""
    print("providers")
    seen = {}
    try:
        seen = json.loads((REGISTRY.parent / "provider-limits.json").read_text())
        if not isinstance(seen, dict):
            raise ValueError("not a JSON object")
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        info(f"provider-limits.json is unreadable ({e}): last limit notices not shown")
        seen = {}
    omp_home = Path(os.environ.get("PI_CODING_AGENT_DIR") or HOME / ".omp/agent")
    for name, cmd in (("claude", ("claude", "auth", "status")), ("codex", ("codex", "login", "status"))):
        if not tool(name):
            status = "not installed"
        else:
            p = run(*cmd)
            first = next((l.strip() for l in ((p.stdout + "\n" + p.stderr) if p else "").splitlines() if l.strip()), "")[:80]
            try:
                logged = json.loads(p.stdout).get("loggedIn") if name == "claude" and p else None   # whenever it parses, whatever the exit code
            except (ValueError, AttributeError):
                logged = None
            if logged is not None:
                status = "logged in" if logged else "NOT logged in"
            elif name == "claude" and p and p.returncode == 0:
                status = "status unreadable"
            elif name == "claude" and p and re.search(r"unknown|unrecognized|invalid|unexpected|usage", first, re.I):
                status = f"auth status unsupported (update Claude Code): {first}"
            elif p and p.returncode == 0 and first:
                status = first
            else:
                status = f"NOT logged in or status unavailable: {first or 'no output'}"
        info(f"{name}: {status}")
    info(f"omp: {'provider config found' if tool('omp') and (omp_home / 'agent.db').exists() else 'not configured or not installed'}")
    for name, d in sorted(seen.items()):
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(d["at"])))
            info(f"last limit notice for {name}: {when} (lane {d.get('lane', '?')}): {str(d.get('message', ''))[:120]}")
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            info(f"provider-limits.json: the entry for {name} has the wrong shape: skipped")


def doctor():
    tools_check()
    providers_check()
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
