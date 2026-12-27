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

import lonca_agent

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
    for line in [fix] if isinstance(fix, str) else fix:
        print(f"       {line if line.startswith('by hand: ') else 'fix: ' + line}")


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


def global_cli_check():
    from lonca_legacy import HARNESS_LINKS, MCP, Legacy, lonca_mcp_command

    print("global CLI configuration")
    migrate = "preview the removal with lonca migrate --dry-run"
    state = HOME / ".local/state/lonca/mcp-added"
    try:
        recorded = set(state.read_text().splitlines()) if state.is_file() else set()
    except (OSError, UnicodeError):
        info(f"could not read {state}; check the migration record by hand")
        recorded = set()
    for harness, name in MCP.items():
        path = HOME / name
        try:
            entries = Legacy.mcp_entries(harness, inspect_only=True)
        except (OSError, ValueError):
            info(f"could not inspect {harness} user MCP in {path}; check this file by hand")
            continue
        for server in ("kanzo", "deja"):
            if not lonca_mcp_command(entries.get(server), server):
                continue
            message = f"{harness} still has global {server} MCP in {path}"
            if f"{harness} {server}" in recorded:
                fail(message, migrate)
            else:
                info(f"{message} (unrecorded user entry)")
    for name, target in HARNESS_LINKS.items():
        path = HOME / name
        if path.is_symlink() and path.resolve() == (LIVE / target).resolve():
            fail(f"global Lonca link still installed at {path}", migrate)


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
        from lonca_service import directives, launchd_path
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
                job = plistlib.loads(plist.read_bytes())
                args = job.get("ProgramArguments", [])
            except Exception:   # any unreadable plist: reported as pointing nowhere
                job, args = {}, []
            args = [str(Path(x).resolve()) if x.startswith("/") else x for x in args]   # macOS /var -> /private/var
            wanted = program(name)
            if not wanted or args != wanted:
                fail(f"launchd job {label} runs {args or 'nothing'}, not the installer's {wanted}",
                     f"rm {q(plist)} && {INSTALL} --yes --timers")
                continue
            if name in ("lonca-go-cache", "lonca-health"):
                env = job.get("EnvironmentVariables", {})
                desired_path = launchd_path(directives(LIVE / f"config/systemd/{name}.service"), str(HOME))
                actual_path = env.get("PATH") if isinstance(env, dict) else None
                if (not isinstance(actual_path, str)
                        or [Path(part).resolve() for part in actual_path.split(":")]
                        != [Path(part).resolve() for part in desired_path.split(":")]):
                    fail(f"launchd job {label} has an outdated PATH", f"{INSTALL} --yes --timers")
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
    gitdir = stdout("git", "-C", LIVE, "rev-parse", "--absolute-git-dir")
    fetched = Path(gitdir) / "FETCH_HEAD" if gitdir else None
    if fetched and fetched.is_file():
        days = int((time.time() - fetched.stat().st_mtime) // 86400)
        info(f"last fetch {f'{days} day(s) ago' if days else 'today'}; run git fetch to compare with origin/main")
    else:
        info("no fetch recorded; run git fetch to compare with origin/main")
    counts = (stdout("git", "-C", LIVE, "rev-list", "--left-right", "--count", "origin/main...HEAD") or "").split() if origin else []
    behind, ahead = (int(n) for n in counts) if len(counts) == 2 and all(n.isdigit() for n in counts) else (None, None)
    main = stdout("git", "-C", LIVE, "rev-parse", "--verify", "refs/heads/main")
    where = "detached" if branch == "HEAD" else "main" if branch == "main" else "other"
    found = checkout_finding(q(LIVE), where, branch, ahead, behind, origin, len(dirty.splitlines()), time.strftime("%Y-%m-%d"), head, main)
    if found:
        fail(*found)
    else:
        ok("~/lonca is clean, on main and equal to origin/main")


def checkout_finding(live, where, branch, ahead, behind, origin, dirty, stamp, head, main):
    """The one finding for the state of ~/lonca, or None when it is clean, on main and equal to origin/main.

    where: main | other (a branch) | detached; ahead/behind: commits vs origin/main, None when unknown (never 0);
    origin: origin/main's sha or None; dirty: number of uncommitted changes; main: local main's sha or None.
    Returns (message, remedies): the remedies are run in order; a remedy that starts with "by hand: " is not a command.
    A remedy never drops a commit: HEAD (when detached or ahead) and local main are saved to branches first."""
    git = f"git -C {live}"
    known = ahead is not None and behind is not None
    parts, fixes = [], []
    if dirty:
        parts.append(f"has {dirty} uncommitted change(s)")
        fixes.append("by hand: commit or discard them in ~/lonca so every agent reads the same rules")
    if where == "detached":
        parts.append("is on a detached HEAD")
    elif where == "other":
        parts.append(f"is on branch {branch} (not main)")
    # -C: a rerun after a partial failure finds the branch again (the name holds 12 hex digits of the commit it saves)
    save_head = f"{git} switch -C local-install-{stamp}-{head[:12]}"
    to_main = f"{git} switch main" if main else f"{git} switch -c main origin/main"   # no local main yet: make it
    if origin is None:
        parts.append("has no origin/main")
        if where == "detached":
            fixes.append(save_head)
        fixes.append(f"{git} remote set-url origin https://github.com/selimdizer/lonca 2>/dev/null || {git} remote add origin https://github.com/selimdizer/lonca; {git} fetch origin")
    elif not known:
        parts.append("cannot compare with origin/main")
        if where == "detached":
            fixes.append(save_head)
        fixes.append(f"by hand: find out why this fails: {git} rev-list --left-right --count origin/main...HEAD")
    else:
        if ahead:
            parts.append(f"is {f'{behind} behind and ' if behind else ''}{ahead} ahead of origin/main")
        elif behind:
            parts.append(f"is {behind} behind origin/main")
        keep_main = (f"{git} branch -f local-main-{stamp}-{main[:12]} main" if where != "main" and ahead and main and main not in (head, origin) else None)
        if where == "main" and ahead:
            fixes += [save_head, f"{git} branch -f main origin/main", to_main]
        elif where == "main" and behind:
            fixes.append(f"{git} merge --ff-only origin/main")
        elif where == "other":
            fixes.append(to_main)   # the branch keeps its commits; the next run looks at main
        elif where == "detached":
            if ahead:
                fixes += [save_head] + ([keep_main] if keep_main else []) + [f"{git} branch -f main origin/main", f"{git} switch main"]
            else:
                fixes.append(to_main)   # HEAD is already inside origin/main
    if not parts:
        return None
    if dirty:   # committing changes what the other remedies would do: they are worked out again on the next run
        fixes = fixes[:1]
    return "~/lonca " + ", ".join(parts), fixes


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
            elif (version := found[0].get("folderVersion") if found[0].get("readFromFolder") else found[0].get("version")) != want:
                fail(f"plugin {version} in {repo} is not {want} (the checkout's version)",
                     f"cd {q(repo)} && claude plugin marketplace update lonca && claude plugin update lonca@lonca --scope local")
            else:
                ok(f"plugin {want} in {repo}")
    if not checked:
        info(f"plugin {want}: no registered project uses it")


def providers_check():
    """Provider availability for routing a lane (lane --resume --agent): login status and the last limit notice; never a FAIL.
    Then the routing of the project the caller stands in: which of the specs its `[routing]` names can answer now, from what this
    report already knows (never a probe: no quota is spent)."""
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
    state = {}   # harness -> "ready", or the short reason it is not (for the routing lines below)
    omp_home = Path(os.environ.get("PI_CODING_AGENT_DIR") or HOME / ".omp/agent")
    for name, cmd in (("claude", ("claude", "auth", "status")), ("codex", ("codex", "login", "status"))):
        if not tool(name):
            status, state[name] = "not installed", "not installed"
        else:
            p = run(*cmd)
            first = next((l.strip() for l in ((p.stdout + "\n" + p.stderr) if p else "").splitlines() if l.strip()), "")[:80]
            try:
                logged = json.loads(p.stdout).get("loggedIn") if name == "claude" and p else None   # whenever it parses, whatever the exit code
            except (ValueError, AttributeError):
                logged = None
            if logged is not None:
                status, state[name] = ("logged in", "ready") if logged else ("NOT logged in", "NOT logged in")
            elif name == "claude" and p and p.returncode == 0:
                status, state[name] = "status unreadable", "status unreadable"
            elif name == "claude" and p and re.search(r"unknown|unrecognized|invalid|unexpected|usage", first, re.I):
                status, state[name] = f"auth status unsupported (update Claude Code): {first}", "status unsupported"
            elif p and p.returncode == 0 and first:
                status, state[name] = first, "ready"
            else:
                status, state[name] = f"NOT logged in or status unavailable: {first or 'no output'}", "NOT logged in"
        info(f"{name}: {status}")
    omp_ready = tool("omp") and (omp_home / "agent.db").exists()
    state["omp"] = "ready" if omp_ready else "not configured"
    info(f"omp: {'provider config found' if omp_ready else 'not configured or not installed'}")
    for name, d in sorted(seen.items()):
        try:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(d["at"])))
            info(f"last limit notice for {name}: {when} (lane {d.get('lane', '?')}): {str(d.get('message', ''))[:120]}")
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            info(f"provider-limits.json: the entry for {name} has the wrong shape: skipped")
    routing_check(state, seen)


def spec_state(spec, allowed, state, limits):
    """What this report knows about one routing spec without asking a provider: whether the project allows its provider, whether
    its harness is installed and logged in, and its last recorded limit notice."""
    kind = str(spec).split(":", 1)[0]
    spent = lonca_agent.provider(spec)
    if allowed is not None and spent not in allowed:
        return f"provider {spent or 'unknown'} not allowed here"
    known = state.get(kind, "harness not checked here")
    if known != "ready":
        return known
    if kind in limits:
        try:
            return "last limit notice " + time.strftime("%Y-%m-%d %H:%M", time.localtime(float(limits[kind]["at"])))
        except (TypeError, ValueError, KeyError, OverflowError, OSError):
            return "a limit notice was recorded"
    return "no known blocker"


def routing_check(state, limits):
    """The project around the caller: its `allowed_providers` and each `[routing]` role's fallbacks, each spec marked with what
    this report knows about it. A marker or routing it cannot read is information here, never a FAIL."""
    try:
        allowed, routes = lonca_agent.routing(os.getcwd())
    except ValueError as e:
        info(f"routing: {e}")
        return
    if allowed is None and not routes:
        return   # not in a project, or one that names no routing: nothing to route here
    info(f"allowed providers here: {' '.join(allowed) if allowed is not None else 'every provider (none listed)'}")
    if not routes:
        info("routing: the project names no [routing] fallback (one agent per lane)")
        return
    for role in sorted(routes):
        info(f"routing {role}: " + ", then ".join(f"{spec} ({spec_state(spec, allowed, state, limits)})" for spec in routes[role]))


def boards_check():
    """kanzo-sync set refuses a board with no linked repos: list the ones a registered project uses (matched by name)."""
    print("kanzo boards")
    if not shutil.which("kanzo"):
        return
    from lonca_registry import files_board, names, registered
    exported = run("kanzo", "export", "--format", "json", timeout=30)
    try:
        boards = json.loads(exported.stdout)["projects"] if exported and exported.returncode == 0 else []
        used = names(root for root in registered() if not files_board(root))
        bare = sorted(b["slug"] for b in boards if not b.get("repos") and b["slug"] in used)
    except (ValueError, KeyError, TypeError):
        return
    for slug in bare:
        fail(f"kanzo board {slug} has no linked repos: lanes cannot set its cards", f"link the project's repo on the {slug} board in Kanzo")
    if not bare:
        ok("every board a registered project uses has linked repos")


def switch_check(key, default, broken):
    """A true/false key of each registered project's marker."""
    from lonca_registry import PROJECT_MARKERS, registered
    for root in sorted(registered()):
        marker = next((root / m for m in PROJECT_MARKERS if (root / m).is_file()), None)
        text = marker.read_text(errors="replace").split("\n[")[0] if marker else ""
        value = re.search(rf"^{key}[ \t]*=[ \t]*([^#\n]*)", text, re.M)
        word = value[1].strip() if value else default
        info(f"{root}: {'on' if word == 'true' else 'off' if word == 'false' else f'broken: {key} = {word} ({broken})'}")


def lane_approve_check():
    print("lane --approve")
    switch_check("lane_approve", "true", "every approval is refused")


def force_with_lease_check():
    print("allow_force_with_lease (a lane may replace its own pushed commits)")
    switch_check("allow_force_with_lease", "false", "no lane starts")


def close_done_lanes_check():
    print("close_done_lanes (a lane's terminal closes after its DONE)")
    switch_check("close_done_lanes", "true", "no lane closes on DONE")


def lead_permissions_check():
    print("lonca lead")
    from lonca_lead import SETTING, claude_account, not_lead, plain_sessions, skip_setting
    try:
        info(f"{SETTING}: {'on (leads run every command without asking)' if skip_setting() else 'off (leads ask)'}")
    except (OSError, ValueError) as error:
        fail(str(error), "by hand: correct it; `lonca lead` refuses to start until then")
    try:
        for session, folder in plain_sessions(claude_account("claude")[0]):
            info(f"{folder}: {not_lead(session)}")
    except (OSError, ValueError) as error:
        info(f"open sessions without the lead agent not checked: {error}")


def accounts_check():
    """The accounts by name, without their email addresses: this report gets pasted into issues."""
    print("lonca account")
    from lonca_accounts import MAIN, OWNED, STATE, SWITCH, auto_switch, clock, load, omarchy_owns, pin_seat, pin_seats, standing, storage
    from lonca_logins import Locked
    from lonca_pins import FILE, left_over, notes, read_pins, strays, unsigned
    try:
        pins = read_pins()
        for root in unsigned(pins):
            fail(f"{root} is pinned to {', '.join(pins[root])}, without a sign-in on this machine: Claude does not start there",
                 f"in {root}: lonca account pin claude {','.join(pins[root])}")
        for root in pins:
            if not Path(root).is_dir():
                info(f"{root} is pinned and does not exist any more; its entry is in {FILE}")
    except (OSError, ValueError) as error:
        fail(str(error), "by hand: repair the file; until then no lead or lane starts on Claude")
        pins = {}
    if not STATE.exists():
        return
    locked = False
    for seat in (MAIN, *pin_seats()):
        try:
            state = load(seat)
            if seat.key:
                info(f"pinned to {', '.join(seat.names)}: {', '.join(r for r, names in pins.items() if pin_seat(names).key == seat.key) or 'no project any more'}")
                for line in notes(seat) + left_over(seat):
                    info(line)
            for account, _, _, about in standing(state):
                info(f"{account['name']}: {about}{state.seat.note}")
            try:
                for line in storage(state):
                    info(f"{line}{state.seat.note}")
            except Locked as error:
                if not locked:
                    fail(str(error), "security unlock-keychain")
                locked = True
        except (OSError, ValueError) as error:
            fail(str(error), "by hand: repair the file it names; `lonca account` changes nothing until then")
            continue
        if switched := state.get("switched"):
            info(f"last switch: {switched[0]} to {switched[1]}, {clock(switched[2])}{state.seat.note}")
    try:
        for line in strays():
            info(line)
    except (OSError, ValueError):   # the pins file: told above
        pass
    if omarchy_owns():
        info(f"{OWNED}, and never switches there by itself")
    try:
        info(f"automatic switch: {'on' if auto_switch() else 'off'} ({SWITCH})")
    except (OSError, ValueError, SyntaxError) as error:
        fail(str(error), f"by hand: set {SWITCH} to true or false; nothing is switched until then")


def codex_accounts_check():
    """As accounts_check(): no email addresses."""
    import lonca_codex as codex
    from lonca_accounts import clock
    try:
        pins = codex.read_pins("codex")
        state = codex.load()
        for line in codex.kept_lines(state):
            info(f"Codex: {line}")
        for root in codex.unsigned(pins, state):
            fail(f"{root} is pinned to the Codex account {', '.join(pins[root])}, which has no sign-in on this machine: Codex does not start there",
                 f"lonca account add codex {pins[root][0]}")
        for account, about in codex.standing(state):
            info(f"Codex {account['name']}: {about}")
            for line in codex.links(account):
                info(f"Codex {account['name']}: {line}")
        for line in codex.pin_lines(pins, state):
            info(f"Codex {line}")
        if (switched := state.get("switched")):
            info(f"last Codex switch: {switched[0]} to {switched[1]}, {clock(switched[2])}")
    except (OSError, ValueError) as error:
        fail(str(error), "by hand: repair the file it names; until then no Codex lane starts")


def old_logins_check():
    from lonca_accounts import old_unfinished
    try:
        files, hidden = old_unfinished()
        for line in hidden:
            info(line)
        for path in files:
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(path.lstat().st_mtime))
            info(f"{path}, last changed {when}, can hold a login: an older Lonca's unfinished file, or your own copy. "
                 f"Lonca never removes it; if you do not need it: rm -- {q(path)}")
    except OSError as error:
        info(f"could not look for unfinished login files: {error}")


def doctor():
    tools_check()
    providers_check()
    links_check()
    hooks_check()
    global_cli_check()
    timers_check()
    boards_check()
    lane_approve_check()
    force_with_lease_check()
    close_done_lanes_check()
    lead_permissions_check()
    accounts_check()
    codex_accounts_check()
    old_logins_check()
    checkout_check()
    plugin_check()
    from lonca_health import report as health_report
    summary, metrics, limits = health_report()
    print("machine health")
    info(summary)
    for metric in metrics:
        if metric.exceeded(limits):
            info(f"health threshold reached: {metric.display()}")
    print()
    if problems:
        print(f"{problems} problem(s): each FAIL line has its fix above.")
        return 1
    print("No problems found.")
    return 0
