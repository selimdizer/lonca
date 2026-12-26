"""`lonca excalidraw`: a drawing canvas for one project, shared by its agents and the owner, and one for each lane.

It runs the pinned mcp-excalidraw-server (config/excalidraw) with one port and one data folder per canvas. `enable` and
`disable` are in bin/lonca, which owns the project's files; everything here runs in the canvas's own state, below its `root`:
the project's folder, or the lane's temp folder. A lane's canvas starts by itself and ends with the lane (stop_lane_canvas in lonca_registry)."""
import fcntl
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
CONFIG = SRC / "config/excalidraw"
STATE = ".lonca/excalidraw"
REFUSED = 97   # guard.mjs exits with it when the program on the port is not the canvas
SKILLS = {"claude": ".claude/skills/excalidraw/SKILL.md", "codex": ".agents/skills/excalidraw/SKILL.md"}
FOLDER = "docs/diagrams"
USAGE = """usage: lonca excalidraw <command>

  enable | disable   turn the canvas on or off for this project (lead or owner); disable keeps the drawings
  open               start the canvas if needed and print its address, also for a browser on another computer
  save <name>        write docs/diagrams/<name>.excalidraw and .svg (a name with a / is a path of your own)
  stop               stop the canvas; the drawing stays and is back at the next start
  open --lane <name> print the address of a running lane's canvas (lead or owner)

In a lane every command works on the lane's own canvas, which starts by itself and ends with the lane: no enable.

Every other command goes to the pinned tool: add, apply, get, query, update, delete, selection, describe, screenshot,
render, export, import, mermaid, snapshot, arrange, clear, status, help [command]. `share` (an upload) is off."""


def installed():
    """The folder of the pinned install. Its name follows the lock file, so a Lonca update never runs an older install."""
    lock = hashlib.sha256((CONFIG / "package-lock.json").read_bytes()).hexdigest()[:12]
    return Path.home() / ".local/share/lonca/excalidraw" / lock


def install():
    """Install the pinned package once: another process that needs it at the same time waits for this one."""
    from lonca_registry import STATE as LOCKS, state_lock
    if not installed().is_dir():
        with state_lock(LOCKS / "excalidraw-install"):
            install_locked()


def install_locked():
    dest = installed()
    if dest.is_dir():
        return
    if not shutil.which("npm") or not shutil.which("node"):
        raise ValueError("the canvas needs Node.js 20 or newer with npm")
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".new-", dir=dest.parent))
    try:
        for name in ("package.json", "package-lock.json"):
            shutil.copyfile(CONFIG / name, work / name)
        print("installing the pinned canvas (about 70 MB, shared by the projects that enable it) ...", file=sys.stderr)
        subprocess.run(["npm", "ci", "--ignore-scripts", "--omit=dev", "--no-audit", "--no-fund"], cwd=work, check=True, stdout=sys.stderr)
        work.rename(dest)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for old in dest.parent.iterdir():   # other versions and broken-off installs; a canvas still running from one restarts at its next command
        if old != dest and re.fullmatch(r"[0-9a-f]{12}|\.new-\w+", old.name) and not old.is_symlink():
            shutil.rmtree(old, ignore_errors=True)


def version():
    """What a running canvas must report: a Lonca update that changes the package or the guard restarts it."""
    return hashlib.sha256(b"".join((CONFIG / name).read_bytes() for name in ("package-lock.json", "guard.mjs"))).hexdigest()[:12]


def state_folder(root):
    folder = root / STATE
    if folder.resolve() != folder:
        raise ValueError(f"refusing symlink: {folder}")
    return folder


def stored_port(root):
    """The project's port, None when the canvas is not enabled."""
    try:
        return int((state_folder(root) / "port").read_text())
    except FileNotFoundError:
        return None


def stored_ports(roots):
    """The ports of other projects. One with a broken state folder has no canvas that runs, and must not stop the others."""
    ports = set()
    for root in roots:
        try:
            ports.add(stored_port(root))
        except (OSError, ValueError):
            pass
    return ports


def key(root):
    return (state_folder(root) / "key").read_text().strip()


def sign(root, text):
    return hmac.new(key(root).encode(), text.encode(), hashlib.sha256).hexdigest()


def project_id(root):
    """Tells a copied project folder, whose key is the same, from the original."""
    return hashlib.sha256(os.fsencode(root)).hexdigest()[:16]


def holder(root, port):
    """Who answers on `port`: (pid, version, session) of this project's canvas, () for any other program, None when nothing listens.
    The canvas signs a fresh number with the project's key, so another program can neither pose as it nor learn the key."""
    nonce = secrets.token_hex(16)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/", headers={"X-Lonca-Nonce": nonce})
        answer = connection.getresponse()
        state, proof = answer.getheader("X-Lonca-Canvas", ""), answer.getheader("X-Lonca-Proof", "")
    except ConnectionRefusedError:
        return None
    except (OSError, http.client.HTTPException):
        return ()
    finally:
        connection.close()
    # the fields guard.mjs signs; anything else is not our canvas
    fields = re.fullmatch(r"([0-9]+):([0-9a-f]{16}):([0-9]+):([0-9a-f]{12}):([0-9a-f]{32})", state)
    if not fields or fields[1] != str(port) or fields[2] != project_id(root):
        return ()
    try:
        if not hmac.compare_digest(proof.encode(), sign(root, f"proof:{nonce}:{state}").encode()):
            return ()
    except FileNotFoundError:   # no key: nothing here can be ours
        return ()
    return int(fields[3]), fields[4], fields[5]


def free(port):
    """Nothing listens on `port`, on this address or on all of them. No SO_REUSEADDR: with it macOS lets two programs share a port."""
    with socket.socket() as s:
        s.settimeout(2)
        if s.connect_ex(("127.0.0.1", port)) == 0:
            return False
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def taken_ports(root):
    """The ports of every project's and lane's canvas but the one at `root`, also of those that are stopped."""
    from lonca_registry import registered, resources
    projects = registered([])
    return stored_ports(r for r in [*projects, *(temp for p in projects for temp in resources(p, "temp"))] if r != root)


def choose_port(root, taken):
    """Keep the canvas's port unless another program holds it or it is in `taken`, the ports of the other canvases.
    A new one is below the ports systems hand out by themselves. The caller holds the registry lock until it is stored."""
    port = stored_port(root)
    if port and port not in taken and holder(root, port) != ():
        return port
    first = int(hashlib.sha256(os.fsencode(root)).hexdigest(), 16) % 10000
    for n in range(100):
        port = 20000 + (first + n) % 10000
        if port not in taken and free(port):
            return port
    raise ValueError("no free port for the canvas between 20000 and 29999")


def project_root():
    p = subprocess.run([SRC / "bin/lonca-project"], capture_output=True, text=True)
    if p.returncode:
        raise ValueError(p.stderr.strip() or "not in a Lonca project")
    return Path(p.stdout.rstrip("\n").split("\t")[1]).resolve()


def canvas_env(root, port):
    from lonca_registry import in_lane
    env = dict(os.environ)
    env.update(
        EXPRESS_SERVER_URL=f"http://127.0.0.1:{port}",   # the server it starts binds this address
        EXCALIDRAW_DATA_DIR=str(root / STATE / "data"),
        LOG_FILE_PATH=str(root / STATE / "canvas.log"),
        LONCA_CANVAS_KEY_FILE=str(root / STATE / "key"),
        LONCA_CANVAS_PROJECT=project_id(root),
        LONCA_CANVAS_VERSION=version(),
        NODE_OPTIONS=f"--import={(CONFIG / 'guard.mjs').as_uri()}")
    for name in ("EXCALIDRAW_NO_AUTOSTART", "ENABLE_CANVAS_SYNC"):
        env.pop(name, None)
    if in_lane():   # only start_in_lane may start a server: the tool's own start would hand it this environment and folder
        env["EXCALIDRAW_NO_AUTOSTART"] = "1"
    return env


def foreign(port):
    """What to say when another program answers on the canvas's port; its pid only when this user may see it."""
    pid = ""
    for command, pattern in ((["ss", "-Hltnp", f"sport = :{port}"], r"pid=(\d+)"), (["lsof", "-nPt", f"-iTCP:{port}", "-sTCP:LISTEN"], r"(\d+)")):
        try:
            found = re.search(pattern, subprocess.run(command, capture_output=True, text=True, timeout=5).stdout)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if found:
            pid = f" (pid {found[1]})"
            break
    return f"another program{pid} holds port {port} and is not this project's canvas"


def run(root, port, *args, env=None, **options):
    """The pinned tool. Its guard ends it with REFUSED before it sends anything to a program that is not the canvas."""
    tool = installed() / "node_modules/mcp-excalidraw-server/dist/bin.js"
    code = subprocess.run(["node", tool, *args], env=env or canvas_env(root, port), **options).returncode
    if code == REFUSED:
        refuse(port)
    if code:
        sys.exit(code)


def refuse(port):
    from lonca_registry import in_lane
    sys.exit(f"lonca excalidraw: {foreign(port)}; nothing was sent to it. "
             + ("Run the command again for a new port" if in_lane() else "The lead or owner runs `lonca excalidraw enable` for a new port"))


def stop(root):
    """Stop the project's canvas by the pid it signed, so it works without Node and after the package is gone.
    Returns why it may still run, None when it does not: the caller decides, and removing a project goes on."""
    try:
        port = stored_port(root)
        found = holder(root, port) if port else None
        if found is None:
            return None
        if not found:
            return f"{foreign(port)}; nothing was stopped"
        os.kill(found[0], signal.SIGTERM)
        # Its end, not its closed port: with a page open it lives on for some seconds and keeps the drawings locked.
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.kill(found[0], 0)
            except ProcessLookupError:
                return None
            time.sleep(0.1)
        return f"the canvas (pid {found[0]}) did not stop within 10 s"
    except (OSError, ValueError) as error:
        return f"cannot stop the canvas: {error}"


def forget(root):
    """Turn the project's canvas off: its address and key go, its drawings stay."""
    folder = root / STATE
    if folder.resolve() == folder:
        for name in ("port", "key"):
            (folder / name).unlink(missing_ok=True)


def lane_record():
    """The registered record of the lane this runs in: its temp folder holds the canvas, its worktree gets the saved files."""
    from lonca_registry import lane_above, records, registered
    # The process above us goes first, as in own_lane(): a command can change its own variable.
    env_file = lane_above(marked=lambda name: name == "LONCA_LANE_ENV") or os.environ.get("LONCA_LANE_ENV", "")
    rec = next((r for _, r in records(registered([])) if r["temp"] == os.path.dirname(env_file)), None)
    if not rec:
        raise ValueError(f"no lane registered under {Path.home()} has the env file {env_file or '(LONCA_LANE_ENV is not set)'}, so it has no canvas; "
                         "`lonca excalidraw render` works without one")
    return rec


def ready_in_lane():
    """The package, and a Node that runs it: a lane has no `enable` that checked them."""
    try:
        found = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
    except OSError:
        found = ""
    major = re.match(r"v(\d+)", found)
    if not major or int(major[1]) < 20:
        sys.exit(f"lonca excalidraw: the canvas needs Node.js 20 or newer ({found or 'none'} found); go on without a drawing and say so in your report")
    install()


def make_key(root):
    folder = state_folder(root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (folder / "key").exists():
        store(folder / "key", secrets.token_hex(32))


def store(path, text):
    fd, new = tempfile.mkstemp(dir=path.parent)   # mode 600
    with os.fdopen(fd, "w") as out:
        out.write(text)
    os.replace(new, path)


def start_in_lane(root):
    """Start the canvas of the lane with the temp folder `root` unless it runs."""
    from lonca_registry import REGISTRY
    port = stored_port(root)
    found = holder(root, port) if port else None
    if found and found[1] == version():
        return
    if found and (problem := stop(root)):   # started before a Lonca update
        sys.exit(f"lonca excalidraw: {problem}")
    fd = os.open(REGISTRY, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)   # as `enable`: nobody else chooses a port meanwhile
        make_key(root)
        port = choose_port(root, taken_ports(root))
        store(state_folder(root) / "port", f"{port}\n")
    finally:
        os.close(fd)
    # The server lives on after this command. It gets neither the lane's variables (they may hold secrets) nor its working folder,
    # which would keep the worktree in use.
    env = {k: v for k, v in canvas_env(root, port).items() if k in ("HOME", "PATH", "LANG", "LONCA_LANE", "LONCA_LANE_ID", "EXPRESS_SERVER_URL",
           "EXCALIDRAW_DATA_DIR", "LOG_FILE_PATH", "NODE_OPTIONS") or k.startswith("LONCA_CANVAS_")}
    env["XDG_STATE_HOME"] = str(state_folder(root))   # its pid file
    run(root, port, "start", env=env, cwd=root, stdout=subprocess.DEVNULL)


def leads_lane(rec):
    """Whether the agent session this runs in started the lane or belongs to its project. Its terminal says so, not the folder of the
    command: an agent can run one anywhere."""
    me = os.environ.get("HC_TERMINAL_ID")
    if not me:
        return False
    if me == rec.get("lead"):
        return True
    p = subprocess.run([SRC / "bin/leads", "--json"], stdout=subprocess.PIPE, text=True)
    return p.returncode == 0 and any(s["address"] == me and s["root"] == rec["project"] for s in json.loads(p.stdout))


def open_lane(argv):
    from lonca_registry import find_lane, in_agent, in_lane
    if in_lane():
        sys.exit("lonca excalidraw open: --lane is for the owner or lead; a lane opens its own canvas without it")
    if len(argv) != 3 or argv[1] != "--lane":
        sys.exit("usage: lonca excalidraw open --lane <name>")
    rec = find_lane(argv[2], "lonca excalidraw open")
    if in_agent() and not leads_lane(rec):
        sys.exit(f"lonca excalidraw open: lane {rec['name']} belongs to another project than this agent's terminal, or that cannot be told; "
                 "its lead opens it, or the owner in a terminal of their own")
    root = Path(rec["temp"])
    port = stored_port(root)
    found = holder(root, port) if port else None
    if not found:
        sys.exit(f"lonca excalidraw open: no canvas is running in lane {rec['name']}; the lane's next drawing command starts it")
    show_address(root, port, found)


def show_address(root, port, found):
    query = "/?token=" + sign(root, f"pass:{found[2]}")
    print(f"http://127.0.0.1:{port}{query}\n\n"
          f"The token lets a browser in until the canvas stops (each start makes a new one) and is as good as a password: do not put this address in a file, a PR or a chat with others.\n"
          f"From a browser on another computer, run one of these; never open the port itself:\n"
          f"  there: ssh -N -L {port}:127.0.0.1:{port} {socket.gethostname()}      then open the address above\n"
          f"  here:  tailscale serve --bg --https={port} http://127.0.0.1:{port}      then open the https address it prints, with {query[:8]}... from above")


def main(argv):
    from lonca_registry import in_lane
    action = argv[0] if argv else "help"
    if action in ("help", "--help", "-h") and len(argv) < 2:
        return print(USAGE)
    if action in ("share", "install-skill"):
        sys.exit(f"lonca excalidraw: {action} is off: " + ("it uploads the drawing; use `save` and commit the files"
                 if action == "share" else "`lonca excalidraw enable` adds the project's skill"))
    if any(a == "--url" or a.startswith("--url=") for a in argv):
        sys.exit("lonca excalidraw: --url is off: a project has one canvas")
    if action == "open" and any(a.startswith("--lane") for a in argv):
        return open_lane(argv)
    lane = None
    if in_lane():
        if action in ("render", "help"):   # no server, so no canvas; the guard still keeps the tool from calling anything
            ready_in_lane()
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                make_key(root)
                return run(root, 1, *argv)
        lane = lane_record()
        root = Path(lane["temp"])
        if action not in ("stop", "status"):
            ready_in_lane()
            start_in_lane(root)
            if action == "start":   # the tool's `start` ignores EXCALIDRAW_NO_AUTOSTART
                return
        elif not stored_port(root):
            return print("no canvas has run in this lane; the first drawing command starts it")
    else:
        root = project_root()
    port = stored_port(root)
    if not port:
        sys.exit(f"lonca excalidraw: not enabled for {root}; the lead or owner runs: lonca excalidraw enable")
    if action == "stop":
        problem = stop(root)
        return sys.exit(f"lonca excalidraw: {problem}" if problem else None)
    if not installed().is_dir():
        sys.exit("lonca excalidraw: this Lonca version pins another canvas version; the lead or owner runs: lonca excalidraw enable")
    found = holder(root, port)
    if found == ():
        refuse(port)
    if found and found[1] != version() and (problem := stop(root)):   # started before a Lonca update: the next line starts the new one
        sys.exit(f"lonca excalidraw: {problem}")
    if action == "open":
        if not lane:   # a lane's runs since start_in_lane
            run(root, port, "start", stdout=subprocess.DEVNULL)
        found = holder(root, port)
        if not found:   # the browser sends the token to whatever answers there
            refuse(port)
        return show_address(root, port, found)
    if action == "save":
        if len(argv) != 2:
            sys.exit("usage: lonca excalidraw save <name>")
        if lane:
            top = lane["worktree"]
        else:
            git = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
            top = git.stdout.strip() if git.returncode == 0 else "."
        name = argv[1][:-len(".excalidraw")] if argv[1].endswith(".excalidraw") else argv[1]
        base = Path(name) if "/" in name else Path(top) / FOLDER / name
        base.parent.mkdir(parents=True, exist_ok=True)
        scene, image = f"{base}.excalidraw", f"{base}.svg"
        run(root, port, "export", "--out", scene, stdout=subprocess.DEVNULL)
        # from the file just written, so the two never differ
        run(root, port, "render", scene, "--out", image, stdout=subprocess.DEVNULL)
        print(f"{scene}\n{image}")
        return
    run(root, port, *argv)
