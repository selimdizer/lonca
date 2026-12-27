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
from lonca_logins import STORE, private, read
from lonca_pins import here, is_name, link, own_files, project_of, read_pins, write_pin
from lonca_registry import printable

FIRST = Path.home() / ".codex"
HOMES = ROOT / "codex"
FILE = HOMES / "state.json"
# Omarchy's list. The login (auth.json) and the SQLite files stay in each home.
SHARED = (FIRST, ("sessions", "archived_sessions", "rules", "prompts", "skills", "plugins"), ("history.jsonl", "config.toml", "hooks.json", "AGENTS.md"))
LOGIN = "auth.json"
KEYS = ("CODEX_API_KEY", "CODEX_ACCESS_TOKEN")   # Codex prefers each of them to the home's login


# ---- state

def load():
    """The accounts in their order, checked: folders are deleted by name later. "in_use": the account of the projects without a pin (""), and of
    each list of pinned accounts."""
    data = read(FILE)
    if not data and not FILE.exists():
        return {"accounts": [], "in_use": {}}
    try:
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
    except (KeyError, TypeError, AttributeError):
        good = False
    if not good:
        raise ValueError(f"{FILE} has a layout this Lonca does not know; nothing was changed")
    return data


def save(state):
    private(FILE, state)


@contextlib.contextmanager
def locked():
    """Yields the state, under Lonca's lock. What a killed command left is removed: a sign-in nobody recorded, unfinished files."""
    with only_one(HOMES):
        state = load()
        known = {a["folder"] for a in state["accounts"]}
        for folder in [f for f in HOMES.iterdir() if re.fullmatch(r"[a-z0-9_]{8}", f.name) and f.is_dir() and not f.is_symlink() and f.name not in known]:
            fd = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if not users_of(folder):
                    shutil.rmtree(folder)
            except BlockingIOError:   # a running `add`, see sign_in_folder
                pass
            finally:
                os.close(fd)
        for folder in [HOMES, *(home_of(a) for a in state["accounts"])]:
            if folder.is_dir():
                sweep(folder)
        with contextlib.suppress(ValueError):   # a login Lonca cannot read counts as signed out (working)
            adopt(state)
        yield state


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


def users_of(home):
    """The processes that run in this home."""
    return [pid for pid, folder in STORE.homes("CODEX_HOME") if Path(folder).resolve() == home.resolve()]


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
    mine =next((a for a in pool if a["name"] == state["in_use"].get(key(names))), None)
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
    if not FILE.exists() and not names:
        return None
    with locked() as state:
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
    {"add": add, "remove": remove}[args.command](args.name)


def take_first(state):
    """The login that is in ~/.codex already becomes the first account."""
    if not state["accounts"] and signed_in(FIRST):
        state["accounts"].append({"name": "main", "folder": "", "who": person(FIRST)[0]})
        state["in_use"][""] = "main"
        save(state)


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
def sign_in_folder():
    """A new home that is removed afterwards unless the state names it. It is locked while we run, so another command keeps it."""
    with locked():
        folder = Path(tempfile.mkdtemp(dir=HOMES, prefix=""))
        fd = os.open(folder, os.O_RDONLY)
        fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        link(folder, SHARED)
        yield folder
    finally:
        os.close(fd)
        with locked():
            pass


def add(name):
    if not is_name(name):
        raise ValueError("a name has 1 to 32 small letters, digits, - or _")
    refuse_keyring()
    with locked() as state:
        take_first(state)
        again = find(state, name)
        if again and not again["who"][0]:
            raise ValueError(f"{name} is ~/.codex, which is signed in without a ChatGPT account; choose another name")
    print("Sign in to " + (f"{name} again" if again else "the account you are adding") + ". Open the address below in a private window: "
          "your normal browser would reuse the account it is signed in to." + (" If that browser opens by itself, close its page." if sys.platform == "darwin" else "")
          + "\nDo not log out of Codex for this: that ends the saved sign-in."
          + ("\nThe login of another account that is in ~/.codex now is replaced." if again and not again["folder"] and signed_in(FIRST) and not working(again) else "") + "\n", flush=True)
    for last in (False, True):
        with sign_in_folder() as folder:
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
    if not account:
        first = not any(a["folder"] == "" for a in state["accounts"])
        account = {"name": name, "folder": "" if first else folder.name, "who": who}
        state["accounts"].append(account)
        state["in_use"].setdefault("", name)
    home = home_of(account)
    if home != folder:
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


def remove(name):
    with locked() as state:
        account = named(state, name)
        home = home_of(account)
        if roots := pinned_by(name):
            raise ValueError(f"{name} stays: {', '.join(roots)} {'is' if len(roots) == 1 else 'are'} pinned to it. In that folder: lonca account unpin codex")
        if not account["folder"]:
            raise ValueError(f"{name} stays: it is ~/.codex itself, which every Codex account shares its history and settings with. To use another one: lonca account use codex <name>")
        if pids := users_of(home):
            raise ValueError(f"a session runs on {name} (process {', '.join(pids)}); quit it first")
        if own := own_files(home, SHARED):
            raise ValueError(f"{home} has its own {', '.join(own)}, which would be deleted. Move what you need to ~/.codex, delete the rest there, and try again")
        state["accounts"].remove(account)
        state["in_use"] = {k: n for k, n in state["in_use"].items() if n != name}
        successor = choose(state, [])[0]["name"]
        save(state)
        shutil.rmtree(home)
    print(f"{name} is forgotten on this machine; {successor} is in use. Its sign-in was not ended at OpenAI; that is done on chatgpt.com, in the settings of the account.")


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
    if state["accounts"]:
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
    for root in unsigned(pins, state):
        print(f"\n{root} is pinned to the Codex account {', '.join(pins[root])}, without a sign-in on this machine: lonca account add codex {pins[root][0]}")
