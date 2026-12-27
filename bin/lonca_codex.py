"""lonca account for Codex: a home per account, and which one a project's Codex starts in (docs/design/accounts.md, section 4).

A running Codex keeps the login it started with, so a login never moves: the first account stays in ~/.codex, and each further one has a
home of its own that links the shared files to it. A switch only changes which home new and resumed sessions get. lonca_codex_stops moves
the lanes that stopped at a usage limit.
"""
import base64
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from lonca_accounts import ROOT, auto_switch, is_time, limit_text, limited, only_one, sweep, switch_notice
from lonca_lead import process
from lonca_logins import STORE, private, read
from lonca_pins import here, is_name, link, own_files, project_of, read_pins, write_pin
from lonca_registry import hc_term, hc_terminals, printable

FIRST = Path.home() / ".codex"
HOMES = ROOT / "codex"
FILE = HOMES / "state.json"
# Omarchy's list. The login (auth.json) and the SQLite files stay in each home.
SHARED = (FIRST, ("sessions", "archived_sessions", "rules", "prompts", "skills", "plugins"), ("history.jsonl", "config.toml", "hooks.json", "AGENTS.md"))
LOGIN = "auth.json"
NAME = "lonca-account.json"   # in each further home: {"name": its account}, so that it can come back when the state is lost
NEW = ".new"   # ends the name of a home until its sign-in is recorded; only such a home, without a login, is ever removed unasked
RUNNING = HOMES / "running.json"   # pid -> what `run` started Codex with, because Codex can hide its environment
KEYS = ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN")   # Codex prefers each of them to the home's login


# ---- state

def load():
    """The accounts in their order, checked: folders are deleted by name later. "in_use": the account of the projects without a pin (""), and of
    each list of pinned accounts."""
    if not FILE.exists():
        return {"accounts": [], "in_use": {}}
    try:
        data = read(FILE)
        accounts = data["accounts"]
        names, folders = [a["name"] for a in accounts], [a["folder"] for a in accounts]
        good = (all(map(is_name, names)) and len({*names}) == len(names) and len({*folders}) == len(folders)
                and all(f == "" or re.fullmatch(r"[a-z0-9_]{8}", f) and not (HOMES / f).is_symlink() for f in folders)   # the names mkdtemp makes
                and all(isinstance(a["who"], list) and len(a["who"]) == 2 for a in accounts)
                and all(is_time(limit["at"]) and (limit["reset"] is None or is_time(limit["reset"])) and "window" in limit
                        for a in accounts if (limit := a.get("limit")) is not None)
                and all(is_time(a.get("since", 0)) for a in accounts)
                and all(name in names for name in data["in_use"].values())
                and ("switched" not in data or len(data["switched"]) == 3 and is_time(data["switched"][2])))
    except (KeyError, TypeError, AttributeError, ValueError):
        good = False
    if not good:
        raise ValueError(f"{FILE} has a layout this Lonca does not know; nothing was changed. Every sign-in is still in its folder beside it. "
                         "To start over, move that file away: the next Codex command takes the accounts back by their sign-ins")
    return data


def save(state):
    private(FILE, state)


@contextlib.contextmanager
def locked():
    """Yields the state, under Lonca's lock, after recover(). Unfinished files of a killed command are removed."""
    with only_one(HOMES):
        state = load()
        recover(state)
        for folder in [HOMES, *(home_of(a) for a in state["accounts"])]:
            if folder.is_dir():
                sweep(folder)
        with contextlib.suppress(ValueError):   # a login Lonca cannot read counts as signed out (working)
            adopt(state)
        yield state


def unlisted(state):
    """(folder, the name it can come back under, else why not) of each home the state does not name. Reads only."""
    folders = sorted(HOMES.iterdir()) if HOMES.is_dir() else []
    for folder in folders:
        if (not re.fullmatch(rf"[a-z0-9_]{{8}}({re.escape(NEW)})?", folder.name) or folder.is_symlink() or not folder.is_dir()
                or folder.name in {a["folder"] for a in state["accounts"]}):
            continue
        name = why = None
        try:
            name, who = read(folder / NAME).get("name"), person(folder)[0] if signed_in(folder) else None
            if not who:
                why = "it has no sign-in"
            elif not who[0]:
                why = "its sign-in is no ChatGPT account"
            elif same := next((a["name"] for a in state["accounts"] if a["who"] == who), None):
                why = f"its account is here already, as {same}"
            elif not is_name(name):
                why = "the name of its account is lost"
            elif find(state, name):
                why = f"another account is named {name} now"
        except ValueError:
            why = "its sign-in cannot be read"
        yield folder, None if why else name, why


def recover(state):
    """Homes the state does not name: the state was lost, or an `add` was killed. One with a sign-in comes back under its name, or stays as it is
    (kept_lines). Only what a killed `add` left before its sign-in is removed."""
    if any(unlisted(state)):
        with contextlib.suppress(ValueError):
            take_first(state)
    for folder, name, _ in unlisted(state):
        fd = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if name:
                keep(state, name, folder, person(folder)[0])
                save(state)
                print(f"lonca account: the Codex account {name} was not in Lonca's list and is back, by its sign-in", file=sys.stderr)
            elif folder.suffix == NEW and not os.path.lexists(folder / LOGIN):   # its `add` had this lock, so that one is gone
                shutil.rmtree(folder)
        except BlockingIOError:   # a running `add`, see sign_in_folder
            pass
        finally:
            os.close(fd)


def keep(state, name, folder, who):
    """This home is the account's from now on."""
    home = folder.with_suffix("")
    if folder != home:
        folder.rename(home)
    state["accounts"].append({"name": name, "folder": home.name, "who": who})
    state["in_use"].setdefault("", name)


def kept_lines(state):
    """What `list` and doctor say about them."""
    for folder, name, why in unlisted(state):
        if name:
            yield f"{folder} has the sign-in of {name}, which is not in Lonca's list; the next Codex command takes it back"
        elif folder.suffix != NEW or os.path.lexists(folder / LOGIN):
            yield f"{folder} is kept, but not used: {why}. To delete it: lonca account remove codex {folder.name}"


def adopt(state):
    """Somebody ran `codex login` in ~/.codex: its account is another one now, so what was known about the old one is over. A pin names the
    old one, and then the new login is not used for it (working)."""
    first = next((a for a in state["accounts"] if not a["folder"]), None)
    if first and signed_in(FIRST) and (who := person(FIRST)[0]) != first["who"] and not pinned_by(first["name"]):
        first["who"] = who
        first.pop("limit", None)
        save(state)


def find(state, name):
    return next((a for a in state["accounts"] if a["name"] == name), None)


def named(state, name):
    if not (account := find(state, name)):
        raise ValueError(f"no Codex account named {name}; `lonca account list` shows them. A new one: lonca account add codex {name}")
    return account


def home_of(account):
    return HOMES / account["folder"] if account["folder"] else FIRST


def account_at(state, env):
    """The account a Codex with this environment runs on, None when it is not one of Lonca's: a home of Omarchy or the user, an API key."""
    if any(env.get(k) for k in KEYS):
        return None
    home = Path(env.get("CODEX_HOME") or FIRST).resolve()
    return next((a for a in state["accounts"] if home_of(a).resolve() == home), None)


def environment(pid, lane=None):
    """What tells the account of a Codex process, None when nothing does. Codex can hide its environment (it did in `codex login` 0.179); then
    it is what Lonca started it with."""
    with contextlib.suppress(OSError):
        return STORE.environment(pid)
    if lane:
        return {"CODEX_HOME": lane["seat"]} if lane.get("seat") else None
    entry = read(RUNNING).get(str(pid))
    return entry["env"] if entry and process(pid)[0] == entry["started"] else None


def note_running(env):
    """This process becomes a Codex with this environment."""
    with only_one(HOMES):
        known = {pid: entry for pid, entry in read(RUNNING).items() if process(pid)[0] == entry["started"]}
        private(RUNNING, {**known, str(os.getpid()): {"started": process(os.getpid())[0], "env": env}})


def sessions():
    """(address, terminal, pid, lane or None) of the live Codex terminals."""
    from lonca_closing import lane_of
    for address in [t["address"] for t in hc_terminals()[0] if t.get("state") == "live" and t.get("agent") == "codex"]:
        term, known = hc_term(address)
        if known and (pid := (term.get("foreground") or {}).get("pid")):
            yield address, term, pid, lane_of(address, term, known)


def users_of(home):
    """{pid: text for a refusal} of the processes that run in this home, and of every Codex of which nothing tells the home."""
    pids = {str(pid): f"process {pid}" for pid, folder in STORE.homes("CODEX_HOME") if Path(folder).resolve() == home.resolve()}
    if running := codex_pids():
        lanes = {str(pid): lane for _, _, pid, lane in sessions()}
        for pid in running:
            env = environment(pid, lanes.get(pid))
            if not env and pid not in codex_pids():   # it ended meanwhile
                continue
            if not env:
                pids[pid] = f"process {pid} ({printable(process(pid)[1])[:120]}), which does not show its account"
            elif Path(env.get("CODEX_HOME") or Path(env.get("HOME") or Path.home()) / ".codex").resolve() == home.resolve():
                pids[pid] = f"process {pid}"
    return pids


def codex_pids():
    """Every Codex of this user, with or without a CODEX_HOME."""
    out = subprocess.run(["ps", "-U", str(os.getuid()), "-o", "pid=,comm="], capture_output=True, text=True, check=True).stdout
    return [pid for pid, _, program in (line.strip().partition(" ") for line in out.splitlines()) if os.path.basename(program.strip()) == "codex"]


# ---- logins. Codex keeps one in <home>/auth.json, on macOS too, unless its config says otherwise (refuse_keyring)

def signed_in(home):
    """Whether this home has a login of any kind; an API key counts."""
    return any(value for key, value in read(home / LOGIN).items() if key not in ("auth_mode", "last_refresh"))


def person(home):
    """([user, workspace], email) of the ChatGPT login in this home, (["", ""], "") for any other kind. One person in two workspaces has two
    accounts, each with its own limits."""
    tokens = read(home / LOGIN).get("tokens")
    if not tokens:
        return ["", ""], ""
    try:
        part = tokens["id_token"].split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        auth = claims.get("https://api.openai.com/auth") or {}
        who = [auth.get("chatgpt_user_id") or auth.get("user_id"), tokens.get("account_id") or auth.get("chatgpt_account_id")]
        email = claims.get("email") or (claims.get("https://api.openai.com/profile") or {}).get("email") or ""
        if not tokens["refresh_token"] or not all(isinstance(w, str) and w for w in who):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise ValueError(f"{home / LOGIN} has a layout this Lonca does not know; nothing was changed") from None
    return who, str(email)


def working(account):
    """Whether this account's login is in its home."""
    try:
        return signed_in(home_of(account)) and person(home_of(account))[0] == account["who"]
    except ValueError:
        return False


def usable(account):
    return working(account) and not limited(account)


def refuse_keyring():
    """Every home shares config.toml. With the login in the system's keyring Lonca can neither tell whose it is nor keep it apart."""
    try:
        text = (FIRST / "config.toml").read_text(errors="replace")
    except FileNotFoundError:
        return
    if m := re.search(r"""^\s*cli_auth_credentials_store\s*=\s*["'](?!file["'])(\w*)""", text, re.M):
        raise ValueError(f'{FIRST}/config.toml has cli_auth_credentials_store = "{m[1]}", and Lonca knows only "file". Change it and sign in to Codex again')


# ---- which home a project's Codex starts in

def key(names):
    return ",".join(sorted(names))


def pin_of(folder, pins=None):
    """The accounts the project of this folder is pinned to, [] for none."""
    pins = read_pins("codex") if pins is None else pins
    return pins.get(project_of(folder), []) if pins else []


def choose(state, names):
    """(account, whether it can work now) for a project with this pin, [] for none: the one in use, or the next one when that one is at its
    limit or signed out and the automatic switch is on. It is in use from now on."""
    pool = [a for name in names if (a := find(state, name))] if names else state["accounts"]
    if not pool:
        raise ValueError(f"this project is pinned to the Codex account {', '.join(names)}, which has no sign-in on this machine; run lonca account add codex {names[0]}")
    mine = next((a for a in pool if a["name"] == state["in_use"].get(key(names))), None)
    if mine and (usable(mine) or len(pool) > 1 and not auto_switch()):
        return mine, usable(mine)
    account = next(filter(usable, pool), None) or mine or pool[0]
    if account is not mine:
        state["in_use"][key(names)] = account["name"]
        if mine:
            state["switched"] = [mine["name"], account["name"], time.time()]
    return account, usable(account)


def start(folder):
    """The home for a Codex that starts for this folder, brought up to date; None when Lonca has no Codex accounts. It is given for ~/.codex
    too: Omarchy's `codex` picks an account of its own when none is given."""
    names = pin_of(folder)
    if not names and not FILE.exists() and not any(unlisted(load())):
        return None
    with locked() as state:
        if not names and not state["accounts"]:
            return None
        account, _ = choose(state, names)
        if not working(account):
            raise ValueError(f"the Codex account {account['name']} needs sign-in; run lonca account add codex {account['name']}")
        prepare(account)
        save(state)
    return home_of(account)


def prepare(account):
    if account["folder"]:
        link(home_of(account), SHARED)


def run(*args):
    if home := start(os.getcwd()):
        if pin_of(os.getcwd()) and (given := next((k for k in KEYS if os.environ.get(k)), None)):
            raise ValueError(f"this project is pinned to a Codex account, and {given} makes Codex use another one; unset it first")
        os.environ["CODEX_HOME"] = str(home)
        note_running({"CODEX_HOME": str(home), **{k: "set" for k in KEYS if os.environ.get(k)}})
    try:
        os.execvp("codex", ["codex", *args])
    except FileNotFoundError:
        raise ValueError("the codex command is not installed") from None


# ---- commands

def command(args):
    if args.command == "pin" and args.how:
        raise ValueError(f"--{args.how} is for Claude: a Codex account needs no second sign-in for a pin")
    if args.command == "unpin" and args.forget:
        raise ValueError("--forget is for Claude: unpinning a Codex account leaves no sign-in behind")
    if args.command == "pin":
        return pin(args.names.split(","))
    if args.command == "unpin":
        return unpin()
    if args.command == "use":
        return use(args.name, args.project)
    if args.command == "remove":
        return remove(args.name, args.yes)
    add(args.name)


def take_first(state):
    """The login that is in ~/.codex already becomes the first account."""
    if not state["accounts"] and signed_in(FIRST):
        state["accounts"].append({"name": "main", "folder": "", "who": person(FIRST)[0]})
        state["in_use"][""] = "main"
        save(state)


def replaces(account):
    """Whether a sign-in to this account replaces another one's login in its home. One that cannot be read counts."""
    try:
        return signed_in(home_of(account)) and not working(account)
    except ValueError:
        return True


def refuse_running(account):
    """The sessions that run on the login a sign-in replaces would lose it."""
    if replaces(account) and (pids := users_of(home_of(account))):
        raise ValueError(f"{home_of(account)} is signed in to another account now, and Codex may be running on it: {'; '.join(pids.values())}; "
                         "quit it first. Nothing was changed")


def sign_in(folder):
    """Codex's own sign-in, in the new home."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CODEX_", "OPENAI_"))}
    env.update(CODEX_HOME=str(folder), BROWSER="false")   # on macOS Codex opens the normal browser all the same
    try:
        code = subprocess.run(["codex", "login"], env=env).returncode
    except FileNotFoundError:
        raise ValueError("the codex command is not installed") from None
    if code or not person(folder)[0][0]:
        raise ValueError("the sign-in did not finish" + ("" if code else f", or Codex did not keep a ChatGPT login in {LOGIN}") + "; nothing was added")
    (folder / LOGIN).chmod(0o600)


@contextlib.contextmanager
def sign_in_folder(name):
    """A new home for this account, dropped afterwards unless keep() renamed it. It is locked while we run, so another command keeps it."""
    with locked():
        folder = Path(tempfile.mkdtemp(dir=HOMES, prefix="", suffix=NEW))
        fd = os.open(folder, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        private(folder / NAME, {"name": name})
        link(folder, SHARED)
        yield folder
    finally:
        if folder.exists():
            (folder / LOGIN).unlink(missing_ok=True)   # first: after a kill here, a refused login must not come back
            shutil.rmtree(folder)
        os.close(fd)


def add(name):
    if not is_name(name):
        raise ValueError("a name has 1 to 32 small letters, digits, - or _")
    refuse_keyring()
    with locked() as state:
        take_first(state)
        again = find(state, name)
        if again and not again["who"][0]:
            raise ValueError(f"{name} is ~/.codex, which is signed in without a ChatGPT account; choose another name")
        if again:
            refuse_running(again)
    print("Sign in to " + (f"{name} again" if again else "the account you are adding") + ". Open the address below in a private window: "
          "your normal browser would reuse the account it is signed in to." + (" If that browser opens by itself, close its page." if sys.platform == "darwin" else "")
          + "\nDo not log out of Codex for this: that ends the saved sign-in."
          + (f"\nThe login of another account that is in {home_of(again)} now is replaced." if again and replaces(again) else "") + "\n", flush=True)
    for last in (False, True):
        with sign_in_folder(name) as folder:
            sign_in(folder)
            with locked() as state:
                who = person(folder)[0]
                mine, other = find(state, name), next((a for a in state["accounts"] if a["who"] == who), None)
                if done := (mine["who"] == who if mine else not other):
                    record(state, name, folder, who)
        if done:
            break
        wrong = f"That sign-in is {other['name'] if other else 'another account'}, not {name}" if mine else f"That account is already here, as {other['name']}"
        if not last:
            print(f"\n{wrong}. It was dropped. Sign in once more, as the other account, in a private window.\n", flush=True)
    else:
        raise ValueError(f"{wrong}; nothing was added")
    print(f"\n{name} is signed in" + (" again." if again else "."))
    in_use = state["in_use"][""]
    print(f"{name} is in use." if in_use == name else f"{in_use} is in use. Switch with: lonca account use codex {name}")
    if not again and len(state["accounts"]) > 1:
        switch_notice()


def record(state, name, folder, who):
    """Record the finished sign-in. The new home stays the account's, unless it has one or ~/.codex is free: then the login goes there, where
    running sessions of the same account find it."""
    account = find(state, name)
    if not account and (signed_in(FIRST) or any(a["folder"] == "" for a in state["accounts"])):
        keep(state, name, folder, who)
    else:
        if not account:
            account = {"name": name, "folder": "", "who": who}
            state["accounts"].append(account)
            state["in_use"].setdefault("", name)
        refuse_running(account)   # again: the sign-in took a while
        home = home_of(account)
        home.mkdir(mode=0o700, exist_ok=True)
        with open(home / "auth.lock", "a") as lock:   # Codex's own lock for a change of the login
            fcntl.flock(lock, fcntl.LOCK_EX)
            private(home / LOGIN, read(folder / LOGIN))
    save(state)


def use(name, project=False):
    names = pin_of(os.getcwd()) if project else []
    if project and not names:
        raise ValueError("this folder's project is not pinned to a Codex account; `lonca account pin codex <name>` does that")
    with locked() as state:
        account = named(state, name)
        if names and name not in names:
            raise ValueError(f"this project is pinned to {', '.join(names)}, not to {name}")
        if not working(account):
            raise ValueError(f"{name} needs sign-in: lonca account add codex {name}")
        account.pop("limit", None)   # the user's word: it is in again, and only a stop from now on says otherwise
        account["since"] = time.time()
        before = state["in_use"].get(key(names))
        state["in_use"][key(names)] = name
        if before not in (None, name):
            state["switched"] = [before, name, account["since"]]
        save(state)
    print(f"{name} is in use for new and resumed Codex lanes{note(names)}. A running Codex keeps the account it started on.")
    import lonca_codex_stops
    for line in lonca_codex_stops.watch(blocking=True):
        print(printable(line))


def note(names):
    return f" of the projects pinned to {', '.join(names)}" if names else ""


def pinned_by(name):
    return [root for root, names in read_pins("codex").items() if name in names]


def only_here(home):
    """What a removal of this home deletes besides its login: everything that is no link to ~/.codex."""
    shared = {*SHARED[1], *SHARED[2], LOGIN, "auth.lock", NAME}
    return sorted(f.name + "/" * (f.is_dir() and not f.is_symlink()) for f in home.iterdir() if f.name not in shared)


def confirm(question, yes):
    if yes:
        return
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:
        raise ValueError("nobody answered; nothing was changed. Without a question: --yes") from None
    if answer.strip().lower() not in ("y", "yes"):
        raise ValueError("nothing was changed")


def remove_unlisted(folder, yes):
    """The owner's word to delete what recover() keeps."""
    confirm(f"{folder} can hold the only copy of a Codex sign-in{also(only_here(folder))}. Delete it?", yes)
    with only_one(HOMES):
        if folder not in [f for f, *_ in unlisted(load())]:
            raise ValueError(f"{folder} is in use by now; nothing was changed")
        if pids := users_of(folder):
            raise ValueError(f"{folder} stays: Codex may be running in it: {'; '.join(pids.values())}; quit it first")
        shutil.rmtree(folder)
    print(f"{folder} is deleted. Its sign-in was not ended at OpenAI.")


def also(files):
    return f", and has these files of its own: {', '.join(files)}" if files else ""


def remove(name, yes):
    state = load()
    if not find(state, name) and (folder := next((f for f, *_ in unlisted(state) if f.name == name), None)):
        return remove_unlisted(folder, yes)
    account = find(state, name)
    told = only_here(home_of(account)) if account and account["folder"] and home_of(account).is_dir() else []
    if told and not pinned_by(name):
        confirm(f"{home_of(account)} has files that only this account uses, and they are deleted with it: {', '.join(told)}. Remove {name}?", yes)
    with locked() as state:
        account = named(state, name)
        home = home_of(account)
        if roots := pinned_by(name):
            raise ValueError(f"{name} stays: {', '.join(roots)} {'is' if len(roots) == 1 else 'are'} pinned to it. In that folder: lonca account unpin codex")
        if not account["folder"]:
            raise ValueError(f"{name} stays: it is ~/.codex itself, which every Codex account shares its history and settings with. To use another one: lonca account use codex <name>")
        if pids := users_of(home):
            raise ValueError(f"{name} stays: Codex may be running on it: {'; '.join(pids.values())}; quit it first")
        if own := own_files(home, SHARED):
            raise ValueError(f"{home} has its own {', '.join(own)}, which would be deleted. Move what you need to ~/.codex, delete the rest there, and try again")
        if home.is_dir() and (more := [f for f in only_here(home) if f not in told]):
            raise ValueError(f"{home} has files that were not there before the question: {', '.join(more)}; nothing was changed. Try again")
        state["accounts"].remove(account)
        state["in_use"] = {k: n for k, n in state["in_use"].items() if n != name}
        successor = choose(state, [])[0]["name"] if state["accounts"] else None
        if home.is_dir():
            (home / LOGIN).unlink(missing_ok=True)   # first: a home with a login would come back after a kill
        save(state)
        if home.is_dir():
            shutil.rmtree(home)
    print(f"{name} is forgotten on this machine; {successor or 'no Codex account'} is in use. Its sign-in was not ended at OpenAI; that is done on chatgpt.com, in the settings of the account.")


def pin(names):
    if not all(map(is_name, names)) or len({*names}) != len(names):
        raise ValueError("name one account, or several with a comma between them, each once: lonca account pin codex work,private")
    root = here()
    with locked() as state:
        take_first(state)
        for name in names:
            if not working(named(state, name)):
                raise ValueError(f"{name} needs sign-in: lonca account add codex {name}")
    write_pin(root, names, "codex")
    print(f"{root} is pinned to {', '.join(names)}. "
          + ("At a usage limit it switches only between these." if len(names) > 1 else "It never switches: at a usage limit it waits for the reset."))
    print("Its Codex lanes start there; running ones take it with `lane --pause <name>` and `lane --resume <name>`. Codex by hand: lonca account run codex")


def unpin():
    root = here()
    if root not in read_pins("codex"):
        return print(f"{root} is not pinned to a Codex account.")
    write_pin(root, None, "codex")
    print(f"{root} uses the Codex account of the other projects again. Running lanes take it at their next pause and resume.")


# ---- what `list` and `lonca doctor` show. Reads only

def standing(state):
    for account in state["accounts"]:
        about = ("in use" if state["in_use"].get("") == account["name"] else "waiting") if working(account) else f"needs sign-in: lonca account add codex {account['name']}"
        yield account, ", ".join(filter(None, (about, str(home_of(account)).replace(str(Path.home()), "~", 1), limit_text(account))))


def links(account):
    """What is wrong with the links of this account's home."""
    if not account["folder"]:
        return []
    home, (_, folders, files) = home_of(account), SHARED
    own, gone = own_files(home, SHARED), [n for n in (*folders, *files) if not os.path.lexists(home / n)]
    return ([f"not shared with ~/.codex, because {home} has its own: {', '.join(own)}"] if own else []) + (
        [f"links that are gone from {home}: {', '.join(gone)}. They come back at the next start on this account"] if gone else [])


def pin_lines(pins, state):
    for names in {key(names): names for names in pins.values()}.values():
        roots = [root for root, others in pins.items() if key(others) == key(names)]
        yield f"pinned to {', '.join(names)}: {', '.join(roots)}" + (f" (in use: {state['in_use'][key(names)]})" if len(names) > 1 and key(names) in state["in_use"] else "")


def unsigned(pins, state):
    return [root for root, names in pins.items() if not any(state and find(state, name) for name in names)]


def show():
    pins = read_pins("codex")
    state = load()
    kept = [*kept_lines(state)]
    if state["accounts"] or kept:
        print("\nCodex")
    for account, about in standing(state):
        try:
            email = person(home_of(account))[1]
        except ValueError:
            email = ""
        print(printable(f"{'*' if state['in_use'].get('') == account['name'] else ' '} {account['name']:<12} {email or '-'}  ({about})").replace("\n", " "))
        for line in links(account):
            print(f"  {line}")
    for line in pin_lines(pins, state):
        print(f"  {line}")
    for line in kept:
        print(f"  {line}")
    for root in unsigned(pins, state):
        print(f"\n{root} is pinned to the Codex account {', '.join(pins[root])}, without a sign-in on this machine: lonca account add codex {pins[root][0]}")
