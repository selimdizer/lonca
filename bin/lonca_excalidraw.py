"""`lonca excalidraw`: a drawing canvas for one project, shared by its agents and the owner.

It runs the pinned mcp-excalidraw-server (config/excalidraw) with one port and one data folder per project. `enable` and
`disable` are in bin/lonca, which owns the project's files; everything here runs in the project's own state."""
import hashlib
import http.client
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
CONFIG = SRC / "config/excalidraw"
STATE = ".lonca/excalidraw"
SKILLS = {"claude": ".claude/skills/excalidraw/SKILL.md", "codex": ".agents/skills/excalidraw/SKILL.md"}
FOLDER = "docs/diagrams"
USAGE = """usage: lonca excalidraw <command>

  enable | disable   turn the canvas on or off for this project (lead or owner); disable keeps the drawings
  open               start the canvas if needed and print its address, also for a browser on another computer
  save <name>        write docs/diagrams/<name>.excalidraw and .svg (a name with a / is a path of your own)
  stop               stop the canvas; the drawing stays and is back at the next start

Every other command goes to the pinned tool: add, apply, get, query, update, delete, selection, describe, screenshot,
render, export, import, mermaid, snapshot, arrange, clear, status, help [command]. `share` (an upload) is off."""


def installed():
    """The folder of the pinned install. Its name follows the lock file, so a Lonca update never runs an older install."""
    lock = hashlib.sha256((CONFIG / "package-lock.json").read_bytes()).hexdigest()[:12]
    return Path.home() / ".local/share/lonca/excalidraw" / lock


def install():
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
        try:
            work.rename(dest)
        except OSError:
            if not dest.is_dir():   # else another enable finished first
                raise
    finally:
        shutil.rmtree(work, ignore_errors=True)


def canvas_id(root):
    return hashlib.sha256(os.fsencode(root)).hexdigest()[:16]


def holder(port):
    """The canvas id that answers on `port`; "" for another program, None when nothing listens."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=5) as answer:
            return answer.headers.get("X-Lonca-Canvas") or ""
    except urllib.error.URLError as error:
        return None if isinstance(error.reason, ConnectionRefusedError) else ""
    except (OSError, http.client.HTTPException):
        return ""


def bindable(port):
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_port(root):
    """Keep the project's port unless another program holds it. A new one is below the ports systems hand out by themselves."""
    path = root / STATE / "port"
    me = canvas_id(root)
    if path.exists() and holder(int(path.read_text())) in (me, None):
        return int(path.read_text())
    first = int(me, 16) % 10000
    for n in range(100):
        port = 20000 + (first + n) % 10000
        if bindable(port):
            (root / STATE).mkdir(mode=0o700, parents=True, exist_ok=True)
            path.write_text(f"{port}\n")
            return port
    raise ValueError("no free port for the canvas between 20000 and 29999")


def project_root():
    p = subprocess.run([SRC / "bin/lonca-project"], capture_output=True, text=True)
    if p.returncode:
        raise ValueError(p.stderr.strip() or "not in a Lonca project")
    return Path(p.stdout.rstrip("\n").split("\t")[1]).resolve()


def canvas_env(root, port):
    env = dict(os.environ)
    env.update(
        EXPRESS_SERVER_URL=f"http://127.0.0.1:{port}",   # the server it starts binds this address
        EXCALIDRAW_DATA_DIR=str(root / STATE / "data"),
        LOG_FILE_PATH=str(root / STATE / "canvas.log"),
        LONCA_CANVAS=canvas_id(root),
        # Uploads stay off also for a path this command does not know: port 9 (discard) answers nothing.
        EXCALIDRAW_SHARE_UPLOAD_URL="http://127.0.0.1:9/",
        EXCALIDRAW_SHARE_BASE_URL="http://127.0.0.1:9",
        NODE_OPTIONS=f"--import={(CONFIG / 'guard.mjs').as_uri()}")
    for name in ("EXCALIDRAW_NO_AUTOSTART", "ENABLE_CANVAS_SYNC"):
        env.pop(name, None)
    return env


def tool():
    return ["node", str(installed() / "node_modules/mcp-excalidraw-server/dist/bin.js")]


def stop(root):
    """Stop the project's canvas if it runs."""
    path = root / STATE / "port"
    if path.exists() and holder(int(path.read_text())) == canvas_id(root):
        subprocess.run([*tool(), "stop"], env=canvas_env(root, int(path.read_text())), check=True, stdout=subprocess.DEVNULL)


def main(argv):
    action = argv[0] if argv else "help"
    if action in ("help", "--help", "-h") and len(argv) < 2:
        return print(USAGE)
    if action in ("share", "install-skill"):
        sys.exit(f"lonca excalidraw: {action} is off: " + ("it uploads the drawing; use `save` and commit the files"
                 if action == "share" else "`lonca excalidraw enable` adds the project's skill"))
    if any(a == "--url" or a.startswith("--url=") for a in argv):
        sys.exit("lonca excalidraw: --url is off: a project has one canvas")
    root = project_root()
    if not (root / STATE / "port").exists():
        sys.exit(f"lonca excalidraw: not enabled for {root}; the lead or owner runs: lonca excalidraw enable")
    if not installed().is_dir():
        sys.exit("lonca excalidraw: this Lonca version pins another canvas version; the lead or owner runs: lonca excalidraw enable")
    port = int((root / STATE / "port").read_text())
    if holder(port) not in (canvas_id(root), None):
        sys.exit(f"lonca excalidraw: another program holds port {port}; the lead or owner runs `lonca excalidraw enable` for a new one")
    env = canvas_env(root, port)
    if action == "open":
        subprocess.run([*tool(), "start"], env=env, check=True, stdout=subprocess.DEVNULL)
        host = socket.gethostname()
        print(f"http://127.0.0.1:{port}\n\n"
              f"From a browser on another computer, run one of these; the canvas has no password, so never open the port itself:\n"
              f"  there: ssh -N -L {port}:127.0.0.1:{port} {host}      then open the address above\n"
              f"  here:  tailscale serve --bg --https={port} http://127.0.0.1:{port}      every device your tailnet lets in can then draw")
        return
    if action == "save":
        if len(argv) != 2:
            sys.exit("usage: lonca excalidraw save <name>")
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
        name = argv[1][:-len(".excalidraw")] if argv[1].endswith(".excalidraw") else argv[1]
        base = Path(name) if "/" in name else Path(top.stdout.strip() if top.returncode == 0 else ".") / FOLDER / name
        base.parent.mkdir(parents=True, exist_ok=True)
        scene, image = f"{base}.excalidraw", f"{base}.svg"
        subprocess.run([*tool(), "export", "--out", scene], env=env, check=True, stdout=subprocess.DEVNULL)
        # from the file just written, so the two never differ
        subprocess.run([*tool(), "render", scene, "--out", image], env=env, check=True, stdout=subprocess.DEVNULL)
        print(f"{scene}\n{image}")
        return
    os.execvpe("node", [*tool(), *argv], env)
