#!/usr/bin/env python3
"""Sessions that stopped at a usage limit go on after `lonca account use`: the StopFailure hook records them, only the two known dialogs get a
key, Enter is never pressed, everything else is left alone. Throwaway HOME, invented logins, a fake hc; the fake Claudes are `sleep` processes.
With --macos: the same on a fake Keychain (fake_mac.py)."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from fixture_home import temporary_home
from lead_shell import lead_shell

SRC = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("account_fixture", SRC / ".github/accounts.py")
accounts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(accounts)
TEXT = "The usage limit stop is over. Continue what you were doing."

# As hc 1 terminal per file: {"address", "status", "screen", "log": the transcript, ...}. `esc` and a row's number close a dialog.
HC = f"""#!{sys.executable}
import json, os, sys
from pathlib import Path
home, a = Path(os.environ["HOME"]), sys.argv[1:]
folder = home / "terms"
def fail(kind, code):
    print(json.dumps(dict(error=dict(kind=kind, message=kind))), file=sys.stderr); sys.exit(code)
def term(who):
    for f in folder.glob("*.json"):
        t = json.loads(f.read_text())
        if who in (t["address"], t.get("name")): return f, t
    fail("not_found", 3)
if (home / "hc.silent").exists(): sys.exit(1)
if a[0] == "ls":
    print(json.dumps(dict(terminals=[json.loads(f.read_text()) for f in sorted(folder.glob("*.json"))])))
elif a[0] == "get": print(json.dumps(term(a[1])[1]))
elif a[0] == "read": print(term(a[1])[1]["screen"])
elif a[0] in ("keys", "send"):
    f, t = term(a[1])
    with open(home / "typed", "a") as typed: typed.write(json.dumps([a[0], t["address"], a[-1]]) + "\\n")
    if a[0] == "keys":
        if not (home / "stays").exists(): f.write_text(json.dumps(dict(t, status="idle", screen="> ")))
        if t.get("pending"):   # the message that opened the account dialog goes out a moment later
            os.system("(sleep 0.5; cat '%s' >> '%s') >/dev/null 2>&1 &" % (t["pending"], t["log"]))
    elif t["status"] == "blocked": fail("blocked", 9)
    elif not (home / "swallowed").exists():
        with open(t["log"], "a") as log: log.write(json.dumps(dict(type="user", message=dict(role="user", content=a[-1]))) + "\\n")
else: sys.exit("fake hc: " + " ".join(a))
"""
MENU = """ > second message
  ⎿  You've hit your weekly limit · resets Dec 26, 5:56pm (Europe/Istanbul)
╭──────────────────────────────────────────────────────────╮
│ What do you want to do?                                  │
│ ❯ 1. Stop and wait for limit to reset                    │
│   2. Wait here, then continue automatically at Dec 26    │
│   3. Switch to usage credits                             │
│ Enter to confirm · Esc to cancel                         │
╰──────────────────────────────────────────────────────────╯
"""
PERMISSION = """ Bash command
 Do you want to proceed?
 ❯ 1. Yes
   2. No, and tell Claude what to do differently (esc)
 Esc to cancel · Tab to amend
"""
ACCOUNT = """ This session belongs to another account
 ❯ 1. Continue this session as work@example.test
   2. Continue, and don't ask again for work@example.test
   3. Change login
 Enter to confirm · Esc to cancel
"""


class Home(accounts.Home):
    def __init__(self, base, name, second=True, auto=False):
        super().__init__(base, name)
        if not auto:
            self.toml.parent.mkdir(parents=True)
            self.toml.write_text("account_auto_switch = false\n")
        self.log = self.home / ".cache/ai-runs/setup/lane-watch.log"
        (self.home / "stubs/hc").write_text(HC)
        (self.home / "stubs/hc").chmod(0o755)
        (self.home / "terms").mkdir()
        (self.seat / "sessions").mkdir()
        self.processes, self.main, self.work = [], accounts.login("main"), accounts.login("work")
        self.sign_in(self.main)
        if second:
            self.add("work", self.work)
        self.stops = self.home / ".local/state/lonca/limit-stops.json"

    def session(self, address, *entries, status="idle", screen="> ", env=None, **term):
        """A terminal in which a Claude has a session with these last messages."""
        pid = subprocess.Popen(["sleep", "300"], env={**self.env, **(env or {})})
        self.processes.append(pid)
        log = self.seat / f"projects/-work/session-{address}.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text("".join(json.dumps(e) + "\n" for e in entries))
        (self.seat / f"sessions/{pid.pid}.json").write_text(json.dumps({"pid": pid.pid, "sessionId": f"session-{address}"}))
        self.put(address, status=status, screen=screen, log=str(log), state="live", agent="claude-code", created_ms=7, cwd=term.pop("cwd", "/"),
                 foreground={"pid": pid.pid}, **term)
        return log

    def switch_session(self, address):
        """`/clear`: the Claude in this terminal has another session, without a transcript yet."""
        pid = json.loads((self.home / f"terms/{address}.json").read_text())["foreground"]["pid"]
        (self.seat / f"sessions/{pid}.json").write_text(json.dumps({"pid": pid, "sessionId": "session-new"}))

    def put(self, address, **fields):
        file = self.home / f"terms/{address}.json"
        old = json.loads(file.read_text()) if file.exists() else {"address": address}
        file.write_text(json.dumps({**old, **fields}))

    def typed(self):
        """What reached a terminal since the last look."""
        file = self.home / "typed"
        lines = [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []
        file.unlink(missing_ok=True)
        return sorted([kind, to, text.split("] ", 1)[-1]] for kind, to, text in lines)

    def hook(self, address, error="rate_limit", session=None, check=False):
        """The hook; the check it starts in the background only with `check`."""
        event = {"hook_event_name": "StopFailure", "error": error, "session_id": session or f"session-{address}"}
        command = [SRC / "bin/limit-stop"] if check else [sys.executable, "-c", "import lonca_stops as s\ns.detached = lambda *a: None\ns.main([])"]
        r = subprocess.run(command, input=json.dumps(event), capture_output=True, text=True, timeout=60,
                           env={**self.env, "PYTHONPATH": accounts.code_path(self.home, SRC / "bin"), "HC_TERMINAL_ID": address})
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), r

    def recorded(self):
        return json.loads(self.stops.read_text()) if self.stops.exists() else {}

    def watch(self, before=""):
        return self.python(f"import json, lonca_stops as s\n{before}\nprint(json.dumps(s.watch()))")

    def later(self):
        """A minute after the last message."""
        self.stops.write_text(json.dumps({k: {**v, "sent": 0} for k, v in self.recorded().items()}))

    def end(self):
        for process in self.processes:
            process.kill()
            process.wait()


def said(role, text, **more):
    return {"type": role, "timestamp": more.pop("at", stamp(time.time())), "message": {"role": role, "content": [{"type": "text", "text": text}]}, **more}


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def limit(at=None, window="five_hour", reset=1999999999):
    """The entry Claude 2.1.355 writes at a usage limit."""
    return said("assistant", "You've hit your limit", at=stamp(at or time.time()), isApiErrorMessage=True, apiError="usage_limit_reached", error="rate_limit",
                apiErrorStatus=429, quotaLimits={"status": "rejected", "resetsAt": reset, "rateLimitType": window})


ASKED = said("user", "work on it")
AFTER = {"type": "system", "subtype": "informational", "content": "Usage limit reached · set to continue automatically"}   # Claude's own line below a stop


def recording(h):
    """The hook: this session, its account and its reset time; nothing for any other error or session."""
    log = h.session("t1", ASKED)
    writer = subprocess.Popen(["sh", "-c", f"sleep 1; cat >> '{log}'"], stdin=subprocess.PIPE, text=True)   # the transcript is written after the hook starts
    writer.stdin.write(json.dumps(limit()) + "\n" + json.dumps(AFTER) + "\n")
    writer.stdin.close()
    h.hook("t1")
    writer.wait()
    stop = h.recorded()["session-t1"]
    assert (stop["account"], stop["reset"], stop["window"], stop["terminal"], stop["by"]) == (["person-main", "org-main"], 1999999999, "five_hour", "t1", "hook"), stop
    h.stops.unlink()

    overload = said("assistant", "Server is temporarily limiting requests", isApiErrorMessage=True, error="rate_limit", apiErrorStatus=429)
    h.session("t2", ASKED, overload)
    h.hook("t2")   # another account does not help
    h.hook("t1", error="server_error")
    h.hook("t1", session="session-of-a-claude-p-below-it")
    h.session("t3", ASKED, limit(), env={"CLAUDE_CONFIG_DIR": str(h.home / "elsewhere")})
    h.hook("t3")
    h.session("t4", ASKED, limit(), env={"ANTHROPIC_API_KEY": "x"})
    h.hook("t4")
    assert h.recorded() == {}, h.recorded()


def continuing(h):
    """`use` continues the stopped sessions, those the hook missed too, and only them."""
    h.session("t1", ASKED, limit(), AFTER)
    h.hook("t1")
    h.session("t2", ASKED, limit(window="seven_day"), status="blocked", screen=MENU)
    h.session("t3", ASKED, limit(), said("user", "go on"), said("assistant", "done"))
    h.session("t4", ASKED, status="working")
    h.session("t5", ASKED, status="blocked", screen=PERMISSION)
    h.session("t6", ASKED, limit(), env={"CLAUDE_CONFIG_DIR": str(h.home / "elsewhere")})
    gone = h.session("t7", ASKED, limit())
    h.put("t7", state="finished")
    out = h.run("use", "claude", "work").stdout
    assert h.typed() == [["keys", "t2", "esc"], ["send", "t1", TEXT], ["send", "t2", TEXT]], out
    if accounts.MACOS:   # Claude reads the Keychain again after 30 s; the fake sleep returns at once
        assert "35 seconds" in out and 30 < float((h.home / "slept").read_text().split()[0]) <= 35, out
    assert "t1 was told to go on" in out and "t2 was told to go on" in out and gone.exists(), out
    h.watch()
    assert h.typed() == [] and h.recorded() == {}, "a session that went on was told again"

    # a stop of the account in use waits for a switch (its own reset time: with the old one's it would be a late reply of the old account)
    h.session("t1", ASKED, limit(reset=1999990000))
    h.watch()
    assert h.typed() == [] and h.recorded()["session-t1"]["account"] == ["person-work", "org-work"]
    # an hc that does not answer costs the switch nothing and loses no record
    (h.home / "hc.silent").touch()
    h.run("use", "claude", "main")
    assert h.typed() == [] and "session-t1" in h.recorded()
    (h.home / "hc.silent").unlink()
    h.watch()   # the backstop
    assert h.typed() == [["send", "t1", TEXT]]


def dialogs(h):
    """A key goes only to the exact dialog, in a terminal hc calls blocked, whose last message is the stop."""
    quoted = MENU + PERMISSION
    h.session("t1", ASKED, limit(), status="blocked", screen=quoted)
    h.session("t2", ASKED, limit(), status="idle", screen=MENU)
    h.session("t3", ASKED, limit(), status="blocked", screen=ACCOUNT)
    h.session("t4", ASKED, limit(), said("user", "next"), status="blocked", screen=MENU)
    h.session("t5", ASKED, limit(), status="blocked", screen=MENU.replace("Stop and wait for limit to reset", "Buy more"))
    h.session("t6", ASKED, limit(), status="blocked", screen=MENU.replace("What do you want to do?", "Which plan do you want?"))
    out = h.run("use", "claude", "work").stdout
    assert h.typed() == [], "a key or a text went into a dialog Lonca must leave alone"
    for address in ("t1", "t2", "t3", "t5", "t6"):
        assert f"{address} stopped at a usage limit and was not continued" in out, out
    assert "t4" not in out and "Continue, and don't ask again" in out, out
    assert json.loads(h.watch()) == [], "the same trouble was told twice"

    # once the live test has recorded the account dialog's row and key
    known = "s.WAIT = 1; s.ACCOUNT_ROW = r\"(?:❯ ?)?(\\d)\\. Continue, and don['’]t ask again.*\""
    h.watch(known)
    assert h.typed() == [["keys", "t3", "2"], ["send", "t3", TEXT]]
    # Claude then sends the message that opened the dialog: no second one
    (h.home / "pending").write_text(json.dumps(said("user", TEXT)) + "\n")
    h.session("t3", ASKED, limit(at=time.time() - 9), status="blocked", screen=ACCOUNT, pending=str(h.home / "pending"))
    h.python(f"import lonca_stops as s\ns.account_of = lambda *a: ['person-main', 'org-main']\ns.scan()")
    h.watch(known.replace("WAIT = 1", "WAIT = 5"))
    assert h.typed() == [["keys", "t3", "2"]]
    # a menu that stays open gets no text
    (h.home / "stays").touch()
    h.put("t2", status="blocked")
    assert "stayed open" in h.watch("s.WAIT = 1")
    assert h.typed() == [["keys", "t2", "esc"]]


def again(h):
    """A second message, never a third; a late reply of the old account still counts as its stop."""
    stop = limit()
    log = h.session("t1", ASKED, stop)
    h.run("use", "claude", "work")
    assert h.typed() == [["send", "t1", TEXT]]
    late = limit()   # the same window and reset, right after the switch
    with log.open("a") as f:
        f.write(json.dumps(late) + "\n")
    h.hook("t1")
    assert h.recorded()["session-t1"]["account"] == ["person-main", "org-main"]
    h.watch()
    assert h.typed() == [["send", "t1", TEXT]]
    with log.open("a") as f:
        f.write(json.dumps(limit()) + "\n")
    assert "stopped again" in h.watch() and h.typed() == []
    # the new account at its own limit is no late reply
    with log.open("a") as f:
        f.write(json.dumps(limit(reset=1999990000)) + "\n")
    h.hook("t1")
    stop = h.recorded()["session-t1"]
    assert (stop["account"], stop["tries"]) == (["person-work", "org-work"], 0), stop
    # a message that never arrived is sent once more, but not at once
    (h.home / "swallowed").touch()
    h.run("use", "claude", "main")
    h.watch()
    assert h.typed() == [["send", "t1", TEXT]]
    h.later()
    h.watch()
    assert h.typed() == [["send", "t1", TEXT]]


def moved_on(h):
    """The terminal runs another session by now, and the scan could not tell: neither a key nor a text goes there."""
    for address, screen, status in (("t1", "> ", "idle"), ("t2", MENU, "blocked")):
        h.session(address, ASKED, limit(), screen=screen, status=status)
        h.hook(address)
        h.switch_session(address)
    h.run("use", "claude", "work")
    assert h.typed() == [] and {*h.recorded()} == {"session-t1", "session-t2"}, h.recorded()


def pruning(h):
    """What no scan settles goes a day after its reset time, and the file holds 200 stops at most."""
    now = time.time()
    old = lambda at, reset: {"at": at, "reset": reset, "window": "five_hour", "account": ["a", "b"], "tries": 0, "terminal": "t9", "by": "hook"}
    h.session("t1", ASKED, limit(reset=int(now) - 90000))
    h.stops.parent.mkdir(parents=True, exist_ok=True)
    h.stops.write_text(json.dumps({"over": old(now - 99999, now - 86500), "resets": old(now - 9, now + 9), "just": old(now - 9999, now - 60), "none": old(now - 9, None)}))
    h.hook("t1")
    assert {*h.recorded()} == {"resets", "just", "none", "session-t1"}, h.recorded()
    h.stops.write_text(json.dumps({f"s{n}": old(now - n, now + 9999) for n in range(300)}))
    h.hook("t1")
    left = h.recorded()
    assert len(left) == 200 and "session-t1" in left and "s0" in left and "s299" not in left, len(left)


def one_account(h):
    """Nothing is recorded without a second account; `use` finds the stop once there is one."""
    h.session("t1", ASKED, limit())
    h.hook("t1")
    assert not h.stops.exists() and json.loads(h.watch()) == [] and not h.stops.exists()
    h.add("work", h.work)
    h.run("use", "claude", "work")
    assert h.typed() == [["send", "t1", TEXT]]


def lanes(h):
    """A paused lane gets nothing; trouble in a lane goes to its lead."""
    def run(*args, cwd=h.home):
        r = subprocess.run([str(a) for a in args], cwd=cwd, env=h.env, capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, (args, r.stdout, r.stderr)
        return r.stdout.strip()
    (h.home / "lonca").symlink_to(SRC, target_is_directory=True)
    shop = h.home / "work/shop"
    shop.mkdir(parents=True)
    run("git", "init", "-q", "-b", "main", shop)
    run("git", "-C", shop, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i")
    run(sys.executable, SRC / "bin/lonca", "init", "--agents", "codex", shop)
    for name, address in (("one", "t1"), ("two", "t2")):
        tree = Path(run(sys.executable, SRC / "bin/lonca_registry.py", "--branch-path", "--", shop, name))
        run("git", "-C", shop, "worktree", "add", "-q", tree, "-b", name)
        temp = h.home / f"tmp/lane-{name}"
        temp.mkdir(parents=True, mode=0o700)
        result = h.home / f".cache/ai-runs/shop/{name}/result.md"
        result.parent.mkdir(parents=True)
        lane_id = run(SRC / "bin/lane-record", name, tree, "lead", "claude:implementer", "main", result, "", name, shop, shop, temp, "1")
        h.session(address, ASKED, limit(), name=name, labels={"lonca.run": str(temp)}, argv=[f"LONCA_LANE_ID={lane_id}"],
                  status="blocked" if name == "one" else "idle", screen=PERMISSION if name == "one" else "> ")
    h.session("lead", ASKED, said("assistant", "waiting"))
    h.python("import lonca_registry as r\nrec = next(x for _, x in r.records(r.registered()) if x['name'] == 'two')\nr.save(r.lane_watch_path(rec), {'paused': True})")
    h.run("use", "claude", "work")
    typed = h.typed()
    assert len(typed) == 1 and typed[0][:2] == ["send", "lead"] and "STUCK: one stopped at a usage limit" in typed[0][2], typed


# ---- the automatic switch

def limits(h, change=None):
    """The accounts' reset times; `change` replaces some, as when time passes."""
    file = h.root / "state.json"
    data = json.loads(file.read_text())
    for account in data["claude"]["accounts"]:
        if account["name"] in (change or {}):
            account["limit"]["reset"] = change[account["name"]]
    if change:
        file.write_text(json.dumps(data))
    return {a["name"]: a["limit"]["reset"] for a in data["claude"]["accounts"] if a.get("limit")}


def project(h):
    """A Lonca project and its digest."""
    shop = h.home / "shop"
    shop.mkdir()
    (shop / ".lonca.toml").write_text('name = "shop"\n')
    digest = shop / ".lonca/digest.jsonl"
    return shop, lambda: [json.loads(line) for line in digest.read_text().splitlines()] if digest.exists() else []


def automatic(h):
    """A stop moves work to the next account within seconds, for every stopped session, and nothing moves back."""
    h.toml.unlink()   # on without the setting
    h.session("t1", ASKED, limit())
    h.session("t2", ASKED, limit(window="seven_day"), status="blocked", screen=MENU)   # its hook never ran
    h.session("t3", ASKED, status="working")
    h.hook("t1", check=True)
    end = time.monotonic() + 60
    while not (h.log.exists() and "t2 was told" in h.log.read_text()) and time.monotonic() < end:
        time.sleep(0.2)
    h.agree(h.work, main=h.main)
    assert h.typed() == [["keys", "t2", "esc"], ["send", "t1", TEXT], ["send", "t2", TEXT]]
    log = h.log.read_text()
    assert log.index("main is at its usage limit until") < log.index("switched from main to work") < log.index("t1 was told to go on"), log
    # a request of the old account that was under way says nothing about the new one, also when the first stop's record is gone
    h.watch()
    h.session("t3", ASKED, limit())
    h.watch()
    h.agree(h.work, main=h.main)
    assert h.typed() == [["send", "t3", TEXT]] and {*limits(h)} == {"main"}, limits(h)
    # the old account's reset changes nothing
    limits(h, {"main": time.time() - 1})
    h.watch()
    h.agree(h.work, main=h.main)
    # the next stop does; it has to be one of the new account
    h.session("t3", ASKED, limit(at=time.time() - 3600, reset=1999990000))
    h.watch()
    h.agree(h.work, main=h.main)
    h.typed()
    h.session("t3", ASKED, limit(reset=1999990000))
    h.watch()
    h.agree(h.main, work=h.work)
    assert h.typed() == [["send", "t3", TEXT]]


def choosing(h):
    """The first account that is signed in and not limited, on a real stop only."""
    third, fourth = accounts.login("third"), accounts.login("fourth")
    h.add("third", third)
    h.add("fourth", fourth)
    overload = said("assistant", "Server is temporarily limiting requests", isApiErrorMessage=True, error="rate_limit", apiErrorStatus=429)
    h.session("t1", ASKED, overload)
    h.watch()
    h.agree(h.main, work=h.work, third=third, fourth=fourth)
    # off: the limit is kept, nothing moves; a setting nobody can read is not taken for "on"
    h.session("t1", ASKED, limit())
    for text, why in (("account_auto_switch = false\n", ""), ("account_auto_switch = \"no\"\n", "account_auto_switch")):
        h.toml.write_text(text)
        assert why in h.watch()
        h.agree(h.main, work=h.work, third=third, fourth=fourth)
    assert limits(h) == {"main": 1999999999} and h.typed() == []
    h.toml.write_text("account_auto_switch = true\n")
    # work is signed out, a session runs in the folder of third
    folders = {a["name"]: h.root / "claude" / a["folder"] for a in h.state()["accounts"]}
    accounts.credentials(folders["work"]).unlink()
    h.processes.append(subprocess.Popen(["sleep", "300"], env={**h.env, "CLAUDE_CONFIG_DIR": str(folders["third"])}))
    time.sleep(0.2)
    h.watch()
    h.agree(fourth, main=h.main, third=third)
    assert h.typed() == [["send", "t1", TEXT]]


def by_hand(h):
    """`use` puts an account back that was out, also the one in use, and keeps the limit of the one before."""
    h.session("t1", ASKED, limit(reset=None))   # a spend limit: no reset time
    h.toml.write_text("account_auto_switch = false\n")
    h.run("use", "claude", "work")
    assert limits(h) == {"main": None} and h.typed() == [["send", "t1", TEXT]]
    assert "until you use it again" in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    h.run("use", "claude", "main")
    assert limits(h) == {}
    h.session("t1", ASKED, limit(reset=None))
    h.watch()
    assert limits(h) == {"main": None} and h.typed() == []
    h.run("use", "claude", "main")   # the user raised it
    assert limits(h) == {} and h.typed() == [["send", "t1", TEXT]]


def all_out(h):
    """One urgent message to the owner, no switch, and work goes on at the earliest reset, on that account."""
    shop, digest = project(h)
    now = int(time.time())
    h.session("t1", ASKED, limit(reset=now + 5000), cwd=str(shop))
    h.watch()
    h.agree(h.work, main=h.main)
    h.typed()
    h.session("t1", ASKED, limit(reset=now + 9000), cwd=str(shop))
    (h.home / "hc.silent").touch()
    h.watch()
    (h.home / "hc.silent").unlink()
    for _ in range(3):
        h.watch()
    h.agree(h.work, main=h.main)
    items = digest()
    assert h.typed() == [] and len(items) == 1 and items[0]["kind"] == "urgent" and items[0]["by"] == "lane-watch", items
    assert time.strftime("%H:%M", time.localtime(now + 5000)) in items[0]["title"] and "main" in items[0]["text"] and "work" in items[0]["text"], items
    limits(h, {"main": now - 1})
    h.watch()
    h.agree(h.main, work=h.work)
    assert h.typed() == [["send", "t1", TEXT]] and len(digest()) == 1
    # the account in use is the first to come back: no move. A new time without accounts is told again
    h.session("t1", ASKED, limit(reset=now + 7000), cwd=str(shop))
    h.watch()
    h.agree(h.main, work=h.work)
    assert len(digest()) == 2 and h.typed() == []
    limits(h, {"main": now - 1})
    log = h.seat / "projects/-work/session-t1.jsonl"
    log.write_text(log.read_text().replace(str(now + 7000), str(now - 1)))
    h.stops.write_text(h.stops.read_text().replace(str(now + 7000), str(now - 1)))
    h.watch()
    h.agree(h.main, work=h.work)
    assert h.typed() == [["send", "t1", TEXT]]


def forged(h):
    """A record is no reason to switch: the stop has to be the last message of the session that runs in the terminal."""
    h.session("t1", ASKED, said("assistant", "done"))
    real = {"at": time.time(), "reset": 1999999999, "window": "five_hour", "account": ["person-main", "org-main"], "tries": 0, "terminal": "t1", "by": "hook"}
    h.stops.parent.mkdir(parents=True, exist_ok=True)
    h.session("t2")   # nobody can tell what its last message is: its record stays
    for terminal in ("t1", "t2", "t9"):
        h.stops.write_text(json.dumps({"session-t1": {**real, "terminal": terminal}, "session-x": real}))
        r = subprocess.run([SRC / "bin/limit-stop", "check"], env={**h.env, "LONCA_LANE": "x"}, capture_output=True, text=True, timeout=60)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), r
        h.agree(h.main, work=h.work)
    assert limits(h) == {} and h.typed() == []
    # nonsense in place of a reset time is none
    h.session("t1", ASKED, limit(reset="soon"))
    h.watch()
    assert limits(h) == {"main": None}
    h.agree(h.work, main=h.main)


def at_once(h):
    """Several checks together move once; one that finds a cut-off move finishes it first."""
    h.session("t1", ASKED, limit())
    checks = [subprocess.Popen([SRC / "bin/limit-stop", "check"], env=h.env) for _ in range(4)]
    assert [c.wait(60) for c in checks] == [0] * 4
    h.agree(h.work, main=h.main)
    assert h.typed() == [["send", "t1", TEXT]] and h.log.read_text().count("switched from") == 1, h.log.read_text()
    for at in range(1, 99):
        twin = h.twin(f"cut-{at}")
        if twin.run("use", "claude", "main", killed=at).returncode == 0:
            break
        if not twin.state()["journal"]:
            continue
        twin.expire_locks()
        twin.stops = twin.home / h.stops.relative_to(h.home)
        twin.session("t1", ASKED, limit(reset=1999990000))
        twin.processes = twin.processes[-1:]
        twin.watch()
        twin.end()
        assert not twin.state()["journal"] and sorted([*twin.parked(), twin.seated()["claudeAiOauth"]["refreshToken"]]) == sorted(map(accounts.rt, (h.main, h.work)))
    assert at > 5, at


def omarchys(h):
    """Omarchy's ~/.claude keeps its login."""
    registry = h.home / ".local/state/omarchy/agents/accounts/claude.json"
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"accounts": [{"id": "a", "primary": True}, {"id": "b"}]}))
    h.session("t1", ASKED, limit())
    h.watch()
    h.agree(h.main, work=h.work)
    assert h.typed() == [] and limits(h) == {}


def doctors(h):
    """`lonca doctor` and `list`: each account, its limit, the last switch."""
    look = lambda: h.python("import lonca_doctor as d\nd.accounts_check()\nprint(d.problems)")
    reset = int(time.time()) + 90000
    h.session("t1", ASKED, limit(reset=reset))
    h.watch()
    until = "at its usage limit until " + time.strftime("%Y-%m-%d %H:%M", time.localtime(reset))
    out = look()
    assert f"main: waiting, {until}" in out and "work: in use" in out and out.count("usage limit until") == 1 and out.endswith("\n0\n"), out
    assert "last switch: main to work, " + time.strftime("%Y-%m-%d") in out and "automatic switch: on" in out and "@example.test" not in out, out
    assert until in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    h.toml.write_text("account_auto_switch = \"no\"\n")
    out = look()
    assert "FAIL" in out and "account_auto_switch" in out, out


def dead(name, **token):
    """An invented sign-in with these fields of its login changed."""
    one = accounts.login(name)
    one["credentials"]["claudeAiOauth"].update(token)
    return one


def refused(at=None):
    """What a session shows when its account's sign-in does not work any more."""
    return said("assistant", "Login expired · Please run /login", at=stamp(at or time.time()), isApiErrorMessage=True, error="authentication_failed")


def ask():
    return said("user", "go on")


def stored(h):
    """The waiting logins of the accounts, by name."""
    return {a["name"]: accounts.credentials(h.root / "claude" / a["folder"]) for a in h.state()["accounts"]}


def expired(h):
    """A waiting sign-in that ended or has no refresh token is passed over and told once; an expired access token is normal."""
    shop, digest = project(h)
    later = int(time.time() + 9e5) * 1000
    ended, valid = accounts.login("ended"), dead("valid", expiresAt=1, refreshTokenExpiresAt=later)
    h.add("ended", ended)
    h.add("valid", valid)
    change = lambda name, **token: stored(h)[name].write_text(json.dumps({**json.loads(stored(h)[name].read_text()), "claudeAiOauth": token}))
    token = h.work["credentials"]["claudeAiOauth"]
    change("work", **{k: v for k, v in token.items() if k != "refreshToken"})
    change("ended", **ended["credentials"]["claudeAiOauth"], refreshTokenExpiresAt=int(time.time() - 60) * 1000)
    h.session("t1", ASKED, limit(), cwd=str(shop))
    h.watch()
    assert h.person() == "person-valid" and h.typed() == [["send", "t1", TEXT]], h.person()
    items = digest()
    assert len(items) == 1 and items[0]["kind"] == "urgent", items
    listed, report = h.run("list").stdout, h.python("import lonca_doctor as d\nd.accounts_check()")
    for name in ("work", "ended"):
        command = f"lonca account add claude {name}"
        assert command in items[0]["text"] and f"needs sign-in: {command}" in next(l for l in listed.splitlines() if f" {name} " in l), (items, listed)
        assert f"{name}: needs sign-in: {command}" in report, report
    assert "valid" not in items[0]["text"] and listed.count("needs sign-in") == 2, (items, listed)
    assert "needs sign-in" in h.run("use", "claude", "ended", ok=False).stderr and h.person() == "person-valid"
    h.session("t1", ASKED, limit(reset=1999990000), cwd=str(shop))   # every account is out: one more message, without the commands again
    h.watch()
    h.watch()
    assert len(digest()) == 2 and "add claude" not in digest()[1]["text"], digest()
    # many names do not fit the digest's row: it says how many
    h.python("import lonca_stops as s, json\n"
             f"s.told = lambda *a: None\nassert 'told in' in s.tell_owner([dict(at=1, terminal='t1')], False, ['a' * 32, 'b' * 32])[0]")
    assert "2 accounts" in digest()[-1]["title"]
    # signed in again: usable
    h.add("ended", accounts.login("ended"))
    h.watch()
    assert h.person() == "person-ended" and len(digest()) == 3


def failing(h):
    """A sign-in that fails in use, with the login cleared as Claude does it, left there, or without its refresh token: the next account."""
    shop, digest = project(h)
    third = accounts.login("third")
    h.add("third", third)
    h.session("t1", ask(), limit(), cwd=str(shop))
    h.watch()
    h.agree(h.work, main=h.main, third=third)
    # a request sent before the switch says nothing about the new account
    h.session("t2", said("user", "x", at=stamp(time.time() - 30)), refused(), cwd=str(shop))
    h.typed()
    h.watch()
    h.agree(h.work, main=h.main, third=third)
    assert [t[:2] for t in h.typed()] == [["send", "t2"]] and digest() == []
    credentials = json.loads(h.login.read_text())
    for case in ("cleared", "emptied", "left", "no profile"):
        twin = h.twin(f"failing-{case.replace(' ', '-')}")
        twin.stops, twin.log, twin.processes = twin.home / h.stops.relative_to(h.home), twin.home / h.log.relative_to(h.home), []
        machine = {k: v for k, v in credentials.items() if k in accounts.MACHINE}
        if case != "left":
            left = {"claudeAiOauth": {"accessToken": "", "refreshToken": "", "expiresAt": 0}} if case == "emptied" else {}
            twin.login.write_text(json.dumps({**machine, **left}))
        if case == "no profile":
            twin.config.write_text(json.dumps({k: v for k, v in json.loads(twin.config.read_text()).items() if k != "oauthAccount"}))
        for old in (twin.home / "terms").glob("*.json"):
            old.unlink()
        try:
            twin.session("t1", ask(), refused(), cwd=str(twin.home / "shop"))
            twin.session("t2", ask(), refused(), cwd=str(twin.home / "shop"))
            twin.hook("t1", error="authentication_failed")
            assert twin.recorded()["session-t1"]["by"] == "hook"
            log = twin.watch()
            assert twin.person() == "person-third" and [t[:2] for t in twin.typed()] == [["send", "t1"], ["send", "t2"]], (case, log, twin.person())
            twin.watch()
            _, items = shop, [json.loads(l) for l in (twin.home / "shop/.lonca/digest.jsonl").read_text().splitlines()]
            assert len(items) == 1 and "lonca account add claude work" in items[0]["text"], items
            assert "needs sign-in" in next(l for l in twin.run("list").stdout.splitlines() if " work " in l)
            # the last one fails too: one message, and nothing is tried again
            for old in (twin.home / "terms").glob("*.json"):
                old.unlink()
            twin.login.write_text(json.dumps(machine))
            twin.session("t1", ask(), refused(), cwd=str(twin.home / "shop"))
            for _ in range(3):
                twin.later()
                twin.watch()
            items = [json.loads(l) for l in (twin.home / "shop/.lonca/digest.jsonl").read_text().splitlines()]
            assert twin.typed() == [] and len(items) == 2 and "add claude third" in items[1]["text"] and "main is at its usage limit" in items[1]["text"], items
            # main is back: work goes on there
            limits(twin, {"main": time.time() - 1})
            twin.watch()
            assert twin.person() == "person-main" and [t[:2] for t in twin.typed()] == [["send", "t1"]]
        finally:
            twin.end()


def login_by_hand(h):
    """`/login` in the seat puts the account back that needed a sign-in, and its stopped sessions go on."""
    h.run("remove", "claude", "work")
    h.add("spare", dead("spare", refreshTokenExpiresAt=1000))
    h.session("t1", ask(), refused(at=time.time() - 2))
    h.login.write_text(json.dumps(accounts.MACHINE))
    h.watch()
    assert "needs sign-in" in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    assert h.typed() == []
    h.sign_in(accounts.login("main"))
    h.watch()
    assert [t[:2] for t in h.typed()] == [["send", "t1"]] and "in use" in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    assert "main" not in limits(h)


def rewritten(h):
    """The file of a dead login that Claude left there also holds MCP logins: only another login of the account is a new sign-in."""
    shop, digest = project(h)
    seat, waiting = h.login, stored(h)["work"]
    os.utime(seat, (time.time() - 5,) * 2)   # not written in the second of the stop
    parked = json.loads(waiting.read_text())
    del parked["claudeAiOauth"]["refreshToken"]
    waiting.write_text(json.dumps(parked))
    h.session("t1", ask(), refused(), cwd=str(shop))
    h.watch()
    assert h.typed() == [] and len(digest()) == 1, digest()
    for n in range(3):
        time.sleep(0.02)
        seat.write_text(json.dumps({**json.loads(seat.read_text()), "mcpOAuth": {"server": {"accessToken": f"mcp-{n}"}}}))
        log = h.watch()
        assert h.typed() == [] and len(digest()) == 1, (n, log, digest())
        assert "needs sign-in" in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    new = json.loads(seat.read_text())
    new["claudeAiOauth"].update(accessToken="new-access", refreshToken="new-refresh")
    seat.write_text(json.dumps(new))
    h.watch()
    assert [t[:2] for t in h.typed()] == [["send", "t1"]] and "needs sign-in" not in next(l for l in h.run("list").stdout.splitlines() if " main " in l)
    assert len(digest()) == 1
    # signed in again before Lonca saw the stop: the new login is not blamed for it
    h.session("t2", said("user", "x", at=stamp(time.time() - 9)), refused(at=time.time() - 8), cwd=str(shop))
    new["claudeAiOauth"].update(accessToken="newer-access", refreshToken="newer-refresh")
    seat.write_text(json.dumps(new))
    (h.root / "state.json").write_text(json.dumps({"claude": {**h.state(), "since": 0}}))
    h.watch()
    assert ["send", "t2"] in [t[:2] for t in h.typed()] and "main" not in limits(h) and len(digest()) == 1


AUTOMATIC = (automatic, choosing, by_hand, all_out, forged, at_once, omarchys, doctors, expired, failing, login_by_hand, rewritten)


def main(base):
    if sys.platform != "linux":
        return print("limit-stops: runs on Linux only, also for macOS (--macos)")
    for test in (recording, continuing, dialogs, again, moved_on, pruning, one_account, lanes, *AUTOMATIC):
        h = Home(base, test.__name__, second=test is not one_account, auto=test in AUTOMATIC)
        try:
            test(h)
        finally:
            h.end()
        print(f"limit-stops: {test.__name__} ok", flush=True)


if __name__ == "__main__":
    lead_shell()
    with temporary_home() as fixture:
        main(fixture)
