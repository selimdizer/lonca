"""Codex sessions that stopped at a usage limit (docs/design/accounts.md, section 4), looked for by lane-watch and `lonca account use codex`.

Codex keeps the account it started on. So a lane is paused and the same session resumed in the next account's home; any other session was
started by the owner and is never restarted: it is told the command that goes on with it. Once the account of a session is in again, both
are told to go on.
"""
import os
import shlex
import subprocess
import time

import lonca_codex as codex
from lonca_accounts import auto_switch, clock, limit_text, limited, note_limit
from lonca_closing import BIN, lane_of, outside_env, resume
from lonca_lead import CLOCK, process
from lonca_logins import STORE
from lonca_registry import STATE, framed, hc_term, hc_terminals, lane_paused, lane_watch_path, read_state, save, state_lock
from lonca_stops import KEEP, SETTLE, TEXT, TRIES, digest, tell
from lonca_stuck import codex_sessions, codex_stop, tail_entries

# "sessions": session id -> what was done about its stop; "out": the lists of accounts of which the owner knows that all are out
RECORD = STATE / "codex-stops.json"


def scan(state, record):
    """The live Codex sessions whose last turn ended at a usage limit of the account they run on: [{"session", "terminal", "account", "folder",
    "lane", "at", "reset", "window"}]. What a session was told is dropped from the record once it goes on."""
    terminals, _ = hc_terminals()
    found = []
    for address in (t["address"] for t in terminals if t.get("state") == "live" and t.get("agent") == "codex"):
        term, known = hc_term(address)
        front = term.get("foreground") or {}
        if not known or not front.get("pid"):
            continue
        try:
            account = codex.account_at(state, STORE.environment(front["pid"]))
        except OSError:
            continue
        lane = lane_of(address, term, known)
        folder, (since, _) = lane["worktree"] if lane else front.get("cwd") or term.get("cwd"), process(front["pid"])
        if account and folder and since:
            found.append((address, account["name"], lane, os.path.realpath(folder), since))
    stops = []
    for address, account, lane, folder, since in found:
        # shortcut: Codex names no session for a process, so two terminals in one folder cannot be told apart and are left alone; when hc or
        # Codex tells which session a terminal has open
        if [f for _, _, _, f, _ in found].count(folder) > 1:
            continue
        session, path = next(codex_sessions(folder, since), (None, None))
        stop = codex_stop(tail_entries(path)) if session else None
        done = record["sessions"].get(session, {})
        if not stop:
            if time.time() - done.get("sent", 0) > SETTLE:   # else the message can still end at the limit again
                record["sessions"].pop(session, None)
        # A resumed session carries its last message along: that stop belongs to the account it had before.
        elif stop["at"] > done.get("moved", 0) and stop["at"] >= since - CLOCK:
            stops.append({**stop, "session": session, "terminal": address, "account": account, "folder": folder, "lane": lane})
    return stops


def decide(state, stops):
    """Note the limits and pick the account of each project with a stopped session. Returns log lines, and gives each stop its "pin", "next"
    account, whether that one is "free", and whether every account is "out"."""
    lines, pins = [], codex.read_pins("codex")
    for stop in stops:
        account = codex.find(state, stop["account"])
        if stop["at"] > account.get("since", 0) and (stop["reset"] is None or stop["reset"] > time.time()) and note_limit(account, [stop]):
            lines.append(f"Codex account {account['name']} is {limit_text(account)}")
    for stop in stops:
        names = stop["pin"] = codex.pin_of(stop["lane"]["repo"] if stop["lane"] else stop["folder"], pins)
        before = state["in_use"].get(codex.key(names))
        try:
            account, stop["free"] = codex.choose(state, names)
        except ValueError:   # pinned to an account without a sign-in here: `list` and doctor name it
            stop.update(next=None, free=False, out=False)
            continue
        stop["next"] = account["name"]
        stop["out"] = not stop["free"] and (len(names or state["accounts"]) == 1 or auto_switch())
        if before not in (None, account["name"]):
            lines.append(f"switched Codex from {before} to {account['name']}{codex.note(names)}")
    return lines


def tell_owner(state, stops, record):
    """One urgent digest item for each list of accounts that are all out, once until one is in again."""
    lines = []
    of = lambda key: [a for a in state["accounts"] if not key or a["name"] in key.split(",")]
    record["out"] = [key for key in record["out"] if not any(map(codex.usable, of(key)))]
    for key in dict.fromkeys(codex.key(s["pin"]) for s in stops):
        mine = [s for s in stops if codex.key(s["pin"]) == key]
        if mine[0]["out"] and key not in record["out"]:
            accounts = [a for a in of(key) if limited(a)]
            resets = [(a["limit"]["reset"], a["name"]) for a in accounts if a["limit"]["reset"]]
            title = "No Codex account left" + (f" until {clock(min(resets)[0])}" if resets else "")
            text = " ".join(f"{a['name']} is {limit_text(a)}." for a in accounts)
            text += (f" Work goes on by itself on {min(resets)[1]} at most 10 minutes after its reset time." if resets
                     else f" No reset time is known. Once a limit is raised: lonca account use codex <name>{' --project' if key else ''}.")
            if key:
                text += f" The project is pinned to {', '.join(mine[0]['pin'])}, so Lonca uses no other account for it."
            folder, why = digest(mine, title, text)
            if folder:
                record["out"].append(key)
            lines.append(f"{title}; " + (f"the owner was told in {folder}" if folder else f"the owner was not told, next try at the next run: {why}"))
    return lines


def move(stop):
    """Pause the stopped lane and resume its session in the next account's home, which `lane --resume` looks up. Returns why not, "" when it runs."""
    lane = stop["lane"]
    p = subprocess.run([BIN / "lane-pause", "pause", "--limit", lane["name"]], cwd=lane["repo"], env=outside_env(), capture_output=True, text=True)
    if p.returncode:
        return " ".join((p.stderr or p.stdout).split())[-300:] or f"lane --pause: exit {p.returncode}"
    return resume(lane, framed("lane-watch", TEXT))


def go_on(stop, done):
    """(what was done, why not), both "" when there is nothing to do."""
    name, account, lead = stop["lane"]["name"] if stop["lane"] else stop["terminal"], stop["next"], not stop["lane"]
    if stop["account"] == account:
        if done.get("tries", 0) >= TRIES:
            return "", f"it stopped again after {TRIES} messages"
        return (f"{name} was told to go on after its stop at a usage limit", "") if tell(stop["terminal"], TEXT) else ("", "the message could not be typed")
    if not lead:
        why = move(stop)
        return ("", why) if why else (f"{name} went on in the Codex account {account}", "")
    if done.get("offered") == account:
        return "", ""
    line = f"cd {shlex.quote(stop['folder'])} && lonca account run codex resume {stop['session']}"
    text = (f"This Codex session is at the usage limit of the account {stop['account']}, and {account} is free. A running Codex cannot change its account. "
            f"To go on, close this session and run: {line}")
    return (f"{name} was told how to go on in the Codex account {account}", "") if tell(stop["terminal"], text) else ("", "the message could not be typed")


def continue_stopped(blocking=True):
    if not codex.FILE.exists():
        return []
    with state_lock(RECORD, blocking=blocking) as mine:   # `use` and lane-watch at once: one message
        if not mine:
            return []
        record = {"sessions": {}, "out": [], **read_state(RECORD)}
        with codex.locked() as state:
            stops = scan(state, record)
            lines = decide(state, stops)
            codex.save(state)
        lines += tell_owner(state, stops, record)
        save(RECORD, record)
        for stop in stops:
            done = record["sessions"].get(stop["session"], {})
            lane = stop["lane"]
            if not stop["free"] or lane and lane_paused(lane) or time.time() - done.get("sent", 0) < SETTLE:
                continue
            did, why = go_on(stop, done)
            if did:
                lines.append(did)
                done = {"sent": time.time(), "tries": done.get("tries", 0) + 1, "offered": stop["next"], **({"moved": stop["at"]} if lane and stop["next"] != stop["account"] else {})}
            elif why and why != done.get("told"):
                line = (f"{stop['lane']['name'] if lane else stop['terminal']} stopped at a usage limit of the Codex account {stop['account']} and was not continued: {why}. "
                        + (f"By hand: lane --pause {lane['name']}, then lane --resume {lane['name']}" if lane else f"Look at it: hc attach {stop['terminal']}"))
                lines.append(line)
                lead = lane and (read_state(lane_watch_path(lane)).get("lead") or lane.get("lead"))
                if not lead or tell(lead, f"STUCK: {line}"):   # not delivered: again on the next run
                    done = {**done, "told": why}
            if done:
                record["sessions"][stop["session"]] = {**done, "at": stop["at"]}
        live = {s["session"] for s in stops}
        record["sessions"] = {s: d for s, d in record["sessions"].items() if s in live or time.time() - max(d["at"], d.get("sent", 0)) < KEEP}
        save(RECORD, record)
    return lines


def watch(blocking=False):
    """For lane-watch: log lines; never raises."""
    try:
        return continue_stopped(blocking)
    except Exception as error:   # the rest of the lane-watch run goes on
        return [f"could not look after the Codex sessions that stopped at a usage limit: {str(error) or type(error).__name__}"]
