#!/usr/bin/env python3
"""`lonca excalidraw` in a throwaway HOME with two projects and the real pinned package (npm ci is the only network use):
opt-in per project, separate canvases, who may talk to the server, uploads off, saved files, undo."""
import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / ".github"))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # enable and disable are refused in a lane

SKILLS = (".claude/skills/excalidraw/SKILL.md", ".agents/skills/excalidraw/SKILL.md")


def request(port, path="/api/elements", method="GET", body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
    r = c.getresponse()
    return r.status, r.headers, r.read()


def upgrade(port, origin):
    """The first line the server answers to a WebSocket handshake; empty when it drops the connection."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: {origin}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
                   "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").encode())
        try:
            return s.recv(1024).split(b"\r\n")[0]
        except ConnectionResetError:
            return b""


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve() / "home"
    home.mkdir()
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "LONCA_PROJECT", "XDG_", "EXCALIDRAW", "NODE_OPTIONS"))}
    env = dict(keep, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
               GIT_CONFIG_NOSYSTEM="1", npm_config_cache=str(home / ".npm"))

    def lonca(*args, cwd, ok=True, stdin=None, **more):
        r = subprocess.run([sys.executable, SRC / "bin/lonca", *args], cwd=cwd, env={**env, **more}, input=stdin,
                           capture_output=True, text=True, timeout=300)
        assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (args, r.returncode, r.stdout, r.stderr)
        return r.stdout if ok else r.stderr

    def draw(*args, **kwargs):
        return lonca("excalidraw", *args, **kwargs)

    shop, blog = home / "work/shop", home / "work/blog"
    try:
        for root in (shop, blog):
            root.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", root], env=env, check=True)
            subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"], env=env, check=True)
            # codex only: init needs no claude CLI then
            lonca("init", "--agents", "codex", str(root), cwd=home)
        assert "not enabled" in draw("describe", cwd=shop, ok=False)
        assert "ask your lead" in draw("enable", cwd=shop, ok=False, LONCA_LANE="1")

        draw("enable", cwd=shop)
        assert (shop / SKILLS[1]).is_file() and not (shop / SKILLS[0]).exists()   # only the project's own agents
        assert not (blog / ".lonca/excalidraw").exists() and not (home / ".agents").exists() and not (home / ".codex").exists()
        assert subprocess.check_output(["git", "-C", shop, "status", "--porcelain"], env=env) == b""
        draw("enable", cwd=blog)
        ports = [int((r / ".lonca/excalidraw/port").read_text()) for r in (shop, blog)]
        assert ports[0] != ports[1], ports

        draw("add", cwd=shop, stdin=json.dumps([{"id": "a", "type": "rectangle", "x": 0, "y": 0, "width": 160, "height": 60, "text": "Shop"}]))
        opened = draw("open", cwd=blog)
        assert opened.startswith(f"http://127.0.0.1:{ports[1]}\n") and "ssh -N -L" in opened and "tailscale serve" in opened
        assert "Shop" in draw("describe", cwd=shop) and "Shop" not in draw("describe", cwd=blog)
        # a lane's worktree draws on its project's canvas
        tree = home / "tree"
        subprocess.run(["git", "-C", shop, "worktree", "add", "-q", tree], env=env, check=True)
        assert "Shop" in draw("describe", cwd=tree)

        port = ports[0]
        own = f"http://127.0.0.1:{port}"
        assert request(port)[0] == 200 and request(port, Origin=own)[0] == 200
        assert request(port, Host="canvas.tail1234.ts.net", Origin="https://canvas.tail1234.ts.net")[0] == 200
        for bad in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{ports[1]}"},
                    {"Host": f"evil.example:{port}"}, {"Host": f"evil.example:{port}", "Origin": f"http://evil.example:{port}"}):
            status, headers, body = request(port, **bad)
            assert status == 403 and b"Shop" not in body and "Access-Control-Allow-Origin" not in headers, (bad, status)
            assert request(port, "/api/elements/clear", "DELETE", **bad)[0] == 403
        assert b" 101 " in upgrade(port, own) and upgrade(port, "https://evil.example") == b""
        with socket.socket() as s:   # another loopback address reaches a server that listens on every interface
            s.settimeout(5)
            if sys.platform == "linux":
                assert s.connect_ex(("127.0.0.2", port)) != 0
        status, headers, page = request(port, "/")
        assert status == 200 and b"EXCALIDRAW_ASSET_PATH" in page and "default-src 'self'" in headers["Content-Security-Policy"]
        assert request(port, "/fonts/Excalifont/any.woff2")[2][:4] == b"\0\1\0\0"   # a TrueType file, not esm.sh's

        assert "share is off" in draw("share", cwd=shop, ok=False)
        assert "--url is off" in draw("describe", "--url", f"http://127.0.0.1:{ports[1]}", cwd=shop, ok=False)

        scene, image = map(Path, draw("save", "flow", cwd=tree).split())
        assert scene == tree / "docs/diagrams/flow.excalidraw" and image == tree / "docs/diagrams/flow.svg"
        assert any(e.get("text") == "Shop" for e in json.loads(scene.read_text())["elements"]) and "<svg" in image.read_text()
        first = scene.read_bytes(), image.read_bytes()
        draw("stop", cwd=shop)
        assert "Shop" in draw("describe", cwd=shop)   # back from the data folder after a restart
        draw("save", "flow", cwd=tree)
        assert (scene.read_bytes(), image.read_bytes()) == first   # an unchanged drawing makes no diff

        # a port another project's canvas holds is refused, never drawn on; enable then picks a new one
        draw("stop", cwd=shop)
        (shop / ".lonca/excalidraw/port").write_text(f"{ports[1]}\n")
        assert "another program holds port" in draw("clear", "--yes", cwd=shop, ok=False)
        draw("enable", cwd=shop)
        assert int((shop / ".lonca/excalidraw/port").read_text()) != ports[1]
        assert "Shop" in draw("describe", cwd=shop)

        draw("disable", cwd=shop)
        assert not (shop / SKILLS[1]).exists() and (shop / ".lonca/excalidraw/data").is_dir()
        assert "not enabled" in draw("describe", cwd=shop, ok=False)
        lonca("remove", str(blog), cwd=home)
        assert not (blog / ".agents").exists()
        with socket.socket() as s:   # remove stops the canvas too
            assert s.connect_ex(("127.0.0.1", ports[1])) != 0
    finally:
        # after a failure: stop this run's canvases by the pid in their own data folders
        for root in (shop, blog):
            for data in (root / ".lonca/excalidraw/data/canvas-state.lock").glob("*"):
                pid = json.loads(data.read_text())["pid"]
                try:
                    os.kill(pid, 15)
                except ProcessLookupError:
                    pass
print("excalidraw: ok")
