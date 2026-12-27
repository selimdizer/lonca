"""Projects tied to Claude accounts (docs/design/accounts.md, section 5).

`lonca account pin` writes the project and its accounts to ~/.config/lonca/accounts.json and signs in to them in a seat of their own, a
config folder beside ~/.claude (lonca_accounts.Seat). Everything that starts Claude for a project asks here which seat it has. As a
script, `lonca_pins.py check` is the UserPromptSubmit hook (bin/pin-check): it stops a prompt that would go out on another account.
"""
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from lonca_accounts import (MAIN, PINS, Seat, available, cut_off, elsewhere, ended, enroll, find, hand_over, limited, load, locked, login_of, move,
                            name_for, named, needs_sign_in, new_account, new_folder, not_in_use, not_omarchy, omarchy_owns, only_one, pin_seat, pin_seats,
                            profile_of, put_profile, ready, ready_to_settle, refused, remove_folder, save, seat_locks, show_accounts, show_storage,
                            signed_in, spent, users_of, who, works)
from lonca_logins import CONFIG, SEAT, STORE, private, read
from lonca_plugins import rewrite
from lonca_settings import config_path

BIN = Path(__file__).resolve().parent
FILE = Path(config_path()).with_name("accounts.json")
# One history and one set of settings for every seat: each is a link to the one in ~/.claude (Omarchy's list and `rules`, `paste-cache`, `sessions`).
FOLDERS = ("projects", "file-history", "paste-cache", "todos", "plans", "sessions", "rules", "skills", "agents", "commands", "plugins", "hooks", "themes", "output-styles")
FILES = ("history.jsonl", "settings.json", "keybindings.json", "CLAUDE.md")
SHARED = (SEAT, FOLDERS, FILES)
# What a seat's .claude.json gets from ~/.claude.json: once, so that Claude does not ask a new user's questions; and at every start.
FIRST = ("theme", "hasCompletedOnboarding", "lastOnboardingVersion", "editorMode")
APPROVED = ("hasTrustDialogAccepted", "hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown", "enabledMcpjsonServers",
            "disabledMcpjsonServers", "enableAllProjectMcpServers", "enabledMcpServers", "disabledMcpServers")
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")   # Claude prefers each of them to the seat's login


# ---- which seat a project has

def read_pins(cli="claude"):
    """{project root: [account, ...]}"""
    data = read(FILE)
    try:
        pins = data.get(cli, {}).get("pins", {})
        good = all(isinstance(names, list) and names and len({*names}) == len(names) and all(map(is_name, names)) for names in pins.values())
    except (AttributeError, TypeError):
        good = False
    if not good:
        raise ValueError(f"{FILE} has a layout this Lonca does not know. Repair it first")
    return pins


def is_name(name):
    return isinstance(name, str) and bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name))


def write_pin(root, names, cli="claude"):
    """Pin the project at root, or with names None let it go."""
    with only_one():
        pins = read_pins(cli)
        pins.pop(root, None)
        if names:
            pins[root] = names
        data = read(FILE)
        FILE.parent.mkdir(parents=True, exist_ok=True)
        private(FILE, {**data, cli: {**data.get(cli, {}), "pins": pins}})


def project_of(folder):
    """The root of the folder's project, None outside any."""
    p = subprocess.run([BIN / "lonca-project", folder], capture_output=True, text=True)
    if p.returncode == 3:
        return None
    if p.returncode:
        raise ValueError(p.stderr.strip() or f"cannot tell which project {folder} belongs to")
    return p.stdout.rstrip("\n").split("\t")[1]


def pinned(folder):
    """The seat of the project this folder belongs to, None when it runs in ~/.claude."""
    pins = read_pins()
    root = project_of(folder) if pins else None
    return pin_seat(pins[root]) if root in pins else None


def own_seat():
    seat = pinned(os.getcwd())
    if not seat:
        raise ValueError("this folder's project is not pinned to an account; `lonca account pin claude <name>` does that")
    return seat


def here():
    root = project_of(os.getcwd())
    if not root:
        raise ValueError(f"{os.getcwd()} is in no Lonca project; set it up with: lonca init")
    return root


def pinned_by(name):
    """Why this account is needed by a pinned seat, None when it is not."""
    for seat in pin_seats():
        account = find(load(seat), name)
        if account and not account.get("outside"):
            roots = [root for root, names in read_pins().items() if pin_seat(names).key == seat.key]
            return (f"{', '.join(roots)} {'is' if len(roots) == 1 else 'are'} pinned to it. In that folder: lonca account unpin claude" if roots
                    else f"a sign-in to it is left from an earlier pin; `lonca account list` says why. To delete that one: {forget_command(seat)}")
    return None


# ---- starting in a seat

def start(seat):
    """Bring the seat up to date and return its folder, for CLAUDE_CONFIG_DIR."""
    if not seat.file.exists():
        raise ValueError(f"this project is pinned to {', '.join(seat.names)}, which has no sign-in for it on this machine; run {seat.sign_in(seat.names[0])}")
    link(seat.home)
    sync(seat)
    return seat.home


def link(home, shared=SHARED):
    """Link what this home shares with the CLI's normal one: (that one, its folders, its files)."""
    source, folders, files = shared
    home.mkdir(mode=0o700, exist_ok=True)
    for name in (*folders, *files):
        if name in folders:
            with contextlib.suppress(FileExistsError):   # the CLI cannot make a folder behind a link that leads nowhere
                (source / name).mkdir(mode=0o700, parents=True)
        with contextlib.suppress(FileExistsError):   # something of the home's own is left alone; `list` names it
            (home / name).symlink_to(source / name)


def own_files(home, shared=SHARED):
    """What should be shared with the CLI's normal home and is not."""
    source, folders, files = shared
    return [name for name in (*folders, *files) if os.path.lexists(home / name) and os.path.realpath(home / name) != os.path.realpath(source / name)]


def table(value):
    return value if isinstance(value, dict) else {}


def sync(seat):
    """MCP servers, folder trust and MCP approvals, one way from ~/.claude.json. A server that was copied and is gone there is removed; one that
    exists only in the seat stays. The names of the copied ones are kept beside the seat."""
    source, file, record = read(CONFIG), seat.home / ".claude.json", seat.root / "synced.json"
    servers = {"": table(source.get("mcpServers")), **{path: table(table(p).get("mcpServers")) for path, p in table(source.get("projects")).items()}}
    copied = {place: [*names] for place, names in read(record).items()}
    now = {place: sorted(names) for place, names in servers.items() if names}

    def merged(place, mine):
        return {**{k: v for k, v in table(mine).items() if k not in copied.get(place, ())}, **servers.get(place, {})}

    def change(old):
        data = json.loads(old or b"{}")
        if not isinstance(data, dict):
            raise ValueError("it is not a JSON object")
        new = {**{k: source[k] for k in FIRST if k in source}, **data}
        if (mine := merged("", data.get("mcpServers"))) or "mcpServers" in data:
            new["mcpServers"] = mine
        projects = dict(table(data.get("projects")))
        for path in {*table(source.get("projects")), *copied} - {""}:
            normal, had = table(table(source.get("projects")).get(path)), table(projects.get(path))
            project = {**had, **{k: normal[k] for k in APPROVED if k in normal}}
            if (mine := merged(path, had.get("mcpServers"))) or "mcpServers" in had:
                project["mcpServers"] = mine
            if project != had:
                projects[path] = project
        if projects:
            new["projects"] = projects
        return None if new == data else json.dumps(new, indent=2).encode()

    # Written before too: a run that dies in between must not take a copied server for the seat's own.
    if (both := {place: sorted({*now.get(place, ()), *copied.get(place, ())}) for place in {*now, *copied}}) != copied:
        private(record, both)
    try:
        rewrite(file, change)
    except (ValueError, OSError) as error:
        raise ValueError(f"could not bring {file} up to date: {error}") from None
    if now != both:
        private(record, now)


def own_servers(seat):
    copied = read(seat.root / "synced.json").get("", ())
    return sorted({*table(read(seat.home / ".claude.json").get("mcpServers"))} - {*copied})


def in_a_seat():
    """Whether this process inherited a pinned seat, which belongs to one project only."""
    home = os.environ.get("CLAUDE_CONFIG_DIR")
    return bool(home) and PINS.resolve() in Path(home).resolve().parents


def run(cli, *args):
    if cli == "codex":
        from lonca_codex import run as run_codex
        return run_codex(*args)
    if cli != "claude":
        raise ValueError(f"cannot start {cli}: only claude and codex have accounts here")
    seat = pinned(os.getcwd())
    if seat:
        os.environ["CLAUDE_CONFIG_DIR"] = str(start(seat))
    elif in_a_seat():
        del os.environ["CLAUDE_CONFIG_DIR"]
    try:
        os.execvp("claude", ["claude", *args])
    except FileNotFoundError:
        raise ValueError("the claude command is not installed") from None


# ---- pin and unpin

@contextlib.contextmanager
def claimed(seat):
    """The seat stays while its accounts are signed in, before a pin names it."""
    with locked(seat) as state:
        fd = os.open(seat.root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            raise ValueError("another `lonca account pin` for these accounts is running") from None
        save(state)   # from here on tidy() knows the seat
    try:
        yield
    finally:
        os.close(fd)


def pin(names, how):
    if not all(map(is_name, names)) or len({*names}) != len(names):
        raise ValueError("name one account, or several with a comma between them, each once: lonca account pin claude work,private")
    root = here()
    read_pins()   # a damaged file is told before the sign-ins
    if not omarchy_owns():
        with locked() as main, ready(main):   # the login in ~/.claude gets its name
            save(main)
    with locked() as main:
        for name in names:
            if not any(a["name"] == name for a in elsewhere(MAIN)):
                named(main, name)
    seat = pin_seat(names)
    try:
        with claimed(seat):
            unsure = (load(seat)["journal"] or {}).get("unsure", ())
            for name in sorted(names, key=lambda n: n not in unsure):   # these first: until they have signed in, nothing else in the seat can change
                obtain(seat, name, how)
            with locked(seat) as state, ready(state) as fresh:
                state["accounts"].sort(key=lambda a: names.index(a["name"]) if a["name"] in names else len(names))   # the order of the last pin counts
                seated = find(state, state["seated"])
                if not seated or seated.get("outside"):
                    mine = [a for a in state["accounts"] if not a.get("outside")]
                    move(state, next((a for a in mine if not limited(a) and available(a)), mine[0]), fresh)
                save(state)
            start(seat)
            write_pin(root, names)
    finally:
        for line in tidy():
            print(line)
    print(f"{root} is pinned to {', '.join(names)}; {load(seat)['seated']} is in use. "
          + ("At a usage limit it switches only between these." if len(names) > 1 else "It never switches: at a usage limit it waits for the reset."))
    print("Start its lead with `lonca lead`, and Claude by hand with `lonca account run claude`: a plain `claude` in it is stopped at the first prompt.")
    still_open(root, seat)


def obtain(seat, name, how):
    """A working sign-in to this account in the seat: the one it has, a new one, or the one the other projects use."""
    with locked(seat) as state, ready_to_settle(state, name):
        unsettled = state["journal"]   # whose login the seat holds is settled only by signing in
        if not unsettled and (mine := find(state, name)) and not mine.get("outside") and works(state, mine):
            return
        main = load()
        other = find(main, name)
        waiting = bool(other) and not unsettled and works(main, other)
    if how == "move" and not waiting:
        raise ValueError(f"{name} has no working sign-in in ~/.claude's accounts to move; without --move Lonca asks for a new one")
    # Omarchy's ~/.claude never uses the accounts that wait in Lonca: nobody else needs this sign-in.
    if waiting and (how == "move" or not how and (omarchy_owns() or wants_move(name))):
        take(seat, name)
    else:
        enroll(seat, name)


def wants_move(name):
    print(f"{name} is also used by your projects without a pin, and one sign-in cannot be in two places.\n"
          f"  1  sign in to {name} once more, for this project\n  2  move its sign-in here: the other projects no longer use {name}")
    try:
        answer = input("Choose [1]: ").strip()
    except EOFError:
        raise ValueError("nobody answered; nothing was changed. Without a question: --sign-in or --move") from None
    if answer not in ("", "1", "2"):
        raise ValueError("nothing was changed")
    return answer == "2"


def carry(folder, account, part=None):
    """Move the login of a folder, or with part only that much of it, to this account."""
    STORE.carry(folder, account.folder, part)
    signed_in(account)


def adopt_account(state, account, name):
    """The account in another seat, with its profile and as yet without a login."""
    mine = next((a for a in state["accounts"] if a["who"] == account["who"]), None)
    if not mine:
        mine = new_account(state, name, account["who"])
        mine["folder"] = new_folder(state.seat).name
    mine.pop("outside", None)
    return mine


def take(seat, name):
    """Move the sign-in of an account of ~/.claude into the seat."""
    with locked(seat) as state:
        main = load()
        account = named(main, name)
        if main["journal"]:
            not_omarchy()

        def carry_over():
            not_in_use(account)
            mine = adopt_account(state, account, name)
            put_profile(mine.folder, profile_of(account.folder))
            save(state)
            carry(account.folder, mine)
            if state["seated"] != name:   # else the move below notes it: until then the disk says that the one in use has failed (settle)
                save(state)
            main["accounts"].remove(account)
            save(main)
            remove_folder(account.folder)

        if omarchy_owns():
            carry_over()
        else:
            with ready(main) as fresh:
                hand_over(main, account, fresh)
                carry_over()
        if state["seated"] == name:   # its sign-in there had ended
            with ready(state) as fresh:
                if state["seated"] == name:
                    move(state, find(state, name), fresh, "older")
    print(f"The sign-in of {name} moved here. Your projects without a pin no longer use it.")


def unpin():
    root = here()
    if root not in read_pins():
        return print(f"{root} is not pinned.")
    write_pin(root, None)
    print(f"{root} uses the accounts of ~/.claude again.")
    for line in tidy():
        print(line)
    still_open(root, MAIN)


def still_open(root, seat):
    """Name the project's sessions that run in another seat: the folder of a session is fixed when it starts."""
    from lonca_lead import in_project, runs_claude, session_records
    left = []
    for pid, record, folder in session_records(SEAT):
        with contextlib.suppress(OSError):   # it ended meanwhile
            if folder and not STORE.uses(STORE.environment(pid), seat.home) and runs_claude(pid, record.get("startedAt")) and in_project(folder, root):
                left.append(f"  process {pid} in {folder}")
    if left:
        print("These open sessions keep the account they started on" + (", and their next prompt is stopped" if seat.key else "")
              + ". Restart them: a lead with `lonca lead`, a lane with `lane --pause <name>` and `lane --resume <name>`.\n" + "\n".join(left))


def tidy(kept=True):
    """Move the sign-ins of seats that no project is pinned to any more back to ~/.claude's accounts. Returns a line for each, and with kept
    for each that stays; never raises."""
    lines = []
    for seat in pin_seats():
        try:
            if not in_a_pin(seat):
                lines += retire(seat)
                lines += left_over(seat) if kept else []
        except Exception as error:   # lane-watch goes on, and `pin` shows its own error
            lines.append(f"could not take back the sign-ins of {seat.root}: {str(error) or type(error).__name__}")
    return lines + (strays() if kept else [])


def in_a_pin(seat):
    return seat.key in {pin_seat(names).key for names in read_pins().values()}


def retire(seat, forget=False):
    """Move what can go back out of the seat, and remove the seat once no login is left in it. A login leaves it only by being moved: whether
    ~/.claude's accounts have another one that works is not for Lonca to guess. With forget the owner said to delete what is left."""
    with locked(seat) as state:
        fd = os.open(seat.root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:   # `lonca account pin` is at work in it
            return []
        else:
            if in_a_pin(seat) or in_use_now(state):
                return []
            main, back = load(), []
            cut = cut_off_return(main)
            if cut or not logins(state) or any(not obstacle(state, main, *one) for one in logins(state)):
                with contextlib.nullcontext() if omarchy_owns() else seat_locks(MAIN, *(a.folder for a in main["accounts"])) as fresh, \
                        seat_locks(seat, *(a.folder for a in state["accounts"])):
                    if fresh and (cut := cut_off_return(main)):
                        signed_in(cut)
                        move(main, cut, fresh, "older")
                    for folder, name, person in logins(state):
                        if not obstacle(state, main, folder, name, person):
                            give_back(state, main, folder, name, person, fresh)
                            back.append(name)
            if logins(state) and not forget:
                return said_back(back)
            lost = [a["name"] for a in state["accounts"] if not any(b["who"] == a["who"] for b in main["accounts"])]
            own = own_files(seat.home)   # somebody's files, not Lonca's
            for folder in (*(f for f in seat.folders.iterdir() if f.is_dir() and not f.is_symlink()), seat.home):
                STORE.forget(folder)
            shutil.rmtree(seat.folders)
            for path in (seat.home / ".claude.json", seat.root / "synced.json"):
                path.unlink(missing_ok=True)
            seat.file.unlink(missing_ok=True)   # after the logins: until then the next run finds the seat and goes on here
            if not own:
                shutil.rmtree(seat.root)
        finally:
            os.close(fd)
    return said_back(back) + (
        [f"{name} has no working sign-in left; to use it again: lonca account add claude {name}" for name in lost]) + (
        [f"{seat.home} stays: it has {', '.join(own)} of its own"] if own else [])


def said_back(names):
    return [f"{', '.join(names)}: the sign-in is back with your projects without a pin"] if names else []


def in_use_now(state):
    return any(users_of(f) for f in (state.seat.home, *(a.folder for a in state["accounts"])))


def by_person(state, person):
    return next((a for a in state["accounts"] if a["who"] == person), None)


def logins(state):
    """[(folder, name, person)] of every login that is in the seat now, whatever the state says about it."""
    home, person = state.seat.home, ["", ""]
    with contextlib.suppress(ValueError):
        person = who(profile_of(home))
    known = by_person(state, person)
    here = [(home, known["name"] if known else "an account without a name here", person)] if has_login(home) else []
    return here + [(a.folder, a["name"], a["who"]) for a in state["accounts"] if has_login(a.folder)]


def has_login(folder):
    try:
        return bool(login_of(folder))
    except ValueError:   # what cannot be read can be one
        return True


def obstacle(state, main, folder, name, person):
    """Why this login of the seat cannot be moved to ~/.claude's accounts, None when it can. It takes the place of another login only when
    that one is known to have ended. Reads only."""
    if state["journal"]:
        return f"a switch in this seat was cut off, so it is not certain that this login is {name}'s"
    if main["journal"]:
        return "a switch in ~/.claude was cut off and is not finished"
    try:
        login_of(folder)
    except ValueError as error:
        return f"it cannot be read: {error}"
    if not person[0]:
        return "nothing says which account it belongs to"
    known = by_person(main, person)
    if omarchy_owns():
        in_use, here = False, {}
        if known and main["seated"] == known["name"]:
            return "Omarchy manages the sign-in in ~/.claude"
    else:
        in_use, here = who(profile_of(SEAT)) == person, login_of(SEAT)
        if here and not who(profile_of(SEAT))[0]:
            return "nothing says which account ~/.claude is signed in to"
    if known and login_of(known.folder) and (here and in_use or not ended(known, known.folder)):
        return f"your projects without a pin have a sign-in to {name} of their own, and it is not known to have ended"
    if here and in_use and not (known and main["seated"] == known["name"] and ended(known, SEAT)):
        return f"~/.claude is signed in to {name} itself, and that sign-in is not known to have ended"
    mine = by_person(state, person)
    if (known and login_of(known.folder) or here and in_use) and (spent(folder) or mine and refused(mine)):
        return "neither this sign-in nor the one of your projects without a pin is known to work"
    return None


def cut_off_return(main):
    """The account in use in ~/.claude whose sign-in has ended while the one that give_back() brought waits: that run was cut off."""
    if omarchy_owns() or main["journal"]:
        return None
    known = find(main, main["seated"])
    return known if known and who(profile_of(SEAT)) == known["who"] and login_of(SEAT) and login_of(known.folder) and ended(known, SEAT) else None


def give_back(state, main, folder, name, person, fresh):
    """Move a login of the seat, for which there is no obstacle(), to ~/.claude's accounts. `fresh` is None when ~/.claude is Omarchy's."""
    login, profile, before = login_of(folder), profile_of(folder), by_person(state, person)
    mine = adopt_account(main, {"who": person}, name if before and not find(main, name) else name_for(main, profile))
    here = login_of(SEAT) if fresh else {}
    replaces = bool(here) and who(profile_of(SEAT)) == person   # it has ended: obstacle()
    mine.folder.mkdir(mode=0o700, exist_ok=True)
    put_profile(mine.folder, profile)
    save(main)
    carry(folder, mine, login if folder == state.seat.home else None)   # without the seat's MCP sign-ins
    if before and refused(before):   # what is known about it goes with it
        mine["limit"] = before["limit"]
    if replaces:
        move(main, mine, fresh, "older")
    elif fresh and not here and not needs_sign_in(mine):   # nobody is signed in there
        main["seated"] = None
        move(main, mine, fresh)
    else:
        save(main)
    if login_of(SEAT if main["seated"] == mine["name"] and fresh else mine.folder) != login:
        raise ValueError(f"the sign-in of {name} did not arrive in ~/.claude's accounts")


def forget_command(seat):
    return f"lonca account unpin claude --forget {seat.key}"


def left_over(seat):
    """Why a seat no project is pinned to is still there. Reads only."""
    if in_a_pin(seat) or not seat.file.exists():
        return []
    state, main = load(seat), load()
    if in_use_now(state):
        why = ["sessions still run in it"]
    else:
        why = [f"{name}: {obstacle(state, main, folder, name, person) or 'it goes back at the next lane-watch run'}" for folder, name, person in logins(state)]
    return [f"The sign-ins of an earlier pin to {', '.join(seat.names)} are kept ({'; '.join(why) or 'no login is left'}). To use them: "
            f"lonca account pin claude {','.join(seat.names)}. To delete what cannot go back: {forget_command(seat)}"]


def lost_seats():
    """The seats without a state that hold a login: nothing tells which accounts they were for."""
    seats = [Seat(f, f / "home") for f in (sorted(PINS.iterdir()) if PINS.is_dir() else ()) if f.is_dir() and not (f / "state.json").exists()]
    return [s for s in seats if any(map(STORE.holds, (s.home, *s.folders.glob("*/"))))]


def strays():
    return [f"Lonca's record of the seat {seat.root} is gone, and it holds sign-ins, so they are kept. To use them: `lonca account pin` with the same "
            f"accounts. To delete what cannot go back: {forget_command(seat)}" for seat in lost_seats() if not in_a_pin(seat)]


def forget_seat(key):
    """The owner's word to delete what tidy() keeps."""
    seat = next((s for s in (*pin_seats(), *lost_seats()) if s.key == key), None)
    if not seat:
        raise ValueError(f"no sign-ins are kept under {key}; `lonca account list` shows them")
    if in_a_pin(seat):
        raise ValueError("a project is pinned to these accounts; in its folder: lonca account unpin claude")
    for line in retire(seat, forget=True):
        print(line)
    if (seat.root / "claude").exists():
        raise ValueError("sessions still run on these sign-ins, or a `lonca account pin` is at work with them; nothing was deleted")
    print("No sign-in is kept from that pin any more. None was ended at Anthropic.")


def show():
    """The pins, for `lonca account list`."""
    pins = read_pins()
    for seat in pin_seats():
        roots = [root for root, names in pins.items() if pin_seat(names).key == seat.key]
        state = load(seat)
        print(f"\nPinned to {', '.join(seat.names)}: {', '.join(roots) or 'no project any more'}")
        show_accounts(state)
        cut_off(state)
        show_storage(state)
        for line in notes(seat) + left_over(seat):
            print(f"  {line}")
    for line in strays():
        print(f"\n{line}")
    for root in unsigned(pins):
        print(f"\n{root} is pinned to {', '.join(pins[root])}, without a sign-in on this machine: lonca account pin claude {','.join(pins[root])} (in the project's folder)")


def notes(seat):
    servers, own = own_servers(seat), own_files(seat.home)
    return ([f"MCP servers only here, not in ~/.claude.json: {', '.join(servers)}"] if servers else []) + (
        [f"not shared with ~/.claude, because {seat.home} has its own: {', '.join(own)}"] if own else [])


def unsigned(pins):
    return [root for root, names in pins.items() if not pin_seat(names).file.exists()]


# ---- the prompt hook

def wrong_account(event):
    """Why this session's prompt must not go out, None when it may. A pin is a promise: in a pinned project, what cannot be checked is stopped."""
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd()   # where the session started, not where it has gone since
    seat = pinned(folder)
    if not seat:
        return None
    names = " or ".join(seat.names)
    if key := next((k for k in KEYS if os.environ.get(k)), None):
        return f"this project is pinned to the Claude account {names}, and {key} makes Claude use another one. Unset it and start Claude again."
    if not STORE.uses(os.environ, seat.home):
        return f"this project is pinned to the Claude account {names}, and this session runs on another one. {reopen(folder, event)}"
    try:
        state = load(seat)
        if not login_of(seat.home):   # Claude says so itself
            return None
        allowed, profile = [a["who"] for a in state["accounts"] if not a.get("outside")], profile_of(seat.home)
    except ValueError as error:
        return f"this project is pinned to the Claude account {names}, and Lonca cannot tell which one is in use: {error}"
    if who(profile) in allowed:
        return None
    if not seat.file.exists():
        return (f"this project is pinned to the Claude account {names}, and Lonca's record of its sign-ins is gone from this machine. "
                f"In the project's folder: lonca account pin claude {','.join(seat.names)}")
    return (f"this project is pinned to the Claude account {names}, and somebody signed in to {profile.get('emailAddress') or 'another one'} here. "
            f"Run /login and sign in to {names}, or in the project's folder: lonca account pin claude {','.join(seat.names)}")


def reopen(folder, event):
    """How to go on with this conversation in the right seat."""
    from lonca_lead import ROLES, started
    if lane := os.environ.get("LONCA_LANE"):
        return f"Its lead moves it over with: lane --pause {lane}, then lane --resume {lane}"
    agent = said = None
    with contextlib.suppress(OSError, TypeError):   # before the first message there is no transcript
        agent, said = started(event["transcript_path"])
    session = f" --resume {shlex.quote(str(event.get('session_id')))}" if said else ""
    command = f"lonca lead{session or ' --new'}" if agent in ROLES else f"lonca account run claude{session}"
    return f"Close it and run: cd {shlex.quote(folder)} && {command}"


def check():
    try:
        event = json.load(sys.stdin)
        why = wrong_account(event)
    except Exception as error:   # it is not known to be a pinned project: a warning, and the prompt goes out
        sys.exit(f"Lonca could not check whether this project is pinned to a Claude account: {str(error) or type(error).__name__}")
    if why:
        print(json.dumps({"decision": "block", "reason": f"Lonca did not send this prompt: {why}"}))


if __name__ == "__main__" and sys.argv[1:] == ["check"]:
    check()
