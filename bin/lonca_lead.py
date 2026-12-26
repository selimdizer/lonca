"""`lonca lead`: start or resume the lead of the project the current folder belongs to.

Claude writes an `agent-setting` record into the transcript of every session started with `--agent`, so the lead's last
session is the newest interactive transcript of this project whose agent is the lead: lanes, checkers and plain sessions
name another agent or none. Codex records neither a role nor which sessions are open, so a Codex lead is chosen in Codex's
own picker.
"""
import calendar
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from lonca_settings import config_path, read_settings

BIN = Path(__file__).resolve().parent
SETTING = "lead_skip_permissions"
ROLES = ("lead", "lonca:lead")
SKIP = {"claude": "--dangerously-skip-permissions", "codex": "--dangerously-bypass-approvals-and-sandbox"}


def skip_setting():
    """The user's `lead_skip_permissions`: false unless their config says true."""
    try:
        value = read_settings([SETTING]).get(SETTING, False)
    except (SyntaxError, ValueError) as error:
        raise ValueError(f"cannot read {config_path()}: {error}") from None
    if not isinstance(value, bool):
        raise ValueError(f"{SETTING} in {config_path()} must be true or false")
    return value


def tool(name, *args):
    """The output of one of Lonca's own commands; its error ends this one with the same exit code."""
    p = subprocess.run([BIN / name, *args], stdout=subprocess.PIPE, text=True)
    if p.returncode:
        sys.exit(p.returncode)
    return p.stdout.rstrip("\n")


def project_root(folder):
    """The root of the project that holds `folder`, or None outside any project."""
    p = subprocess.run([BIN / "lonca-project", folder], stdout=subprocess.PIPE, text=True)
    if p.returncode == 3:
        return None
    if p.returncode:
        sys.exit(p.returncode)
    return p.stdout.rstrip("\n").split("\t")[1]


def in_project(folder, root):
    """Whether another session's `folder` belongs to the project at `root` (a linked worktree elsewhere does too). A project that
    cannot be read is not this one, whose marker was just read: its error is not ours to end on."""
    p = subprocess.run([BIN / "lonca-project", folder], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    return p.returncode == 0 and p.stdout.rstrip("\n").split("\t")[1] == root


def lead_folder(transcript):
    """The folder a transcript's session was started in, or None when it is no interactive lead session or holds no message."""
    agent = folder = None
    with open(transcript, "rb") as lines:
        for line in lines:
            if b'"agent-setting"' not in line and (folder or b'"cwd"' not in line):
                continue
            try:
                record = json.loads(line)
            except ValueError:   # a line cut off by a crash
                continue
            if not isinstance(record, dict):
                continue
            if record.get("type") == "agent-setting":
                agent = record.get("agentSetting")
            elif not folder and record.get("type") in ("user", "assistant") and isinstance(record.get("cwd"), str):
                if str(record.get("entrypoint", "")).startswith("sdk"):   # `claude -p` and the Agent SDK
                    return None
                folder = record["cwd"]
    return folder if agent in ROLES else None


def last_lead(root, home):
    """(session id, folder) of the project's most recent Claude lead session in this account, or None."""
    store = home / "projects"
    # Claude names a transcript folder after the working directory and shortens a name over 200 characters.
    name = re.sub(r"[^A-Za-z0-9]", "-", root)[:200]
    found = []
    for path in store.glob("*/*.jsonl"):
        if path.parent.name.startswith(name):
            try:
                found.append((path.stat().st_mtime, path))
            except FileNotFoundError:
                pass
    for _, path in sorted(found, reverse=True):
        folder = lead_folder(path)
        if folder and os.path.isdir(folder) and in_project(folder, root):
            return path.stem, folder
    return None


def claude_account(program, keep=None):
    """(config folder, environment that keeps `program` on it): the account whose sessions the launched Claude will see.
    The one place that decides this; Lonca follows the account that is active and never selects one. `keep`: the config folder
    a session is in already, which a headless lane goes on in whatever account is active now (it uses no login)."""
    if keep:
        main = Path(keep) == Path.home() / ".claude"
        return Path(keep), {"OMARCHY_AGENT_CLAUDE_HOME": ""} if main else {"CLAUDE_CONFIG_DIR": keep}
    home = os.environ.get("CLAUDE_CONFIG_DIR")
    if home:
        return Path(home), {"CLAUDE_CONFIG_DIR": home}
    helper = shutil.which("omarchy-agent-account-home")
    if not helper:
        return Path.home() / ".claude", {}
    # Omarchy's switcher is a `claude` that sets CLAUDE_CONFIG_DIR when it starts; one found before it on PATH does not switch.
    if os.path.dirname(shutil.which(program) or "").endswith("/omarchy/agent-accounts/bin"):
        p = subprocess.run([helper, "claude"], stdout=subprocess.PIPE, text=True)
        if p.returncode:
            raise ValueError("cannot tell which Claude account is active (omarchy-agent-account-home failed)")
        home = p.stdout.rstrip("\n")
    if home:
        return Path(home), {"CLAUDE_CONFIG_DIR": home}
    # The main account must stay implicit; an empty pin is the switcher's own way to say so.
    return Path.home() / ".claude", {"OMARCHY_AGENT_CLAUDE_HOME": ""}


def runs_claude(pid, started):
    """Whether the Claude that wrote its session record at `started` (ms) still runs as `pid`. A crash leaves the record
    behind, and a program that got the pid afterwards, another Claude too, started after the record was written."""
    p = subprocess.run(["ps", "-p", str(pid), "-o", "lstart=,args="], stdout=subprocess.PIPE, text=True,
                       env={**os.environ, "LC_ALL": "C", "TZ": "UTC0"})
    if "claude" not in p.stdout:
        return False
    try:
        born = calendar.timegm(time.strptime(" ".join(p.stdout.split()[:5]), "%a %b %d %H:%M:%S %Y"))
        return born <= started / 1000 + 5   # ps rounds, and derives the time from the boot clock
    except (TypeError, ValueError):
        return True   # cannot tell: a false "open" costs a flag, a false "closed" costs messages


def open_lead(root, home, session):
    """The pid of a running Claude that has `session` open or is a lead of this project, or None. A lead without a first
    message has no transcript to resume yet, but Claude's record of open sessions names its agent and folder."""
    for path in (home / "sessions").glob("*.json"):
        try:
            record = json.loads(path.read_bytes())
            pid, folder = int(record["pid"]), record.get("cwd")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        lead = (record.get("agent") in ROLES and isinstance(folder, str)
                and not str(record.get("entrypoint", "")).startswith("sdk"))
        if session and record.get("sessionId") == session or lead and os.path.isdir(folder) and in_project(folder, root):
            if runs_claude(pid, record.get("startedAt")):
                return pid
    return None


def bypass(arg):
    """Whether this word of LONCA_LEAD_CMD makes claude or codex run commands without asking."""
    return bool(arg.startswith("--dangerously-") or arg in ("--yolo", "--full-auto", "--approve-for-me")
                or re.search(r"(bypassPermissions|danger-full-access|(^|=|^-a)[\"']?never)[\"']?$", arg))


def permission_flags(kind, args, custom):
    flag = SKIP.get(kind)
    if args.permissions == "ask":
        own = next((a for a in custom if bypass(a)), None)
        if own:
            raise ValueError(f"LONCA_LEAD_CMD itself has {own}; take it out to be asked")
        return []
    if args.permissions != "skip" and not skip_setting():
        return []
    if not flag:
        print(f"lonca lead: {custom[0]} starts with its own permission mode; Lonca knows only claude's and codex's", file=sys.stderr)
    return [flag] if flag and flag not in custom else []


def add_arguments(parser):
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--new", dest="start", action="store_const", const="new", help="start a new session")
    which.add_argument("--pick", dest="start", action="store_const", const="pick", help="choose the session in the agent's own resume picker (Codex: always, since Lonca cannot tell which "
                       "of its sessions was the lead or is still open; do not pick one that is open elsewhere)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--skip-permissions", dest="permissions", action="store_const", const="skip",
                      help="run every command without asking (Codex: also without its sandbox), whatever the setting says")
    mode.add_argument("--ask-permissions", dest="permissions", action="store_const", const="ask",
                      help=f"leave `{SETTING} = true` out this time")
    parser.add_argument("--print", action="store_true", help="print the shell command instead of running it")


def lead(args):
    from lonca_registry import in_lane
    if in_lane():
        sys.exit("lonca lead: a lane does not start leads; this is for the owner's own terminal")
    folder = os.path.realpath(os.getcwd())
    root = project_root(folder)
    if root is None:
        sys.exit(f"lonca lead: {folder} is not in a Lonca project; set it up with: lonca init")
    # Split at spaces, without quoting rules: what the Herdr action has always done with this variable.
    custom = os.environ.get("LONCA_LEAD_CMD", "").split()
    kind = os.path.basename(custom[0]) if custom else "claude"
    permissions = permission_flags(kind, args, custom)
    resume, env = [], {}
    if kind == "codex":
        if args.start != "new":
            resume = ["resume"]
            print(f"lonca lead: Codex cannot tell which session was the lead: pick it from the sessions of {folder} "
                  "(not one that is open elsewhere), or use lonca lead --new", file=sys.stderr)
    elif kind == "claude":
        if args.start == "pick":
            resume = ["--resume"]
        elif args.start != "new":
            try:
                home, account = claude_account(custom[0] if custom else "claude")
            except ValueError as error:
                sys.exit(f"lonca lead: {error}; set CLAUDE_CONFIG_DIR or use lonca lead --new")
            last = last_lead(root, home)
            pid = open_lead(root, home, last and last[0])
            if pid:
                sys.exit(f"lonca lead: this project's lead is already open (process {pid}): go to its terminal, "
                         "or use lonca lead --new or --pick")
            if last:
                session, folder = last
                resume, env = ["--resume", session], account
            print(f"lonca lead: resuming {session} in {folder}" if last else f"lonca lead: no earlier lead session in {home}, starting one",
                  file=sys.stderr)
    elif args.start != "new":
        sys.exit(f"lonca lead: LONCA_LEAD_CMD starts {custom[0]}, and only claude and codex sessions can be resumed; use lonca lead --new")

    env["DEJA_POLICY_FILE"] = tool("deja-scope", folder)
    if kind == "codex":
        command = custom
        if subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True).returncode:
            # Let Codex discover the project's AGENTS.md, which points to the installed rules.
            marker = os.path.basename(tool("lonca-project", "--marker", folder))
            command = [*custom, "-c", "project_root_markers=" + json.dumps([marker])]
    else:
        window = tool("lonca-project", "--context-window", folder)
        if window:
            env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"] = window
        role = tool("lonca-project", "--claude-agent", "lead", folder)
        command = custom or ["claude", "--agent", role]
        # `claude --agent` does not apply the role file's `effort:` itself. An --effort in LONCA_LEAD_CMD wins.
        at = next((i for i, a in enumerate(command) if a == f"--agent={role}" or command[i:i + 2] == ["--agent", role]), None)
        if at is not None and not any(a.split("=")[0] == "--effort" for a in command):
            effort = tool("lonca-project", "--claude-effort", "lead", folder)
            if effort:
                command = [*command[:at], "--effort", effort, *command[at:]]
    command = [command[0], *resume, *permissions, *command[1:]]

    if args.print:
        line = shlex.join(["env", *(f"{k}={v}" for k, v in env.items()), *command])
        print(line if args.start == "new" else f"cd {shlex.quote(folder)} && {line}")
        return
    if not shutil.which(command[0]):
        sys.exit(f"lonca lead: {command[0]} is not in PATH")
    os.chdir(folder)
    os.execvpe(command[0], command, {**os.environ, **env})
