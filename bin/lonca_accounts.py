"""lonca account: several sign-ins of one agent CLI, and which one its sessions use (docs/design/accounts.md).

All sessions run in one config folder, ~/.claude (the seat). A switch moves the login in it out to the account's own folder
and another account's login in; running sessions follow on their next message. A refresh token works once, so a login is only
ever in one place: it is moved, never copied, under the locks Claude takes to renew one, and a journal in state.json says how
far a move got.
"""
import argparse
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from lonca_plugins import LOCK_STALE, LOCK_WAIT, claude_locks, rewrite
from lonca_registry import in_lane, printable
from lonca_settings import config_path, read_settings

SEAT, CONFIG = Path.home() / ".claude", Path.home() / ".claude.json"
ROOT = Path.home() / ".local/state/lonca/accounts"
FOLDERS, STATE = ROOT / "claude", ROOT / "state.json"
OMARCHY = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "omarchy/agents/accounts"
# Keys of .credentials.json that belong to the machine, not to the account (list from claude-swap).
MACHINE = {"mcpOAuth", "mcpOAuthClientConfig", "mcpXaaIdp", "mcpXaaIdpConfig", "pluginSecrets", "keychainOverflow"}
RENEWAL_STALE = 60   # seconds; Claude holds its login locks while it talks to the server
DIALOG = "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG"
SWITCH = "account_auto_switch"
SIGN_IN = "sign in again: lonca account add claude"


# ---- files

def private(path, data):
    """Replace a file in one step. A linked file is replaced at its target: beside the link the old login would live on."""
    path = path.resolve()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".lonca-tmp-")   # mode 0600
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(json.dumps(data, indent=2).encode())
            out.flush()
            os.fsync(out.fileno())
        if path == CONFIG.resolve() and path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
        flush(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def flush(folder):
    """A move deletes the old copy last: after a power cut the new one has to be there."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def sweep(folder):
    """Remove the unfinished files a killed command left in this folder; one can hold a login. Only under Lonca's lock."""
    for path in folder.iterdir():
        if re.fullmatch(r"(\.credentials|\.claude|state)\.json\.lonca-tmp-[a-z0-9_]{8}", path.name):
            path.unlink()


def old_unfinished():
    """Unfinished files under the name versions before `.lonca-tmp-` gave them; one can hold a login. A person's own copy can have such a
    name too (`.credentials.json.lonca-20261225`), so nothing removes them: `lonca doctor` lists them. Returns them, and what hid others."""
    files, hidden, places = [], [], set()
    for folder in [SEAT, ROOT, *(sorted(FOLDERS.iterdir()) if FOLDERS.is_dir() else ())]:
        login = folder / ".credentials.json"
        try:
            login.stat()
        except OSError as error:
            if error.errno == errno.ELOOP:
                hidden.append(f"{login} is a link that leads to itself")
        places |= {os.path.realpath(folder), os.path.dirname(os.path.realpath(login))}   # realpath: before Python 3.13 resolve() raises on a loop
    for place in filter(os.path.isdir, sorted(places)):
        try:
            files += sorted(p for p in Path(place).iterdir() if re.fullmatch(r"(\.credentials|\.claude|state)\.json\.lonca-[a-z0-9_]{8}", p.name))
        except OSError as error:
            hidden.append(f"could not look in {place}: {error.strerror}")
    return files, hidden


def read(path):
    try:
        data = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {}
    except (ValueError, RecursionError):
        raise ValueError(f"{path} is not valid JSON; nothing was moved. Repair it first") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path} has a layout this Lonca does not know; nothing was moved")
    return data


def config_of(folder):
    return CONFIG if folder == SEAT else folder / ".claude.json"


def login_of(folder):
    """The account's part of the credentials in this folder, {} when nobody is signed in."""
    file = folder / ".credentials.json"
    part = {k: v for k, v in read(file).items() if k not in MACHINE}
    token = part.get("claudeAiOauth")
    # Claude clears a login it could not renew. What it leaves was not measured: no token entry, or one with an empty refresh token.
    cleared = {*part} <= {"organizationUuid"} or isinstance(token, dict) and "refreshToken" in token and not token["refreshToken"]
    if cleared and not file.with_name(file.name + ".sealed").exists():
        return {}
    if not isinstance(token, dict) or not all(isinstance(token.get(k), str) and token[k] for k in ("accessToken", "refreshToken")):
        raise ValueError(f"{file} has a layout this Lonca does not know; nothing was moved")
    return part


def spent(folder):
    """Whether the stored login cannot be renewed any more. An expired access token is normal for one that waits: Claude renews it."""
    token = read(folder / ".credentials.json").get("claudeAiOauth")
    if not isinstance(token, dict):
        return False
    end = token.get("refreshTokenExpiresAt")   # absent in older logins
    # Milliseconds, like expiresAt, though not measured: a time in seconds must not make every account look ended.
    return not token.get("refreshToken") or isinstance(end, (int, float)) and (end / 1000 if end > 4e10 else end) <= time.time()


def profile_of(folder):
    profile = read(config_of(folder)).get("oauthAccount")
    return profile if isinstance(profile, dict) else {}


def who(profile):
    """One person in two organisations has two accounts, each with its own limits."""
    return [str(profile.get("accountUuid") or ""), str(profile.get("organizationUuid") or "")]


def put_login(folder, part):
    """Write the account's part (nothing: remove it) and leave the machine's keys in this folder."""
    file = folder / ".credentials.json"
    kept = {k: v for k, v in read(file).items() if k in MACHINE}
    if part or kept:
        private(file, {**kept, **part})
    elif file.exists():
        file.resolve().unlink()
        flush(file.resolve().parent)


def put_profile(folder, profile):
    config = read(config_of(folder))
    if config.get("oauthAccount") != profile:
        private(config_of(folder), {**config, "oauthAccount": profile})


# ---- state

def is_time(value):
    """A Unix time in seconds that can be shown; transcripts and state files are not ours alone."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 4e9


def load():
    """The state, checked: its folder names are deleted by name later, and its journal decides what happens to a login."""
    data = read(STATE)
    if not data and not STATE.exists():
        return {"accounts": [], "seated": None, "since": 0, "journal": None}
    try:
        state = data["claude"]
        state["accounts"] = [Account(a) for a in state["accounts"]]
        names, folders = [a["name"] for a in state["accounts"]], [a["folder"] for a in state["accounts"]]
        journal = state["journal"]
        good = (all(isinstance(n, str) for n in names) and len({*names}) == len(names) and len({*folders}) == len(folders)
                and all(re.fullmatch(r"[a-z0-9_]{8}", f) and not (FOLDERS / f).is_symlink() for f in folders)   # the names mkdtemp makes
                and all(isinstance(a["who"], list) and len(a["who"]) == 2 for a in state["accounts"])
                and all(is_time(limit["at"]) and (limit["reset"] is None or is_time(limit["reset"])) and "window" in limit
                        for a in state["accounts"] if (limit := a.get("limit")) is not None)
                and is_time(state["since"]) and state["seated"] in [None, *names]
                and ("switched" not in state or len(state["switched"]) == 3 and is_time(state["switched"][2]))
                and (journal is None or journal["to"] in names and journal["from"] in [None, *names] and journal["step"] in range(5)
                     and {"discard", "who"} <= {*journal} and isinstance(journal["who"], list) and {*journal["unsure"]} <= {*names}))
    except (KeyError, TypeError, ValueError, AttributeError):
        good = False
    if not good:
        raise ValueError(f"{STATE} has a layout this Lonca does not know; nothing was changed")
    return state


def save(state):
    private(STATE, {"claude": state})


class Account(dict):
    @property
    def folder(self):
        return FOLDERS / self["folder"]


def find(state, name):
    return next((a for a in state["accounts"] if a["name"] == name), None)


def named(state, name):
    account = find(state, name)
    if not account:
        raise ValueError(f"no Claude account named {name}; `lonca account list` shows them")
    return account


def new_folder():
    # Never renamed later: on macOS the Keychain item is named after the folder's path.
    return Path(tempfile.mkdtemp(dir=FOLDERS, prefix=""))


def omarchy_owns():
    """Omarchy moves logins in ~/.claude itself once it has a second account; a registry nobody can read counts as that."""
    try:
        accounts = json.loads((OMARCHY / "claude.json").read_bytes()).get("accounts", [])
        # Omarchy adds the primary account to a registry that does not name it.
        return len(accounts) + (not any(a.get("primary") for a in accounts)) > 1
    except FileNotFoundError:
        return False
    except (OSError, ValueError, AttributeError, TypeError):
        return True


OWNED = "Omarchy manages the Claude accounts in ~/.claude, so Lonca moves no login into or out of it"


def not_omarchy():
    if omarchy_owns():
        raise ValueError(f"{OWNED}. Switch there with `omarchy agent account use claude <name>`")


@contextlib.contextmanager
def locked(blocking=True):
    """Lonca's own lock; yields the state, or None when it is taken and we do not wait."""
    for folder in (ROOT, FOLDERS):
        folder.mkdir(parents=True, exist_ok=True)
        folder.chmod(0o700)
    if not (ROOT / ".gitignore").exists():
        (ROOT / ".gitignore").write_text("*\n")   # a home folder kept in git
    with open(ROOT / ".claude.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            yield None
            return
        state = load()
        clean_up(state)
        yield state


def clean_up(state):
    """What a killed command left: folders of a sign-in nobody recorded, unfinished files. A folder deleted by hand comes back empty:
    its account is signed out."""
    known = {a["folder"] for a in state["accounts"]}
    for account in state["accounts"]:
        account.folder.mkdir(mode=0o700, exist_ok=True)
    for folder in [f for f in FOLDERS.iterdir() if f.is_dir() and not f.is_symlink() and f.suffix != ".lock"]:
        if folder.name in known:
            sweep(folder)
        elif not users_of(folder):
            fd = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                shutil.rmtree(folder)
            except BlockingIOError:   # a running `add`, see sign_in_folder
                pass
            finally:
                os.close(fd)
    for lock in FOLDERS.glob("*.lock"):
        if not lock.with_suffix("").exists():
            try:
                lock.rmdir()
            except OSError as error:
                print(f"warning: {lock} is not a lock of Lonca's and was left alone ({error.strerror})", file=sys.stderr)
    sweep(ROOT)
    if state["journal"]:
        sweep((SEAT / ".credentials.json").resolve().parent)


@contextlib.contextmanager
def sign_in_folder():
    """A new folder that is removed afterwards unless the state names it. It is locked while we run, so another command keeps it."""
    with locked():
        folder = new_folder()
        fd = os.open(folder, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        yield folder
    finally:
        os.close(fd)
        with locked():   # clean_up
            pass


@contextlib.contextmanager
def seat_locks(*folders):
    """The locks a move needs: Omarchy's, when it is there, then Claude's for each folder and for ~/.claude.json."""
    SEAT.mkdir(mode=0o700, exist_ok=True)
    with contextlib.ExitStack() as stack:
        if OMARCHY.is_dir():
            theirs, end = stack.enter_context(open(OMARCHY / ".claude.lock", "a")), time.monotonic() + LOCK_WAIT
            while True:
                try:
                    fcntl.flock(theirs, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > end:
                        raise ValueError("Omarchy is changing its Claude accounts; nothing was moved. Try again") from None
                    time.sleep(0.05)
        not_omarchy()
        wanted = []
        for folder in (SEAT, *folders):
            # Which name Claude locks for a linked ~/.claude was not measured: take both.
            beside = {f"{folder}.lock": 0, f"{folder.resolve()}.lock": 0}
            wanted += [(folder / ".oauth_refresh.lock", RENEWAL_STALE), *((name, RENEWAL_STALE) for name in beside),
                       (folder / ".storage-write.lock", RENEWAL_STALE)]
        yield stack.enter_context(claude_locks([*wanted, (f"{CONFIG}.lock", LOCK_STALE)]))   # last: Claude waits for this one only 16 s


def users_of(folder):
    """The processes that run in this folder: its login cannot be taken from under them."""
    wanted, found = b"CLAUDE_CONFIG_DIR=", []
    for environ in Path("/proc").glob("[0-9]*/environ"):
        with contextlib.suppress(OSError):
            for entry in environ.read_bytes().split(b"\0"):
                if entry.startswith(wanted) and Path(os.fsdecode(entry[len(wanted):])).resolve() == folder.resolve():
                    found.append(environ.parent.name)
    return found


def not_in_use(account):
    if pids := users_of(account.folder):
        raise ValueError(f"a session runs in the folder of {account['name']} (process {', '.join(pids)}); quit it first")


# ---- the move. Every caller holds Lonca's lock and seat_locks()

def adopt(state):
    """Take the login in the seat as it is: the user can sign in there with `/login`, or have signed out."""
    part, profile = login_of(SEAT), profile_of(SEAT)
    if not part:
        state["seated"] = None
        return
    if not who(profile)[0]:
        raise ValueError(f"{CONFIG} does not say which account ~/.claude is signed in to; run /login in Claude first")
    seated = find(state, state["seated"])
    account = next((a for a in state["accounts"] if a["who"] == who(profile)), None)
    if account and signed_in_since(account):
        signed_in(account)
    elif seated and seated is account:
        return
    if account:
        if login_of(account.folder):
            not_in_use(account)
        state.update(seated=account["name"], since=time.time())
        save(state)
        put_login(account.folder, {})   # the older sign-in of the same account
        return
    base = re.sub(r"[^a-z0-9]+", "-", str(profile.get("emailAddress") or "").split("@")[0].lower()).strip("-")[:24] or "account"
    name = next(n for n in ("main", base, *(f"{base}-{i}" for i in range(2, 1000))) if not find(state, n))
    since = time.time() if state["accounts"] else 0   # the first one was there before Lonca looked: its earlier stops are its own
    state["accounts"].append(Account(name=name, folder=new_folder().name, who=who(profile)))
    state.update(seated=name, since=since)
    save(state)


def move(state, target, fresh, discard=None):
    """Put the target's login into the seat. The login there is parked, or with discard given up: "older", the target signed in again
    and it is the sign-in before that; "unknown", nobody can tell whose it is and every account it can belong to has signed in again."""
    if not (part := login_of(target.folder)) or not who(profile_of(target.folder))[0]:
        raise ValueError(f"{target['name']} is not signed in; {SIGN_IN} {target['name']}")
    not_in_use(target)
    read(CONFIG)   # an unreadable file stops the move here, before the first change
    before = find(state, state["seated"])
    if before is target:   # signed in again
        before = None
    pairs = state["journal"]["who"] if discard == "unknown" else [a["who"] for a in (before, target) if a]
    journal = state["journal"] = {"from": before and before["name"], "to": target["name"], "who": pairs, "step": 0, "unsure": [],
                                  "discard": mark(login_of(SEAT)) if discard == "older" else discard}
    save(state)
    try:
        fresh()
        if discard == "unknown":
            # Emptied first: a login that is in the seat after this step can only be the target's, also when Claude has renewed it.
            put_login(SEAT, {})
            put_profile(SEAT, profile_of(target.folder))
        elif before:
            put_profile(before.folder, profile_of(SEAT))
            put_login(before.folder, login_of(SEAT))
        journal["step"] = 1
        save(state)
        fresh()
        put_login(SEAT, part)
        journal["step"] = 2
        save(state)
        finish(state, target, fresh)
    except OSError:   # a full disk: put it back now if that works, else the next command does
        with contextlib.suppress(OSError, ValueError):
            recover(state, fresh)
        raise


def replace(state, target, fresh, discard):
    """As move() with discard, but a login by hand of an account the journal does not know is parked: it can be that account's only one."""
    here = who(profile_of(SEAT))
    if not login_of(SEAT) or not here[0] or here in state["journal"]["who"]:
        return move(state, target, fresh, discard)
    state["journal"] = None
    adopt(state)
    name, address = state["seated"], profile_of(SEAT).get("emailAddress") or "another account"
    move(state, target, fresh)
    print(printable(f"~/.claude had been signed in to {address} by hand. That login waits as {name}.").replace("\n", " "))


def mark(login):
    """Tells later whether a login is still the same one, without keeping it."""
    return hashlib.sha256(json.dumps(login, sort_keys=True).encode()).hexdigest()


def finish(state, target, fresh):
    """The seat holds the target's login: the rest of the move."""
    fresh()
    put_profile(SEAT, profile_of(target.folder))
    state["journal"]["step"] = 4
    state.update(seated=target["name"], since=time.time())
    if state["journal"]["from"]:
        state["switched"] = [state["journal"]["from"], target["name"], state["since"]]   # for `lonca doctor`; `use` can renew `since`
    save(state)
    fresh()
    put_login(target.folder, {})
    clear(state)


def clear(state):
    state["journal"] = None
    save(state)


def recover(state, fresh):
    """Finish or undo the move a crash cut off. The logins say how far it got; when Claude has renewed the one in the seat since,
    only the journal does."""
    journal = state["journal"]
    if not journal:
        return
    unsure(state)
    before, target, discard = find(state, journal["from"]), find(state, journal["to"]), journal["discard"]
    seat, waiting = login_of(SEAT), login_of(target.folder)
    parked = login_of(before.folder) if before else {}
    if waiting and seat == waiting:
        return finish(state, target, fresh)
    unwritten = not seat if discard == "unknown" else discard == mark(seat)
    if discard and (journal["step"] == 0 or unwritten):
        return replace(state, target, fresh, "unknown" if discard == "unknown" else "older")
    here = who(profile_of(SEAT))
    known = not here[0] or here in ([target["who"]] if discard else journal["who"])
    if not seat or not known:   # signed out, or `/login` with another account: nothing here is known to be dead
        state["seated"] = None
    elif journal["step"] >= 2 or discard or not before:   # a renewed login can only be the target's
        return finish(state, target, fresh)
    elif journal["step"] == 1 and seat != parked:
        # Renewed after the seat was, or was not, written: it can be either account's only living login.
        journal["unsure"] = [before["name"], target["name"]]
        save(state)
        unsure(state)
    elif parked:   # the seat still has it, possibly renewed: this copy is the dead one
        put_login(before.folder, {})
    clear(state)


def unsure(state):
    """No move until every account the seat's login can belong to has signed in again."""
    if names := state["journal"] and state["journal"]["unsure"]:
        raise ValueError("a switch was cut off and Claude renewed the login since, so Lonca cannot tell whose login ~/.claude holds. "
                         f"Nothing was deleted. Please sign in again to {'each of these' if len(names) > 1 else 'this one'}: "
                         + ", ".join(f"lonca account add claude {n}" for n in names)
                         + ". An account that cannot sign in any more: lonca account forget <name>")


@contextlib.contextmanager
def ready(state):
    """The state is true and stays true: a cut-off move is finished and the seat's login has a name."""
    unsure(state)
    with seat_locks(*(a.folder for a in state["accounts"])) as fresh:
        recover(state, fresh)
        adopt(state)
        yield fresh


@contextlib.contextmanager
def ready_to_settle(state, name):
    """As ready(), but an unsure move of this account is what the caller settles, and Omarchy's ~/.claude stays out of it (yields None)."""
    in_journal = lambda: state["journal"] and name in (state["journal"]["from"], state["journal"]["to"])
    if omarchy_owns():
        if in_journal():
            not_omarchy()
        yield None
        return
    with seat_locks(*(a.folder for a in state["accounts"])) as fresh:
        try:
            recover(state, fresh)
        except ValueError:
            if not (in_journal() and state["journal"]["unsure"]):
                raise
        else:
            adopt(state)
        yield fresh


def finish_unfinished():
    """For lane-watch: finish a cut-off move before Claude renews a login. Returns a log line or None; never raises."""
    if sys.platform != "linux" or not STATE.exists():
        return None
    try:
        if not (journal := load()["journal"]) or journal["unsure"] or omarchy_owns():
            return None
        with locked(blocking=False) as state:
            if state is None:
                return None
            with ready(state):
                return "finished a cut-off switch of the Claude account"
    except Exception as error:   # whatever it is, the rest of the lane-watch run goes on
        return f"could not check for a cut-off switch of the Claude account: {str(error) or type(error).__name__}"


# ---- usage limits. A stop is {"at", "reset", "window"} from a transcript (lonca_stops); an account keeps its last one as "limit"

LATE = 60   # seconds after a switch in which a request of the old account can still fail
AUTH = "authentication_failed"   # the "window" of a stop because the sign-in does not work any more: out until the next sign-in


def limited(account):
    """Whether the account is out: until its reset time, or without one until `use` puts it back."""
    limit = account.get("limit")
    return bool(limit) and (limit["reset"] is None or limit["reset"] > time.time())


def refused(account):
    return limited(account) and account["limit"]["window"] == AUTH


def needs_sign_in(account):
    """For an account that waits; the one in use is judged by refused() only."""
    return refused(account) or spent(account.folder) or not login_of(account.folder)


def signed_in(account):
    """It has a new sign-in: what was known about the old one is over. A usage limit is not."""
    account.pop("told", None)
    if refused(account):
        account.pop("limit")


def failed_login(at):
    """The mark of the seat's login, for a failed sign-in that is seen now for the first time. None when the file was written after it: that can
    be a new login, and if it is not, the session stops again."""
    login = login_of(SEAT)
    return None if login and (SEAT / ".credentials.json").stat().st_mtime > at else mark(login)


def other_login(known):
    """Whether the seat has another login than this one: from a `/login`, or renewed. Its file also changes with MCP logins."""
    login = login_of(SEAT)
    return bool(login) and mark(login) != known


def signed_in_since(account):
    return refused(account) and other_login(account["limit"].get("login"))


def holds(stop):
    """Whether what stopped the session still stops the account in use."""
    if stop["window"] == AUTH:
        return not other_login(stop.get("login"))
    return stop["reset"] is None or stop["reset"] > time.time()


def limit_text(account):
    if refused(account):
        return f"needs sign-in: lonca account add claude {account['name']}"
    if not limited(account):
        return ""
    reset = account["limit"]["reset"]
    return "at its usage limit " + (f"until {clock(reset)}" if reset else "without a reset time: out until you use it again")


def clock(at):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def in_use(state):
    """The account in use, as in who(). Claude can clear its profile too when it clears a login that it could not renew."""
    here = who(profile_of(SEAT))
    if here[0] or login_of(SEAT):
        return here
    failed = sorted(filter(refused, state["accounts"]), key=lambda a: a["limit"]["at"])
    known = find(state, state["seated"]) or (failed[-1] if failed else None)
    return known["who"] if known else here


def account_at(state, stop):
    """The account a stop belongs to, as in who(): the one in use, or the one whose limit it repeats, for a request that was under way
    during a switch and a stop found only after it. A failed sign-in is the old account's when its request was sent before the switch."""
    seated = in_use(state)
    if stop["window"] == AUTH:
        before = find(state, state.get("switched", [None])[0])
        return before["who"] if before and stop["asked"] < state["since"] else seated
    if stop["reset"] and stop["at"] - state["since"] <= LATE:
        for account in state["accounts"]:
            limit = account.get("limit") or {}
            if account["who"] != seated and (limit.get("window"), limit.get("reset")) == (stop["window"], stop["reset"]):
                return account["who"]
    return seated


def stops_in_use(state, stops):
    """Those that show that the account in use is out now. With nobody signed in only a failed sign-in counts: the user can have signed out."""
    seated, known, empty = in_use(state), find(state, state["seated"]), not login_of(SEAT)
    since = state["since"] if known and known["who"] == seated else 0   # a `/login` by hand since: no time is known
    return [s for s in stops if since <= s["at"] and holds(s) and account_at(state, s) == seated and (s["window"] == AUTH or not empty)]


def note_limit(account, stops):
    """Keep the latest reset time. Returns whether the account was not known to be out."""
    before = limited(account)
    known = [account["limit"]] if before else []
    if stops:
        account["limit"] = max(known + [{k: s[k] for k in ("at", "reset", "window", "login") if k in s} for s in stops], key=lambda l: l["reset"] or float("inf"))
    return bool(stops) and not before


def available(account):
    try:
        return bool(not needs_sign_in(account) and who(profile_of(account.folder))[0]) and not users_of(account.folder)
    except ValueError:
        return False


def auto_switch():
    """The setting; on when it is absent."""
    value = read_settings([SWITCH]).get(SWITCH, True)
    if not isinstance(value, bool):
        raise ValueError(f"{SWITCH} in {config_path()} is neither true nor false")
    return value


def switch_at_limit(stops):
    """The automatic switch, for stops that are the last message of a live session: note why the account in use is out and seat the first
    other account that is signed in and not limited. Returns (log lines, whether every account is out, the names of the accounts that
    need a sign-in and of which the owner was not told)."""
    state = load()
    back = any(signed_in_since(a) for a in state["accounts"] if a["who"] == in_use(state))
    if omarchy_owns() or not back and not stops_in_use(state, stops):
        return [], False, []
    lines = []
    with locked() as state:
        here, stops = in_use(state), stops_in_use(state, stops)   # before ready(): it can give the seat a later `since`
        with ready(state) as fresh:   # it also takes a sign-in by hand
            save(state)
            seated = next((a for a in state["accounts"] if a["who"] == here), None)
            if not stops or not seated or state["seated"] not in (None, seated["name"]):   # another command was faster
                return lines, False, []
            if note_limit(seated, stops):
                lines.append(f"{seated['name']} {'' if refused(seated) else 'is '}{limit_text(seated)}")
            save(state)
            if not auto_switch():
                return lines, False, []
            target = next((a for a in state["accounts"] if a is not seated and not limited(a) and available(a)), None)
            if target:
                move(state, target, fresh)
                state["switched"] = [seated["name"], target["name"], state["since"]]   # move() names nobody when the seat was empty
                save(state)
                lines.append(f"switched from {seated['name']} to {target['name']}")
            need = [a["name"] for a in state["accounts"] if a is not target and not a.get("told") and (refused(a) if a is seated else needs_sign_in(a))]
    return lines, not target, need


def told(names):
    """The owner knows that these accounts need a sign-in."""
    with locked() as state:
        for account in state["accounts"]:
            if account["name"] in names:
                account["told"] = True
        save(state)


# ---- settings

def dialog_off():
    """Claude's "This session belongs to another account" dialog would block a session that is resumed after a switch."""
    file = SEAT / "settings.json"

    def change(old):
        try:
            data = json.loads(old or b"{}")
            env = data.setdefault("env", {})
            if env.get(DIALOG) == "1":
                return None
            env[DIALOG] = "1"
        except (ValueError, AttributeError, TypeError):
            raise ValueError("it is not plain JSON") from None
        return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()

    try:
        SEAT.mkdir(mode=0o700, exist_ok=True)
        rewrite(file, change)
    except (OSError, ValueError) as error:
        return print(f'lonca account: could not change {file} ({error}). Add this by hand: "env": {{"{DIALOG}": "1"}}', file=sys.stderr)
    print(f"Claude's dialog \"This session belongs to another account\" is off for all your projects ({DIALOG} in {file}). "
          "It counts for sessions started from now on: restart open leads once.")


def switch_notice():
    """The automatic switch is on by default; write the setting down so the user finds it."""
    file = Path(config_path())
    try:
        value = read_settings([SWITCH]).get(SWITCH)
        if value is None:
            file.parent.mkdir(parents=True, exist_ok=True)
            rewrite(file, lambda old: f"{SWITCH} = true\n".encode() + (old or b""))   # first, so it is above any [table]
    except (OSError, ValueError, SyntaxError) as error:
        return print(f"lonca account: could not write {SWITCH} to {file}: {error}", file=sys.stderr)
    if value is False:
        print(f"The automatic switch at a usage limit is off ({SWITCH} = false in {file}).")
    else:
        print("The automatic switch is on: when the account in use reaches its usage limit, your sessions go on with the next one. "
              f"To turn it off: {SWITCH} = false in {file}")


# ---- commands

def sign_in(folder):
    """The CLI's own sign-in, in the new folder. It opens no browser: the normal one would reuse the account it is signed in to."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC_"))}
    env.update(CLAUDE_CONFIG_DIR=str(folder), BROWSER="false")
    try:
        code = subprocess.run(["claude", "auth", "login"], env=env).returncode
    except FileNotFoundError:
        raise ValueError("the claude command is not installed") from None
    if code or not login_of(folder) or not who(profile_of(folder))[0]:
        raise ValueError("the sign-in did not finish; nothing was added")
    (folder / ".credentials.json").chmod(0o600)


def add(name):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name):
        raise ValueError("a name has 1 to 32 small letters, digits, - or _")
    with locked() as state, ready_to_settle(state, name):   # what stops a move is told before the sign-in, not after
        if again := find(state, name):
            not_in_use(again)
    print("Sign in to " + (f"{name} again" if again else "the account you are adding") + ". Open the address below in a private window: "
          "your normal browser would reuse the account it is signed in to.\nDo not log out of Claude for this: that ends the saved sign-in.\n", flush=True)
    for last in (False, True):
        with sign_in_folder() as folder:
            sign_in(folder)
            with locked() as state, ready_to_settle(state, name) as fresh:
                mine = find(state, name)
                other = next((a for a in state["accounts"] if a["who"] == who(profile_of(folder))), None)
                if done := other is mine:
                    added(state, name, folder, fresh)
        if done:   # no lock of Claude's is held here: the settings can wait for one of their own
            dialog_off()
            if fresh and len(state["accounts"]) > 1:
                switch_notice()
            return
        wrong = f"That sign-in is {other['name'] if other else 'another account'}, not {name}" if mine else f"That account is already here, as {other['name']}"
        if not last:
            print(f"\n{wrong}. It was dropped. Sign in once more, as the other account, in a private window.\n", flush=True)
    raise ValueError(f"{wrong}; nothing was added")


def added(state, name, folder, fresh):
    """Record the finished sign-in, and seat it when its account is the one in use or nobody is signed in."""
    account = find(state, name)
    old = account and account.folder
    if not account:
        account = Account(name=name, who=who(profile_of(folder)))
        state["accounts"].append(account)
    account["folder"] = folder.name
    signed_in(account)
    journal = state["journal"]
    unsettled = fresh and journal and [n for n in journal["unsure"] if n != name]
    if unsettled:
        journal["unsure"] = unsettled   # the seat's login may be that account's only living one: it stays
        save(state)
    elif fresh and journal:
        replace(state, find(state, journal["to"]), fresh, "unknown")
    elif fresh and state["seated"] in (None, name):
        move(state, account, fresh, "older" if state["seated"] == name else None)
    else:
        save(state)
    if old:
        shutil.rmtree(old)
    print(f"\n{name} is signed in" + (" again." if old else "."))
    if not fresh:
        print(f"{OWNED}; {name} waits in its own folder. "
              "The automatic switch at a usage limit works only for pinned projects then, which come with a later Lonca version. "
              f"To turn it off: {SWITCH} = false in {config_path()}")
    elif unsettled:
        print(f"One more sign-in is needed before accounts can be switched: lonca account add claude {unsettled[0]}")
    elif state["seated"] == name:
        print(f"{name} is in use.")
    else:
        print(f"{state['seated']} is in use. Switch with: lonca account use claude {name}")


def use(name):
    _, stops = stopped("scan") or ({}, [])   # before the move: a stop belongs to the account that is in use when it is found
    with locked() as state:
        not_omarchy()
        account = named(state, name)
        stops = stops_in_use(state, stops)
        with ready(state) as fresh:
            if not (already := state["seated"] == name):
                if spent(account.folder):
                    raise ValueError(f"{name} needs sign-in: lonca account add claude {name}")
                if before := find(state, state["seated"]):
                    note_limit(before, stops)
                move(state, account, fresh)
            for known in ("limit", "told"):   # the user's word: it is in again, and only a stop from now on says otherwise
                account.pop(known, None)
            state["since"] = time.time()
            save(state)
    print(f"{name} is already in use." if already else f"{name} is in use. Running Claude sessions follow on their next message.")
    for line in stopped("continue_stopped") or ():
        print(printable(line))
    if not already:
        print("Sessions in Herdr terminals that stopped at a usage limit go on by themselves. In another terminal type \"continue\"; "
              "if it shows a menu, press Esc first.")


def stopped(step):
    """A step of lonca_stops. The switch counts, whatever becomes of the stopped sessions; lane-watch looks at them again."""
    import lonca_stops
    try:
        return getattr(lonca_stops, step)()
    except Exception as error:
        print(f"lonca account: could not look at the sessions that stopped at a usage limit: {str(error) or type(error).__name__}", file=sys.stderr)


def remove(name):
    with locked() as state:
        account = named(state, name)
        not_in_use(account)
        if omarchy_owns():
            journal = state["journal"] or {}
            if name in (journal.get("from"), journal.get("to")):
                not_omarchy()
            drop(state, account)
        else:
            with ready(state) as fresh:
                others = [a for a in state["accounts"] if a is not account]
                if not others:
                    raise ValueError(f"{name} is the only account; it stays")
                if state["seated"] == name:
                    successor = next((a for a in others if login_of(a.folder)), None)
                    if not successor:
                        raise ValueError(f"no other account is signed in, so {name} stays; {SIGN_IN} {others[0]['name']}")
                    move(state, successor, fresh)
                    print(f"{successor['name']} is in use now.")
                drop(state, account)
    print(f"{name} is forgotten on this machine. Its sign-in was not ended at Anthropic; that is done on claude.ai, in the settings of the account.")


def forget(name, yes):
    """For an account that cannot sign in any more. ~/.claude keeps its login, except when an unsure move waits for this account only:
    the move is settled then, and that login, which can be this account's last working one, is replaced by the other account's."""
    state = load()
    named(state, name)
    if not yes:
        journal = state["journal"] or {}
        other = next((n for n in (journal.get("from"), journal.get("to")) if n not in (None, name)), None)
        if other and journal["unsure"] == [name]:
            print(f"Attention: the switch is unsure and {other} has signed in again: forgetting {name} puts {other} into use and drops {name}'s login "
                  "in ~/.claude too. It can be the last one that works.")
        else:
            print(f"This deletes the waiting login of {name} on this machine. ~/.claude keeps its login.")
        try:
            answer = input(f"Forget {name}? [y/N] ")
        except EOFError:
            raise ValueError("nobody answered; nothing was changed. Without a question: --yes") from None
        if answer.strip().lower() not in ("y", "yes"):
            raise ValueError("nothing was changed")
    with locked() as state:
        account = named(state, name)
        not_in_use(account)
        with ready_to_settle(state, name) as fresh:
            journal = fresh and state["journal"]   # still there: an unsure move
            if not journal:
                if fresh and state["seated"] == name:
                    raise ValueError(f"{name} is in use; switch to another account first, or use `lonca account remove claude {name}`")
                drop(state, account)
            else:
                other = next((find(state, n) for n in (journal["from"], journal["to"]) if n not in (None, name)), None)
                if not other:
                    raise ValueError(f"{name} is the last account the login in ~/.claude can belong to; {SIGN_IN} {name}")
                state["accounts"].remove(account)
                state["seated"] = None
                journal.update({"from": None, "to": other["name"], "unsure": [n for n in journal["unsure"] if n != name]})
                if journal["unsure"]:
                    save(state)
                    print(f"One more sign-in is needed before accounts can be switched: lonca account add claude {other['name']}")
                else:
                    replace(state, other, fresh, "unknown")
                    print(f"{other['name']} is in use now.")
                shutil.rmtree(account.folder)
    print(f"{name} is forgotten on this machine.")


def drop(state, account):
    state["accounts"].remove(account)
    save(state)
    shutil.rmtree(account.folder)


def standing(state):
    """(account, whether it is in use, its profile, a line about it) of each account, for `list` and `lonca doctor`."""
    seat = {} if omarchy_owns() else profile_of(SEAT)
    again = (state["journal"] or {}).get("unsure", [])
    for account in state["accounts"]:
        name = account["name"]
        seated = bool(seat) and not again and account["who"] == who(seat) and bool(login_of(SEAT))
        about = ("in use, ~/.claude" if seated else f"may not work any more; {SIGN_IN} {name}" if name in again
                 else f"needs sign-in: lonca account add claude {name}" if needs_sign_in(account) else "waiting")
        limit = "" if refused(account) and not seated else limit_text(account)
        yield account, seated, seat if seated else profile_of(account.folder), ", ".join(filter(None, (about, limit)))


def show():
    """Reads only: a lane may ask too."""
    state, theirs = load(), omarchy_owns()
    seat = {} if theirs else profile_of(SEAT)
    known = [a["name"] for a in state["accounts"] if a["who"] == who(seat)]
    if not state["accounts"]:
        print("No Claude accounts in Lonca. Add one: lonca account add claude <name>")
    for account, seated, profile, about in standing(state):
        print(printable(f"{'*' if seated else ' '} {account['name']:<12} {profile.get('emailAddress') or '-'}  {profile.get('organizationName') or '-'}  ({about})").replace("\n", " "))
    if theirs:
        print(f"{OWNED}.")
    elif state["accounts"] and not known and login_of(SEAT):
        print(printable(f"~/.claude is signed in to {seat.get('emailAddress') or 'an unknown account'}, which gets a name at the next switch.").replace("\n", " "))
    try:
        unsure(state)
    except ValueError as error:
        return print(f"Attention: {error}")
    if state["journal"]:
        print("A switch was cut off; the next `lonca account use` finishes it.")


def main(argv):
    parser = argparse.ArgumentParser(prog="lonca account", description="Several Claude accounts on this machine, and which one your sessions use.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="the accounts and which one is in use")
    for name, about in (("add", "sign in once more; the login already in ~/.claude becomes \"main\". An existing name: sign in to it again"),
                        ("use", "switch now; running sessions follow on their next message"),
                        ("remove", "forget the login on this machine, without logging out")):
        command = commands.add_parser(name, help=about)
        command.add_argument("cli", choices=("claude", "codex"))
        command.add_argument("name")
    command = commands.add_parser("forget", help="drop an account that cannot sign in any more, and its waiting login. If the switch is unsure "
                                  "and the other account has signed in again, that one is put into use and the forgotten account's login in ~/.claude is dropped too")
    command.add_argument("name")
    command.add_argument("--yes", action="store_true", help="do not ask")
    args = parser.parse_args(argv)
    if sys.platform != "linux":
        sys.exit("lonca account: macOS is not supported yet; nothing was changed")
    if args.command == "list":
        return show()
    if args.command != "forget" and args.cli == "codex":
        sys.exit("lonca account: Codex is not supported yet; nothing was changed")
    if in_lane():
        sys.exit("lonca account: ask your lead: it changes the login of every session on this machine")
    if args.command == "forget":
        return forget(args.name, args.yes)
    {"add": add, "use": use, "remove": remove}[args.command](args.name)
