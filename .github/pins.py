#!/usr/bin/env python3
"""Projects pinned to Claude accounts: a seat and a sign-in of their own, one shared history, a switch only inside the pin, a prompt on the
wrong account stopped, and leads, lanes and checkers in the right seat. Throwaway HOME, invented logins, fake `claude` and `hc`. With --macos: the same on a fake Keychain
(fake_mac.py)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fixture_home import temporary_home
from lead_shell import lead_shell

SRC = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("limit_fixture", SRC / ".github/limit-stops.py")
stops = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stops)
accounts, limit, said, ASKED, TEXT = stops.accounts, stops.limit, stops.said, stops.ASKED, stops.TEXT
login, rt = accounts.login, accounts.rt

# Signs in like the fixture of accounts.py, takes the plugin commands of `lonca init`, and else tells how it was started.
CLAUDE = accounts.CLAUDE.replace('queue = json.loads', '''if sys.argv[1:2] == ["plugin"]:
    file = Path(".claude/settings.local.json")
    if sys.argv[2] == "list":
        print(json.dumps([dict(id="lonca@lonca", scope="local", projectPath=os.getcwd(), version="1", readFromFolder=str(home / "lonca"))] if file.exists() else []))
    elif sys.argv[2] == "install":
        file.parent.mkdir(exist_ok=True)
        file.write_text(json.dumps(dict(enabledPlugins=dict([("lonca@lonca", True)]), extraKnownMarketplaces=dict(lonca=dict(source=dict(source="directory", path=str(home / "lonca")))))))
    sys.exit()
if sys.argv[1:3] != ["auth", "login"]:
    print(json.dumps(dict(argv=sys.argv[1:], seat=os.environ.get("CLAUDE_CONFIG_DIR"))))
    sys.exit()
queue = json.loads''', 1)

HC = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
file = Path(os.environ["HOME"]) / "terminal.json"
argv = json.loads(file.read_text()) if file.exists() else []
live = dict(state="live", status="idle", name=argv[argv.index("--name") + 1], address="t9", cwd=argv[argv.index("--cwd") + 1]) if argv else None
if sys.argv[1] == "run": file.write_text(json.dumps(sys.argv[1:]))
elif sys.argv[1] == "ls": print(json.dumps(dict(terminals=[live] if live else [])))
elif sys.argv[1] == "get":
    if not live or sys.argv[2] not in (live["name"], live["address"]):
        print(json.dumps(dict(error=dict(kind="not_found", message="no terminal"))), file=sys.stderr)
        sys.exit(3)
    print(json.dumps(live))
"""


class Home(stops.Home):
    """Two accounts, `main` in use, and a project `shop` with a Git repository."""
    def __init__(self, base, name, **kw):
        super().__init__(base, name, auto=True, **kw)
        (self.home / "stubs/claude").write_text(CLAUDE)
        self.shop = self.project("shop")
        self.pins = self.home / ".config/lonca/accounts.json"

    def twin(self, name):
        other = super().twin(name)
        other.shop, other.pins = other.home / "shop", other.home / ".config/lonca/accounts.json"
        if other.pins.exists():   # a pin names the project by its path
            other.pins.write_text(other.pins.read_text().replace(str(self.shop), str(other.shop)))
        for link in filter(Path.is_symlink, (other.root / "pins").glob("*/home/*")):   # to its own ~/.claude
            link.unlink()
            link.symlink_to(other.seat / link.name)
        return other

    def project(self, name):
        root = self.home / name
        root.mkdir()
        (root / ".lonca.toml").write_text(f'name = "{name}"\n')
        return root

    def at(self, folder, *args, **kw):
        """`lonca account` in this folder."""
        home, self.home = self.home, folder
        try:
            return self.run(*args, HOME=str(home), **kw)
        finally:
            self.home = home

    def pin(self, names, *logins, how="--sign-in", folder=None, **kw):
        (self.home / "logins.json").write_text(json.dumps(list(logins)))
        return self.at(folder or self.shop, "pin", "claude", names, *([how] if how else []), **kw)

    def seats(self):
        """{accounts of the seat: its folder}"""
        return {tuple(a["name"] for a in json.loads(f.read_text())["claude"]["accounts"]): f.parent / "home" for f in (self.root / "pins").glob("*/state.json")}

    def own(self):
        """The one pinned seat."""
        [seat] = self.seats().values()
        return seat

    def tokens(self):
        """Every refresh token on this machine, one entry for each place it is in."""
        files = [self.login, *stored_in(self.root)]
        logins = [json.loads(f.read_text()).get("claudeAiOauth") for f in files if f.exists()]
        return sorted(token["refreshToken"] for token in logins if token)

    def start(self, *command, folder=None, ok=True, **env):
        r = subprocess.run([str(c) for c in command], cwd=folder or self.shop, env={**self.env, "LONCA_LEAD_SHELL": "1", **env}, capture_output=True, text=True, timeout=120)
        assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (command, r.returncode, r.stdout, r.stderr)
        return r

    def prompt(self, folder, **env):
        """Why the hook stops a prompt of a session that was started in this folder, None when it goes out."""
        event = {"hook_event_name": "UserPromptSubmit", "session_id": "s-1", "cwd": str(self.home), "prompt": "hi", "transcript_path": env.pop("log", None)}
        r = subprocess.run([SRC / "bin/pin-check"], input=json.dumps(event), cwd=self.home, capture_output=True, text=True, timeout=60,
                           env={**self.env, "CLAUDE_PROJECT_DIR": str(folder), **env})
        self.warning = r.stderr
        assert r.returncode != 2 and "Traceback" not in r.stderr, r
        if not r.stdout:
            return None
        out = json.loads(r.stdout)
        assert out["decision"] == "block", out
        return out["reason"]


def stored_in(folder):
    """The files with what is stored for the config folders in here."""
    return [f for f in map(accounts.credentials, (p for p in folder.rglob("*/") if p.is_dir() and not p.is_symlink())) if f.exists()]


def person(home):
    return json.loads((home / ".claude.json").read_text())["oauthAccount"]["accountUuid"]


def token(home):
    return json.loads(accounts.credentials(home).read_text())["claudeAiOauth"]["refreshToken"]


def signing_in(h):
    """An account that is used elsewhere too gets one more sign-in, in a seat of the project's own; ~/.claude does not change."""
    before = h.login.read_bytes(), h.config.read_bytes()
    other_org = login("else", person="work", organization="second")
    # the same person in another organisation is another account: refused twice, and nothing is pinned or left behind
    assert "not work" in h.pin("work", other_org, other_org, ok=False).stderr
    assert not h.pins.exists() and h.seats() == {} and h.tokens() == sorted([rt(h.main), rt(h.work)])
    second = login("work")
    out = h.pin("work", second).stdout
    assert "is pinned to work" in out and "never switches" in out, out
    assert json.loads(h.pins.read_text()) == {"claude": {"pins": {str(h.shop): ["work"]}}}
    seat = h.own()
    assert token(seat) == rt(second) and person(seat) == "person-work"
    assert h.tokens() == sorted([rt(h.main), rt(h.work), rt(second)]) and h.person() == "person-main"
    assert h.login.read_bytes() == before[0] and h.config.read_bytes() == before[1]
    h.private()
    # one history and one set of settings
    (seat / "projects/-x").mkdir()
    (seat / "history.jsonl").write_text("{}\n")
    (seat / "CLAUDE.md").write_text("my rules")
    assert (h.seat / "projects/-x").is_dir() and (h.seat / "history.jsonl").exists() and (h.seat / "CLAUDE.md").read_text() == "my rules"
    assert (seat / "settings.json").resolve() == h.seat / "settings.json" and (seat / "sessions").resolve() == h.seat / "sessions"
    # again: nothing to sign in to; another project with the same accounts shares the seat, in any order
    h.pin("work")
    other, both = h.project("other"), login("main")
    h.pin("work", folder=other)
    assert len(h.seats()) == 1
    h.pin("main,work", both, login("work"))
    h.pin("work,main", folder=other)
    assert {*h.seats()} == {("work",), ("work", "main")}, h.seats()   # the first one is kept: ~/.claude's accounts have work too
    h.run("unpin", "claude", "--forget", h.seats()["work",].parent.name)
    # the order of the last pin counts, and `list` tells which project uses what
    listed = h.run("list").stdout
    assert "Pinned to work, main:" in listed and str(h.shop) in listed and str(other) in listed and listed.count("(in use)") == 1, listed
    # refusals
    for names, word in (("work,work", "once"), ("Work", "name one"), ("nobody", "no Claude account named nobody")):
        assert word in h.pin(names, ok=False).stderr
    assert "no Lonca project" in h.run("pin", "claude", "work", ok=False).stderr
    assert "nobody answered" in h.pin("main", how=None, answer="", ok=False).stderr
    assert "ask your lead" in h.at(h.shop, "pin", "claude", "main", LONCA_LANE="x", ok=False).stderr
    assert "pinned to it" in h.run("remove", "claude", "work", ok=False).stderr
    assert json.loads(h.pins.read_text())["claude"]["pins"] == {str(h.shop): ["main", "work"], str(other): ["work", "main"]}


def moving(h):
    """"Move it here": the sign-in is in one place, and the other projects do not use the account any more."""
    out = h.pin("work", how=None, answer="2\n").stdout
    assert "sign in to work once more" in out and "no longer use it" in out, out
    seat = h.own()
    assert token(seat) == rt(h.work) and h.tokens() == sorted([rt(h.main), rt(h.work)])
    assert [a["name"] for a in h.state()["accounts"]] == ["main"]
    assert "only for pinned projects" in h.run("use", "claude", "work", ok=False).stderr
    assert "no working sign-in" in h.pin("work,main", how="--move", ok=False).stderr and h.tokens() == sorted([rt(h.main), rt(h.work)])
    # for the other projects it is added again, under its name only
    again = login("work")
    assert "already here, as work" in h.add("job", login("work"), login("work"), ok=False).stderr
    assert "not work" in h.add("work", login("job"), login("job"), ok=False).stderr
    h.add("work", again)
    assert h.tokens() == sorted([rt(h.main), rt(h.work), rt(again)])
    # an account in use by ~/.claude: another one takes over there first
    h.run("use", "claude", "work")
    shop2 = h.project("shop2")
    h.pin("main,work", login("main"), None, folder=shop2, ok=False)   # the second sign-in is given up: nothing is pinned
    [half] = [seat for names, seat in h.seats().items() if names != ("work",)]
    assert str(shop2) not in h.pins.read_text() and len(h.tokens()) == 4, "the finished sign-in is kept"
    h.run("unpin", "claude", "--forget", half.parent.name)
    assert h.tokens() == sorted([rt(h.main), rt(h.work), rt(again)])
    # work has a sign-in in ~/.claude too: whether that one works is not guessed, this one is kept until the owner says otherwise
    key = h.own().parent.name
    assert "pinned to these accounts" in h.run("unpin", "claude", "--forget", key, ok=False).stderr
    out = h.at(h.shop, "unpin", "claude").stdout
    assert "work: ~/.claude is signed in to work itself" in out and f"unpin claude --forget {key}" in out and "lonca account pin claude work" in out, out
    for told in (h.run("list").stdout, h.python("import lonca_doctor as d\nd.accounts_check()")):
        assert f"--forget {key}" in told and "is signed in to work itself" in told, told
    assert h.python("import lonca_accounts as a; print(a.finish_unfinished())") == "None\n", "lane-watch would say it every 10 minutes"
    assert f"--forget {key}" in h.run("remove", "claude", "work", ok=False).stderr
    h.pin("work")   # without a sign-in
    assert token(h.own()) == rt(h.work)
    h.at(h.shop, "unpin", "claude")
    assert "ask your lead" in h.run("unpin", "claude", "--forget", key, LONCA_LANE="x", ok=False).stderr
    h.run("unpin", "claude", "--forget", key)
    assert h.seats() == {} and h.tokens() == sorted([rt(h.main), rt(again)])
    assert "no sign-ins are kept" in h.run("unpin", "claude", "--forget", key, ok=False).stderr
    h.pin("work", how="--move")
    assert h.person() == "person-main" and token(h.own()) == rt(again) and h.tokens() == sorted([rt(h.main), rt(again)])
    assert "no other account is signed in" in h.pin("main", how="--move", ok=False).stderr and h.person() == "person-main"
    # unpin: the sign-in goes back, but not while a session runs in the seat
    process = subprocess.Popen(["sleep", "60"], env={**h.env, "CLAUDE_CONFIG_DIR": str(h.own())})
    h.at(h.shop, "unpin", "claude")
    assert json.loads(h.pins.read_text())["claude"]["pins"] == {} and token(h.own()) == rt(again)
    assert "sessions still run" in h.run("list").stdout and "sessions still run" in h.run("unpin", "claude", "--forget", h.own().parent.name, ok=False).stderr
    tidy = lambda: h.python("import lonca_accounts as a; print(a.finish_unfinished())")
    assert tidy() == "None\n" and h.seats()
    process.kill()
    process.wait()
    assert "work: the sign-in is back" in tidy() and h.seats() == {} and not [*(h.root / "pins").iterdir()]
    assert h.tokens() == sorted([rt(h.main), rt(again)]) and {a["name"] for a in h.state()["accounts"]} == {"main", "work"}
    h.run("use", "claude", "work")
    h.agree(again, main=h.main)


def keeping(h):
    """What somebody put into the seat survives an unpin."""
    h.pin("work", login("work"))
    seat = h.own()
    (seat / "rules").unlink()
    (seat / "rules").mkdir()
    (seat / "rules/mine.md").write_text("x")
    assert "its own: rules" in h.run("list").stdout and "its own: rules" in h.python("import lonca_doctor as d\nd.accounts_check()")
    h.pin("work")
    assert (seat / "rules/mine.md").exists()
    h.at(h.shop, "unpin", "claude")
    assert f"{seat} stays" in h.run("unpin", "claude", "--forget", seat.parent.name).stdout
    assert (seat / "rules/mine.md").read_text() == "x" and h.tokens() == sorted([rt(h.main), rt(h.work)]) and h.seats() == {}


def every(start, command, check):
    """Run the command in copies of the home, killed before each change to the disk, and check each. Returns about how many there are."""
    def one(step):
        twin = start.twin(f"{start.home.name}-{step}")
        r = command(twin, killed=step)
        twin.expire_locks()
        check(twin, r.returncode == 0)
        shutil.rmtree(twin.home)
        return r.returncode == 0
    for first in range(1, 400, 8):
        with ThreadPoolExecutor(8) as pool:
            if any(pool.map(one, range(first, first + 8))):
                return first
    raise AssertionError("the command never ended")


def failed(h, seat):
    """The sign-in in use in this seat does not work any more, as a session's stop records it."""
    h.python(f"""import time, lonca_accounts as a
state = a.load({seat})
a.find(state, state["seated"])["limit"] = dict(at=time.time(), reset=None, window=a.AUTH, login=a.mark(a.login_of(state.seat.home)))
a.save(state)""")


def last_one(h):
    """A sign-in that works is never dropped for one that has failed, wherever `unpin` or `pin --move` is cut off."""
    second = login("work")
    h.pin("work", second)
    h.run("use", "claude", "work")
    failed(h, "a.MAIN")
    assert "needs sign-in" in h.run("list").stdout

    def back(twin, done):
        assert rt(second) in twin.tokens(), (done, twin.tokens())
        if not done:
            twin.at(twin.shop, "unpin", "claude")
            twin.python("import lonca_accounts as a; a.finish_unfinished()")
        assert twin.seats() == {} and token(twin.seat) == rt(second) and twin.person() == "person-work"
        assert twin.tokens() == sorted([rt(h.main), rt(second)]) and "needs sign-in" not in twin.run("list").stdout
    assert every(h, lambda twin, **kw: twin.at(twin.shop, "unpin", "claude", **kw), back) > 10

    # the other way: the pinned one has failed, and the one of the other projects moves here
    h.run("use", "claude", "main")
    h.add("work", third := login("work"))
    failed(h, "a.pin_seat(['work'])")

    def moved(twin, done):
        assert rt(third) in twin.tokens(), (done, twin.tokens())
        twin.pin("work", *([] if done or rt(third) not in twin.parked() else [login("work")]), how="--move" if rt(third) in twin.parked() else None)
        assert token(twin.own()) == rt(third) and twin.tokens() == sorted([rt(h.main), rt(third)]), (done, twin.tokens())
    assert every(h, lambda twin, **kw: twin.pin("work", how="--move", **kw), moved) > 10


def never_dropped(h):
    """No path deletes a login of a pinned seat that was not moved, whatever is unknown: the seat stays, says why and names the command that
    deletes it. Each case starts with `work` in the seat and in use in ~/.claude, and changes the states before `unpin`."""
    h.pin("work,main", login("work"), login("main"))
    h.run("use", "claude", "work")
    AUTH = {"at": time.time(), "reset": None, "window": "authentication_failed"}
    read, write = lambda f: json.loads(f.read_text()), lambda f, data: f.write_text(json.dumps(data))
    account = lambda state, name="work": next(a for a in state["accounts"] if a["name"] == name)
    parked = lambda t, state, name: (t.own().parent if state.seat else t.root) / "claude" / account(state, name)["folder"]

    class State(dict):
        """A state file as a case changes it."""
        def __init__(self, twin, seat):
            self.twin, self.seat, self.file = twin, seat, (twin.own().parent if seat else twin.root) / "state.json"
            super().__init__(read(self.file)["claude"])

    def journal(step, unsure):
        def change(t, main, pin):
            pin["journal"] = {"from": "main", "to": "work", "who": [a["who"] for a in pin["accounts"]], "step": step, "discard": None, "unsure": unsure}
        return change

    def signed_in_as(person, organization=None):
        def change(t, main, pin):
            new = login("x", person=person, organization=organization)
            write(t.own() / ".claude.json", {"oauthAccount": new["profile"]})
            write(accounts.credentials(t.own()), new["credentials"])
        return change

    def two_of_one(t, main, pin):
        write(accounts.credentials(parked(t, pin, "work")), login("work")["credentials"])

    def nameless(t, main, pin):
        write(t.own() / ".claude.json", {})

    def main_nameless(t, main, pin):
        data = read(t.config)
        del data["oauthAccount"]
        write(t.config, data)

    def by_hand(t, main, pin):   # `/login` in ~/.claude, which Lonca has not seen
        main["seated"] = "main"

    def unrecorded(t, main, pin):
        main["accounts"] = [a for a in main["accounts"] if a["name"] != "work"]
        main["seated"] = None

    def garbled(t, main, pin):
        accounts.credentials(t.own()).write_text(accounts.credentials(t.own()).read_text() + "}")

    main_failed = lambda **limit: lambda t, main, pin: account(main).update(limit={**AUTH, **limit})
    both = lambda *changes: lambda t, main, pin: [change(t, main, pin) for change in changes]
    cases = {
        "~/.claude's works": (lambda t, main, pin: None, "not known to have ended"),
        "it failed, which login is not known": (main_failed(login=None), "not known to have ended"),
        "it failed, the mark is missing": (main_failed(), "not known to have ended"),
        "it failed, another login is there now": (main_failed(login="0" * 64), "not known to have ended"),
        "both failed": (both(main_failed(login=None), lambda t, main, pin: account(pin).update(limit=dict(AUTH, login=None))), "not known to have ended"),
        "~/.claude does not say who it is": (main_nameless, "which account ~/.claude is signed in to"),
        "~/.claude signed in by hand": (by_hand, "not known to have ended"),
        "~/.claude's is not recorded": (unrecorded, "not known to have ended"),
        "unsure switch": (journal(1, ["main", "work"]), "was cut off"),
        "unsure switch, one signed in": (journal(1, ["main"]), "was cut off"),
        "cut-off switch": (journal(1, []), "was cut off"),
        "the seat does not say who it is": (nameless, "which account it belongs to"),
        "two logins of one account": (two_of_one, "not known to have ended"),
        "third account by hand, unsure": (both(signed_in_as("job"), journal(1, ["main", "work"])), "was cut off"),
        "unreadable login": (garbled, "it cannot be read"),
        "no state": (None, "record of the seat"),
    }

    def one(case):
        n, (what, (change, why)) = case
        t = h.twin(f"never-{n}")
        seat = t.own().parent
        main, pin = State(t, False), State(t, True)
        if change:
            change(t, main, pin)
            for state in (main, pin):
                write(state.file, {"claude": state})
        else:
            pin.file.unlink()
        kept = lambda: {f: f.read_bytes() for f in stored_in(seat)}
        before, normal = kept(), t.login.read_bytes()
        assert len(before) >= 2, what
        out = t.at(t.shop, "unpin", "claude").stdout
        t.python("import lonca_accounts as a; a.finish_unfinished()")
        if what == "cut-off switch":   # lane-watch finished it: moved inside the seat, never lost
            assert len(t.tokens()) == 4 and seat.exists(), what
        else:
            assert kept() == before and t.login.read_bytes() == normal, what
        assert why in out, (what, out)
        reads = [] if what == "unreadable login" else [t.run("list").stdout, t.python("import lonca_doctor as d\nd.accounts_check()")]   # they name the file
        for told in (out, *reads):
            assert f"lonca account unpin claude --forget {seat.name}" in told and "@example" not in out, (what, told)
        t.run("unpin", "claude", "--forget", seat.name)
        assert not seat.exists() and t.login.read_bytes() == normal, what

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, enumerate(cases.items())))

    # moved with what is known about it: a failed one waits as failed, a third account gets a name
    t = h.twin("never-moved")
    t.run("use", "claude", "main")
    main, pin = State(t, False), State(t, True)
    shutil.rmtree(parked(t, main, "work"))
    main["accounts"] = [a for a in main["accounts"] if a["name"] != "work"]
    account(pin)["limit"] = dict(AUTH, login=None)
    for state in (main, pin):
        write(state.file, {"claude": state})
    tokens = t.tokens()
    assert "work: the sign-in is back" in t.at(t.shop, "unpin", "claude").stdout and t.tokens() == tokens
    assert "needs sign-in" in next(line for line in t.run("list").stdout.splitlines() if " work " in line)
    # nobody is signed in to ~/.claude: the one that comes back is put into use
    t = h.twin("never-empty")
    t.login.unlink()
    t.at(t.shop, "unpin", "claude")
    assert t.person() == "person-work" and token(t.seat) not in {rt(h.work), rt(h.main)}


def forgotten(h):
    """The seat's state.json is gone: the pinned account is not taken for a stranger, and `pin` repairs the seat without a sign-in."""
    h.pin("work", second := login("work"))
    seat = h.own()
    for old in (None, "outside"):   # the file is gone; it has the pinned account as a stranger, as a version before this one wrote it
        file = seat.parent / "state.json"
        data = json.loads(file.read_text())
        file.unlink()
        if old:
            data["claude"]["accounts"][0]["outside"] = True
            file.write_text(json.dumps(data))
        else:
            why = h.prompt(h.shop, CLAUDE_CONFIG_DIR=str(seat))
            assert "record of its sign-ins is gone" in why and "somebody" not in why, why
        h.pin("work", *([second := login("work")] if old else []))
        assert token(seat) == rt(second) and h.prompt(h.shop, CLAUDE_CONFIG_DIR=str(seat)) is None
        assert "outside" not in file.read_text() and h.tokens() == sorted([rt(h.main), rt(h.work), rt(second)])
    # the login that waits in a seat is known again too
    h.pin("work,main", login("work"), login("main"))
    both, tokens = h.seats()["work", "main"], h.tokens()
    (both.parent / "state.json").unlink()
    h.pin("work,main")
    assert h.tokens() == tokens and h.seats()["work", "main"] == both


def killed(h):
    """A kill before every change to the disk: no sign-in is lost or in two places, and the command finishes when it is run again."""
    second = login("work")
    whole = sorted([rt(h.main), rt(h.work)])
    h.run("use", "claude", "work")   # so that a move out of ~/.claude is in it as well

    def moved(twin, done):
        assert {*twin.tokens()} == {*whole}, (done, twin.tokens())   # in the middle of a switch one is in two places, and its journal says so
        if not done:
            twin.python("import lonca_accounts as a; a.finish_unfinished()")
            assert twin.tokens() == whole
            waits = rt(h.work) in twin.parked() or "claudeAiOauth" in twin.seated() and token(twin.seat) == rt(h.work)
            twin.pin("work", how="--move" if waits else "--sign-in")
        assert twin.tokens() == whole and token(twin.own()) == rt(h.work) and twin.person() == "person-main"
        assert str(twin.shop) in twin.pins.read_text() and not [*twin.root.rglob("*.lonca-tmp-*")]
    steps = every(h, lambda twin, **kw: twin.pin("work", how="--move", **kw), moved)

    def signed_in(twin, done):
        assert {*whole} <= {*twin.tokens()}
        if not done:
            twin.python("import lonca_accounts as a; a.finish_unfinished()")
            assert {*whole} <= {*twin.tokens()}
            twin.pin("work", second)
        assert len(twin.tokens()) == 3 and person(twin.own()) == "person-work"
    steps += every(h, lambda twin, **kw: twin.pin("work", second, **kw), signed_in)

    h.pin("work", how="--move")

    def back(twin, done):
        assert {*twin.tokens()} == {*whole}, (done, twin.tokens())
        if not done:
            twin.at(twin.shop, "unpin", "claude")
            twin.python("import lonca_accounts as a; a.finish_unfinished()")
        assert twin.tokens() == whole and twin.seats() == {}, (done, twin.tokens(), whole, twin.seats())
        twin.run("use", "claude", "work")
        assert token(twin.seat) == rt(h.work)
    steps += every(h, lambda twin, **kw: twin.at(twin.shop, "unpin", "claude", **kw), back)
    assert steps > 60, steps


def syncing(h):
    """`.claude.json`: MCP servers, trust and approvals come from ~/.claude.json at every start, one way, and only they."""
    h.pin("work", login("work"))
    seat, file = h.own(), h.own() / ".claude.json"
    start = lambda: json.loads(h.start(SRC / "bin/lonca", "account", "run", "claude").stdout)
    read = lambda f: json.loads(f.read_text())
    change = lambda f, **new: f.write_text(json.dumps({**read(f), **new}))
    repo = {"hasTrustDialogAccepted": True, "enabledMcpjsonServers": ["a"], "mcpServers": {"local": {"command": "l"}}, "history": ["private"]}
    change(h.config, mcpServers={"one": {"command": "1"}, "two": {"command": "2"}}, projects={"/repo": repo}, hasCompletedOnboarding=True, theme="dark", userID="u")
    assert start()["seat"] == str(seat)
    got = read(file)
    assert got["mcpServers"] == {"one": {"command": "1"}, "two": {"command": "2"}} and got["hasCompletedOnboarding"] and got["theme"] == "dark"
    assert got["projects"]["/repo"] == {k: v for k, v in repo.items() if k != "history"} and "userID" not in got and "note" not in got
    assert got["oauthAccount"]["accountUuid"] == "person-work" and file.stat().st_mode & 0o777 == 0o600
    # gone in ~/.claude.json: gone here; changed there: changed here; only here: kept, and `list` names it
    got["mcpServers"]["mine"] = {"command": "m"}
    got["projects"]["/repo"]["history"] = ["here"]
    file.write_text(json.dumps({**got, "theme": "light"}))
    change(h.config, mcpServers={"one": {"command": "new"}}, projects={"/repo": {"hasTrustDialogAccepted": False}})
    before = h.config.read_bytes()
    start()
    got = read(file)
    assert got["mcpServers"] == {"one": {"command": "new"}, "mine": {"command": "m"}} and got["theme"] == "light", got
    assert got["projects"]["/repo"] == {"hasTrustDialogAccepted": False, "enabledMcpjsonServers": ["a"], "mcpServers": {}, "history": ["here"]}, got["projects"]
    assert h.config.read_bytes() == before, "one way only"
    assert "only here, not in ~/.claude.json: mine" in h.run("list").stdout
    # nothing new: the file is not written; Claude's lock is respected
    at = file.stat().st_mtime_ns
    start()
    assert file.stat().st_mtime_ns == at
    change(h.config, mcpServers={})
    (seat / ".claude.json.lock").mkdir()
    assert "lock" in h.start(SRC / "bin/lonca", "account", "run", "claude", ok=False).stderr and "one" in read(file)["mcpServers"]


def switching(h):
    """At a limit a pinned project moves only between its own accounts, and ~/.claude only between the others."""
    shop, digest = h.shop, lambda: [json.loads(line) for line in (h.shop / ".lonca/digest.jsonl").read_text().splitlines()]
    third, work, side = login("third"), login("work"), login("side")
    h.add("third", third)
    h.add("side", side)
    side2 = login("side")
    h.pin("work,side", work, side2)
    seat = h.own()
    state = lambda: json.loads((seat.parent / "state.json").read_text())["claude"]
    env = {"CLAUDE_CONFIG_DIR": str(seat)}
    assert person(seat) == "person-work"
    reset = int(time.time()) + 9000
    h.session("t1", ASKED, limit(reset=reset), env=env, cwd=str(shop))
    h.session("t2", ASKED, status="working")
    h.hook("t1")
    [stop] = h.recorded().values()
    assert stop["account"] == ["person-work", "org-work"] and stop["by"] == "hook", stop
    log = h.watch()
    assert person(seat) == "person-side" and token(seat) == rt(side2) and h.typed() == [["send", "t1", TEXT]], log
    h.agree(h.main, work=h.work, third=third, side=side)
    assert rt(work) in h.tokens()
    # the limit is the account's: ~/.claude passes over it as well
    assert stops.limits(h) == {"work": reset}, stops.limits(h)
    h.session("t2", ASKED, limit(reset=reset + 60), cwd="/")
    h.watch()
    assert h.person() == "person-third" and person(seat) == "person-side"
    h.typed()
    # every account of the pin is out: no other one is used, the owner is told once, in the project
    h.session("t1", ASKED, limit(reset=reset + 120), env=env, cwd=str(shop))
    for _ in range(3):
        h.watch()
    assert person(seat) == "person-side" and h.person() == "person-third" and h.typed() == []
    [item] = digest()
    assert item["kind"] == "urgent" and item["title"].startswith("The pinned Claude accounts are out until") and "pinned to work, side" in item["text"], item
    # the first reset that passes: that account goes on
    data = {"claude": state()}
    next(a for a in data["claude"]["accounts"] if a["name"] == "work")["limit"]["reset"] = time.time() - 1
    (seat.parent / "state.json").write_text(json.dumps(data))
    h.watch()
    assert person(seat) == "person-work" and h.typed() == [["send", "t1", TEXT]]
    # by hand: only within the pin, and ~/.claude stays as it is
    assert "is pinned to work, side" in h.at(shop, "use", "claude", "third", "--project", ok=False).stderr
    assert "not pinned" in h.at(h.project("free"), "use", "claude", "work", "--project", ok=False).stderr
    h.at(shop, "use", "claude", "side", "--project")
    assert person(seat) == "person-side" and h.person() == "person-third"
    h.run("use", "claude", "side")   # the owner's word counts for the account in every seat
    assert not any(a.get("limit") for a in state()["accounts"] if a["name"] == "side")
    report = h.python("import lonca_doctor as d\nd.accounts_check()\nprint(d.problems)")
    assert f"pinned to work, side: {shop}" in report and "side: in use (projects pinned to work, side)" in report and "@example" not in report and report.endswith("\n0\n"), report


def single(h):
    """A pin to one account never switches, whatever the setting: the owner gets one message, and work goes on after the reset."""
    h.toml.write_text("account_auto_switch = false\n")
    work, digest = login("work"), h.shop / ".lonca/digest.jsonl"
    h.pin("work", work)
    seat = h.own()
    h.session("t1", ASKED, limit(), env={"CLAUDE_CONFIG_DIR": str(seat)}, cwd=str(h.shop))
    for _ in range(3):
        h.watch()
    assert token(seat) == rt(work) and h.typed() == [] and h.person() == "person-main"
    [item] = [json.loads(line) for line in digest.read_text().splitlines()]
    assert item["title"].startswith("The pinned Claude account is out until") and "uses no other account" in item["text"], item
    file = seat.parent / "state.json"
    data = json.loads(file.read_text())
    data["claude"]["accounts"][0]["limit"]["reset"] = time.time() - 1
    file.write_text(json.dumps(data))
    h.session("t1", ASKED, limit(reset=int(time.time()) - 1), env={"CLAUDE_CONFIG_DIR": str(seat)}, cwd=str(h.shop))
    h.watch()
    assert h.typed() == [["send", "t1", TEXT]] and token(seat) == rt(work)
    # its sign-in ended: the message names the command that signs in here, and that command does
    h.session("t1", stops.ask(), stops.refused(), env={"CLAUDE_CONFIG_DIR": str(seat)}, cwd=str(h.shop))
    h.watch()
    item = json.loads(digest.read_text().splitlines()[-1])
    assert "lonca account pin claude work" in item["text"] and "account add" not in item["text"], item
    new = login("work")
    h.pin("work", new)
    assert token(seat) == rt(new) and h.tokens() == sorted([rt(h.main), rt(h.work), rt(new)])
    h.watch()
    assert [t[:2] for t in h.typed()] == [["send", "t1"]]


def prompts(h):
    """A prompt in a pinned project goes out only on an account of the pin; other projects are never stopped."""
    free, repo = h.project("free"), h.shop / "repo"
    repo.mkdir()
    assert "bin/pin-check" in json.dumps(json.loads((SRC / "hooks/hooks.json").read_text())["hooks"]["UserPromptSubmit"])
    assert h.prompt(h.shop) is None and h.prompt(h.home) is None   # no pin at all
    h.pin("work", login("work"))
    seat = str(h.own())
    good = {"CLAUDE_CONFIG_DIR": seat}
    assert h.prompt(h.shop, **good) is None and h.prompt(repo, **good) is None
    for folder in (free, h.home):
        assert h.prompt(folder) is None and h.prompt(folder, CLAUDE_CONFIG_DIR=str(h.home / "x")) is None and h.warning == ""
    # ~/.claude, also when it happens to hold the pinned account: it can switch away
    h.run("use", "claude", "work")
    why = h.prompt(repo)
    assert "pinned to the Claude account work" in why and f"cd {repo} && lonca account run claude" in why and "--resume" not in why, why
    log = h.home / "log.jsonl"
    log.write_text(json.dumps({"type": "user", "cwd": str(repo), "message": {}}) + "\n")
    assert h.prompt(repo, log=str(log)).endswith("lonca account run claude --resume s-1")
    log.write_text(json.dumps({"type": "agent-setting", "agentSetting": "lonca:lead"}) + "\n" + log.read_text())
    assert h.prompt(repo, log=str(log)).endswith("lonca lead --resume s-1")
    assert "lane --pause one" in h.prompt(repo, LONCA_LANE="one")
    assert "ANTHROPIC_API_KEY" in h.prompt(repo, **good, ANTHROPIC_API_KEY="x")
    # /login with an account outside the pin, also the same person in another organisation
    for stranger in (login("job"), login("x", person="work", organization="second")):
        kept = (h.own() / ".claude.json").read_bytes(), accounts.credentials(h.own()).read_bytes()
        (h.own() / ".claude.json").write_text(json.dumps({"oauthAccount": stranger["profile"]}))
        accounts.credentials(h.own()).write_text(json.dumps(stranger["credentials"]))
        assert "/login" in h.prompt(repo, **good) and stranger["profile"]["emailAddress"] in h.prompt(repo, **good)
        if stranger["profile"]["accountUuid"] == "person-job":
            for file, old in zip((h.own() / ".claude.json", accounts.credentials(h.own())), kept):
                file.write_bytes(old)
    # `pin` again puts an account of the pin back, and keeps the stranger's sign-in
    h.pin("work", login("work"))
    assert h.prompt(repo, **good) is None and rt(stranger) in h.tokens() and "not in the pin" in h.run("list").stdout
    # a session that started elsewhere and only went into the project's folder is not stopped (its cwd is not what counts)
    assert h.prompt(free) is None
    # what cannot be read: nobody else is stopped, and this project is when it is known to be pinned
    state = h.own().parent / "state.json"
    state.write_text("{")
    assert "cannot tell" in h.prompt(repo, **good) and h.prompt(free) is None
    (free / ".lonca.toml").write_text("name = [")
    assert h.prompt(free) is None and "could not check" in h.warning
    h.pins.write_text("{")
    assert h.prompt(repo) is None and "accounts.json" in h.warning


def starting(h):
    """Leads, lanes, resumed lanes, checkers and `run` get the seat; other projects do not, also when a pinned session starts them."""
    (h.home / "lonca").symlink_to(SRC, target_is_directory=True)
    git = lambda *a: h.start("git", "-c", "user.name=t", "-c", "user.email=t@t", *a)
    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "i")
    h.start("git", "clone", "-q", "--bare", h.shop, h.home / "origin.git")
    git("remote", "add", "origin", h.home / "origin.git")
    git("fetch", "-q")
    h.start(SRC / "bin/lonca", "init", "--agents", "claude", h.shop)
    free = h.project("free")
    lead = lambda *a, **kw: json.loads(h.start(SRC / "bin/lonca", "lead", *a, **kw).stdout)
    assert lead("--new")["seat"] is None
    h.pin("work", login("work"))
    seat = str(h.own())
    assert lead("--new")["seat"] == lead("--pick")["seat"] == lead()["seat"] == seat
    assert f"CLAUDE_CONFIG_DIR={seat}" in h.start(SRC / "bin/lonca", "lead", "--new", "--print").stdout   # what the Herdr action types
    assert lead("--new", CLAUDE_CONFIG_DIR=str(h.home / "x"))["seat"] == seat
    assert lead("--new", folder=free, CLAUDE_CONFIG_DIR=seat)["seat"] is None
    assert "env -u CLAUDE_CONFIG_DIR " in h.start(SRC / "bin/lonca", "lead", "--new", "--print", folder=free, CLAUDE_CONFIG_DIR=seat).stdout
    # a lead that ran in ~/.claude is found and resumed in the seat
    log = h.seat / f"projects/{re.sub('[^A-Za-z0-9]', '-', str(h.shop))}/old-lead.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"type": "agent-setting", "agentSetting": "lonca:lead"}) + "\n" + json.dumps({"type": "user", "cwd": str(h.shop), "message": {}}) + "\n")
    got = lead()
    assert got["argv"][:2] == ["--resume", "old-lead"] and got["seat"] == seat, got

    run = lambda *a, **kw: json.loads(h.start(SRC / "bin/lonca", "account", "run", "claude", *a, **kw).stdout)
    assert run("--resume", "x", "--help") == {"argv": ["--resume", "x", "--help"], "seat": seat}
    assert run(folder=free)["seat"] is None and run(folder=free, CLAUDE_CONFIG_DIR=seat)["seat"] is None
    assert run(folder=free, CLAUDE_CONFIG_DIR=str(h.home / "x"))["seat"] == str(h.home / "x")
    brief = h.home / "brief.md"
    brief.write_text("x")
    got = json.loads(h.start(SRC / "bin/lonca-role", "verifier", brief, LONCA_LANE="one").stdout)
    assert got["seat"] == seat and got["argv"][0] == "-p", got

    # a lane: the seat, its folder trust, and the lane record; at a resume the pin is looked up again
    (h.home / "stubs/hc").write_text(HC)
    result = h.home / ".cache/ai-runs/shop/run/one.result.md"
    record = lambda: json.loads(Path(f"{result}.lane.json").read_text())
    waits = dict(LONCA_READY_WAIT="1", LONCA_ACK_WAIT="0", TMPDIR=str(h.home / "tmp"))
    given = lambda: [a for a in json.loads((h.home / "terminal.json").read_text()) if a.startswith("CLAUDE_CONFIG_DIR=")]
    h.start(SRC / "bin/lane", h.shop, "one", "claude:implementer", brief, result, "main", CLAUDE_CONFIG_DIR=str(h.home / "x"), **waits)
    assert given() == [f"CLAUDE_CONFIG_DIR={seat}"] and record()["seat"] == seat, (given(), record())
    trusted = lambda home: json.loads((home / ".claude.json").read_text())["projects"].get(str(h.shop), {}).get("hasTrustDialogAccepted")
    assert trusted(Path(seat)) and not trusted(h.home)

    def resume():
        (h.home / "terminal.json").unlink()   # its terminal has ended
        h.python("import lonca_registry as r, time\nrec = next(x for _, x in r.records(r.registered()))\nr.save(r.lane_watch_path(rec), {'paused': time.time()})")
        h.start(SRC / "bin/lane", "--resume", record()["name"], "--message", "go on", **waits)
    resume()
    assert given() == [f"CLAUDE_CONFIG_DIR={seat}"] and record()["seat"] == seat
    h.pin("main", login("main"))
    other = h.seats()["main",]
    resume()
    assert given() == [f"CLAUDE_CONFIG_DIR={other}"] and record()["seat"] == str(other)
    h.at(h.shop, "unpin", "claude")
    resume()
    assert given() == [] and "seat" not in record() and trusted(h.home)

    # pinned on another machine: no lead or lane on the wrong account
    h.run("unpin", "claude", "--forget", Path(seat).parent.name)
    h.pins.write_text(json.dumps({"claude": {"pins": {str(h.shop): ["work"]}}}))
    (h.home / "terminal.json").unlink()
    for command in (("lead", "--new"), ("account", "run", "claude")):
        assert "lonca account pin claude work" in h.start(SRC / "bin/lonca", *command, ok=False).stderr
    assert "lonca account pin claude work" in h.start(SRC / "bin/lane", h.shop, "two", "claude:implementer", brief, h.home / ".cache/ai-runs/shop/run/two.result.md", "main", ok=False, **waits).stderr
    assert not (h.home / "terminal.json").exists()
    report = h.python("import lonca_doctor as d\nd.accounts_check()\nprint(d.problems)")
    assert "without a sign-in" in report and report.endswith("\n1\n") and "without a sign-in" in h.run("list").stdout, report


def reopening(h):
    """`pin` names the project's open sessions that stay on the old account."""
    pid = subprocess.Popen(["sh", "-c", "exec -a claude sleep 300"] if os.path.basename(os.path.realpath("/bin/sh")) == "bash" else
                           [sys.executable, "-c", "import signal; signal.pause()", "claude"], env=h.env)
    h.processes.append(pid)
    (h.seat / f"sessions/{pid.pid}.json").write_text(json.dumps({"pid": pid.pid, "sessionId": "s", "cwd": str(h.shop), "startedAt": time.time() * 1000}))
    out = h.pin("work", login("work")).stdout
    assert f"process {pid.pid} in {h.shop}" in out and "next prompt is stopped" in out, out


def omarchy(h):
    """Omarchy owns ~/.claude: nothing in it changes, a waiting sign-in goes to the pin without a question, and the pin switches."""
    registry = h.home / ".local/state/omarchy/agents/accounts/claude.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"accounts": [{"id": "main", "primary": True}, {"id": "side"}]}))
    mine = lambda: (h.login.read_bytes(), h.config.read_bytes(), registry.read_bytes())
    before, third = mine(), login("third")
    assert "lonca account pin claude" in h.add("third", third).stdout
    h.pin("work,third", how=None)
    seat = h.own()
    assert token(seat) == rt(h.work) and rt(third) in h.tokens() and mine() == before
    h.session("t1", ASKED, limit(), env={"CLAUDE_CONFIG_DIR": str(seat)}, cwd=str(h.shop))
    h.session("t2", ASKED, limit())
    h.watch()
    assert person(seat) == "person-third" and h.typed() == [["send", "t1", TEXT]] and mine() == before
    h.end()   # its last session
    out = h.at(h.shop, "unpin", "claude").stdout
    assert "third, work: the sign-in is back" in out, out
    assert h.seats() == {} and mine() == before and {rt(third), rt(h.work)} <= {*h.tokens()}


TESTS = (signing_in, moving, keeping, last_one, never_dropped, forgotten, killed, syncing, switching, single, prompts, starting, reopening, omarchy)


def main(base):
    if sys.platform != "linux":
        return print("pins: runs on Linux only, also for macOS (--macos)")

    def one(test):
        h = Home(base, test.__name__)
        try:
            test(h)
        finally:
            h.end()
    only = [globals()[name] for name in sys.argv[1:] if name != "--macos"]
    with ThreadPoolExecutor(4) as pool:   # each has its own home, and waits for commands most of the time
        for test, done in [(test, pool.submit(one, test)) for test in only or TESTS]:
            done.result()
            print(f"pins: {test.__name__} ok", flush=True)


if __name__ == "__main__":
    lead_shell()
    with temporary_home() as fixture:
        main(fixture)
