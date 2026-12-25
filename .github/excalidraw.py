#!/usr/bin/env python3
"""`lonca excalidraw` in a throwaway HOME with two projects and the real pinned package (npm ci is the only network use):
opt-in per project, separate canvases, who may talk to the server, uploads off, saved files, stop, undo."""
import hmac
import http.client
import http.server
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / ".github"))
sys.path.insert(0, str(SRC / "bin"))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # enable and disable are refused in a lane
import lonca_excalidraw as canvas  # noqa: E402

SKILLS = (".claude/skills/excalidraw/SKILL.md", ".agents/skills/excalidraw/SKILL.md")


def request(port, path="/api/elements", method="GET", body=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body, {k.replace("_", "-"): v for k, v in headers.items()})
    r = c.getresponse()
    return r.status, r.headers, r.read()


def upgrade(port, origin, cookie):
    """The first line the server answers to a WebSocket handshake; empty when it drops the connection."""
    with socket.create_connection(("127.0.0.1", port), timeout=10) as s:
        s.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: {origin}\r\nCookie: {cookie}\r\nConnection: Upgrade\r\n"
                   "Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").encode())
        try:
            return s.recv(1024).split(b"\r\n")[0]
        except ConnectionResetError:
            return b""


class Recorder(http.server.BaseHTTPRequestHandler):
    """Another program on a port: it answers like a canvas and keeps everything it is sent."""
    seen, pid, project = [], 0, ""
    proof = None   # (nonce, state) -> (state, proof); without it the proof is a guess

    def do_GET(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.seen.append(f"{self.command} {self.path}\n{self.headers}{self.rfile.read(length)}")
        body = json.dumps({"success": True, "status": "healthy", "service": "mcp-excalidraw-canvas", "pid": self.pid, "elements": []}).encode()
        state, proof = f"{self.server.server_port}:{self.project}:{self.pid}:{canvas.version()}:{'0' * 32}", "0" * 64
        if Recorder.proof:
            state, proof = Recorder.proof(self.headers.get("X-Lonca-Nonce"), state)
        self.send_response(200)
        self.send_header("X-Lonca-Canvas", state)
        self.send_header("X-Lonca-Proof", proof)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    do_POST = do_DELETE = do_PUT = do_HEAD = do_GET

    def log_message(self, *args):
        pass


def recorder(port):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def closed(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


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

    def git_status(root):
        return subprocess.check_output(["git", "-C", root, "status", "--porcelain"], env=env, text=True)

    def port_of(root):
        return int((root / ".lonca/excalidraw/port").read_text())

    shop, blog = home / "work/shop", home / "work/blog"
    packages = home / ".local/share/lonca/excalidraw"
    victim = subprocess.Popen(["sleep", "600"])
    try:
        for root in (shop, blog):
            root.mkdir(parents=True)
            subprocess.run(["git", "init", "-q", root], env=env, check=True)
            subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"], env=env, check=True)
            # codex only: init needs no claude CLI then
            lonca("init", "--agents", "codex", str(root), cwd=home)
        assert "not enabled" in draw("describe", cwd=shop, ok=False)
        assert "ask your lead" in draw("enable", cwd=shop, ok=False, LONCA_LANE="1")

        (packages / "aaaaaaaaaaaa").mkdir(parents=True)   # the install of an older lock file
        draw("enable", cwd=shop)
        assert [p.name for p in packages.iterdir()] == [canvas.installed().name]
        assert (shop / SKILLS[1]).is_file() and not (shop / SKILLS[0]).exists()   # only the project's own agents
        assert not (blog / ".lonca/excalidraw").exists() and not (home / ".agents").exists() and not (home / ".codex").exists()
        assert git_status(shop) == ""
        draw("enable", cwd=blog)
        ports = [port_of(r) for r in (shop, blog)]
        assert ports[0] != ports[1], ports
        assert (shop / ".lonca/excalidraw/key").stat().st_mode & 0o777 == 0o600
        assert canvas.key(shop) != canvas.key(blog)

        draw("add", cwd=shop, stdin=json.dumps([{"id": "a", "type": "rectangle", "x": 0, "y": 0, "width": 160, "height": 60, "text": "Shop"}]))
        opened = draw("open", cwd=blog)
        assert opened.startswith(f"http://127.0.0.1:{ports[1]}/?token=") and "ssh -N -L" in opened and "tailscale serve" in opened
        assert "Shop" in draw("describe", cwd=shop) and "Shop" not in draw("describe", cwd=blog)
        # a lane's worktree draws on its project's canvas
        tree = home / "tree"
        subprocess.run(["git", "-C", shop, "worktree", "add", "-q", tree], env=env, check=True)
        assert "Shop" in draw("describe", cwd=tree)

        # the address `open` prints lets a browser in with a cookie; nothing else gets an answer
        port = ports[0]
        own = f"http://127.0.0.1:{port}"
        address = draw("open", cwd=shop).split("\n")[0]
        assert canvas.key(shop) not in address
        status, headers, _ = request(port, address[len(own):])
        assert status == 303 and headers["Location"] == "/" and "HttpOnly" in headers["Set-Cookie"], (status, headers)
        cookie = headers["Set-Cookie"].split(";")[0]
        other = request(ports[1], opened.split("\n")[0].split(str(ports[1]))[1])[1]["Set-Cookie"].split(";")[0]
        for wrong in ({}, {"Cookie": other}, {"Cookie": cookie[:-1] + "x"}, {"X-Lonca-Pass": "x"}, {"X-Lonca-Pass": "é".encode("latin-1")}):
            for path, method in (("/api/elements", "GET"), ("/", "GET"), ("/health", "GET"), ("/api/elements/clear", "DELETE")):
                status, _, body = request(port, path, method, **wrong)
                assert status == 401 and b"Shop" not in body, (wrong, path, status)
        assert request(port, "/?token=wrong")[0] == 401
        assert b"Shop" in request(port, Cookie=cookie)[2] and request(port, Origin=own, Cookie=cookie)[0] == 200
        assert request(port, Host="canvas.tail1234.ts.net", Origin="https://canvas.tail1234.ts.net", Cookie=cookie)[0] == 200

        # other pages are refused also with the cookie, which a browser may add for them
        image = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
        for bad in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Origin": f"http://127.0.0.1:{ports[1]}"},
                    {"Host": f"evil.example:{port}"}, {"Host": f"evil.example:{port}", "Origin": f"http://evil.example:{port}"},
                    image, {**image, "Sec-Fetch-Site": "same-site"}, {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}):
            status, headers, body = request(port, Cookie=cookie, **bad)
            assert status in (400, 403) and b"Shop" not in body and "Access-Control-Allow-Origin" not in headers, (bad, status)
            assert request(port, "/api/elements/clear", "DELETE", Cookie=cookie, **bad)[0] in (400, 403)
        link = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        assert request(port, "/", Cookie=cookie, **link)[0] == 200   # a link to the page itself may stand anywhere
        assert b" 101 " in upgrade(port, own, cookie)
        assert upgrade(port, own, "") == upgrade(port, "https://evil.example", cookie) == b""
        if sys.platform == "linux":
            with socket.socket() as s:   # another loopback address reaches a server that listens on every interface
                s.settimeout(5)
                assert s.connect_ex(("127.0.0.2", port)) != 0

        # no request ends the server
        pid = canvas.holder(shop, port)[0]
        for path in ("/fonts/constructor/x", "/fonts/__proto__/x", "/fonts/toString/x", "//", "/%", "/?token=%"):
            for headers in ({}, {"Cookie": cookie}, image):
                assert request(port, path, **headers)[0] < 600
        assert canvas.holder(shop, port)[:2] == (pid, canvas.version())
        # it signs nothing but a plain number of its own format
        for bad in ("used", "", "0" * 31, "0" * 33, "A" * 32, f"{'0' * 32}:{port}:x"):
            status, headers, _ = request(port, "/", X_Lonca_Nonce=bad)
            assert status == 400 and "X-Lonca-Proof" not in headers, bad

        status, headers, page = request(port, "/", Cookie=cookie)
        assert status == 200 and b"EXCALIDRAW_ASSET_PATH" in page and "default-src 'self'" in headers["Content-Security-Policy"]
        assert request(port, "/fonts/Excalifont/any.woff2", Cookie=cookie)[2][:4] == b"\0\1\0\0"   # a TrueType file, not esm.sh's

        # uploads: refused by the command, and the package's own upload code cannot reach any other address
        assert "share is off" in draw("share", cwd=shop, ok=False)
        assert "--url is off" in draw("describe", "--url", f"http://127.0.0.1:{ports[1]}", cwd=shop, ok=False)
        listener = recorder(0)
        tool = next(packages.iterdir()) / "node_modules/mcp-excalidraw-server/dist/bin.js"
        direct = {**canvas.canvas_env(shop, port), "HOME": str(home), "EXCALIDRAW_SHARE_UPLOAD_URL": f"http://127.0.0.1:{listener.server_port}/"}
        shared = subprocess.run(["node", tool, "share"], env=direct, capture_output=True, text=True, timeout=60)
        assert shared.returncode and "is not this project's canvas" in shared.stdout + shared.stderr and not Recorder.seen, (shared, Recorder.seen)
        listener.shutdown()
        missing = subprocess.run(["node", "-e", "fetch(process.env.EXPRESS_SERVER_URL + '/nothing').then(r => console.log(r.status, r.statusText))"],
                                 env=direct, capture_output=True, text=True, timeout=60)
        assert missing.stdout == "404 Not Found\n", missing   # the tool puts both in its error messages

        scene, picture = map(Path, draw("save", "flow", cwd=tree).split())
        assert scene == tree / "docs/diagrams/flow.excalidraw" and picture == tree / "docs/diagrams/flow.svg"
        assert any(e.get("text") == "Shop" for e in json.loads(scene.read_text())["elements"]) and "<svg" in picture.read_text()
        first = scene.read_bytes(), picture.read_bytes()
        draw("stop", cwd=shop)
        assert closed(port)
        assert "Shop" in draw("describe", cwd=shop)   # back from the data folder after a restart
        draw("save", "flow", cwd=tree)
        assert (scene.read_bytes(), picture.read_bytes()) == first   # an unchanged drawing makes no diff

        # every start has a token of its own: the old address and cookie are worth nothing
        again = draw("open", cwd=shop).split("\n")[0]
        assert again != address and again == draw("open", cwd=shop).split("\n")[0]
        assert request(port, Cookie=cookie)[0] == request(port, address[len(own):])[0] == 401 and upgrade(port, own, cookie) == b""
        fresh = request(port, again[len(own):])[1]["Set-Cookie"].split(";")[0]
        assert b"Shop" in request(port, Cookie=fresh)[2]

        # with a page open the server closes its port first and lives on for a moment: `stop` waits for its end, or the next start fails
        with socket.create_connection(("127.0.0.1", port), timeout=10) as page:
            page.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: {own}\r\nCookie: {fresh}\r\nConnection: Upgrade\r\n"
                          "Upgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n").encode())
            assert b" 101 " in page.recv(1024)
            draw("stop", cwd=shop)
            assert "Shop" in draw("describe", cwd=shop)

        # a canvas started before a Lonca update is replaced at the next command
        draw("stop", cwd=shop)
        subprocess.run(["node", tool, "start"], env={**direct, "LONCA_CANVAS_VERSION": "0" * 12}, check=True, capture_output=True)
        assert canvas.holder(shop, port)[1] == "0" * 12
        assert "Shop" in draw("describe", cwd=shop) and canvas.holder(shop, port)[1] == canvas.version()

        # a program that took the port gets no pass and no drawing, and nothing it names is stopped
        genuine = request(port, "/", X_Lonca_Nonce="a" * 32)[1]
        used = genuine["X-Lonca-Canvas"], genuine["X-Lonca-Proof"]
        draw("stop", cwd=shop)
        assert hmac.compare_digest(used[1], canvas.sign(shop, f"proof:{'a' * 32}:{used[0]}"))

        def nothing_leaked():
            seen = "".join(Recorder.seen)
            Recorder.seen.clear()
            assert seen and not re.search(f"(?i)x-lonca-pass|{canvas.key(shop)}|Shop|Secret", seen), seen

        Recorder.pid, Recorder.project = victim.pid, canvas.project_id(shop)
        impostor = recorder(port)
        refused = rf"another program \(pid {os.getpid()}\) holds port {port} .*nothing was sent"
        for proof in (None, lambda nonce, state: used):   # a guess, then the canvas's own answer to an earlier number
            Recorder.proof = proof
            for command in (["clear", "--yes"], ["open"]):
                assert re.search(refused, draw(*command, cwd=shop, ok=False))
            assert "nothing was stopped" in draw("stop", cwd=shop, ok=False)
            assert victim.poll() is None
            nothing_leaked()
        impostor.shutdown()
        impostor.server_close()

        # the same when it takes the port after the command's first check: this `node` waits for that before it starts the real one
        fake = home / "fake"
        fake.mkdir()
        (fake / "node").write_text(f"""#!/bin/sh
touch {fake}/go
n=0; while [ ! -e {fake}/taken ] && [ $n -lt 200 ]; do sleep 0.05; n=$((n+1)); done
[ -e {fake}/started ] && exit 0
exec {shutil.which("node")} "$@"
""")
        (fake / "node").chmod(0o755)

        def raced(*command, **options):
            servers = []

            def take():
                deadline = time.monotonic() + 20
                while not (fake / "go").exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                servers.append(recorder(port))
                (fake / "taken").touch()
            taker = threading.Thread(target=take)
            taker.start()
            try:
                r = subprocess.run([sys.executable, SRC / "bin/lonca", "excalidraw", *command], cwd=shop, capture_output=True, text=True, timeout=60,
                                   env={**env, "PATH": f"{fake}:{env['PATH']}"}, **options)
            finally:
                taker.join()
                servers[0].shutdown()
                servers[0].server_close()
                (fake / "go").unlink()
                (fake / "taken").unlink()
            assert r.returncode and "token=" not in r.stdout and "Traceback" not in r.stderr, (command, r)
            nothing_leaked()
            return r.stderr

        secret = json.dumps([{"id": "s", "type": "rectangle", "x": 0, "y": 0, "width": 9, "height": 9, "text": "Secret"}])
        for proof in (None, lambda nonce, state: used):
            Recorder.proof = proof
            assert re.search(refused, raced("add", input=secret))
            for command in (["open"], ["clear", "--yes"], ["describe"], ["status"], ["selection"], ["get", "a"], ["delete", "a"], ["query"],
                            ["screenshot"], ["save", "raced"], ["import", str(scene), "--replace"], ["snapshot", "list"]):
                assert re.search(refused, raced(*command)), command
        assert not (shop / "docs/diagrams/raced.excalidraw").exists()
        # it takes the port when the canvas has started, before `open` prints the address
        (fake / "started").touch()
        Recorder.proof = None
        assert re.search(refused, raced("open"))
        (fake / "started").unlink()
        # the canvas proves itself and its connection ends: whoever answers the next connection gets nothing
        Recorder.proof = lambda nonce, state: (state, canvas.sign(shop, f"proof:{nonce}:{state}"))
        raced("add", input=secret)

        # two live canvases with one key, this project's on another port and a copy of its folder: the impostor asks them to sign
        copy = home / "copy"
        (copy / ".lonca/excalidraw").mkdir(parents=True)
        shutil.copy(shop / ".lonca/excalidraw/key", copy / ".lonca/excalidraw/key")
        twins = {}
        try:
            for root in (shop, copy):
                with socket.socket() as s:
                    s.bind(("127.0.0.1", 0))
                    twin = s.getsockname()[1]
                subprocess.run(["node", tool, "start"], env={**canvas.canvas_env(root, twin), "HOME": str(home), "EXCALIDRAW_DATA_DIR": str(home / f"twin{twin}")},
                               check=True, capture_output=True, timeout=60)
                twins[twin] = canvas.holder(root, twin)[0]
            assert canvas.holder(shop, list(twins)[1]) == ()   # the copy's canvas is not the project's

            def relay(twin, inject, state_of):
                def proof(nonce, state):
                    headers = request(twin, "/", X_Lonca_Nonce=nonce + inject)[1]
                    return state_of(headers.get("X-Lonca-Canvas") or state), headers.get("X-Lonca-Proof") or "0" * 64
                return proof
            for twin in twins:
                for inject, state_of in (("", lambda s: s), ("", lambda s: f"{port}:" + s.split(":", 1)[1]),
                                         (f":{port}:x", lambda s: f"{port}:x:{s}"), (f":{port}", lambda s: f"{port}:{s}")):
                    Recorder.proof = relay(twin, inject, state_of)
                    assert re.search(refused, raced("add", input=secret))
                    impostor = recorder(port)
                    assert re.search(refused, draw("describe", cwd=shop, ok=False))
                    impostor.shutdown()
                    impostor.server_close()
                    nothing_leaked()
        finally:
            for pid in twins.values():
                os.kill(pid, 15)

        # a malformed answer is refused even when it is signed, and never a traceback
        impostor = recorder(port)
        for bad in ("", ":", "x", f"{port}", f"{port}:x:1:2:3", f"{port}:{'0' * 16}:1", f"{port}:{Recorder.project}:x:{'0' * 12}:{'0' * 32}", "é" * 9, ":" * 99):
            Recorder.proof = lambda nonce, state, bad=bad: (bad, canvas.sign(shop, f"proof:{nonce}:{bad}"))
            assert re.search(refused, draw("describe", cwd=shop, ok=False)), bad
        Recorder.proof = None
        nothing_leaked()

        # Ctrl-C ends a command without a traceback
        impostor.shutdown()
        impostor.server_close()
        slow = home / "slow"
        slow.mkdir()
        (slow / "node").write_text(f"#!/bin/sh\ntouch {slow}/go\nexec sleep 30\n")
        (slow / "node").chmod(0o755)
        command = subprocess.Popen([sys.executable, SRC / "bin/lonca", "excalidraw", "describe"], cwd=shop, env={**env, "PATH": f"{slow}:{env['PATH']}"},
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        deadline = time.monotonic() + 20
        while not (slow / "go").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        os.killpg(command.pid, 2)
        said = command.communicate(timeout=20)
        assert command.returncode == 130 and said == ("", ""), (command.returncode, said)

        impostor = recorder(port)
        draw("enable", cwd=shop)   # picks a new port
        assert port_of(shop) not in ports
        impostor.shutdown()
        impostor.server_close()
        assert "Shop" in draw("describe", cwd=shop)

        # a port that a program on all addresses holds is not free, nor is one stored by a project whose canvas is stopped
        draw("stop", cwd=shop)
        with socket.socket() as wide:
            wide.bind(("", 0))
            wide.listen()
            assert not canvas.free(wide.getsockname()[1])
        draw("stop", cwd=blog)
        (shop / ".lonca/excalidraw/port").write_text(f"{ports[1]}\n")
        draw("enable", cwd=shop)
        assert port_of(shop) != ports[1] == port_of(blog)
        # when `enable` moves a canvas that runs, it stops the old one: two would share a key and the drawings
        draw("describe", cwd=shop)
        moved = port_of(shop)
        (blog / ".lonca/excalidraw/port").write_text(f"{moved}\n")
        draw("enable", cwd=shop)
        assert port_of(shop) != moved and closed(moved)
        # and says so when it cannot: here the canvas on the old port signs the pid of a process that ignores SIGTERM
        stubborn = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(15, signal.SIG_IGN); print(flush=True); time.sleep(600)"],
                                    stdout=subprocess.PIPE)
        stubborn.stdout.readline()
        moved = port_of(shop)
        (blog / ".lonca/excalidraw/port").write_text(f"{moved}\n")
        Recorder.pid, Recorder.project = stubborn.pid, canvas.project_id(shop)
        Recorder.proof = lambda nonce, state: (state, canvas.sign(shop, f"proof:{nonce}:{state}"))
        old = recorder(moved)
        try:
            said = draw("enable", cwd=shop)
        finally:
            old.shutdown()
            old.server_close()
            stubborn.kill()
            stubborn.wait()
            Recorder.pid, Recorder.proof = victim.pid, None
        assert f"warning: the canvas (pid {stubborn.pid}) did not stop within 10 s" in said and str(port_of(shop)) in said and port_of(shop) != moved, said
        # another project's broken port file does not stop `enable`
        (blog / ".lonca/excalidraw/port").write_text("x\n")
        draw("enable", cwd=shop)
        (blog / ".lonca/excalidraw/port").write_text(f"{ports[1]}\n")

        draw("describe", cwd=shop)
        draw("disable", cwd=shop)
        assert not (shop / SKILLS[1]).exists() and (shop / ".lonca/excalidraw/data").is_dir() and not (shop / ".lonca/excalidraw/key").exists()
        assert "not enabled" in draw("describe", cwd=shop, ok=False)

        # remove works when the package of the running canvas is gone; its drawings stay, out of Git
        draw("describe", cwd=blog)
        next(packages.iterdir()).rename(home / "gone")
        lonca("remove", str(blog), cwd=home)
        assert closed(ports[1]) and not (blog / ".agents").exists()
        assert (blog / ".lonca/excalidraw/data").is_dir() and git_status(blog) == "", git_status(blog)
        # and when it cannot be stopped at all
        (home / "gone").rename(packages / canvas.installed().name)
        draw("enable", cwd=shop)
        impostor = recorder(port_of(shop))
        assert "nothing was stopped" in lonca("remove", str(shop), cwd=home)
        assert victim.poll() is None and not (shop / ".agents").exists() and "?? .lonca" not in git_status(shop)
        impostor.shutdown()
    finally:
        victim.kill()
        # after a failure: stop this run's canvases by the pid in their own data folders
        for root in (shop, blog):
            for data in (root / ".lonca/excalidraw/data/canvas-state.lock").glob("*"):
                try:
                    os.kill(json.loads(data.read_text())["pid"], 15)
                except ProcessLookupError:
                    pass
print("excalidraw: ok")
