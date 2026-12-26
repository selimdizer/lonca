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

from lonca_accounts import (CONFIG, MAIN, PINS, SEAT, available, cut_off, elsewhere, enroll, find, flush, hand_over, limited, load, locked, login_of,
                            move, name_for, named, new_account, new_folder, not_in_use, not_omarchy, omarchy_owns, pin_seat, pin_seats, private,
                            profile_of, put_profile, read, ready, ready_to_settle, save, show_accounts, signed_in, users_of, who, works)
from lonca_plugins import rewrite
from lonca_settings import config_path

BIN = Path(__file__).resolve().parent
FILE = Path(config_path()).with_name("accounts.json")
# One history and one set of settings for every seat: each is a link to the one in ~/.claude (Omarchy's list and `rules`, `paste-cache`, `sessions`).
FOLDERS = ("projects", "file-history", "paste-cache", "todos", "plans", "sessions", "rules", "skills", "agents", "commands", "plugins", "hooks", "themes", "output-styles")
FILES = ("history.jsonl", "settings.json", "keybindings.json", "CLAUDE.md")
# What a seat's .claude.json gets from ~/.claude.json: once, so that Claude does not ask a new user's questions; and at every start.
FIRST = ("theme", "hasCompletedOnboarding", "lastOnboardingVersion", "editorMode")
APPROVED = ("hasTrustDialogAccepted", "hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown", "enabledMcpjsonServers",
            "disabledMcpjsonServers", "enableAllProjectMcpServers", "enabledMcpServers", "disabledMcpServers")
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")   # Claude prefers each of them to the seat's login


# ---- which seat a project has

def read_pins():
    """{project root: [account, ...]}"""
    data = read(FILE)
    try:
        pins = data.get("claude", {}).get("pins", {})
        good = all(isinstance(names, list) and names and len({*names}) == len(names) and all(map(is_name, names)) for names in pins.values())
    except (AttributeError, TypeError):
        good = False
    if not good:
        raise ValueError(f"{FILE} has a layout this Lonca does not know. Repair it first")
    return pins


def is_name(name):
    return isinstance(name, str) and bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", name))


def write_pin(root, names):
    """Pin the project at root, or with names None let it go."""
    with locked():
        pins = read_pins()
        pins.pop(root, None)
        if names:
            pins[root] = names
        data = read(FILE)
        FILE.parent.mkdir(parents=True, exist_ok=True)
        private(FILE, {**data, "claude": {**data.get("claude", {}), "pins": pins}})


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
                    else "a project was pinned to it, and its sessions still run or its sign-in could not go back yet; `lonca account list` shows it")
    return None


# ---- starting in a seat

def start(seat):
    """Bring the seat up to date and return its folder, for CLAUDE_CONFIG_DIR."""
    if not seat.file.exists():
        raise ValueError(f"this project is pinned to {', '.join(seat.names)}, which has no sign-in for it on this machine; run {seat.sign_in(seat.names[0])}")
    link(seat)
    sync(seat)
    return seat.home


def link(seat):
    seat.home.mkdir(mode=0o700, exist_ok=True)
    for name in (*FOLDERS, *FILES):
        if name in FOLDERS:
            with contextlib.suppress(FileExistsError):   # Claude cannot make a folder behind a link that leads nowhere
                (SEAT / name).mkdir(mode=0o700, parents=True)
        with contextlib.suppress(FileExistsError):   # something of the seat's own is left alone; `list` names it
            (seat.home / name).symlink_to(SEAT / name)


def own_files(seat):
    """What should be shared with ~/.claude and is not."""
    return [name for name in (*FOLDERS, *FILES) if os.path.lexists(seat.home / name) and os.path.realpath(seat.home / name) != os.path.realpath(SEAT / name)]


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
    if cli != "claude":
        raise ValueError(f"cannot start {cli}: only claude is supported so far")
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


def carry(folder, account):
    """Move the login file of a folder to this account in one step: it is never in two places, wherever a crash falls."""
    os.replace(folder / ".credentials.json", account.folder / ".credentials.json")
    flush(account.folder)
    flush(folder)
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
            shutil.rmtree(account.folder)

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
    from lonca_stops import environment
    left = []
    for pid, record, folder in session_records(SEAT):
        with contextlib.suppress(OSError):   # it ended meanwhile
            home = environment(pid).get("CLAUDE_CONFIG_DIR") or SEAT
            if folder and Path(home).resolve() != seat.home.resolve() and runs_claude(pid, record.get("startedAt")) and in_project(folder, root):
                left.append(f"  process {pid} in {folder}")
    if left:
        print("These open sessions keep the account they started on" + (", and their next prompt is stopped" if seat.key else "")
              + ". Restart them: a lead with `lonca lead`, a lane with `lane --pause <name>` and `lane --resume <name>`.\n" + "\n".join(left))


def tidy():
    """Take back the sign-ins of seats that no project is pinned to any more. Returns a line for each; never raises."""
    lines = []
    for seat in pin_seats():
        try:
            lines += retire(seat)
        except Exception as error:   # lane-watch goes on, and `pin` shows its own error
            lines.append(f"could not take back the sign-ins of {seat.root}: {str(error) or type(error).__name__}")
    return lines


def in_a_pin(seat):
    return seat.key in {pin_seat(names).key for names in read_pins().values()}


def retire(seat):
    if in_a_pin(seat):
        return []
    with locked(seat) as state:
        fd = os.open(seat.root, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:   # `lonca account pin` is at work in it
            return []
        else:
            if in_a_pin(seat) or any(users_of(f) for f in (seat.home, *(a.folder for a in state["accounts"]))):   # after the last session ends
                return []
            main = load()
            if main["journal"]:
                not_omarchy()
            with contextlib.nullcontext() if omarchy_owns() else ready(main) as fresh:
                if state["journal"] and state["journal"]["unsure"]:
                    keep_unsure(state, main)
                    back = []   # each has a sign-in that works in ~/.claude's accounts
                else:
                    with ready(state):
                        back = [a["name"] for a in state["accounts"] if give_back(state, a, main, fresh)]
            lost = [a["name"] for a in state["accounts"] if not any(b["who"] == a["who"] for b in main["accounts"])]
            own = own_files(seat)   # somebody's files, not Lonca's
            shutil.rmtree(seat.folders)
            for path in (seat.home / ".credentials.json", seat.home / ".claude.json", seat.root / "synced.json"):
                path.unlink(missing_ok=True)
            seat.file.unlink()   # after the logins: until then the next run finds the seat and goes on here
            if not own:
                shutil.rmtree(seat.root)
        finally:
            os.close(fd)
    return ([f"{', '.join(back)}: the sign-in is back with your projects without a pin"] if back else []) + (
        [f"{name} has no working sign-in left; to use it again: lonca account add claude {name}" for name in lost]) + (
        [f"{seat.home} stays: it has {', '.join(own)} of its own"] if own else [])


def works_in_main(main, account):
    """Whether ~/.claude's accounts have a sign-in to this account that works."""
    known = next((a for a in main["accounts"] if a["who"] == account["who"]), None)
    # What Omarchy put into ~/.claude since can be another account's.
    return bool(known) and works(main, known) and (main["seated"] != known["name"] or who(profile_of(SEAT)) == known["who"])


def keep_unsure(state, main):
    """Nobody can tell whose login an unsure seat holds: it can be the last one of either account."""
    need = [a["name"] for a in state["accounts"] if (a["name"] in state["journal"]["unsure"] or login_of(a.folder)) and not works_in_main(main, a)]
    here = profile_of(state.seat.home)   # somebody can have signed in to a third account since
    if login_of(state.seat.home) and who(here) not in [a["who"] for a in state["accounts"]] and not works_in_main(main, {"who": who(here)}):
        need.append(here.get("emailAddress") or "the account signed in there")
    if need:
        raise ValueError("a switch in it was cut off and nobody can tell whose login it holds, so nothing was deleted. It goes away once your projects without "
                         f"a pin have a sign-in that works for: {', '.join(need)} (lonca account add claude <name>). To use it again: "
                         f"lonca account pin claude {','.join(state.seat.names)}")


def give_back(state, account, main, fresh):
    """Whether the account's sign-in went back to ~/.claude's accounts. It is dropped when they have one that works. `fresh` is None when
    ~/.claude is Omarchy's."""
    if not works(state, account) or works_in_main(main, account):
        return False
    seated = state["seated"] == account["name"]
    folder = state.seat.home if seated else account.folder
    known = next((a for a in main["accounts"] if a["who"] == account["who"]), None)
    if known and main["seated"] == known["name"] and not fresh:
        raise ValueError(f"the sign-in of {account['name']} in ~/.claude does not work, and Omarchy manages it. Sign in to it there first")
    profile = profile_of(folder)
    name = account["name"] if not find(main, account["name"]) else name_for(main, profile)
    mine = adopt_account(main, account, name)
    mine.folder.mkdir(mode=0o700, exist_ok=True)
    put_profile(mine.folder, profile)
    save(main)
    if seated:
        private(folder / ".credentials.json", login_of(folder))   # without the seat's MCP sign-ins
    carry(folder, mine)
    if fresh and main["seated"] in (None, mine["name"]):   # nobody is signed in there, or its sign-in has failed
        move(main, mine, fresh, "older" if main["seated"] else None)
    else:
        save(main)
    return True


def show():
    """The pins, for `lonca account list`."""
    pins = read_pins()
    for seat in pin_seats():
        roots = [root for root, names in pins.items() if pin_seat(names).key == seat.key]
        state = load(seat)
        print(f"\nPinned to {', '.join(seat.names)}: {', '.join(roots) or 'no project any more; its sign-ins go back once its last session has ended'}")
        show_accounts(state)
        cut_off(state)
        for line in notes(seat):
            print(f"  {line}")
    for root in unsigned(pins):
        print(f"\n{root} is pinned to {', '.join(pins[root])}, without a sign-in on this machine: lonca account pin claude {','.join(pins[root])} (in the project's folder)")


def notes(seat):
    servers, own = own_servers(seat), own_files(seat)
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
    if Path(os.environ.get("CLAUDE_CONFIG_DIR") or SEAT).resolve() != seat.home.resolve():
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
