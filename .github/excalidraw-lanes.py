#!/usr/bin/env python3
"""`lonca excalidraw` inside lanes, in a throwaway HOME: every lane has a canvas of its own that starts by itself, saves into the
lane's worktree, is reached by the owner only and ends with the lane. Once with a stub package, once with the real one."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / ".github"))
from lane_scope import DETACH, detached, scopes_work, with_lanes_of  # noqa: E402
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # the owner's commands are refused in a lane

# The package's command line and server as far as the wrapper sees them; guard.mjs is loaded into both like into the real one.
STUB_BIN = """
import { spawn } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
const [name, ...rest] = process.argv.slice(2), url = process.env.EXPRESS_SERVER_URL;
const up = () => fetch(url + '/health').then(r => r.ok, () => false);
const out = rest[rest.indexOf('--out') + 1];
if (name === 'render') writeFileSync(out, '<svg>' + readFileSync(rest[0], 'utf8') + '</svg>');
else if (name === 'help') console.log('Usage: ' + rest[0]);
else {
  if (!await up()) {
    if (name !== 'start' && process.env.EXCALIDRAW_NO_AUTOSTART === '1') { console.error('Error: auto-start disabled'); process.exit(3); }
    spawn(process.execPath, [new URL('server.js', import.meta.url).pathname],
      { detached: true, stdio: 'ignore', env: { ...process.env, PORT: new URL(url).port } }).unref();
    for (let n = 0; n < 100 && !await up(); n++) await new Promise(r => setTimeout(r, 50));
  }
  if (name === 'add') await fetch(url + '/api/elements', { method: 'POST', body: readFileSync(0) });
  const scene = await (await fetch(url + '/api/elements')).text();
  if (name === 'export') writeFileSync(out, scene); else if (name === 'describe') console.log(scene);
}
"""
STUB_SERVER = """
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import http from 'node:http';
const dir = process.env.EXCALIDRAW_DATA_DIR, file = dir + '/scene.json';
mkdirSync(dir, { recursive: true });
http.createServer(async (req, res) => {
  if (req.method === 'POST') writeFileSync(file, Buffer.concat(await req.toArray()));
  res.end(existsSync(file) ? readFileSync(file) : '[]');
}).listen(process.env.PORT, '127.0.0.1');
"""


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


def status_of(address):
    """The HTTP status a browser gets for a full canvas address."""
    host, _, path = address.removeprefix("http://").partition("/")
    connection = http.client.HTTPConnection(host, timeout=10)
    connection.request("GET", "/" + path)
    return connection.getresponse().status


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def scenario(tmp, stub):
    home = tmp / "home"
    fake = tmp / "bin"
    for folder in (home / "tmp", fake):
        folder.mkdir(parents=True)
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    executable(fake / "hc", f"#!/bin/sh\n[ \"$1\" = ls ] && {{ cat '{tmp}/terminals' 2>/dev/null || echo '{{\"terminals\": []}}'; exit 0; }}\n"
                            f"[ ! -f '{tmp}/terminal-'\"$2\" ] || exec cat '{tmp}/terminal-'\"$2\"\n"
                            "echo '{\"error\": {\"kind\": \"not_found\"}}' >&2; exit 1\n")
    executable(fake / "docker", "#!/bin/sh\nexit 0\n")
    executable(fake / "systemctl", "#!/bin/sh\nexit 0\n")
    installs = tmp / "installs"
    if stub:
        package = tmp / "package/mcp-excalidraw-server"
        (package / "dist").mkdir(parents=True)
        (package / "package.json").write_text('{"type": "module"}')
        (package / "dist/bin.js").write_text(STUB_BIN)
        (package / "dist/server.js").write_text(STUB_SERVER)
        executable(fake / "npm", f"#!/bin/sh\necho x >> '{installs}'\nsleep 1\nmkdir node_modules && cp -R '{package}' node_modules/\n")
    # nothing of the caller's environment but where programs are
    env = {"PATH": f"{fake}:{os.environ['PATH']}", "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1", "npm_config_cache": str(home / ".npm"), "TMPDIR": str(home / "tmp")}

    def run(*args, cwd=home, ok=True, stdin=None, **more):
        r = subprocess.run([str(a) for a in args], cwd=cwd, env={**env, **more}, input=stdin, capture_output=True, text=True, timeout=300)
        assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (args, r.returncode, r.stdout, r.stderr)
        return r.stdout if ok else r.stderr

    shop = home / "work/shop"
    shop.mkdir(parents=True)
    run("git", "init", "-q", "-b", "main", shop)
    run("git", "-C", shop, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i")
    run("git", "-C", shop, "update-ref", "refs/remotes/origin/main", "HEAD")   # so a clean lane worktree counts as pushed
    run(sys.executable, SRC / "bin/lonca", "init", "--agents", "codex", shop)

    class Lane:
        def __init__(self, name, lead=""):
            self.name = name
            self.tree = Path(run(sys.executable, SRC / "bin/lonca_registry.py", "--branch-path", "--", shop, name).strip())
            run("git", "-C", shop, "worktree", "add", "-q", self.tree, "-b", name)
            self.temp = home / f"tmp/lane-{name}"
            self.temp.mkdir(mode=0o700)
            (self.temp / "lane.env").touch()
            result = home / f".cache/ai-runs/shop/{name}/result.md"
            result.parent.mkdir(parents=True)
            self.id = run(SRC / "bin/lane-record", name, self.tree, lead, "claude:implementer", "main", result, "", name, shop, shop, self.temp, "1").strip()
            self.state = self.temp / ".lonca/excalidraw"

        def draw(self, *args, cwd=None, **options):
            # a shell of the lane runs the command, as the agent's tool shell does
            return run("sh", "-c", '"$@"; exit $?', "sh", sys.executable, SRC / "bin/lonca", "excalidraw", *args, cwd=cwd or self.tree,
                       **{"LONCA_LANE": self.name, "LONCA_LANE_ID": self.id, "LONCA_LANE_ENV": str(self.temp / "lane.env"),
                          "TMPDIR": str(self.temp), **options})

        def add(self, text):
            self.draw("add", stdin=json.dumps([{"id": text, "type": "rectangle", "x": 0, "y": 0, "width": 160, "height": 60, "text": text}]))

        def port(self):
            return int((self.state / "port").read_text())

        def pid(self):
            return int(run(sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC / 'bin')!r}); from pathlib import Path\n"
                           f"import lonca_excalidraw as c; print((c.holder(Path({str(self.temp)!r}), {self.port()}) or [0])[0])"))

    def owner(*args, cwd=shop, **options):
        return run(sys.executable, SRC / "bin/lonca", "excalidraw", *args, cwd=cwd, **options)

    lanes = one, two, three = [Lane("one"), Lane("two", lead="tsetup"), Lane("three")]
    started = []
    try:
        # without Node: one clear line; the lane's other work does not need the canvas
        bare = tmp / "bare"
        bare.mkdir()
        for program, path in (("sh", shutil.which("sh")), ("git", shutil.which("git")), ("python3", sys.executable)):
            (bare / program).symlink_to(path)
        said = one.draw("describe", ok=False, PATH=str(bare))
        assert "Node.js 20 or newer" in said and len(said.splitlines()) == 1, said
        executable(bare / "node", "#!/bin/sh\necho v18.0.0\n")
        assert "Node.js 20 or newer" in one.draw("describe", ok=False, PATH=str(bare))

        # two lanes draw at the same time: nobody enabled anything, the package is not there yet
        failures = []

        def first(lane, text):
            try:
                lane.add(text)
            except BaseException as error:   # noqa: B036 - an assert in a thread is lost otherwise
                failures.append(error)
        threads = [threading.Thread(target=first, args=a) for a in ((one, "Red"), (two, "Blue"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not failures, failures
        assert not stub or installs.read_text() == "x\n", "two lanes installed the package"
        assert len(list((home / ".local/share/lonca/excalidraw").iterdir())) == 1
        started = [one.pid(), two.pid()]
        assert all(started) and one.port() != two.port()
        assert "Red" in one.draw("describe") and "Blue" not in one.draw("describe")
        assert "Blue" in two.draw("describe") and "Red" not in two.draw("describe")
        assert (one.state / "key").read_text() != (two.state / "key").read_text()
        assert (one.state / "key").stat().st_mode & 0o777 == 0o600
        assert not (shop / ".lonca/excalidraw").exists(), "a lane touched its project's canvas"

        # one lane's address lets nobody into the other's canvas
        address = {lane: lane.draw("open").split("\n")[0] for lane in (one, two)}
        assert address[one].startswith(f"http://127.0.0.1:{one.port()}/?token=") and status_of(address[one]) == 303
        assert status_of(address[one].replace(str(one.port()), str(two.port()))) == 401
        assert "share is off" in one.draw("share", ok=False)

        # the owner reaches a lane's canvas; a lane reaches only its own, also when it drops its variables
        assert owner("open", "--lane", "one").split("\n")[0] == address[one] and "ssh -N -L" in owner("open", "--lane", "one", cwd=home)
        for other in ("one", "two"):
            refused = two.draw("open", "--lane", other, ok=False)
            assert "for the owner" in refused and "token=" not in refused, refused
        if Path("/proc").is_dir():
            stripped = run("sh", "-c", 'env -u LONCA_LANE "$@"; exit $?', "sh", sys.executable, SRC / "bin/lonca", "excalidraw", "open", "--lane", "one",
                           cwd=two.tree, ok=False, LONCA_LANE="two")
            assert "for the owner" in stripped, stripped
            # a detached command without its variables is still the lane's, and finds the lane's canvas
            if scopes_work():
                os.environ["LONCA_LANE_ENV"] = str(two.temp / "lane.env")   # the agent in the scope has it
                try:
                    said = detached(home, f"lonca-lane-{two.id}-1", "two", DETACH[0], "env", "-C", shop, f"PATH={env['PATH']}", sys.executable,
                                    with_lanes_of(home, home / "lonca-copy") / "bin/lonca", "excalidraw", "describe")
                finally:
                    del os.environ["LONCA_LANE_ENV"]
                assert said.startswith("0:") and "Blue" in said, said
            # it draws on its own canvas whatever folder a single command names
            assert "Blue" in two.draw("describe", cwd=one.tree)
        assert "no canvas is running" in owner("open", "--lane", "three", ok=False) and not three.state.exists()
        assert "no registered lane" in owner("open", "--lane", "nobody", ok=False)
        assert "usage" in owner("open", "--lane", ok=False)
        blog = home / "work/blog"
        run("git", "init", "-q", "-b", "main", blog)
        run(sys.executable, SRC / "bin/lonca", "init", "--agents", "codex", blog)
        assert owner("open", "--lane", "one", cwd=blog).split("\n")[0] == address[one]   # the owner: every project, from anywhere

        # an agent is known by its own terminal, whatever folder the command runs in
        sessions = {"tshop": shop, "tblog": blog, "tsetup": home}
        for session, folder in sessions.items():
            (tmp / f"terminal-{session}").write_text(json.dumps({"address": session, "state": "live", "foreground": {"cwd": str(folder), "argv": ["claude", "--agent", "lonca:lead"]}}))
        (tmp / "terminals").write_text(json.dumps({"terminals": [{"address": s, "state": "live", "agent": "claude-code"} for s in sessions]}))
        for session, lane, allowed in (("tshop", one, True), ("tblog", one, False), ("tsetup", one, False), ("tsetup", two, True), ("", one, False)):
            for cwd in (home, shop, blog):
                said = owner("open", "--lane", lane.name, cwd=cwd, ok=allowed, CLAUDECODE="1", **({"HC_TERMINAL_ID": session} if session else {}))
                assert (address[lane] in said) == allowed and ("token=" in said) == allowed, (session, lane.name, cwd, said)
        for path in [tmp / "terminals", *tmp.glob("terminal-*")]:
            path.unlink()
        assert "a lane needs no enable" in one.draw("enable", ok=False) and "ask your lead" in one.draw("disable", ok=False)

        # saved into the worktree, wherever in or outside it the lane stands
        for cwd in (one.tree, one.temp):
            scene, picture = map(Path, one.draw("save", "flow", cwd=cwd).split())
            assert scene == one.tree / "docs/diagrams/flow.excalidraw" and picture == one.tree / "docs/diagrams/flow.svg"
        assert "Red" in scene.read_text() and "<svg" in picture.read_text()

        # render needs neither a canvas nor a lane Lonca knows
        three.draw("render", scene, "--out", three.tree / "copy.svg")
        assert "<svg" in (three.tree / "copy.svg").read_text() and not three.state.exists()
        three.draw("render", scene, "--out", three.tree / "copy.svg", LONCA_LANE_ENV="/nowhere/lane.env")
        assert "render" in three.draw("help", "render") and not three.state.exists()
        assert "no canvas" in three.draw("status") and not three.state.exists()
        (three.tree / "copy.svg").unlink()

        # a stopped canvas comes back with its drawing, on another port when its own was taken
        port = one.port()
        one.draw("stop")
        assert not alive(started[0])
        thief = subprocess.Popen([sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1"], cwd=bare, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            while True:
                try:
                    status_of(f"http://127.0.0.1:{port}/")
                    break
                except ConnectionRefusedError:
                    assert thief.poll() is None
            assert "Red" in one.draw("describe") and one.port() != port
        finally:
            thief.kill()
            thief.wait()

        # a killed canvas is started again the same way: without the lane's variables, outside its worktree
        os.kill(one.pid(), 9)
        assert "Red" in one.draw("describe", LANE_SECRET="hunter")
        started.append(one.pid())
        assert started[-1]

        def servers():
            """The canvas servers of this scenario: (pid, folder, environment)."""
            for entry in Path("/proc").glob("[0-9]*"):
                try:
                    environ = (entry / "environ").read_bytes()
                    if b"/dist/server.js" in (entry / "cmdline").read_bytes() and str(home).encode() in environ:
                        yield int(entry.name), (entry / "cwd").resolve(), environ
                except OSError:
                    pass
        # it dies between the start and the drawing itself: this `node` kills it there. Nothing but Lonca's own start may bring it back.
        racy = tmp / "racy"
        racy.mkdir()
        executable(racy / "node", f"""#!/bin/sh
case " $* " in *" $DIES_AT "*) kill -9 "$(cat '{racy}/pid')"; sleep 0.3 ;; esac
exec '{shutil.which("node")}' "$@"
""")
        for command in (["describe"], ["save", "raced"], ["open"], ["start"]):
            (racy / "pid").write_text(str(started[-1]))
            one.draw(*command, ok=command[0] in ("open", "start"), LANE_SECRET="hunter", PATH=f"{racy}:{env['PATH']}",
                     DIES_AT={"save": "export", "open": "start"}.get(command[0], command[0]))
            for pid, folder, environ in servers():
                assert b"hunter" not in environ and not folder.is_relative_to(one.tree), (command, folder)
            assert "Red" in one.draw("describe")
            started.append(one.pid())

        # a running canvas is not the lane's work: it neither holds a finished lane open nor its worktree
        if Path("/proc").is_dir():
            looked = run(sys.executable, "-c", f"import sys; sys.path.insert(0, {str(SRC / 'bin')!r})\nimport lonca_registry as r\n"
                         f"rec = r.find_lane('one', 't'); print(r.lane_work(rec, None), r.path_busy(rec['worktree']), r.path_busy(rec['temp']))")
            assert looked == "[] False True\n", looked

        # the project's own canvas works next to them
        owner("enable")
        assert int((shop / ".lonca/excalidraw/port").read_text()) not in (one.port(), two.port())
        assert "Red" not in owner("describe") and "Blue" not in owner("describe", cwd=two.tree)
        assert "Red" in one.draw("describe")   # the lane keeps its own after `enable`

        # `lane --close`: the canvas stops, its data goes, what was saved stays
        said = run(SRC / "bin/lane", "--close", "one", cwd=shop, LONCA_CLOSE_WAIT="5")
        assert "closed one" in said and not alive(started[-1]) and picture.is_file(), said
        assert not one.temp.exists() or not Path("/proc").is_dir(), said
        assert alive(started[1]) and "Blue" in two.draw("describe")
        # a merge: the worktree is gone already, merge-pr hands over the rest
        run("git", "-C", shop, "worktree", "remove", "--force", two.tree)
        said = run(sys.executable, SRC / "bin/lane-close", "--merged", two.tree, cwd=shop, LONCA_CLOSE_WAIT="5")
        assert not alive(started[1]) and (not two.temp.exists() or not Path("/proc").is_dir()), said
        assert owner("describe") is not None
        owner("disable")
    finally:
        for lane in lanes:   # a failed run must leave no canvas behind
            if (lane.state / "port").exists() and (pid := lane.pid()):
                os.kill(pid, 15)
        if (shop / ".lonca/excalidraw/port").exists():
            owner("disable")


for stub in (True, False):
    with tempfile.TemporaryDirectory() as folder:
        scenario(Path(folder).resolve(), stub)
    print(f"excalidraw in lanes, {'stub' if stub else 'real'} package: ok")
