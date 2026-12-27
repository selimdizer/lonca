#!/usr/bin/env python3
"""`lonca account` for Codex: a home per account, which one new and resumed lanes get, pins, and going on at a usage limit.
Throwaway HOME, invented logins made at run time, a stub `codex` and a fake `hc` that really starts what `lane` gives it. No real login is
read. With --macos: as on macOS (fake_mac.py), where Codex keeps its login in the same file."""
import base64
import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from fake_mac import MACOS, code_path
from fixture_home import temporary_home
from lead_shell import lead_shell

SRC = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("account_fixture", SRC / ".github/accounts.py")
accounts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(accounts)
LINKS = {"sessions", "archived_sessions", "rules", "prompts", "skills", "plugins", "history.jsonl", "config.toml", "hooks.json", "AGENTS.md"}   # the design's list
TEXT = "The usage limit stop is over. Continue what you were doing."
WAITS = dict(LONCA_READY_WAIT="5", LONCA_ACK_WAIT="0")

# `codex login` signs in as the next account of logins.json. Anything else is a session: it writes a rollout (`resume` needs it in this home's
# sessions) and stays.
CODEX = f"""#!{sys.executable}
import json, os, signal, sys, time, uuid
from datetime import datetime, timezone
from pathlib import Path
home, seat = Path(os.environ["HOME"]), Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
with open(home / "codex.calls", "a") as calls:
    calls.write(json.dumps(dict(argv=sys.argv[1:], home=os.environ.get("CODEX_HOME"), browser=os.environ.get("BROWSER"),
                                keys=sorted(k for k in os.environ if k.startswith(("CODEX_", "OPENAI_")) and k != "CODEX_HOME"))) + "\\n")
if sys.argv[1:] == ["login"]:
    queue = json.loads((home / "logins.json").read_text())
    one = queue.pop(0)
    (home / "logins.json").write_text(json.dumps(queue))
    if one is None: sys.exit(1)
    if (home / "during").exists():   # a Codex that starts while this sign-in is open
        import subprocess
        p = subprocess.Popen(json.loads((home / "during").read_text()), env={{k: v for k, v in os.environ.items() if k != "CODEX_HOME"}}, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        (home / "during.pid").write_text(str(p.pid))
        time.sleep(0.7)
    (seat / "auth.json").write_text(json.dumps(one))
    sys.exit()
if (home / "answers").exists(): sys.exit()
if sys.argv[1] == "resume":
    log = next((f for f in seat.glob("sessions/*/*/*/*.jsonl") if f.stem[8:] in sys.argv), None)
    if not log: sys.exit(1)
else:
    session = str(uuid.uuid4())
    log = seat / f"sessions/2026/12/27/rollout-{{session}}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps(dict(type="session_meta", payload=dict(id=session, cwd=os.getcwd(), source="cli"))) + "\\n")
if not (home / "slow").exists():   # else it is up and its turn has not begun
    with open(log, "a") as out:
        out.write(json.dumps(dict(type="event_msg", timestamp=datetime.now(timezone.utc).isoformat(), payload=dict(type="task_started"))) + "\\n")
log.touch()
signal.pause()
"""

# Lonca's list of this user's processes (`ps -U`) has only those of this test: with its HOME, or named in own.pids. What else runs on the
# machine, the other tests and the owner's Codex, changes no result. Any other question goes to the real `ps`.
PS = f"""#!{sys.executable}
import os, subprocess, sys
from pathlib import Path
home, real = Path(os.environ["HOME"]), next(p for p in ("/usr/bin/ps", "/bin/ps") if os.path.exists(p))
if "-U" not in sys.argv: os.execv(real, ["ps", *sys.argv[1:]])
own = (home / "own.pids").read_text().split() if (home / "own.pids").exists() else []
def ours(pid):
    try: return pid in own or b"HOME=" + os.fsencode(home) in Path(f"/proc/{{pid}}/environ").read_bytes().split(b"\\0")
    except OSError: return False
out = subprocess.run([real, *sys.argv[1:]], stdout=subprocess.PIPE, text=True, check=True).stdout
print("\\n".join(line for line in out.splitlines() if ours(line.split()[0])))
"""

# A Codex that hides its environment the way Codex does.
HIDDEN = f"""#!{sys.executable}
import ctypes, signal
assert ctypes.CDLL(None).prctl(4, 0, 0, 0, 0) == 0   # PR_SET_DUMPABLE
print("up", flush=True)
signal.pause()
"""

# A terminal per file of terms/. `run` starts the command; the terminal lives as long as its process.
HC = f"""#!{sys.executable}
import json, os, signal, subprocess, sys, time
from pathlib import Path
home, a = Path(os.environ["HOME"]), sys.argv[1:]
folder = home / "terms"
def alive(pid):
    try: return Path(f"/proc/{{pid}}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError: return False
def terms():
    for f in sorted(folder.glob("*.json")):
        t = json.loads(f.read_text())
        yield f, dict(t, state="live" if alive(t["foreground"]["pid"]) else "finished")
def term(who):
    for f, t in terms():
        if who in (t["address"], t.get("name")): return f, t
    print(json.dumps(dict(error=dict(kind="not_found", message="no terminal"))), file=sys.stderr); sys.exit(3)
if a[0] == "run":
    at = a.index("--")
    value = lambda flag: a[a.index(flag) + 1]
    p = subprocess.Popen(a[at + 1:], cwd=value("--cwd"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(home / "terminal.err", "a"), start_new_session=True)
    address = f"t{{p.pid}}"
    labels = dict(a[i + 1].split("=", 1) for i in range(at) if a[i] == "--label")
    (folder / f"{{address}}.json").write_text(json.dumps(dict(address=address, name=value("--name"), cwd=value("--cwd"), labels=labels, status="idle",
                                                             agent="codex", created_ms=7, foreground=dict(pid=p.pid), screen="> ")))
    time.sleep(0.7)   # until the agent is up
elif a[0] == "server": pass
elif a[0] == "ls": print(json.dumps(dict(terminals=[t for _, t in terms()])))
elif a[0] == "get":   # "then": its status once Lonca wrote the paused mark there
    t = term(a[1])[1]
    if t.get("then") and json.loads(Path(t["then"][0]).read_text() or "{{}}").get("paused"): t["status"] = t["then"][1]
    print(json.dumps(t))
elif a[0] == "read": print(term(a[1])[1]["screen"])
elif a[0] == "kill": os.kill(term(a[1])[1]["foreground"]["pid"], signal.SIGKILL)
elif a[0] == "rm": term(a[1])[0].unlink()
elif a[0] == "send":
    with open(home / "typed", "a") as typed: typed.write(json.dumps([term(a[1])[1]["address"], a[-1]]) + "\\n")
else: sys.exit("fake hc: " + " ".join(a))
"""


def login(name, workspace=None, tokens=True):
    """An invented `auth.json`; each call makes other tokens."""
    if not tokens:
        return {"auth_mode": "apikey", "OPENAI_API_KEY": f"at-{uuid.uuid4().hex}"}
    claims = {"email": f"{name}@example.test", "https://api.openai.com/auth": {"chatgpt_user_id": f"user-{name}", "chatgpt_account_id": f"space-{workspace or name}"}}
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return {"auth_mode": "chatgpt", "OPENAI_API_KEY": None, "last_refresh": "2026-12-27T00:00:00Z",
            "tokens": {"id_token": f"at-x.{part}.x", "access_token": f"at-{uuid.uuid4().hex}", "refresh_token": f"rt-{uuid.uuid4().hex}", "account_id": f"space-{workspace or name}"}}


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def event(kind, at=None, **payload):
    return {"type": "event_msg", "timestamp": stamp(at or time.time()), "payload": {"type": kind, **payload}}


def limit(reset=1999999999, at=None, window="primary"):
    """What Codex 0.179 writes at a usage limit: the limits, then the failed turn."""
    windows = {"primary": {"used_percent": 20.0, "window_minutes": 300, "resets_at": 1999990000}, "secondary": {"used_percent": 30.0, "window_minutes": 10080, "resets_at": 1999995000}}
    if reset:
        windows[window] = {"used_percent": 100.0, "window_minutes": 300, "resets_at": reset}
    return (event("token_count", at, info=None, rate_limits=windows),
            event("task_complete", at, last_agent_message=None, error={"message": "You've hit your usage limit.", "codex_error_info": "usage_limit_exceeded"}))


class Home(accounts.Home):
    def __init__(self, base, name, second=True):
        super().__init__(base, name)
        for command, text in (("codex", CODEX), ("hc", HC), ("ps", PS), ("systemd-run", "#!/bin/sh\nexit 1\n")):
            (self.home / "stubs" / command).write_text(text)
            (self.home / "stubs" / command).chmod(0o755)
        if MACOS:   # and no /proc for Lonca
            with open(self.home / "mac/sitecustomize.py", "a") as site:
                site.write("import pathlib\nreal = pathlib.Path.is_dir\npathlib.Path.is_dir = lambda self, **k: str(self) != '/proc' and real(self, **k)\n")
        (self.home / "terms").mkdir()
        self.env = {k: v for k, v in self.env.items() if not k.startswith(("CODEX_", "OPENAI_"))}
        self.codex, self.homes, self.pins = self.home / ".codex", self.root / "codex", self.home / ".config/lonca/accounts.json"
        self.codex.mkdir()
        (self.codex / "config.toml").write_text('model = "x"\n')
        self.main, self.work = login("main"), login("work")
        self.auth(self.codex).write_text(json.dumps(self.main))
        self.processes = []
        if second:
            self.join("work", self.work)

    def auth(self, home):
        return home / "auth.json"

    def join(self, name, *logins, **kw):
        (self.home / "logins.json").write_text(json.dumps(list(logins)))
        return self.run("add", "codex", name, **kw)

    def stored(self):
        return json.loads((self.homes / "state.json").read_text())

    def account(self, name):
        return next(a for a in self.stored()["accounts"] if a["name"] == name)

    def of(self, name):
        """The home of this account."""
        folder = self.account(name)["folder"]
        return self.homes / folder if folder else self.codex

    def refresh(self, home):
        return json.loads(self.auth(home).read_text())["tokens"]["refresh_token"]

    def called(self):
        """The calls of the stub since the last look."""
        file = self.home / "codex.calls"
        lines = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        file.unlink(missing_ok=True)
        return lines

    def start(self, *command, folder=None, ok=True, **env):
        r = subprocess.run([*map(str, command)], cwd=folder or self.home, env={**self.env, **env}, capture_output=True, text=True, timeout=120)
        assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (command, r.returncode, r.stdout, r.stderr)
        return r

    def at(self, folder, *args, ok=True, **env):
        return self.start(sys.executable, SRC / "bin/lonca", "account", *args, folder=folder, ok=ok, **env)

    def project(self, name):
        root = self.home / name
        root.mkdir()
        (root / ".lonca.toml").write_text(f'name = "{name}"\nboard = "files"\n')
        return root

    def given(self, folder):
        """The CODEX_HOME a lane of this project gets."""
        out = self.start(SRC / "bin/lane-trust", folder, "codex").stdout
        return out.strip().removeprefix("CODEX_HOME=") or None

    def session(self, folder, home, *entries, env=(), **meta):
        """A Codex the owner started in a terminal, with these last messages."""
        p = subprocess.Popen(["sleep", "300"], env={**self.env, **({"CODEX_HOME": str(home)} if home else {}), **dict(env)})
        self.processes.append(p)
        session = str(uuid.uuid4())
        log = self.codex / f"sessions/2026/12/27/rollout-{session}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(json.dumps(e) + "\n" for e in ({"type": "session_meta", "payload": {"id": session, "cwd": str(folder), "source": "cli", **meta}}, *entries)))
        address = f"o{p.pid}"
        (self.home / f"terms/{address}.json").write_text(json.dumps(dict(address=address, cwd=str(folder), status="idle", agent="codex", created_ms=7, screen="> ", foreground={"pid": p.pid})))
        return address, session, log

    def typed(self):
        file = self.home / "typed"
        lines = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        file.unlink(missing_ok=True)
        return sorted([to, text.split("] ", 1)[-1]] for to, text in lines)

    def watch(self):
        return json.loads(self.python("import json, lonca_codex_stops as s\nprint(json.dumps(s.watch()))").splitlines()[-1])   # below `resumed lane …`

    def later(self):
        """A minute after the last message."""
        file = self.home / ".local/state/lonca/codex-stops.json"
        record = json.loads(file.read_text())
        file.write_text(json.dumps({**record, "sessions": {k: {**v, "sent": 0} for k, v in record["sessions"].items()}}))

    def end(self):
        for process in self.processes:
            process.kill()
            process.wait()
        during = self.home / "during.pid"
        for pid in [*(json.loads(f.read_text())["foreground"]["pid"] for f in (self.home / "terms").glob("t*.json")), *([int(during.read_text())] if during.exists() else [])]:
            environ = Path(f"/proc/{pid}/environ")
            try:
                if os.fsencode(str(self.home)) in environ.read_bytes():   # ours, not a later process with the same number
                    os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


def signing_in(h):
    """The first login stays in ~/.codex; the second gets a private home whose shared files are links."""
    before = h.auth(h.codex).read_bytes()
    r = h.join("work", h.work, CODEX_API_KEY="x", CODEX_HOME=str(h.home / "elsewhere"))
    home = h.of("work")
    call = h.called()[-1]
    assert (call["argv"], call["browser"], call["keys"]) == (["login"], "false", []) and Path(call["home"]).parent == h.homes, call
    assert "private window" in r.stdout and "main is in use" in r.stdout and "automatic switch is on" in r.stdout, r.stdout
    assert h.auth(h.codex).read_bytes() == before and h.refresh(home) == h.work["tokens"]["refresh_token"]
    assert h.stored()["in_use"] == {"": "main"} and h.account("main")["folder"] == "" and h.account("work")["who"] == ["user-work", "space-work"]
    assert {p.name for p in home.iterdir() if p.is_symlink()} == LINKS and all((home / n).readlink() == h.codex / n for n in LINKS)
    assert not h.auth(home).is_symlink() and home.stat().st_mode & 0o777 == 0o700 and h.auth(home).stat().st_mode & 0o777 == 0o600
    # the same account twice, and a wrong one for a name that exists: one more try, then nothing
    r = h.join("other", login("work"), login("main"), ok=False)
    assert "already here, as work" in r.stdout and "already here, as main" in r.stderr, r
    assert "not work" in h.join("work", login("third"), login("main"), ok=False).stderr
    assert h.refresh(home) == h.work["tokens"]["refresh_token"] and h.auth(h.codex).read_bytes() == before and len(h.stored()["accounts"]) == 2
    # one person in another workspace is another account; the second try counts
    h.join("team", login("work"), login("work", workspace="team"))
    # signed in again: the same home, and a running session finds the new login there
    again = login("work")
    h.join("work", again)
    assert h.of("work") == home and h.refresh(home) == again["tokens"]["refresh_token"]
    assert "did not finish" in h.join("third", None, ok=False).stderr
    assert {p.name for p in h.homes.iterdir() if p.is_dir()} == {home.name, h.of("team").name}, "a home without an account is left"
    out = h.run("list").stdout
    assert "* main" in out and "work@example.test" in out and "Codex" in out, out
    assert "ask your lead" in h.join("x", login("x"), ok=False, LONCA_LANE="one").stderr


def first_account(h):
    """Nobody is signed in: the first account goes into ~/.codex. An API key there is an account too; a login in the keyring is refused."""
    h.auth(h.codex).unlink()
    h.join("solo", h.main)
    assert h.of("solo") == h.codex and h.refresh(h.codex) == h.main["tokens"]["refresh_token"] and "Codex" in h.run("list").stdout
    assert [p for p in h.homes.iterdir() if p.is_dir()] == []
    (h.homes / "state.json").unlink()
    h.auth(h.codex).write_text(json.dumps(login("key", tokens=False)))
    h.join("work", h.work)
    assert h.account("main")["who"] == ["", ""] and "without a ChatGPT account" in h.join("main", h.main, ok=False).stderr
    for store in ("keyring", "auto"):
        (h.codex / "config.toml").write_text(f'cli_auth_credentials_store = "{store}"\n')
        h.called()
        assert store in h.join("third", login("third"), ok=False).stderr and h.called() == []
    (h.codex / "config.toml").write_text('cli_auth_credentials_store = "file"\n')
    h.join("third", login("third"))


def killed(h):
    """A kill before any change to the disk loses no login: the next command works, and no half-made home stays."""
    before = h.auth(h.codex).read_bytes()
    for n in range(1, 200):
        r = h.join("work", h.work, killed=n)
        assert h.auth(h.codex).read_bytes() == before, n
        h.run("list")
        done = r.returncode == 0
        assert done or r.returncode == 9, r
        h.start(SRC / "bin/lane-trust", h.home, "codex")
        named = {a["folder"] for a in h.stored()["accounts"]} - {""} if (h.homes / "state.json").exists() else set()
        if (h.homes / "state.json").exists():
            assert {p.name for p in h.homes.iterdir() if p.is_dir()} == named and not list(h.homes.rglob("*.lonca-tmp-*")), (n, named, sorted(map(str, h.homes.rglob("*"))))
        for folder in named:
            assert h.refresh(h.homes / folder) == h.work["tokens"]["refresh_token"], n
        if done:
            break
        if named:
            h.run("remove", "codex", "work")
    assert done and n > 5, n


def unknown(base):
    """A Codex that hides its environment, beside `killed`. One of the machine changes nothing. One that Lonca sees does not keep what a
    killed `add` left, and `remove` refuses with its number and command."""
    h = Home(base, "unknown", second=False)
    stub = h.home / "hidden/codex"
    stub.parent.mkdir()
    stub.write_text(HIDDEN)
    stub.chmod(0o755)
    p = subprocess.Popen([stub, "resume", "x"], env=h.env, stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "up\n"
        try:
            Path(f"/proc/{p.pid}/environ").read_bytes()
            raise AssertionError("its environment can be read: the test proves nothing")
        except PermissionError:
            pass
        killed(h)
        (h.home / "own.pids").write_text(str(p.pid))
        for n in range(1, 200):
            r = h.join("team", login("team"), killed=n)
            if list(h.homes.glob("*.new")) or r.returncode == 0:
                break
        assert r.returncode == 9 and not list(h.homes.glob("*.new/auth.json")), "no add was killed before its sign-in"
        h.run("use", "codex", "main")
        assert not list(h.homes.glob("*.new")), "what a killed add left stays while an unknown Codex runs"
        work = h.of("work")
        why = h.run("remove", "codex", "work", ok=False).stderr
        assert f"process {p.pid} (" in why and f"{stub} resume x" in why and "quit it first" in why and h.auth(work).exists(), why
    finally:
        p.kill()
        p.wait()
        p.stdout.close()
        h.end()
    h.run("remove", "codex", "work")


def switching(h):
    """`use` changes the home new and resumed lanes get. ~/.codex is named too, and the folder trust goes into its settings."""
    shop = h.project("shop")
    work = h.of("work")
    assert h.given(shop) == str(h.codex)
    assert "running Codex keeps" in h.run("use", "codex", "work").stdout and h.given(shop) == str(work)
    config = (h.codex / "config.toml").read_text()
    assert config.count(f'[projects."{shop}"]\ntrust_level = "trusted"') == 1 and config.startswith('model = "x"') and (work / "config.toml").is_symlink(), config
    # signed out: passed over with the automatic switch, else said
    h.auth(work).rename(h.home / "kept")
    assert "needs sign-in" in h.run("use", "codex", "work", ok=False).stderr and "needs sign-in" in h.run("list").stdout
    h.toml.write_text("account_auto_switch = false\n")
    assert "lonca account add codex work" in h.start(SRC / "bin/lane-trust", shop, "codex", ok=False).stderr
    h.toml.write_text("account_auto_switch = true\n")
    assert h.given(shop) == str(h.codex) and h.stored()["in_use"][""] == "main"
    # somebody runs `codex login` in ~/.codex: that account is `main` from then on
    h.auth(h.codex).write_text(json.dumps(login("new")))
    assert h.given(shop) == str(h.codex) and h.account("main")["who"][0] == "user-new"


def removing(h):
    """`remove` forgets a further account; never ~/.codex, a pinned one, one with a session, or a home with files of its own."""
    shop, home = h.project("shop"), h.of("work")
    before = {p: p.read_bytes() for p in h.codex.rglob("*") if p.is_file()}
    assert "~/.codex itself" in h.run("remove", "codex", "main", ok=False).stderr
    h.at(shop, "pin", "codex", "work")
    assert str(shop) in h.run("remove", "codex", "work", ok=False).stderr
    h.at(shop, "unpin", "codex")
    p = subprocess.Popen(["sleep", "300"], env={**h.env, "CODEX_HOME": str(home)})
    h.processes.append(p)
    assert str(p.pid) in h.run("remove", "codex", "work", ok=False).stderr
    p.kill()
    p.wait()
    (home / "rules").unlink()
    (home / "rules").mkdir()
    assert "rules" in h.run("remove", "codex", "work", ok=False).stderr and "has its own: rules" in h.run("list").stdout
    (home / "rules").rmdir()
    h.run("use", "codex", "work")
    # what only this home has is named, and stays without a yes
    (home / "log").mkdir()
    (home / "memories").mkdir()
    (home / "memories/note.md").write_text("x")
    (home / "state_5.sqlite").write_text("x")
    for answer in (None, "\n", "n\n"):
        r = h.run("remove", "codex", "work", ok=False, answer=answer)
        assert "log/, memories/, state_5.sqlite" in r.stdout and (home / "memories/note.md").exists() and h.refresh(home) == h.work["tokens"]["refresh_token"], r
    out = h.run("remove", "codex", "work", answer="y\n").stdout
    assert "main is in use" in out and not home.exists() and h.stored()["in_use"] == {"": "main"} and len(h.stored()["accounts"]) == 1
    assert {p: p.read_bytes() for p in h.codex.rglob("*") if p.is_file()} == before and [c["argv"] for c in h.called()] == [["login"]], "a logout, or a shared file is gone"


def pinning(h):
    """A pin names homes that exist: no sign-in, no other account, and a list switches inside itself. Claude's pins stay as they are."""
    shop, free = h.project("shop"), h.project("free")
    h.pins.parent.mkdir(parents=True, exist_ok=True)
    h.pins.write_text(json.dumps({"claude": {"pins": {str(free): ["x"]}}}))
    h.join("team", login("team"))
    h.called()
    assert "no Codex account named nobody" in h.at(shop, "pin", "codex", "nobody", ok=False).stderr
    assert "for Claude" in h.at(shop, "pin", "codex", "work", "--move", ok=False).stderr
    h.at(shop, "pin", "codex", "work")
    (shop / "sub").mkdir()
    assert h.called() == [] and h.given(shop) == h.given(shop / "sub") == str(h.of("work")) and h.given(free) == str(h.codex)
    assert json.loads(h.pins.read_text()) == {"claude": {"pins": {str(free): ["x"]}}, "codex": {"pins": {str(shop): ["work"]}}}
    limited(h, "work")
    assert h.given(shop) == str(h.of("work")), "a pinned project left its account"
    h.run("use", "codex", "team")
    assert h.given(shop) == str(h.of("work")) and h.given(free) == str(h.of("team"))
    h.at(shop, "pin", "codex", "work,main")
    assert h.given(shop) == str(h.codex) and h.given(free) == str(h.of("team"))
    assert "not to team" in h.at(shop, "use", "codex", "team", "--project", ok=False).stderr
    h.at(shop, "use", "codex", "work", "--project")
    assert h.given(shop) == str(h.of("work")) and "pinned to main, work" not in h.run("list").stdout and "pinned to work, main" in h.run("list").stdout
    # a pin and another login in ~/.codex: that one is not used for it
    h.at(shop, "pin", "codex", "main")
    h.auth(h.codex).write_text(json.dumps(login("stranger")))
    assert "needs sign-in" in h.start(SRC / "bin/lane-trust", shop, "codex", ok=False).stderr
    h.at(shop, "unpin", "codex")
    assert h.given(shop) == str(h.of("team")) and json.loads(h.pins.read_text())["claude"] == {"pins": {str(free): ["x"]}}
    # pinned on another machine
    h.pins.write_text(json.dumps({"codex": {"pins": {str(shop): ["gone"]}}}))
    assert "lonca account add codex gone" in h.start(SRC / "bin/lane-trust", shop, "codex", ok=False).stderr and "without a sign-in" in h.run("list").stdout
    assert h.given(free) == str(h.of("team"))


def limited(h, name, reset=1999999999):
    state = h.stored()
    next(a for a in state["accounts"] if a["name"] == name)["limit"] = {"at": time.time(), "reset": reset, "window": "primary"}
    (h.homes / "state.json").write_text(json.dumps(state))


def by_hand(h):
    """`lonca account run codex` and a Codex lead start in the project's home."""
    shop = h.project("shop")
    (h.home / "answers").touch()
    h.at(shop, "pin", "codex", "work")
    h.called()
    h.at(shop, "run", "codex", "resume", "x", "--help")
    h.at(h.home, "run", "codex", CODEX_HOME=str(h.home / "omarchys"))
    assert [(c["argv"], c["home"]) for c in h.called()] == [(["resume", "x", "--help"], str(h.of("work"))), ([], str(h.codex))]
    assert "CODEX_API_KEY" in h.at(shop, "run", "codex", ok=False, CODEX_API_KEY="x").stderr and h.called() == []
    (h.home / "lonca").symlink_to(SRC, target_is_directory=True)
    h.start("git", "init", "-q", "-b", "main", folder=shop)
    h.start(SRC / "bin/lonca", "init", "--agents", "codex", shop)
    h.start(SRC / "bin/lonca", "lead", "--new", folder=shop, LONCA_LEAD_CMD="codex")
    assert [c["home"] for c in h.called()] == [str(h.of("work"))]


def without(h):
    """No Codex account in Lonca: nothing is set, so Omarchy or the user decides, and no file is made."""
    assert h.given(h.home) is None and not (h.homes / "state.json").exists() and "Codex" not in h.run("list").stdout
    assert f'[projects."{h.home}"]' in (h.codex / "config.toml").read_text() and h.watch() == []
    (h.home / "answers").touch()
    h.at(h.home, "run", "codex", CODEX_HOME="/omarchys")
    assert [c["home"] for c in h.called()] == ["/omarchys"]


def stopping(h):
    """Which last messages of a rollout are a stop at the account's limit, and until when."""
    full = limit()
    cases = {"stop": full, "weekly": limit(reset=1999999000, window="secondary"), "credits": limit(reset=None),
             "went on": (*full, event("task_started")), "asked": (*full, event("user_message", message="x")), "worked": (full[0], event("task_complete")),
             "other": (full[0], event("task_complete", error={"message": "x", "codex_error_info": "server_overloaded"})), "full only": full[:1]}
    got = json.loads(h.python(f"import json, lonca_stuck as s\nprint(json.dumps({{k: s.codex_stop(v) for k, v in json.loads({json.dumps(json.dumps(cases))}).items()}}))"))
    assert {k: v and v["reset"] for k, v in got.items()} == {"stop": 1999999999, "weekly": 1999999000, "credits": None, "went on": None, "asked": None, "worked": None,
                                                             "other": None, "full only": None} and [k for k, v in got.items() if v] == ["stop", "weekly", "credits"], got


def lane(h, name="one", root="shop", **env):
    """A Codex lane, really started by bin/lane. Returns its record's file."""
    shop = h.home / root
    if not shop.exists():
        h.project(root)
        git = lambda *a: h.start("git", "-c", "user.name=t", "-c", "user.email=t@t", *a, folder=shop)
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "i")
        git("clone", "-q", "--bare", shop, h.home / f"{root}.git")
        git("remote", "add", "origin", h.home / f"{root}.git")
        git("fetch", "-q")
        if not (h.home / "lonca").exists():
            (h.home / "lonca").symlink_to(SRC, target_is_directory=True)
        h.start(SRC / "bin/lonca", "init", "--agents", "codex", shop)
    (h.home / "tmp").mkdir(exist_ok=True)
    brief, result = h.home / "brief.md", h.home / f".cache/ai-runs/{root}/run/{name}.result.md"
    brief.write_text("x")
    h.start(SRC / "bin/lane", shop, name, "codex:implementer", brief, result, "main", folder=shop, TMPDIR=str(h.home / "tmp"), **WAITS, **env)
    return Path(f"{result}.lane.json")


def term_of(h, record):
    """The live terminal of a lane."""
    found = [json.loads(f.read_text()) for f in (h.home / "terms").glob("t*.json")]
    return next(t for t in found if t["labels"].get("lonca.run") == record["temp"])


def log_of(h, record):
    return next(f for f in (h.codex / "sessions").rglob("*.jsonl") if json.loads(f.read_text().splitlines()[0])["payload"]["cwd"] == record["worktree"])


def add_to(log, *entries):
    with open(log, "a") as out:
        out.write("".join(json.dumps(e) + "\n" for e in entries))


def lanes(h):
    """A lane at the limit goes on in the next account's home with the same session; a lane in another state, or on another account, is left."""
    file, other = lane(h), lane(h, "two")
    record = json.loads(file.read_text())
    assert record["seat"] == str(h.codex) and [c["home"] for c in h.called()[1:]] == [str(h.codex)] * 2
    log = log_of(h, record)
    session = json.loads(log.read_text().splitlines()[0])["payload"]["id"]
    # a sub-agent's thread and a `codex exec` in the same folder are not the lane's session
    for source in ({"subagent": {"thread_spawn": {}}}, "exec"):
        name = str(uuid.uuid4())
        (log.parent / f"rollout-{name}.jsonl").write_text(json.dumps({"type": "session_meta", "payload": {"id": name, "cwd": record["worktree"], "source": source}}) + "\n")
    assert h.watch() == [] and h.called() == []
    add_to(log, *limit())
    term = term_of(h, record)
    (h.home / f"terms/{term['address']}.json").write_text(json.dumps({**term, "status": "error"}))   # what hc can say after a failed turn
    (h.home / "slow").touch()
    said = h.watch()
    calls = h.called()
    assert len(calls) == 1 and calls[0]["home"] == str(h.of("work")), (said, calls)
    assert calls[0]["argv"][0] == "resume" and session in calls[0]["argv"] and calls[0]["argv"][-1].endswith(TEXT), calls
    assert "switched Codex from main to work" in said and any("went on in the Codex account work" in line for line in said), said
    assert json.loads(file.read_text())["seat"] == str(h.of("work")) and "limit until" in h.run("list").stdout
    h.later()
    assert h.watch() == [] and h.called() == [] and "limit" not in h.account("work"), "the same stop was handled twice"
    assert json.loads(other.read_text())["seat"] == str(h.codex), "a lane that did not stop was moved"
    # the next account is out too: nothing left, one urgent item; after the reset the lane is told to go on where it is
    soon = int(time.time()) + 6
    time.sleep(1.1)
    add_to(log, *limit(reset=soon))
    said = h.watch()
    assert any("No Codex account left" in line and "the owner was told" in line for line in said), said
    assert h.watch() == [] and h.typed() == [] and h.called() == []
    time.sleep(max(0, soon - time.time()) + 1)
    h.later()
    said = h.watch()
    assert h.typed() == [[term_of(h, json.loads(file.read_text()))["address"], TEXT]] and h.called() == [], said


def pinned_lane(h):
    """A lane of a pinned project waits at the limit; with a list it goes on inside the list. `lane --resume` looks the pin up again."""
    h.join("team", login("team"))
    file = lane(h)
    shop = h.home / "shop"
    h.at(shop, "pin", "codex", "main")
    record = json.loads(file.read_text())
    add_to(log_of(h, record), *limit())
    h.called()
    said = h.watch()
    assert h.called() == [] and any("No Codex account left" in line for line in said) and h.stored()["in_use"][""] == "main", said
    h.at(shop, "pin", "codex", "main,team")
    said = h.watch()
    assert [c["home"] for c in h.called()] == [str(h.of("team"))] and h.stored()["in_use"]["main,team"] == "team", said


def busy(h):
    """A lane that still runs a job is not stopped: its lead is told once, with the commands. From `ps` too, where there is no /proc."""
    lead, *_ = h.session(h.project("lead"), h.home / "elsewhere")
    file = lane(h, HC_TERMINAL_ID=lead)
    record = json.loads(file.read_text())
    add_to(log_of(h, record), *limit())
    term = term_of(h, record)
    job = subprocess.Popen(["sleep", "300"], env={**h.env, "LONCA_LANE_ID": record["lane_id"]})   # what a tool call of the lane left
    h.processes.append(job)
    h.called()
    if not MACOS:   # a process outside the agent's tree is seen in /proc only
        said = h.watch()
        assert h.called() == [] and any("was not continued" in line and "sleep" in line for line in said), said
        told = h.typed()
        assert [t[0] for t in told] == [lead] and f"lane --pause {record['name']}" in told[0][1], told
        assert not any("was not continued" in line for line in h.watch()) and h.typed() == [], "told twice"
        assert Path(f"/proc/{term['foreground']['pid']}").exists() and job.poll() is None
    agent = subprocess.Popen([sys.executable, "-c", """import subprocess, sys, time
subprocess.Popen(["sleep", "60"]); print("helper", flush=True); sys.stdin.readline(); time.sleep(4)
subprocess.Popen(["sleep", "61"]); print("job", flush=True); sys.stdin.readline()"""], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, start_new_session=True)
    try:
        for name, jobs in (("helper", "[]\n"), ("job", "['sleep']\n")):
            assert agent.stdout.readline() == name + "\n"
            got = h.python(f"import lonca_registry as r\nr.lane_containers, r.HELPER_GRACE_S = lambda rec: [], 3\nprint(r.ps_work({{}}, {agent.pid}, shell_tools=False))")
            assert got == jobs, (name, got)
            agent.stdin.write("\n")
            agent.stdin.flush()
    finally:
        os.killpg(agent.pid, signal.SIGKILL)
        agent.wait()


def at_work(h):
    """A lane whose log ends at the limit while hc says that it works is not stopped: at the first look, nor when it began after that look."""
    file = lane(h)
    record = json.loads(file.read_text())
    add_to(log_of(h, record), *limit())
    term = term_of(h, record)
    mark = Path(h.python(f"import json, lonca_registry as r\nprint(r.lane_watch_path(json.load(open({str(file)!r}))))").strip())
    mark.parent.mkdir(parents=True, exist_ok=True)
    h.called()
    for changed, why in (({"status": "working"}, "is working, not idle"), ({"then": [str(mark), "working"]}, "changed while pausing (working)")):
        if not mark.exists():
            mark.write_text("{}")
        (h.home / f"terms/{term['address']}.json").write_text(json.dumps({**term, **changed}))
        r = h.start(SRC / "bin/lane-pause", "pause", "--limit", record["name"], folder=record["repo"], ok=False)
        assert why in r.stderr and not json.loads(mark.read_text()).get("paused"), (why, r.stderr)
        assert Path(f"/proc/{term['foreground']['pid']}").exists() and h.called() == [], "a lane at work was stopped"


def lost(base):
    """No sign-in is deleted because Lonca's list does not name its home: it comes back by its sign-in, or stays and is reported with the
    command that deletes it. Only what a killed `add` left before its sign-in goes."""
    def missing(h, home):
        (h.homes / "state.json").unlink()

    def empty(h, home):
        (h.homes / "state.json").write_text('{"accounts": [], "in_use": {}}')

    def corrupt(h, home):
        (h.homes / "state.json").write_text("")

    def nameless(h, home):
        """Its name is lost too, so nothing says which account it was."""
        (home / "lonca-account.json").unlink(missing_ok=True)
        empty(h, home)

    def unlisted(h, home):
        """Another sign-in of an account that is here."""
        extra = h.homes / "abcd1234"
        extra.mkdir()
        (extra / "auth.json").write_text(json.dumps(login("work")))

    def half(h, home, name="team"):
        """`add` killed after the sign-in, before the list names it."""
        for n in range(1, 200):
            h.run("use", "codex", "main")   # clears what the last try left, so each try has the same steps
            r = h.join(name, login(name), killed=n)
            if json.loads((h.home / "logins.json").read_text()) == []:
                break
        assert r.returncode == 9 and [a["name"] for a in h.stored()["accounts"]] == ["main", "work"], "the add ended"

    def again(h, home):
        """The same for an account that is here."""
        half(h, home, "work")

    def check(lose):
        h = Home(base, f"lost_{lose.__name__}")
        shop, home = h.project("shop"), h.of("work")
        h.at(shop, "pin", "codex", "work")
        lose(h, home)
        report = lambda: h.python("import lonca_doctor as d\nd.codex_accounts_check()")
        logins = lambda: sorted(json.loads(f.read_text())["tokens"]["refresh_token"] for f in h.homes.glob("*/auth.json"))
        before, name = logins(), {half: "team", nameless: "main"}.get(lose, "work")
        shown, told = h.run("list", killed=0).stdout, report()
        r = h.run("use", "codex", name, killed=0)
        if lose is corrupt:   # nothing is guessed; the message says how to go on
            assert r.returncode and logins() == before
            (h.homes / "state.json").rename(h.home / "away")
            shown = told = "takes it back"
            why, r = r.stderr, h.run("use", "codex", name, killed=0)
        assert logins() == before, "a sign-in is gone"
        assert r.returncode == 0 and (lose is nameless or h.given(shop) == str(home)), r
        if lose is corrupt:
            assert "move that file away" in why, why
        if lose in (nameless, unlisted, again):
            kept = home if lose is nameless else next(f.parent for f in h.homes.glob("*/auth.json") if f.parent != home)
            why = "the name of its account is lost" if lose is nameless else "its account is here already, as work"
            line = f"{kept} is kept, but not used: {why}. To delete it: lonca account remove codex {kept.name}"
            assert line in h.run("list").stdout and line in report()
            assert "nobody answered" in h.run("remove", "codex", kept.name, ok=False).stderr and logins() == before
            h.run("remove", "codex", kept.name, answer="y\n")
            assert not kept.exists() and len(logins()) == len(before) - 1
        else:
            assert "takes it back" in shown and "takes it back" in told and f"{name} was not in Lonca's list and is back" in r.stderr, (shown, told, r)
            assert h.account("main")["folder"] == "" and h.of("work") == home and h.stored()["in_use"][""] == name

    failed = {}
    for lose in (missing, empty, corrupt, nameless, unlisted, half, again):
        try:
            check(lose)
        except AssertionError as error:
            failed[lose.__name__] = str(error)[-400:]
    assert not failed, json.dumps(failed, indent=1)


def replacing(h):
    """`main` is pinned and ~/.codex has another login: signing in to `main` again would take it from the Codex that runs on it."""
    h.at(h.project("shop"), "pin", "codex", "main")
    stranger = json.dumps(login("stranger"))
    h.auth(h.codex).write_text(stranger)
    (h.home / "slow").touch()
    h.called()
    p = subprocess.Popen(["codex", "x"], cwd=h.home, env=h.env)   # no CODEX_HOME
    h.processes.append(p)
    for _ in range(100):
        if h.called():
            break
        time.sleep(0.1)
    r = h.join("main", login("main"), ok=False)
    assert str(p.pid) in r.stderr and "quit it first" in r.stderr and h.called() == [] and h.auth(h.codex).read_text() == stranger, r
    p.kill()
    p.wait()
    # started while the sign-in was open
    new = login("main")
    (h.home / "during").write_text(json.dumps(["codex", "x"]))
    r = h.join("main", new, ok=False)
    late = int((h.home / "during.pid").read_text())
    try:
        assert str(late) in r.stderr and h.auth(h.codex).read_text() == stranger, r
    finally:
        os.kill(late, signal.SIGKILL)
    (h.home / "during").unlink()
    for _ in range(100):
        if not Path(f"/proc/{late}").exists():
            break
        time.sleep(0.1)
    assert "is replaced" in h.join("main", new).stdout and h.refresh(h.codex) == new["tokens"]["refresh_token"]


def hidden(h):
    """Codex can hide its environment. Then what Lonca started it with counts, and a Codex nothing is known of may be anyone's."""
    code = """import json, os, subprocess, lonca_codex as c
c.STORE.environment = lambda pid: (_ for _ in ()).throw(OSError())
c.STORE.homes = lambda name: []
state, home = c.load(), c.home_of(c.find(c.load(), "work"))
print(json.dumps([str(PID) in c.users_of(home), str(PID) in c.users_of(c.FIRST)]))"""
    shop = h.project("shop")
    h.at(shop, "pin", "codex", "work")
    (h.home / "slow").touch()
    for command, expected in (([sys.executable, str(SRC / "bin/lonca"), "account", "run", "codex", "x"], [True, False]), (["codex", "x"], [True, True])):
        h.called()
        p = subprocess.Popen(command, cwd=shop, env=h.env)
        h.processes.append(p)
        for _ in range(100):
            if h.called():
                break
            time.sleep(0.1)
        assert json.loads(h.python(code.replace("PID", str(p.pid)))) == expected, command
        p.kill()
        p.wait()


def owners(h):
    """A session the owner started is never restarted: one message with the exact command. Another home, a key and an old stop are not ours."""
    a, b, c, d, e, f = (h.project(n) for n in ("a b", "b", "c", "d", "e", "f"))
    h.session(f, h.codex, *limit(), env={"CODEX_API_KEY": "x"})
    address, session, log = h.session(a, h.codex, *limit())
    h.session(b, h.home / "omarchys", *limit())
    h.session(c, None, event("task_started"))
    h.session(d, h.of("work"), *limit(at=time.time() - 600))   # resumed there: the stop is one of its account before
    h.session(e, None, *limit(), source={"subagent": {"thread_spawn": {}}})
    pid = int(address[1:])
    said = h.watch()
    typed = h.typed()
    assert len(typed) == 1 and typed[0][0] == address, (typed, said)
    assert typed[0][1].endswith(f"cd '{a}' && lonca account run codex resume {session}") and "main" in typed[0][1], typed
    assert Path(f"/proc/{pid}").exists() and "limit" not in h.account("work")
    h.later()
    assert h.watch() == [] and h.typed() == [], "told twice"
    # the account it runs on is in again
    h.run("use", "codex", "main")
    assert h.typed() == [[address, TEXT]]
    add_to(log, event("task_started"))
    h.watch()
    assert h.typed() == []


def off(h):
    """account_auto_switch = false: nothing moves until `use`."""
    h.toml.write_text("account_auto_switch = false\n")
    folder = h.project("a")
    address, session, _ = h.session(folder, h.codex, *limit())
    said = h.watch()
    assert h.typed() == [] and h.stored()["in_use"][""] == "main" and h.account("main")["limit"]["reset"] == 1999999999, said
    h.run("use", "codex", "work")
    assert [t[0] for t in h.typed()] == [address]


def doctors(h):
    """`lonca doctor` names accounts, limits, pins and broken links, and no address."""
    shop = h.project("shop")
    h.at(shop, "pin", "codex", "work")
    limited(h, "main")
    home = h.of("work")
    (home / "prompts").unlink()
    (home / "hooks.json").unlink()
    (home / "hooks.json").write_text("{}")
    report = lambda: h.python("import lonca_doctor as d\nd.codex_accounts_check()\nprint(d.problems)")
    out = report()
    for part in ("Codex main: in use, ~/.codex, at its usage limit until", f"Codex work: waiting, ~/{home.relative_to(h.home)}", "has its own: hooks.json", "gone from", "prompts", f"pinned to work: {shop}"):
        assert part in out, (part, out)
    assert "@" not in out and out.endswith("\n0\n"), out
    h.given(shop)
    assert (home / "prompts").is_symlink() and (home / "hooks.json").read_text() == "{}"
    h.pins.write_text(json.dumps({"codex": {"pins": {str(shop): ["gone"]}}}))
    assert "without" not in report() and "no sign-in on this machine" in report() and report().endswith("\n1\n")
    (h.homes / "state.json").write_text(json.dumps({"in_use": {"": "main"}, "accounts": [{"name": "main", "folder": "../../../x", "who": ["", ""]}]}))
    assert "layout" in report() and "layout" in h.run("remove", "codex", "main", ok=False).stderr


TESTS = (signing_in, first_account, killed, unknown, switching, removing, pinning, by_hand, without, stopping, lanes, pinned_lane, busy, at_work, lost, replacing, hidden, owners, off, doctors)


def main(base):
    if sys.platform != "linux":
        return print("codex-accounts: runs on Linux only, also for macOS (--macos)")

    def one(test):
        if test in (lost, unknown):   # they make their own homes
            return test(base)
        h = Home(base, test.__name__, second=test not in (signing_in, first_account, killed, without))
        try:
            test(h)
        finally:
            h.end()
    only = [globals()[name] for name in sys.argv[1:] if name != "--macos"]
    with ThreadPoolExecutor(4) as pool:
        for test, done in [(test, pool.submit(one, test)) for test in only or TESTS]:
            done.result()
            print(f"codex-accounts: {test.__name__} ok", flush=True)


if __name__ == "__main__":
    lead_shell()
    with temporary_home() as fixture:
        main(fixture)
