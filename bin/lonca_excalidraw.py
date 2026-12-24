"""`lonca excalidraw`: a drawing canvas for one project, shared by its agents and the owner.

It runs the pinned mcp-excalidraw-server (config/excalidraw) with one port and one data folder per project. `enable` and
`disable` are in bin/lonca, which owns the project's files; everything here runs in the project's own state."""
import hashlib
import hmac
import http.client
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


def key(root):
    return (state_folder(root) / "key").read_text().strip()


def sign(root, text):
    return hmac.new(key(root).encode(), text.encode(), hashlib.sha256).hexdigest()


def holder(root, port):
    """Who answers on `port`: (pid, version) of this project's canvas, () for any other program, None when nothing listens.
    The canvas signs a fresh number with the project's key, so another program can neither pose as it nor learn the key."""
    nonce = secrets.token_hex(16)
    request = urllib.request.Request(f"http://127.0.0.1:{port}/", headers={"X-Lonca-Nonce": nonce})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as answer:
            state, proof = answer.headers.get("X-Lonca-Canvas") or "", answer.headers.get("X-Lonca-Proof") or ""
    except urllib.error.URLError as error:
        return None if isinstance(error.reason, ConnectionRefusedError) else ()
    except (OSError, http.client.HTTPException):
        return ()
    try:
        if not hmac.compare_digest(proof.encode(), sign(root, f"{nonce}:{state}").encode()):
            return ()
    except FileNotFoundError:   # no key: nothing here can be ours
        return ()
    its_port, pid, its_version = state.split(":")
    return (int(pid), its_version) if int(its_port) == port else ()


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


def choose_port(root, taken):
    """Keep the project's port unless another program holds it or it is in `taken`, the ports of the other projects.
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
    env = dict(os.environ)
    env.update(
        EXPRESS_SERVER_URL=f"http://127.0.0.1:{port}",   # the server it starts binds this address
        EXCALIDRAW_DATA_DIR=str(root / STATE / "data"),
        LOG_FILE_PATH=str(root / STATE / "canvas.log"),
        LONCA_CANVAS_KEY_FILE=str(root / STATE / "key"),
        LONCA_CANVAS_VERSION=version(),
        NODE_OPTIONS=f"--import={(CONFIG / 'guard.mjs').as_uri()}")
    for name in ("EXCALIDRAW_NO_AUTOSTART", "ENABLE_CANVAS_SYNC"):
        env.pop(name, None)
    return env


def tool():
    return ["node", str(installed() / "node_modules/mcp-excalidraw-server/dist/bin.js")]


def stop(root):
    """Stop the project's canvas by the pid it signed, so it works without Node and after the package is gone.
    Returns why it may still run, None when it does not: the caller decides, and removing a project goes on."""
    try:
        port = stored_port(root)
        found = holder(root, port) if port else None
        if found is None:
            return None
        if not found:
            return f"port {port} does not answer as this project's canvas; nothing was stopped"
        os.kill(found[0], signal.SIGTERM)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if holder(root, port) is None:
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
        sys.exit(f"lonca excalidraw: another program holds port {port}; the lead or owner runs `lonca excalidraw enable` for a new one")
    if found and found[1] != version() and (problem := stop(root)):   # started before a Lonca update: the next line starts the new one
        sys.exit(f"lonca excalidraw: {problem}")
    env = canvas_env(root, port)
    if action == "open":
        subprocess.run([*tool(), "start"], env=env, check=True, stdout=subprocess.DEVNULL)
        query = "/?token=" + sign(root, "pass")
        print(f"http://127.0.0.1:{port}{query}\n\n"
              f"The token lets a browser in once and is as good as a password: do not put this address in a file, a PR or a chat with others.\n"
              f"From a browser on another computer, run one of these; never open the port itself:\n"
              f"  there: ssh -N -L {port}:127.0.0.1:{port} {socket.gethostname()}      then open the address above\n"
              f"  here:  tailscale serve --bg --https={port} http://127.0.0.1:{port}      then open the https address it prints, with {query[:8]}... from above")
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
