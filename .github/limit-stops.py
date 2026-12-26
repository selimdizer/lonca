#!/usr/bin/env python3
"""Sessions that stopped at a usage limit go on after `lonca account use`: the StopFailure hook records them, only the two known dialogs get a
key, Enter is never pressed, everything else is left alone. Throwaway HOME, invented logins, a fake hc; the fake Claudes are `sleep` processes."""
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
    def __init__(self, base, name, second=True):
        super().__init__(base, name)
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
        self.put(address, status=status, screen=screen, log=str(log), state="live", agent="claude-code", created_ms=7, cwd="/",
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

    def hook(self, address, error="rate_limit", session=None, **env):
        event = {"hook_event_name": "StopFailure", "error": error, "session_id": session or f"session-{address}"}
        r = subprocess.run([SRC / "bin/limit-stop"], input=json.dumps(event), capture_output=True, text=True, timeout=60,
                           env={**self.env, "HC_TERMINAL_ID": address, **env})
        assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), r

    def recorded(self):
        return json.loads(self.stops.read_text()) if self.stops.exists() else {}

    def python(self, code):
        r = subprocess.run([sys.executable, "-c", code], cwd=self.home, env={**self.env, "PYTHONPATH": str(SRC / "bin")}, capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr
        return r.stdout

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
    h.hook("t1", error="authentication_failed")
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
    assert "t1 was told to go on" in out and "t2 was told to go on" in out and gone.exists(), out
    h.watch()
    assert h.typed() == [] and h.recorded() == {}, "a session that went on was told again"

    # a stop of the account in use waits for a switch
    h.session("t1", ASKED, limit())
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


def main(base):
    if sys.platform != "linux":
        return print("limit-stops: `lonca account` is for Linux so far")
    for test in (recording, continuing, dialogs, again, moved_on, pruning, one_account, lanes):
        h = Home(base, test.__name__, second=test is not one_account)
        try:
            test(h)
        finally:
            h.end()
        print(f"limit-stops: {test.__name__} ok", flush=True)


if __name__ == "__main__":
    lead_shell()
    with temporary_home() as fixture:
        main(fixture)
