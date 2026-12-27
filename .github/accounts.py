#!/usr/bin/env python3
"""`lonca account` for Claude: sign-ins move into ~/.claude and back, a killed move recovers, Omarchy's accounts are left alone.
Throwaway HOME, invented logins made at run time, a fake `claude`. No real login is read. With --macos: the same on a fake Keychain
(fake_mac.py), and what only macOS has."""
import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fake_mac import MACOS, check_argv, code_path, credentials, install, rekey
from fixture_home import temporary_home
from lead_shell import lead_shell

SRC = Path(__file__).resolve().parents[1]
MACHINE = {"mcpOAuth": {"linear": {"accessToken": "machine-mcp"}}, "pluginSecrets": {"p": "machine-plugin"}}
DIALOG = "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"

# `claude auth login`: signs in as the next account of logins.json, in CLAUDE_CONFIG_DIR.
CLAUDE = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
with open(home / "claude.calls", "a") as calls:
    calls.write(json.dumps(dict(argv=sys.argv[1:], browser=os.environ.get("BROWSER"),
                                claude=sorted(k for k in os.environ if k.startswith(("CLAUDE", "ANTHROPIC"))))) + "\\n")
queue = json.loads((home / "logins.json").read_text())
login = queue.pop(0)
(home / "logins.json").write_text(json.dumps(queue))
if login is None:
    sys.exit(1)
seat = Path(os.environ["CLAUDE_CONFIG_DIR"])
sys.path.append({str(SRC / ".github")!r})
from fake_mac import credentials
credentials(seat).write_text(json.dumps(login["credentials"]))
(seat / ".claude.json").write_text(json.dumps(dict(oauthAccount=login["profile"], firstStart=1)))
"""

# Runs bin/lonca and dies, as with SIGKILL, right before the n-th change to the disk.
KILLED = """import os, pathlib, runpy, sys
at, seen = int(os.environ["KILL_AT"]), 0
def counted(real):
    def call(*args, **kwargs):
        global seen
        seen += 1
        if seen == at:
            os._exit(9)
        return real(*args, **kwargs)
    return call
for name in ("replace", "unlink", "mkdir", "rmdir", "rename"):
    setattr(os, name, counted(getattr(os, name)))
import subprocess
start = subprocess.Popen.__init__
keychain = counted(start)
subprocess.Popen.__init__ = lambda self, args, *a, **k: (keychain if args[0] == "/usr/bin/security" and args[1] != "find-generic-password" else start)(self, args, *a, **k)
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(sys.argv[0]))
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def login(name, person=None, organization=None):
    """An invented sign-in; each call makes other tokens."""
    return {"credentials": {"claudeAiOauth": {"accessToken": f"at-{uuid.uuid4().hex}", "refreshToken": f"rt-{uuid.uuid4().hex}",
                                              "expiresAt": 1, "subscriptionType": "max"}, "accountExtra": f"extra-{name}"},
            "profile": {"accountUuid": f"person-{person or name}", "organizationUuid": f"org-{organization or name}",
                        "emailAddress": f"{person or name}@example.test", "organizationName": f"{organization or name} org"}}


class Home:
    def __init__(self, base, name):
        self.home = Path(base).resolve() / name
        self.seat, self.config = self.home / ".claude", self.home / ".claude.json"
        self.root = self.home / ".local/state/lonca/accounts"
        self.toml = self.home / ".config/lonca/config.toml"
        self.seat.mkdir(parents=True)
        (self.home / "stubs").mkdir()
        (self.home / "stubs/claude").write_text(CLAUDE)
        (self.home / "stubs/claude").chmod(0o755)
        (self.home / "stubs/codex").write_text("#!/bin/sh\necho 'the test has no codex' >&2\nexit 97\n")   # never the machine's own
        (self.home / "stubs/codex").chmod(0o755)
        install(self.home)
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC", "LONCA", "HERDR", "XDG_", "OMARCHY", "GIT_"))}
        self.env = dict(keep, HOME=str(self.home), USER="tester", XDG_CONFIG_HOME=str(self.home / ".config"), GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"),
                        GIT_CONFIG_NOSYSTEM="1", **({"PYTHONPATH": code_path(self.home)} if MACOS else {}), LONCA_PLUGIN_LOCK_WAIT="1", PATH=f"{self.home}/stubs:{os.path.dirname(sys.executable)}:/usr/local/bin:/usr/bin:/bin")

    def twin(self, name):
        """A copy of this home, to kill the next command in."""
        other = copy.copy(self)
        other.home = self.home.with_name(name)
        shutil.copytree(self.home, other.home, copy_function=shutil.copy2, symlinks=True)
        for key in ("seat", "config", "root", "toml"):
            setattr(other, key, other.home / getattr(self, key).relative_to(self.home))
        other.env = {k: v.replace(str(self.home), str(other.home)) for k, v in self.env.items()}
        rekey(self.home, other.home)
        return other

    def expire_locks(self):
        """The holder is dead; Claude and Lonca wait until its locks are stale."""
        for lock in self.home.rglob("*.lock"):
            if lock.is_dir():
                os.utime(lock, (0, 0))

    def renew(self):
        """What a session that ran on after a crash does: the token that was in the seat is dead. Returns it."""
        now = self.seated()
        if "claudeAiOauth" not in now:   # signed out: nothing to renew
            return None
        self.login.write_text(json.dumps(renewed(now)))
        return now["claudeAiOauth"]["refreshToken"]

    @property
    def login(self):
        """What is stored for ~/.claude: a file."""
        return credentials(self.seat)

    def waiting(self):
        """{folder: what is stored for it} of the accounts that wait."""
        folders = [f for f in (self.root / "claude").glob("*/") if f.is_dir()]
        return {f: credentials(f) for f in folders if credentials(f).exists()}

    def state(self):
        return json.loads((self.root / "state.json").read_text())["claude"]

    def sign_in(self, one):
        """What `/login` in ~/.claude writes."""
        old = json.loads(self.config.read_text()) if self.config.exists() else {"projects": {"/repo": {"hasTrustDialogAccepted": True}}, "note": "\ud83d"}
        self.config.write_text(json.dumps({**old, "oauthAccount": one["profile"]}))
        self.login.write_text(json.dumps({**one["credentials"], **MACHINE}))
        self.login.chmod(0o600)

    def run(self, *args, ok=True, killed=None, answer=None, **env):
        command = [sys.executable, "-c", KILLED] if killed is not None else [sys.executable]
        r = subprocess.run([*command, SRC / "bin/lonca", "account", *args], cwd=self.home, input=answer, capture_output=True, text=True, timeout=60,
                           env={**self.env, "KILL_AT": str(killed or 0), **env})
        assert "Traceback" not in r.stderr, r.stderr
        assert not any(t in r.stdout + r.stderr for t in ("at-", "rt-")), "a token was printed"
        if killed is None:
            assert (r.returncode == 0) == ok, (args, r.returncode, r.stdout, r.stderr)
        return r

    def python(self, code):
        r = subprocess.run([sys.executable, "-c", code], cwd=self.home, env={**self.env, "PYTHONPATH": code_path(self.home, SRC / "bin")}, capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def add(self, name, *logins, **kw):
        (self.home / "logins.json").write_text(json.dumps(list(logins)))
        return self.run("add", "claude", name, **kw)

    def calls(self):
        file = self.home / "claude.calls"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def seated(self):
        return json.loads(self.login.read_text()) if self.login.exists() else {}

    def parked(self):
        """The refresh tokens that wait outside the seat."""
        return sorted(json.loads(f.read_text())["claudeAiOauth"]["refreshToken"] for f in self.waiting().values())

    def person(self):
        return json.loads(self.config.read_text())["oauthAccount"]["accountUuid"]

    def snapshot(self):
        return {str(p.relative_to(self.home)): (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
                for p in self.home.rglob("*") if p.is_file() and "stubs" not in p.parts and p.name not in ("security.calls", "slept")}

    def agree(self, who, **parked):
        """The seat holds this login and its profile, every other login is parked once, and the machine's own keys never moved."""
        seated = self.seated()
        assert {k: v for k, v in seated.items() if k not in MACHINE} == who["credentials"], "the seat holds another login"
        assert {k: seated.get(k) for k in MACHINE} == MACHINE, "the machine's keys moved"
        config = json.loads(self.config.read_text())
        assert config["oauthAccount"] == who["profile"], config["oauthAccount"]
        assert config["projects"] == {"/repo": {"hasTrustDialogAccepted": True}} and config["note"] == "\ud83d"
        assert self.parked() == sorted(rt(p) for p in parked.values()), "a login is lost or exists twice"
        self.private()

    def private(self):
        """No login readable by others, none in a leftover file, none in the state, no lock left."""
        check_argv(self.home)
        for path in [*self.root.rglob("*"), *self.home.glob(".claude*"), *self.seat.iterdir()]:
            if path.is_symlink():   # a pinned seat's link to what it shares with ~/.claude
                continue
            assert not path.name.endswith(".lock") or path.is_file() or path.name == "settings.json.lock", f"lock left: {path}"   # that one: stale, taken over by its next user
            if path.is_dir():
                assert self.root not in path.parents or path.stat().st_mode & 0o777 == 0o700, path
            elif "rt-" in path.read_text():
                assert not MACOS and path.name == ".credentials.json" and path.stat().st_mode & 0o777 == 0o600, f"{path} holds a login"


def rt(one):
    return one["credentials"]["claudeAiOauth"]["refreshToken"]


def renewed(credentials):
    """The same sign-in after Claude renewed it: the old refresh token is dead."""
    return {**credentials, "claudeAiOauth": {**credentials["claudeAiOauth"], "accessToken": f"at-{uuid.uuid4().hex}", "refreshToken": f"rt-{uuid.uuid4().hex}"}}


def two(base, name):
    h, main, work = Home(base, name), login("main"), login("work")
    h.sign_in(main)
    out = h.add("work", work).stdout
    return h, main, work, out


def switching(base):
    h, main, work, out = two(base, "switching")
    # the new sign-in waits; the login that was there is "main" and stays in use
    h.agree(main, work=work)
    call = h.calls()[0]
    assert call["argv"][:2] == ["auth", "login"] and call["claude"] == ["CLAUDE_CONFIG_DIR"], call
    assert "private window" in out and call["browser"] not in (None, "", "xdg-open"), "the normal browser would reuse the account it knows"
    assert "automatic switch is on" in out and "later" not in out and "account_auto_switch = false" in out and DIALOG in out and "restart" in out, out
    assert json.loads((h.seat / "settings.json").read_text()) == {"env": {DIALOG: "1"}}
    assert h.toml.read_text() == "account_auto_switch = true\n"

    listed = h.run("list").stdout
    assert "main@example.test" in listed and "work@example.test" in listed, listed
    assert [line.startswith("* ") for line in listed.splitlines() if "@example.test" in line] == [True, False], listed

    out = h.run("use", "claude", "work").stdout
    assert "next message" in out, out
    h.agree(work, main=main)
    assert "already" in h.run("use", "claude", "work").stdout
    # Claude renews a login in the seat: the renewed one is what is parked
    fresh = {**work, "credentials": renewed(work["credentials"])}
    h.sign_in(fresh)
    h.run("use", "claude", "main")
    h.agree(main, work=fresh)

    assert "nobody" in h.run("use", "claude", "nobody", ok=False).stderr
    h.agree(main, work=fresh)
    # a session that runs in the parked folder keeps its login
    folder = next(iter(h.waiting()))
    process = subprocess.Popen(["sleep", "60"], env={**h.env, "CLAUDE_CONFIG_DIR": str(folder)})
    try:
        time.sleep(0.2)
        assert str(process.pid) in h.run("use", "claude", "work", ok=False).stderr
    finally:
        process.kill()
        process.wait()
    h.agree(main, work=fresh)

    # a lane may look, and changes nothing
    before = h.snapshot()
    assert "lead" in h.run("use", "claude", "work", ok=False, LONCA_LANE="x").stderr
    h.run("list", LONCA_LANE="x")
    assert h.snapshot() == before


def adding(base):
    h, main, work, _ = two(base, "adding")
    # the browser reused an account Lonca has: that sign-in is dropped and one more is asked for
    other = login("other")
    out = h.add("other", login("work"), other).stdout
    assert "work" in out and "once more" in out and len(h.calls()) == 3, out
    h.agree(main, work=work, other=other)
    r = h.add("again", login("main"), login("main"), ok=False)
    assert "main" in r.stderr
    h.agree(main, work=work, other=other)
    # one person in two organisations has two accounts
    team = login("team", person="work", organization="team")
    h.add("team", team)
    h.agree(main, work=work, other=other, team=team)
    # a sign-in that did not finish leaves nothing
    before = sorted(p.name for p in (h.root / "claude").iterdir())
    h.add("late", None, ok=False)
    assert before == sorted(p.name for p in (h.root / "claude").iterdir())
    assert h.add("Bad,name", ok=False).stderr and h.add("main2/..", ok=False).stderr

    # an existing name signs in to that account again, waiting or in use, and takes no other account
    again = login("work")
    h.add("work", again)
    h.agree(main, work=again, other=other, team=team)
    now = login("main")
    h.add("main", now)
    h.agree(now, work=again, other=other, team=team)
    h.add("work", login("other"), login("other"), ok=False)
    h.agree(now, work=again, other=other, team=team)

    # `/login` in the seat: Lonca takes it as it is
    byhand = login("fifth")
    h.sign_in(byhand)
    h.run("use", "claude", "work")
    h.agree(again, fifth=byhand, other=other, team=team)
    listed = h.run("list").stdout
    assert "fifth@example.test" in listed and "needs sign-in" in next(l for l in listed.splitlines() if " main " in l), listed
    known = login("other")
    h.sign_in(known)
    h.run("use", "claude", "team")
    h.agree(team, other=known, fifth=byhand)

    # the settings: the user's own values and comments stay
    h, main, work = Home(base, "settings"), login("main"), login("work")
    h.sign_in(main)
    (h.seat / "settings.json").write_text('{"model": "opus", "env": {"A": "é"}}')
    h.toml.parent.mkdir(parents=True)
    h.toml.write_text("# mine\naccount_auto_switch = false\n[x]\n")
    out = h.add("work", work).stdout
    assert json.loads((h.seat / "settings.json").read_text()) == {"model": "opus", "env": {"A": "é", DIALOG: "1"}}
    assert h.toml.read_text() == "# mine\naccount_auto_switch = false\n[x]\n" and "is off" in out, out
    h.toml.write_text("# mine\n[x]\na = 1\n")
    (h.seat / "settings.json").write_text('{ // mine\n"env": {}}')
    r = h.add("third", login("third"))
    assert (h.seat / "settings.json").read_text() == '{ // mine\n"env": {}}' and "by hand" in r.stderr
    assert h.toml.read_text() == "account_auto_switch = true\n# mine\n[x]\na = 1\n"

    # nothing was signed in: the first account goes into use at once
    h, only = Home(base, "first"), login("only")
    out = h.add("only", only).stdout
    assert h.seated() == only["credentials"] and h.person() == "person-only" and h.parked() == []
    assert "account_auto_switch" not in out and not h.toml.exists(), "there is nothing to switch to yet"


def removing(base):
    h, main, work, _ = two(base, "removing")
    h.run("remove", "claude", "main")
    h.agree(work)
    assert [p.name for p in (h.root / "claude").iterdir()] == [json.loads((h.root / "state.json").read_text())["claude"]["accounts"][0]["folder"]]
    assert "only" in h.run("remove", "claude", "work", ok=False).stderr
    h.agree(work)
    h.add("other", login("other"))
    h.run("remove", "claude", "other")
    h.agree(work)
    assert all(c["argv"][:2] == ["auth", "login"] for c in h.calls()), "a logout would revoke the login"


def refusing(base):
    """What cannot be read or locked stops the move, and nothing changes."""
    h, main, work, _ = two(base, "refusing")

    def refused(word):
        before = h.snapshot()
        assert word in (error := h.run("use", "claude", "work", ok=False).stderr), error
        assert h.snapshot() == before

    good = h.config.read_bytes()
    h.config.write_bytes(good[:-1])
    refused(".claude.json")
    h.config.write_bytes(good)
    login_file = h.login
    good = login_file.read_bytes()
    for layout in ({"claudeAiOauth": {"sealed": "x"}}, {"claudeAiOauth2": {"accessToken": "x"}, **MACHINE}, []):
        login_file.write_text(json.dumps(layout))
        refused("layout")
    login_file.write_bytes(good)
    for lock in (h.seat / ".oauth_refresh.lock", h.home / ".claude.lock", h.seat / ".storage-write.lock", h.home / ".claude.json.lock"):
        lock.mkdir()
        refused("lock")
        lock.rmdir()
    h.agree(main, work=work)

    before = h.snapshot()
    for command in ("use", "remove"):   # a Claude account is none of Codex's
        assert "no Codex account named work" in h.run(command, "codex", "work", ok=False).stderr
    assert h.snapshot() == before


def together(base):
    """Two switches at once: one moves, the other finds it done."""
    h, main, work, _ = two(base, "together")
    started = [subprocess.Popen([sys.executable, SRC / "bin/lonca", "account", "use", "claude", "work"], env={**h.env, "LONCA_PLUGIN_LOCK_WAIT": "30"},
                                cwd=h.home, stdout=subprocess.PIPE, text=True) for _ in range(4)]
    out = [p.communicate(timeout=60)[0] for p in started]
    assert not any(p.returncode for p in started) and sum("already" in o for o in out) == 3, out
    h.agree(work, main=main)


def settle(h, first, second):
    """An unsure switch: either login can be the only living one, so both accounts sign in again, in any order, before one is replaced."""
    needs = lambda: [line.split()[0] for line in h.run("list").stdout.splitlines() if "@example.test" in line and "sign in again" in line]
    said = h.run("use", "claude", first, ok=False).stderr
    assert "add claude main" in said and "add claude work" in said and sorted(needs()) == ["main", "work"], said
    seat, fresh = h.seated(), {first: login(first), second: login(second)}
    out = h.add(first, fresh[first]).stdout
    assert h.seated() == seat and rt(fresh[first]) in h.parked() and len(h.parked()) == 2, "a login that may be the only living one is gone"
    assert f"add claude {second}" in out and needs() == [second], out
    assert f"add claude {second}" in h.run("use", "claude", first, ok=False).stderr
    h.add(second, fresh[second])
    h.agree(fresh["work"], main=fresh["main"])   # the switch the user asked for is done
    assert needs() == []


def undecided(first, name, holds="work"):
    """A switch from main to work, cut off right before or after the seat was written, and a renewal since."""
    for step in range(1, 200):
        h = first.twin(f"{name}-{step}")
        assert h.run("use", "claude", "work", killed=step).returncode == 9
        h.expire_locks()
        journal = h.state()["journal"]
        if journal and journal["step"] == 1 and h.person() == "person-main" and (h.seated()["accountExtra"] == f"extra-{holds}"):
            h.renew()
            assert "sign in" in h.run("use", "claude", "work", ok=False).stderr
            return h
    raise AssertionError("no such step")


def strangers(base):
    """`/login` as a third account while a switch waits to be settled: that login is kept, whenever it comes."""
    first, main, work, _ = two(base, "strangers")
    unsure = undecided(first, "strangers-unsure")
    h, third = unsure.twin("strangers-settle"), login("third")
    h.sign_in(third)
    h.add("main", main := login("main"))
    out = h.add("work", work := login("work")).stdout
    h.agree(work, main=main, third=third)
    assert "third@example.test" in out and "waits as third" in out, out
    # the accounts sign in again in the other order
    h, third = unsure.twin("strangers-known"), login("third")
    h.sign_in(third)
    h.add("work", work := login("work"))
    h.add("main", main := login("main"))
    h.agree(work, main=main, third=third)
    # after a settling move was cut off, at any point
    start = unsure.twin("strangers-start")
    start.add("main", main := login("main"))
    for step in range(1, 200):
        h, work, third = start.twin(f"strangers-{step}"), login("work"), login("third")
        if h.add("work", work, killed=step).returncode == 0:
            break
        h.expire_locks()
        written = rt(work) == h.seated().get("claudeAiOauth", {}).get("refreshToken")   # then `/login` itself can replace its only copy
        h.sign_in(third)
        r = h.run("use", "claude", "main", killed=0)
        if r.returncode:
            assert h.state()["journal"]["unsure"] == ["work"], (step, r.stderr)
            h.add("work", work := login("work"))
            h.run("use", "claude", "main")
        everyone = [h.seated()["claudeAiOauth"]["refreshToken"], *h.parked()]
        assert rt(third) in everyone and rt(main) in everyone and len(everyone) in ((2, 3) if written else (3,)), (step, r.stderr)
        h.private()
    else:
        raise AssertionError("add never ended")
    # the same for a repair of the account in use
    for step in range(1, 200):
        h, third = first.twin(f"strangers-repair-{step}"), login("third")
        if h.add("main", login("main"), killed=step).returncode == 0:
            break
        h.expire_locks()
        h.sign_in(third)
        h.run("use", "claude", "work")
        assert rt(third) in h.parked() and h.person() == "person-work", step


def forgetting(base):
    """An account that cannot sign in any more is forgotten; the login in use never is."""
    first, main, work, _ = two(base, "forgetting")
    h = first.twin("forgetting-plain")
    before = h.snapshot()
    assert "in use" in h.run("forget", "main", "--yes", ok=False).stderr
    assert "nobody" in h.run("forget", "nobody", "--yes", ok=False).stderr
    assert "lead" in h.run("forget", "work", "--yes", ok=False, LONCA_LANE="x").stderr
    assert "--yes" in h.run("forget", "work", ok=False, answer="").stderr
    asked = h.run("forget", "work", ok=False, answer="n\n").stdout
    assert "keeps its login" in asked and "into use" not in asked and h.snapshot() == before, asked
    h.run("forget", "work", answer="y\n")
    h.agree(main)
    # both unsure windows, either account, before and after the other one signed in again
    for holds in ("main", "work"):
        unsure = undecided(first, f"forgetting-from-{holds}", holds)
        assert "account forget" in unsure.run("list").stdout
        for lost, stays in (("main", "work"), ("work", "main")):
            for early in (False, True):
                h, fresh = unsure.twin(f"forgetting-{holds}-{lost}-{early}"), login(stays)
                if early:
                    h.add(stays, fresh)
                seat, before = h.seated(), h.snapshot()
                asked = h.run("forget", lost, ok=False, answer="n\n").stdout
                warning = f"the switch is unsure and {stays} has signed in again: forgetting {lost} puts {stays} into use and drops {lost}'s login"
                assert (warning in asked) == early and ("keeps its login" in asked) != early and h.snapshot() == before, asked
                h.run("forget", lost, "--yes")
                if not early:
                    assert h.seated() == seat and f"add claude {stays}" in h.run("use", "claude", stays, ok=False).stderr
                    assert "sign in" in h.run("forget", stays, "--yes", ok=False).stderr
                    h.add(stays, fresh)
                h.agree(fresh)
                assert [a["name"] for a in h.state()["accounts"]] == [stays] and h.state()["journal"] is None
        # killed on the way, with a renewal: nobody is asked in vain and no dead login is kept
        start, fresh = unsure.twin(f"forgetting-{holds}-start"), login("work")
        start.add("work", fresh)
        for step in range(1, 200):
            h = start.twin(f"forgetting-{holds}-{step}")
            if h.run("forget", "main", "--yes", killed=step).returncode == 0:
                break
            h.expire_locks()
            dead = h.renew()
            if [a["name"] for a in h.state()["accounts"]] == ["work"]:
                assert "already" in h.run("use", "claude", "work").stdout, step
            else:
                h.run("forget", "main", "--yes")
            assert h.parked() == [] and h.person() == "person-work" and dead != h.seated()["claudeAiOauth"]["refreshToken"], step
            h.private()
    # Omarchy's ~/.claude stays as it is
    h = first.twin("forgetting-omarchy")
    registry = h.home / ".local/state/omarchy/agents/accounts/claude.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"accounts": [{"id": "a", "primary": True}, {"id": "b"}]}))
    before = h.seated(), h.config.read_bytes()
    h.run("forget", "work", "--yes")
    assert (h.seated(), h.config.read_bytes()) == before and h.parked() == []


def repairing(base):
    """`add` of an account that is there, killed before each change, with and without a renewal: no dead login is kept, none is asked for in vain."""
    first, main, work, _ = two(base, "repairing")
    # an unsure switch in which main has signed in again: the last sign-in replaces the seat's login
    unsure = undecided(first, "repairing-from")
    unsure.add("main", login("main"))
    for start, name in ((first, "main"), (unsure, "work")):
        for renews in (False, True):
            for step in range(1, 200):
                h, fresh = start.twin(f"repairing-{name}-{renews}-{step}"), login(name)
                r = h.add(name, fresh, killed=step)
                if r.returncode == 0:
                    break
                h.expire_locks()
                dead = h.renew() if renews else None
                r = h.run("use", "claude", "main", killed=0)
                if name == "main":
                    assert r.returncode == 0, (step, r.stderr)
                    assert len(h.parked()) == 1 and h.state()["seated"] == "main", step
                    if not renews and rt(fresh) not in h.seated()["claudeAiOauth"]["refreshToken"]:
                        assert h.seated()["claudeAiOauth"] == main["credentials"]["claudeAiOauth"], step
                elif r.returncode:   # killed before the sign-in was recorded; one that was recorded is not asked for again
                    assert h.state()["journal"]["unsure"] == ["work"], (step, r.stderr)
                    h.add("work", login("work"))
                    h.run("use", "claude", "main")
                assert dead not in [h.seated()["claudeAiOauth"]["refreshToken"], *h.parked()], f"step {step}: a dead login is kept as a good one"
                assert len(h.parked()) == 1
                h.private()
            else:
                raise AssertionError("add never ended")
            assert step > 8, step


def damaged(base):
    """A state.json Lonca did not write like this: every command and lane-watch refuse it, and nothing outside its folders is deleted."""
    h, main, work, _ = two(base, "damaged")
    file, good = h.root / "state.json", None
    good = file.read_text()
    outside = h.home / "outside"
    outside.mkdir()
    (outside / "keep").write_text("x")
    (h.root / "claude/linked00").symlink_to(outside)
    watch = lambda: subprocess.run([sys.executable, "-c", "import lonca_accounts; print(lonca_accounts.finish_unfinished())"], cwd=h.home,
                                   env={**h.env, "PYTHONPATH": code_path(h.home, SRC / "bin")}, capture_output=True, text=True)

    def changed(change):
        data = json.loads(good)
        change(data["claude"])
        return data

    move = {"from": "main", "to": "work", "step": 0, "discard": None, "unsure": [], "who": []}
    folder = lambda value: changed(lambda c: c["accounts"][1].update(folder=value))
    for data in ([], {"claude": []}, {"claude": {"journal": move}}, changed(lambda c: c.update(journal={**move, "to": "gone"})),
                 changed(lambda c: c.update(journal={**move, "from": "gone"})), changed(lambda c: c.update(journal={"to": "work"})),
                 changed(lambda c: c.update(accounts=["main"])), changed(lambda c: c.pop("seated")), changed(lambda c: c["accounts"][1].pop("who")),
                 folder(""), folder("."), folder(".."), folder("../claude"), folder(str(outside)), folder("linked00"), folder(None),
                 folder(json.loads(good)["claude"]["accounts"][0]["folder"])):
        file.write_text(json.dumps(data))
        before = h.snapshot()
        for command in (("remove", "claude", "work"), ("use", "claude", "work"), ("list",), ("add", "claude", "work")):
            assert "state.json" in h.run(*command, ok=False).stderr, (command, data)
        r = watch()
        assert r.returncode == 0 and "Traceback" not in r.stderr and ("state.json" in r.stdout), (data, r.stdout, r.stderr)
        assert h.snapshot() == before, data
    file.write_text(good)
    assert (outside / "keep").exists()
    assert watch().stdout == "None\n"
    (h.root / "claude/linked00").unlink()

    # an error without a text has a name in the log
    r = subprocess.run([sys.executable, "-c", "import lonca_accounts as a\ndef load(*_): raise AssertionError\na.load = load\nprint(a.finish_unfinished())"],
                       cwd=h.home, env={**h.env, "PYTHONPATH": code_path(h.home, SRC / "bin")}, capture_output=True, text=True)
    assert "AssertionError" in r.stdout, r.stdout

    # an unfinished file of a killed command goes; a person's own copy beside it stays, whatever date it ends in
    account = next(f for f in (h.root / "claude").iterdir() if f.is_dir())
    left = [h.root / "state.json.lonca-tmp-ab_12xyz", account / ".credentials.json.lonca-tmp-ab_12xyz"]
    own = [h.root / "state.json.lonca-20261225", account / ".credentials.json.lonca-20261225", account / ".claude.json.lonca-20261225"]
    for path in (*left, *own):
        path.write_text("{}")
    h.run("use", "claude", "main")
    assert [p.name for p in left if p.exists()] == [] and [p for p in own if not p.exists()] == [], "swept the wrong files"
    for path in own:
        path.unlink()

    # a file that only looks like a lock stops nothing and stays; so does a lock folder with something in it
    stray, full = h.root / "claude/notes.lock", h.root / "claude/gone.lock"
    stray.write_text("mine")
    full.mkdir()
    (full / "x").write_text("mine")
    r = h.run("use", "claude", "main")
    assert "notes.lock" in r.stderr and "gone.lock" in r.stderr and stray.read_text() == (full / "x").read_text() == "mine"
    stray.unlink()
    shutil.rmtree(full)

    # an account folder deleted by hand: that account signs in again, the others go on
    [(gone, stored)] = h.waiting().items()
    stored.unlink()
    shutil.rmtree(gone)
    assert "not signed in" in h.run("use", "claude", "work", ok=False).stderr
    again = login("work")
    h.add("work", again)
    h.agree(main, work=again)

    # an account that came by `/login` counts: the other one can go
    h, only, byhand = Home(base, "counting"), login("only"), login("byhand")
    h.sign_in(only)
    h.add("only2", login("only"), login("only"), ok=False)   # takes "main" and adds nothing
    h.sign_in(byhand)
    h.run("remove", "claude", "main")
    h.agree(byhand)


def releasing(base):
    """One lock that cannot be released does not keep the others."""
    folder = Path(base) / "releasing"
    folder.mkdir()
    code = """import os, sys
from lonca_plugins import claude_locks
names = [os.path.join(sys.argv[1], n) for n in ("a.lock", "b.lock", "c.lock")]
try:
    with claude_locks([(n, 10) for n in names]):
        open(os.path.join(names[1], "x"), "w").close()
        raise ValueError("the real error")
except ValueError as error:
    print(error, [os.path.exists(n) for n in names])
"""
    r = subprocess.run([sys.executable, "-c", code, folder], env={**os.environ, "PYTHONPATH": str(SRC / "bin")}, capture_output=True, text=True)
    assert r.stdout == "the real error [False, True, False]\n" and "b.lock" in r.stderr, (r.stdout, r.stderr)


def killed(base):
    """Killed before each change to the disk, with and without a renewal by Claude before the next command."""
    first, *logins, _ = two(base, "killed")
    ends = {"plain": set(), "renewed": set(), "renewed, then add": set()}
    for how in ends:
        for step in range(1, 200):
            h, main, work = first.twin(f"killed-{how}-{step}"), *copy.deepcopy(logins)
            r = h.run("use", "claude", "work", killed=step)
            if r.returncode == 0:
                break
            assert r.returncode == 9, r.stderr
            h.expire_locks()
            if how != "plain":
                # what a session that ran on after the crash does; `main` and `work` below are then the living sign-ins
                now = h.seated()
                one = work if rt(work) == now["claudeAiOauth"]["refreshToken"] else main
                one["credentials"] = renewed(one["credentials"])
                h.login.write_text(json.dumps({**now, **one["credentials"]}))
                now_token = rt(one)
            if how == "renewed, then add":   # the command that settles it can also be the first one after the crash
                before = h.seated()
                r = h.add("main", again := login("main"))
                if "One more sign-in" in r.stdout:
                    assert h.seated() == before and rt(again) in h.parked()
                    h.add("work", work := login("work"))
                    h.agree(work, main=again)
                    ends[how].add("settled at once")
                else:
                    h.run("use", "claude", "main")
                    h.agree(again, work=work)
                    ends[how].add("recovered")
                continue
            r = h.run("use", "claude", "main", **({} if how == "plain" else {"killed": 0}))
            if r.returncode == 0:
                h.agree(main, work=work)
                h.run("use", "claude", "work")
                h.agree(work, main=main)
                ends[how].add("recovered")
                continue
            # Claude renewed and nobody can tell whose login the seat holds: nothing is deleted
            assert "sign in" in r.stderr and h.seated()["claudeAiOauth"]["refreshToken"] == now_token, r.stderr
            assert len(h.parked()) == 2 and "sign in" in h.run("list").stdout
            before = h.snapshot()
            h.run("remove", "claude", "work", ok=False)
            assert h.snapshot() == before
            settle(h, *(("work", "main") if step % 2 else ("main", "work")))
            ends[how].add("asked")
        else:
            raise AssertionError("the move never ended")
        assert step > 8, f"only {step} steps were tried"
    assert ends == {"plain": {"recovered"}, "renewed": {"recovered", "asked"}, "renewed, then add": {"recovered", "settled at once"}}, ends

    # lane-watch finishes one too, without a command from the user
    main, work = logins
    for step in range(1, 200):
        h = first.twin(f"killed-watch-{step}")
        assert h.run("use", "claude", "work", killed=step).returncode == 9
        if rt(work) == h.seated()["claudeAiOauth"]["refreshToken"]:
            break
    h.expire_locks()
    subprocess.run([sys.executable, "-c", "import lonca_accounts; print(lonca_accounts.finish_unfinished())"], env={**h.env, "PYTHONPATH": code_path(h.home, SRC / "bin")}, check=True, capture_output=True)
    h.agree(work, main=main)

    # a killed `add` leaves no login behind once another command ran
    for step in range(1, 200):
        h, main, work = Home(base, f"killed-add-{step}"), login("main"), login("work")
        h.sign_in(main)
        r = h.add("work", work, killed=step)
        h.expire_locks()
        if r.returncode == 0:
            break
        h.add("third", third := login("third"))
        named = {a["name"] for a in json.loads((h.root / "state.json").read_text())["claude"]["accounts"]}
        h.agree(main, third=third, **({"work": work} if "work" in named else {}))
    else:
        raise AssertionError("add never ended")


def omarchy(base):
    """Omarchy has several accounts: ~/.claude is its own."""
    h, main, work = Home(base, "omarchy"), login("main"), login("work")
    h.sign_in(main)
    registry = h.home / ".local/state/omarchy/agents/accounts/claude.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"accounts": [{"id": "main", "primary": True}, {"id": "side"}]}))
    mine = lambda: h.login.read_bytes() + h.config.read_bytes() + registry.read_bytes()
    before = mine()
    out = h.add("work", work).stdout
    assert "Omarchy" in out and "only for pinned projects" in out and "account_auto_switch = false" in out and "account use" not in out and mine() == before and h.parked() == [rt(work)], out
    assert [a["name"] for a in json.loads((h.root / "state.json").read_text())["claude"]["accounts"]] == ["work"], "no main is taken"
    assert json.loads((h.seat / "settings.json").read_text())["env"][DIALOG] == "1"
    same = login("main")   # one more sign-in of an account Omarchy uses too
    assert "account use" not in h.add("mine", same).stdout
    assert "Omarchy" in h.run("use", "claude", "work", ok=False).stderr
    assert "Omarchy" in h.run("list").stdout
    assert mine() == before and h.parked() == sorted([rt(work), rt(same)])
    h.run("remove", "claude", "mine")
    h.run("remove", "claude", "work")
    assert mine() == before and h.parked() == []
    registry.write_text("{")   # a registry nobody can read is not taken for "no accounts"
    assert "Omarchy" in h.run("use", "claude", "work", ok=False).stderr and "Omarchy" in h.run("list").stdout

    # it came later, also in the middle of a move
    h, main, work, _ = two(base, "omarchy-later")
    registry = h.home / ".local/state/omarchy/agents/accounts/claude.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"accounts": [{"id": "main", "primary": True}]}))
    h.run("use", "claude", "work")
    h.agree(work, main=main)
    for step in range(1, 200):
        assert h.run("use", "claude", "main", killed=step).returncode == 9
        h.expire_locks()
        if json.loads((h.root / "state.json").read_text())["claude"]["journal"]:
            break
    registry.write_text(json.dumps({"accounts": [{"id": "main", "primary": True}, {"id": "side"}]}))
    before = mine()
    for command in (("use", "claude", "main"), ("remove", "claude", "main"), ("remove", "claude", "work")):
        assert "Omarchy" in h.run(*command, ok=False).stderr
    assert mine() == before


def keychain(base):
    """What only macOS has: the item's names, the file Claude leaves, a locked Keychain, the length of a line, a move between seats that was cut off."""
    first, main, work, _ = two(base, "keychain")
    items = lambda h: {p.name for p in (h.home / "keychain").iterdir()}
    file = first.seat / ".credentials.json"
    folder = next(iter(first.waiting()))
    assert items(first) == {"Claude Code-credentials", f"Claude Code-credentials-{hashlib.sha256(str(folder).encode()).hexdigest()[:8]}"}
    assert not [*first.home.rglob(".credentials.json")]
    storage = lambda h: h.run("list").stdout + h.python("import lonca_doctor as d\nd.accounts_check()\nprint(d.problems)")

    # the file Claude left beside the item: its login goes at the next switch, its machine keys stay
    h, old = first.twin("keychain-leftover"), login("main")
    file = h.seat / ".credentials.json"
    file.write_text(json.dumps({**old["credentials"], "mcpOAuth": {"file": "own"}}))
    assert storage(h).count("still holds an old sign-in beside") == 2
    h.run("use", "claude", "work")
    h.agree(work, main=main)
    assert json.loads(file.read_text()) == {"mcpOAuth": {"file": "own"}} and "old sign-in" not in storage(h)
    # only the file: Claude uses it, so that login is the one that moves, and the new item gets the machine's keys
    h = first.twin("keychain-file")
    file = h.seat / ".credentials.json"
    h.login.rename(file)
    assert storage(h).count("not in the Keychain: it was locked") == 2
    h.run("use", "claude", "work")
    h.agree(work, main=main)
    assert json.loads(file.read_text()) == MACHINE
    # signed out there: the old login in the file does not come back into use
    h = first.twin("keychain-out")
    file = h.seat / ".credentials.json"
    file.write_text(json.dumps(old["credentials"]))
    h.python("import lonca_logins as l\nl.STORE.put(l.SEAT, {})")
    assert h.seated() == MACHINE and not file.exists()

    # locked: told with the way out, nothing changes, nothing goes to a file; list and doctor still answer
    h = first.twin("keychain-locked")
    (h.home / "keychain.locked").touch()
    before = h.snapshot()
    for command in (("use", "claude", "work"), ("remove", "claude", "work"), ("add", "claude", "third")):
        assert "security unlock-keychain" in h.run(*command, ok=False).stderr
    told = storage(h)
    assert h.snapshot() == before and told.count("security unlock-keychain") == 3 and told.endswith("\n1\n") and "main@example.test" in told, told
    assert "not checked, the Keychain is locked" in told and "is missing" not in told, told
    (h.home / "keychain.locked").unlink()
    (h.home / "keychain.asks").touch()   # a window asks for the password and nobody is there
    started = time.monotonic()
    assert "security unlock-keychain" in h.run("use", "claude", "work", ok=False).stderr and time.monotonic() - started < 20
    # it was locked while Claude signed in: the login Claude put into a file is dropped with its folder
    h = Home(base, "keychain-signing-in")
    (h.home / "keychain.locked").touch()
    (h.home / "stubs/claude").write_text(CLAUDE.replace("credentials(seat).write_text", '(seat / ".credentials.json").write_text'))
    assert "security unlock-keychain" in h.add("only", login("only"), ok=False).stderr
    assert not [*h.home.rglob(".credentials.json")] and items(h) == set()
    (h.home / "keychain.locked").unlink()   # open again by the time Lonca looks: into the Keychain
    h.add("only", only := login("only"))
    assert h.seated() == only["credentials"] and not [*h.home.rglob(".credentials.json")]
    # an item somebody deleted
    h = first.twin("keychain-missing")
    [(_, waiting)] = h.waiting().items()
    waiting.unlink()
    assert storage(h).count(f'work: the Keychain item "{waiting.name}" is missing') == 2

    # a line `security -i` would cut is refused before anything moves; one that just fits arrives whole
    h = first.twin("keychain-large")
    seat = lambda size: h.login.write_text(json.dumps({**main["credentials"], **MACHINE, "mcpOAuth": {"it's": "\\ \"é" + "x" * size}}))
    fits = 4095 - int(h.python(f"""import lonca_logins as l, json
print(len(l.STORE.line(l.SEAT, {{**{work['credentials']!r}, **{MACHINE!r}, "mcpOAuth": {{"it's": '\\\\ "é'}}}})))"""))
    seat(fits + 1)
    before = h.snapshot()
    assert "too large" in (said := h.run("use", "claude", "work", ok=False).stderr) and "4096 bytes, and only 4095" in said and h.snapshot() == before, said
    seat(fits)
    h.run("use", "claude", "work")
    seated = h.seated()
    assert fits > 3000 and seated["mcpOAuth"] == {"it's": "\\ \"é" + "x" * fits} and {k: v for k, v in seated.items() if k not in MACHINE} == work["credentials"]
    check_argv(h.home)

    # processes: by the exact text of CLAUDE_CONFIG_DIR, and one whose environment is hidden is in no seat
    look = lambda env: h.python(f"import lonca_stops as s\nseat = s.seat_of({env!r})\nprint(seat and seat.label)").strip()
    seats = [look(e) for e in ({"HOME": "x"}, {"CLAUDE_CONFIG_DIR": str(h.seat)}, {"CLAUDE_SECURESTORAGE_CONFIG_DIR": ""})]
    assert seats == ["~/.claude", "None", "None"], seats
    process = subprocess.Popen(["sleep", "60"], env={**h.env, "CLAUDE_CONFIG_DIR": "/a b/c", "Z": "1"})
    try:
        time.sleep(0.2)
        seen = f"import lonca_logins as l\nprint(l.STORE.environment({process.pid})['CLAUDE_CONFIG_DIR'])"
        assert h.python(seen) == "/a b/c\n"
        (h.home / "ps.hides").touch()
        r = subprocess.run([sys.executable, "-c", seen], env={**h.env, "PYTHONPATH": code_path(h.home, SRC / "bin")}, capture_output=True, text=True)
        assert "OSError" in r.stderr and "is not shown" in r.stderr, r
    finally:
        process.kill()
        process.wait()


def main(base):
    only = [globals()[name] for name in sys.argv[1:] if name != "--macos"]
    if sys.platform == "darwin":
        return print("accounts: runs on Linux only, also for macOS: no test comes near a real Keychain")
    tests = only or (switching, adding, removing, refusing, releasing, damaged, together, killed, repairing, strangers, forgetting, omarchy)
    if MACOS and not only:
        tests += (keychain,)
    with ThreadPoolExecutor(4) as pool:   # each has its own homes, and waits for commands most of the time
        for test, done in [(test, pool.submit(test, base)) for test in tests]:
            done.result()
            print(f"accounts: {test.__name__} ok", flush=True)


if __name__ == "__main__":
    lead_shell()
    with temporary_home() as fixture:
        main(fixture)
