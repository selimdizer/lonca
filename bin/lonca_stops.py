"""Claude sessions that stopped at a usage limit: switch their seat, ~/.claude or that of a pinned project, to an account that is not limited
and continue them (docs/design/accounts.md, section 3).

The StopFailure hook (bin/limit-stop) records a stop at once and starts a check; `scan` finds the ones it missed and drops those that
went on. A stop counts only while it is the last message of the session that runs in that terminal now. Nothing types into a blocked terminal,
except one key in two dialogs, each recognised by its exact rows. Enter is never pressed in a dialog.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from lonca_accounts import (AUTH, MAIN, STATE as ACCOUNTS, account_at, available, clock, failed_login, holds, in_use, is_time, limit_text,
                            limited, load, login_of, omarchy_owns, pin_seats, profile_of, refused, switch_at_limit, told, who)
from lonca_closing import BIN, detached, lane_of, outside_env
from lonca_ledger import TITLE_LONGEST
from lonca_logins import SEAT, STORE
from lonca_registry import STATE, hc_call, hc_term, hc_terminals, lane_paused, lane_watch_path, read_state, save, state_lock, watch_log
from lonca_stuck import _lines, _stamp, tail_entries

STOPS = STATE / "limit-stops.json"   # session id -> its stop
RUN = STATE / "limit-stops-run.json"   # its lock: one check at a time. "out": the owner knows that every account of these seats is out
TEXT = "The usage limit stop is over. Continue what you were doing."
TEXT_AUTH = "Claude has a working sign-in again. Continue what you were doing."
TRIES = 2
SETTLE = 60    # seconds a typed message gets to show up in the transcript
KEEP, MOST = 86400, 200   # seconds a stop stays after its reset time, and how many stay, when no scan can settle them
WAIT = 5       # seconds for Claude to write its transcript, or to close a dialog
MENU, MENU_ROW = "What do you want to do?", "Stop and wait for limit to reset"   # measured on 2.1.355
ACCOUNT_CHOICE = re.compile(r"Continue, and don['’]t ask again")
# shortcut: no key is pressed in the account dialog and the lead is told, until the live test has recorded how the row looks and which
# key it has. Then: a pattern for the whole row, with that key as group 1.
ACCOUNT_ROW = None


# ---- which sessions stopped

def seat_of(env):
    """The seat whose login a Claude with this environment uses, None when it is not one of Lonca's."""
    if any(env.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")):
        return None
    return next((seat for seat in (MAIN, *pin_seats()) if STORE.uses(env, seat.home)), None)


def last_message(session):
    """The last entry of the conversation, with "asked": when the last thing was sent to Claude. None when it cannot be told. What a local
    command such as a menu leaves behind is no message."""
    last = None
    for path in (SEAT / "projects").glob(f"*/{session}.jsonl"):
        for entry in reversed(tail_entries(path)):
            content = (entry.get("message") or {}).get("content")
            if (entry.get("type") in ("user", "assistant") and not entry.get("isSidechain") and not entry.get("isMeta")
                    and not (isinstance(content, str) and content.startswith(("<command-name>", "<local-command")))):
                last = last or {**entry, "asked": 0}
                if entry["type"] == "user":
                    return {**last, "asked": _stamp(entry) or 0}
    return last


def limit_stop(entry):
    """When and until when, for a message that is a real usage-limit stop or a sign-in that does not work any more: another account does not
    help against an overload."""
    quota = entry.get("quotaLimits")
    at = _stamp(entry)
    if at and entry.get("isApiErrorMessage") and entry.get("error") == AUTH:
        return {"at": at, "reset": None, "window": AUTH, "asked": entry["asked"]}
    if entry.get("apiError") != "usage_limit_reached" or not isinstance(quota, dict) or quota.get("status") != "rejected" or not at:
        return None
    reset = quota.get("resetsAt")
    return {"at": at, "reset": reset if is_time(reset) else None, "window": quota.get("rateLimitType")}


def look(address):
    """(session id, its last message, terminal, seat) of the Claude that runs in this terminal on the login of one of Lonca's seats. The session
    is None when there is none, the message None when nobody can tell."""
    term, known = hc_term(address)
    pid = (term.get("foreground") or {}).get("pid")
    if not known:
        return None, None, None, None
    if term.get("state") != "live" or not pid:
        return None, None, term, None
    # Claude's own record of the session it has open: `/clear` starts another one, and a `claude -p` below it has its own pid. Every seat
    # shares it with ~/.claude, like the transcripts.
    session = read_state(SEAT / f"sessions/{pid}.json").get("sessionId")
    try:
        if not re.fullmatch(r"[A-Za-z0-9-]+", str(session or "")) or not (seat := seat_of(STORE.environment(pid))):
            return None, None, term, None
    except OSError:
        return None, None, term, None
    return session, last_message(session), term, seat


def account_of(stop, seat):
    """The account that was at its limit; the one in use when Lonca's state cannot be read."""
    try:
        return account_at(load(seat), stop)
    except ValueError:
        return who(profile_of(seat.home))


def several_accounts():
    return omarchy_owns() or ACCOUNTS.exists() and len(load()["accounts"]) > 1


def watched():
    """The seats whose stops count. ~/.claude: without a second account there is nothing to continue on, and nothing is recorded. A pinned
    project is told when its only account is out, and goes on after the reset."""
    return [*([MAIN] if several_accounts() else []), *pin_seats()]


def among(seat, seats):
    return bool(seat) and seat.key in [s.key for s in seats]


def prune(stops, keep):
    """Drop what is long over; a session in `keep` was seen at its stop just now. The day after the reset is for a session that still
    waits: found anew after a switch, its stop would count for the wrong account."""
    fresh = {s: stop for s, stop in stops.items() if s in keep or not stop["reset"] or stop["reset"] + KEEP > time.time()}
    return dict(sorted(fresh.items(), key=lambda item: (item[0] in keep, item[1]["at"]))[-MOST:])


def note(stops, session, stop, address, seat, by):
    """Put a stop into `stops`. One that is there already keeps its account: it was found out when it happened."""
    old = stops.get(session, {})
    if (old.get("at"), old.get("seat", "")) != (stop["at"], seat.key):   # a session resumed in another seat carries its last message along
        account = account_of(stop, seat)
        stop = {**stop, "account": account, "tries": old.get("tries", 0) if old.get("account") == account else 0}
        if stop["window"] == AUTH:
            stop["login"] = failed_login(seat, stop["at"])
        stops[session] = {**stop, "terminal": address, "seat": seat.key, "by": by}   # by: shows whether the hook works
    else:
        old["terminal"] = address


def hook(event):
    """StopFailure: record the stop of this session. Claude writes its transcript a little later than it calls the hook."""
    address = os.environ.get("HC_TERMINAL_ID")
    if event.get("error") not in ("rate_limit", AUTH) or not address or not (seats := watched()):
        return
    end = time.monotonic() + WAIT
    while True:
        session, entry, _, seat = look(address)
        if session != event.get("session_id") or not among(seat, seats):
            return
        if entry and entry.get("isApiErrorMessage"):
            break
        if time.monotonic() > end:   # lane-watch finds it later
            return
        time.sleep(0.1)
    if stop := limit_stop(entry):
        with state_lock(STOPS):
            stops = read_state(STOPS)
            note(stops, session, stop, address, seat, "hook")
            save(STOPS, prune(stops, {session}))
        # Outside this lane, whose end would cut a switch off, and after the hook: Claude waits for it.
        detached([sys.executable, str(BIN / "limit-stop"), "check"], SEAT)


def scan():
    """Bring the record up to date with every live terminal. Returns it, and the stops seen just now with their terminals: only those say
    that an account is at its limit, whatever the record holds. ({}, []) when hc does not answer."""
    terminals, known = hc_terminals()
    if not known:
        return {}, []
    before, found, silent, seats = read_state(STOPS), {}, set(), watched()
    for address in (t["address"] for t in terminals if t.get("state") == "live" and t.get("agent") == "claude-code"):
        session, entry, term, seat = look(address)
        if term is None or session and entry is None:
            silent.add(address)
        elif session and among(seat, seats) and (stop := limit_stop(entry)):
            found[session] = stop, address, seat
    with state_lock(STOPS):
        stops = read_state(STOPS)
        for session, (stop, address, seat) in found.items():
            note(stops, session, stop, address, seat, "scan")
        # One the hook wrote while we looked stays.
        stops = prune({s: stop for s, stop in stops.items() if s in found or stop["terminal"] in silent or stop != before.get(s)}, found)
        if stops != before:
            save(STOPS, stops)
    # Which login a failed sign-in was about is known only from its first sight.
    return stops, [{**stop, "terminal": address, "seat": seat.key, **({"login": stops[session].get("login")} if stop["window"] == AUTH else {})}
                   for session, (stop, address, seat) in found.items()]


# ---- what the owner has to know

def told_out():
    """The seats of which the owner knows that every account is out; before there were pins it was True."""
    out = read_state(RUN).get("out")
    return [""] if out is True else out or []


def tell_owner(stops, out, need, seat=MAIN):
    """One urgent digest item, in the project of the latest stop in this seat: every account is out (once until one is in again; the leads are
    out themselves), or these accounts need a sign-in (once per account). Returns log lines."""
    out = out and seat.key not in told_out()
    if not out and not need:
        return []
    state = load(seat)
    title = f"Claude sign-in needed: {', '.join(need)}"
    if len(title) > TITLE_LONGEST:
        title = f"Claude sign-in needed for {len(need)} accounts"
    text = ""
    if out:
        nobody = ("No Claude account left" if not seat.key else "The pinned Claude account is out" if len(seat.names) == 1
                  else "The pinned Claude accounts are out")
        seated = in_use(state)
        # The reset of an account that needs a sign-in or is busy helps nobody.
        accounts = [a for a in state["accounts"] if limited(a) and not a.get("outside") and not refused(a) and (a["who"] == seated or available(a))]
        resets = [(a["limit"]["reset"], a["name"]) for a in accounts if a["limit"]["reset"]]
        text = " ".join(f"{a['name']} is {limit_text(a)}." for a in accounts)
        if resets:
            title = f"{nobody} until {clock(min(resets)[0])}"
            text += f" Work goes on by itself on {min(resets)[1]} at most 10 minutes after its reset time."
        else:
            title = nobody
            text += (f" No reset time is known. Once a limit is raised: lonca account use claude <name>{' --project' if seat.key else ''}." if accounts else "")
        if seat.key:
            text += f" The project is pinned to {', '.join(seat.names)}, so Lonca uses no other account for it."
        if len(accounts) < len([a for a in state["accounts"] if not a.get("outside")]) or not seat.key:
            text += " An account that is not named here needs a sign-in or is busy: lonca account list."
    if need:
        text += " Lonca passes over an account whose sign-in does not work any more. To use it again: " + "; ".join(dict.fromkeys(map(seat.sign_in, need)))
    folder, why = digest(stops, title, text)
    if not folder:
        return [f"{title}; the owner was not told, next try at the next run: {why}"]
    if out:
        save(RUN, {"out": [*told_out(), seat.key]})
    if need:
        told(need, seat)
    return [f"{title}; the owner was told in {folder}"]


def digest(stops, title, text):
    """One urgent digest item, in the project of the latest of these stops that has one: (its folder, None), or (None, why not)."""
    why = ""
    for stop in sorted(stops, key=lambda s: -s["at"]):
        term, _ = hc_term(stop["terminal"])
        folder = (term.get("foreground") or {}).get("cwd") or term.get("cwd") or "/"
        r = subprocess.run([sys.executable, BIN / "lonca", "digest", "add", folder, "--by", "lane-watch", "--kind", "urgent", "--title", title, "--text", text],
                           env=outside_env(), capture_output=True, text=True)
        if r.returncode == 0:
            return folder, None
        why = " ".join(r.stderr.split())[-200:]
    return None, why


# ---- continuing them

def choices(screen):
    """(line above, [(key, text)], line below) of the numbered rows a screen ends with, else None. Text further up can quote a dialog."""
    lines = [re.sub(r"\s+", " ", l) for l in _lines(screen) if l]
    row = re.compile(r"(?:❯ ?)?(\d)\. ?(.+)")
    below = "" if not lines or row.fullmatch(lines[-1]) else lines.pop()
    rows = []
    while lines and (m := row.fullmatch(lines[-1])):
        rows.insert(0, (m[1], lines.pop()))
    if not rows or [key for key, _ in rows] != [str(n + 1) for n in range(len(rows))]:
        return None
    return lines[-1] if lines else "", rows, below


def dialog_key(screen):
    """(key, why not) for the dialog on this screen; (None, None) when it is neither of the two."""
    if not (shown := choices(screen)):
        return None, None
    above, rows, below = shown
    texts = [re.sub(r"^(?:❯ ?)?\d\. ?", "", row) for _, row in rows]
    if above == MENU and MENU_ROW in texts and "esc to cancel" in below.lower():
        return "esc", None   # never Enter or a number: one row switches to paid usage credits
    if any(ACCOUNT_CHOICE.match(text) for text in texts):
        keys = [m[1] for _, row in rows if ACCOUNT_ROW and (m := re.fullmatch(ACCOUNT_ROW, row))]
        return (keys[0], None) if len(keys) == 1 else (None, "it shows Claude's account dialog, whose key Lonca does not know yet: choose "
                                                             "\"Continue, and don't ask again\" there")
    return None, None


def until(true, seconds):
    end = time.monotonic() + seconds
    while not (done := true()) and time.monotonic() < end:
        time.sleep(0.1)
    return done


def is_blocked(address):
    status = hc_term(address)[0].get("status")
    return (status.get("state") if isinstance(status, dict) else status) == "blocked"


def tell(address, text):
    return subprocess.run([BIN / "tell", address, text], capture_output=True, text=True,
                          env={**os.environ, "LONCA_TELL_WAIT": "0", "LONCA_TELL_QUEUE": "0", "LONCA_TELL_AS": "lane-watch"}).returncode == 0


def go_on(session, stop):
    """(typed, why not): close a dialog Lonca knows and type the message. (False, "") when there is nothing left to do."""
    address = stop["terminal"]

    def waits():
        now, entry, _, _ = look(address)
        return now == session and entry is not None and (limit_stop(entry) or {}).get("at") == stop["at"]

    code, screen, _ = hc_call("read", address)
    if code:
        return False, "hc did not show its screen"
    key, why = dialog_key(screen)
    blocked = is_blocked(address)
    if why or blocked and not key:
        return False, why or "it waits on a dialog Lonca does not know"
    if not waits():
        return False, ""
    if key:
        if not blocked:
            return False, "its screen shows a dialog, but hc does not call it blocked, so no key was pressed"
        hc_call("keys", address, key)
        if not until(lambda: not is_blocked(address), WAIT):
            return False, "its dialog stayed open"
        # After the account dialog Claude may send the message that opened it.
        if key != "esc" and until(lambda: not waits(), WAIT) or not waits():
            return False, ""
    return (True, "") if tell(address, TEXT if stop["window"] != AUTH else TEXT_AUTH) else (False, "the message could not be typed")


def continue_stopped(blocking=True):
    """In each seat: switch the account when the one in use is at its limit, then continue every stopped session, unless the account in use is
    still out. Returns a line for the limit, the switch, and each session that got the message or needs somebody."""
    with state_lock(RUN, blocking=blocking) as mine:   # `use` and lane-watch at once: one message
        if not mine:
            return []
        stops, seen = scan()
        lines = []
        for seat in watched():
            try:
                lines += settle(seat, {s: stop for s, stop in stops.items() if stop.get("seat", "") == seat.key}, [s for s in seen if s["seat"] == seat.key])
            except Exception as error:   # the other seats go on
                lines.append(failure(error, seat.note))
    return lines


def settle(seat, stops, seen):
    lines, out, need = switch_at_limit(seat, seen)
    lines += tell_owner(seen, out, need, seat)
    if out:
        return lines
    seated, state = who(profile_of(seat.home)), load(seat)
    if not seated[0] or not login_of(seat.home) or any(a["who"] == seated and limited(a) for a in state["accounts"]):
        return lines
    if seat.key in (known := told_out()):
        save(RUN, {"out": [key for key in known if key != seat.key]})
    for session, stop in stops.items():
        here = stop["account"] == seated and stop["at"] >= state["since"]   # before that: it was put back with `use`, or is not its stop
        if here and holds(seat, stop) or time.time() - stop.get("sent", 0) < SETTLE:
            continue
        address = stop["terminal"]
        lane = lane_of(address, *hc_term(address))
        if lane and lane_paused(lane):
            continue
        name, cause = lane["name"] if lane else address, "failed sign-in" if stop["window"] == AUTH else "usage limit"
        if stop["tries"] >= TRIES:
            typed, why = False, f"it stopped again after {TRIES} messages"
        else:
            if (wait := min(STORE.follow, state["since"] + STORE.follow - time.time())) > 0:   # before that it would run on the old login
                time.sleep(wait)
            typed, why = go_on(session, stop)
        change = {}
        if typed:
            change = {"tries": stop["tries"] + 1, "sent": time.time()}
            lines.append(f"{name} was told to go on after its stop at a {cause}")
        elif why and why != stop.get("told"):
            line = f"{name} stopped at a {cause} and was not continued: {why}. Look at it: hc attach {address}"
            lines.append(line)
            lead = lane and (read_state(lane_watch_path(lane)).get("lead") or lane.get("lead"))
            if not lead or tell(lead, f"STUCK: {line}"):   # not delivered: again on the next run
                change = {"told": why}
        if change:
            with state_lock(STOPS):
                now = read_state(STOPS)
                if now.get(session, {}).get("at") == stop["at"]:
                    now[session].update(change)
                    save(STOPS, now)
    return lines


def failure(error, where=""):
    return f"could not switch the account or continue the sessions that stopped at a usage limit{where}: {str(error) or type(error).__name__}"


def watch(blocking=False):
    """For lane-watch: stops the hook missed, a reset time that passed, sessions that need a second message, a switch made in Omarchy.
    Log lines; never raises."""
    try:
        return continue_stopped(blocking) if watched() else []
    except Exception as error:   # the rest of the lane-watch run goes on
        return [failure(error)]


def main(argv):
    """`check`: what the hook starts. It waits for a check that runs already, which can have looked before this stop."""
    if argv == ["check"]:
        time.sleep(WAIT)   # Claude opens its usage-limit menu after the hook: a text typed before that would land in it
        if lines := watch(blocking=True):
            watch_log(lines)
        return
    try:
        event = json.load(sys.stdin)
        if isinstance(event, dict):
            hook(event)
    except Exception as error:   # Claude ignores a StopFailure hook's result; lane-watch looks again
        print(f"limit-stop: {str(error) or type(error).__name__}", file=sys.stderr)
