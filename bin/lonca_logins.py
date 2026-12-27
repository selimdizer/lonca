"""Where Claude keeps the login of a config folder, and which folder a process runs in: the one place where Linux and macOS differ
(docs/design/accounts.md, section 2). STORE is the one of this machine. Everything else about accounts is in lonca_accounts.

Linux: `.credentials.json` in the folder. macOS: a Keychain item per folder, and that file only when Claude could not write the item.
"""
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from pwd import getpwuid

SEAT, CONFIG = Path.home() / ".claude", Path.home() / ".claude.json"
ROOT = Path.home() / ".local/state/lonca/accounts"
LOGIN = ".credentials.json"
# Keys of a stored login that belong to the machine, not to the account (list from claude-swap).
MACHINE = {"mcpOAuth", "mcpOAuthClientConfig", "mcpXaaIdp", "mcpXaaIdpConfig", "pluginSecrets", "keychainOverflow"}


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


def parsed(text, where):
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ValueError(f"{where} is not valid JSON; nothing was moved. Repair it first") from None
    if not isinstance(data, dict):
        raise ValueError(f"{where} has a layout this Lonca does not know; nothing was moved")
    return data


def read(path):
    try:
        return parsed(path.read_bytes(), path)
    except FileNotFoundError:
        return {}


def machine(data):
    return {k: v for k, v in data.items() if k in MACHINE}


def account(data):
    return {k: v for k, v in data.items() if k not in MACHINE}


def mark(login):
    """Tells later whether a login is still the same one, without keeping it."""
    return hashlib.sha256(json.dumps(login, sort_keys=True).encode()).hexdigest()


class Locked(ValueError):
    """The macOS Keychain did not open. There is no way around it: a login never goes to a file instead."""
    def __init__(self):
        super().__init__("the macOS Keychain is locked or refused access, so Lonca stopped. Unlock it with `security unlock-keychain`, which asks for "
                         "your Mac password, and run the command again; a switch that had begun is finished then")


# ---- Linux

class Files:
    follow = 0   # seconds until a running session uses the login that was put under it

    def name(self, folder):
        return str(folder / LOGIN)

    def read(self, folder):
        """What is stored for this folder: the account's part and the machine's."""
        return read(folder / LOGIN)

    def put(self, folder, part):
        """Write the account's part (nothing: remove it) and leave the machine's keys in this folder."""
        file = folder / LOGIN
        kept = machine(read(file))
        if part or kept:
            private(file, {**kept, **part})
        elif file.exists():
            file.resolve().unlink()
            flush(file.resolve().parent)

    def check(self, folder, part):
        """Raise when put() could not store this."""

    def carry(self, source, target, part=None):
        """Move the login of a folder to another one in one step: it is never in two places, wherever a crash falls. With part only that much of it."""
        if part:
            private(source / LOGIN, part)
        os.replace(source / LOGIN, target / LOGIN)
        flush(target)
        flush(source)

    def finish(self):
        """Finish a carry() that a crash cut off. Only under Lonca's lock."""

    def forget(self, folder):
        """Delete everything stored for this folder."""
        (folder / LOGIN).unlink(missing_ok=True)

    def holds(self, folder):
        """Whether anything is stored for it, without reading it."""
        file = folder / LOGIN
        return file.exists() and bool(file.stat().st_size)

    def changed(self, folder):
        """Not later than this the stored login was written."""
        return (folder / LOGIN).stat().st_mtime

    def signed_in(self, folder):
        """`claude auth login` has just stored a login for this folder."""
        (folder / LOGIN).chmod(0o600)

    def opens(self, folders):
        """Whether what is stored for these can be read at all."""
        return True

    def problems(self, places):
        """What is wrong with how these are stored: [(folder, its name in the text, whether a login has to be there)]."""
        return []

    def environment(self, pid):
        """The environment of a process; OSError when it cannot be seen."""
        entries = Path(f"/proc/{pid}/environ").read_bytes().split(b"\0")
        return dict(os.fsdecode(e).split("=", 1) for e in entries if b"=" in e)

    def homes(self, name="CLAUDE_CONFIG_DIR"):
        """(pid, this variable) of every process that has it."""
        wanted = os.fsencode(name) + b"="
        for environ in Path("/proc").glob("[0-9]*/environ"):
            with contextlib.suppress(OSError):
                for entry in environ.read_bytes().split(b"\0"):
                    if entry.startswith(wanted):
                        yield environ.parent.name, os.fsdecode(entry[len(wanted):])

    def uses(self, env, home):
        """Whether a Claude with this environment uses the login of this folder."""
        return Path(env.get("CLAUDE_CONFIG_DIR") or SEAT).resolve() == home.resolve()


# ---- macOS

SECURITY = "/usr/bin/security"   # by its path: it gets logins
SERVICE = "Claude Code-credentials"
LONGEST = 4095   # bytes `security -i` reads of a line; it takes the rest for another command
NOT_FOUND, SHUT = 44, (36, 51, 128)   # exit codes: no such item; locked and nobody to ask, refused, the person pressed Cancel
OPENS = 10   # seconds for the Keychain to answer. A locked one can wait for a password that nobody is there to type
CARRY = ROOT / "carry.json"


class Keychain:
    """Only /usr/bin/security touches an item, as in Claude itself: an item written by another program, Python's own calls to Apple's
    framework included, belongs to that program, and Claude's next read of it waits on a permission window (measured by claude-swap on
    macOS 27.2.1, also for an item that was only changed). Security takes a login on its command line, where other users of the Mac can see
    it, or in a line of at most LONGEST bytes on stdin. Lonca uses stdin only, and refuses beforehand what does not fit."""
    follow = 35   # Claude reads the Keychain again after about 30 s

    def __init__(self):
        self.files, self.shut = Files(), False

    def service(self, folder):
        # Claude hashes the exact text of CLAUDE_CONFIG_DIR, which is unset for ~/.claude.
        return SERVICE if folder == SEAT else f"{SERVICE}-{hashlib.sha256(unicodedata.normalize('NFC', str(folder)).encode()).hexdigest()[:8]}"

    def name(self, folder):
        return f"the Keychain item \"{self.service(folder)}\""

    def security(self, *args, line=None):
        """(exit code, output). Its error text is never passed on: it can quote its input."""
        if self.shut:   # once is enough: each try can wait for a password
            raise Locked()
        try:
            p = subprocess.run([SECURITY, *args], input=line or "", capture_output=True, text=True, timeout=OPENS)
        except subprocess.TimeoutExpired:
            p = None
        except OSError as error:
            raise ValueError(f"{SECURITY} did not start: {error.strerror}") from None
        if not p or p.returncode in SHUT:
            self.shut = True
            raise Locked()
        return p.returncode, p.stdout

    def about(self, command, folder, *more):
        code, out = self.security(command, "-a", user(), "-s", self.service(folder), *more)
        if code not in (0, NOT_FOUND):
            raise ValueError(f"the Keychain gave error {code} for {self.name(folder)}; run the command again")
        return None if code else out

    def item(self, folder):
        """What the folder's item holds, None without one."""
        out = self.about("find-generic-password", folder, "-w")
        if out is None:
            return None
        text = out[:-1] if out.endswith("\n") else out
        if re.fullmatch(r"(?:[0-9a-f]{2})+", text):   # how it prints what is not plain ASCII
            text = bytes.fromhex(text)
        return parsed(text, self.name(folder))

    def read(self, folder):
        item, file = self.item(folder), self.files.read(folder)   # both: a damaged file is told before a move starts
        return file if item is None else item   # as Claude looks for it

    def line(self, folder, data):
        # As text in single quotes, where only \ and ' need a backslash: as hex, Claude's way, half as much would fit.
        text = json.dumps(data, separators=(",", ":")).replace("\x7f", "\\u007f").replace("\\", "\\\\").replace("'", "\\'")
        line = f"add-generic-password -U -a '{user()}' -s '{self.service(folder)}' -w '{text}'\n"
        if len(line) > LONGEST:
            raise ValueError(f"{self.name(folder)} would be too large: {len(line)} bytes, and only {LONGEST} can be written without showing them to other "
                             "users of this Mac, so Lonca does not switch here. The sign-ins of MCP servers take that room: update Claude Code and start it once, as "
                             "newer versions keep large ones elsewhere, or sign out of MCP servers you do not need, with /mcp in Claude")
        return line

    def write(self, folder, data):
        self.security("-i", line=self.line(folder, data))
        if self.item(folder) != data:   # the login's old place is emptied after this
            raise ValueError(f"{self.name(folder)} was not written; run the command again")

    def merged(self, folder, part):
        """(what the item becomes, whether there is one). Claude reads no file once there is an item, so a new one takes the file's machine keys."""
        item = self.item(folder)
        kept = machine(self.files.read(folder) if item is None else item)
        return {**kept, **part}, item is not None

    def check(self, folder, part):
        self.line(folder, self.merged(folder, part)[0])

    def put(self, folder, part):
        """The login in the file goes too: it is an old one, or was the only one. A login that is taken away goes there first, else Claude would
        find it once the item is gone."""
        data, there = self.merged(folder, part)
        if part:
            self.write(folder, data)
        if account(self.files.read(folder)):
            self.files.put(folder, {})
        if not part and there:
            self.write(folder, data) if data else self.about("delete-generic-password", folder)

    def carry(self, source, target, part=None):
        """The Keychain cannot rename an item: CARRY says for finish() what to delete, once the login is in its new place."""
        login = part or account(self.read(source))
        private(CARRY, {"from": str(source), "to": str(target), "login": mark(login)})
        self.write(target, login)
        self.files.forget(target)
        self.finish()

    def finish(self):
        if not (cut := read(CARRY)):
            return
        source, target = Path(str(cut.get("from"))), Path(str(cut.get("to")))
        if not all(ROOT in p.parents and ".." not in p.parts for p in (source, target)):
            raise ValueError(f"{CARRY} has a layout this Lonca does not know; nothing was changed")
        if mark(account(self.item(target) or {})) == cut.get("login"):
            self.forget(source)
        CARRY.unlink()

    def forget(self, folder):
        self.files.forget(folder)
        self.about("delete-generic-password", folder)

    def holds(self, folder):
        return self.files.holds(folder) or self.about("find-generic-password", folder) is not None

    def changed(self, folder):
        shown = self.about("find-generic-password", folder)
        if shown is None:
            return self.files.changed(folder)
        if not (at := re.search(r'"mdat"<timedate>=.*"(\d{14})Z', shown)):
            return time.time()
        return datetime.strptime(at[1], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp() + 1   # it has whole seconds only

    def signed_in(self, folder):
        if account(self.files.read(folder)):   # Claude found the Keychain locked
            self.put(folder, account(self.read(folder)))

    def opens(self, folders):
        for folder in folders:
            try:
                self.item(folder)
            except Locked:
                return False
            except ValueError:   # its reader says so
                pass
        return True

    def problems(self, places):
        lines = []
        for folder, what, wanted in places:
            try:
                item, file = self.item(folder), folder / LOGIN
                beside = account(self.files.read(folder))
                if item is None and beside:
                    lines.append(f"{what}: the sign-in is in {file}, not in the Keychain: it was locked when Claude saved it. The next switch moves it there")
                elif item is None and wanted:
                    lines.append(f"{what}: {self.name(folder)} is missing")
                elif beside:
                    lines.append(f"{what}: {file} still holds an old sign-in beside the one in the Keychain. The next switch removes it")
                if item:
                    self.line(folder, item)
            except Locked:
                raise
            except ValueError as error:
                lines.append(f"{what}: {error}")
        return lines

    def ps(self, *which):
        """[(pid, environment)]: with -E, `ps` shows the environment after the arguments, for processes of this user."""
        out = subprocess.run(["/bin/ps", "-Eww", *which, "-o", "pid=,command="], capture_output=True, text=True, errors="surrogateescape").stdout
        for pid, _, rest in (line.strip().partition(" ") for line in out.splitlines()):
            # shortcut: a value with " NAME=" in it is cut there, as ps separates by spaces only; when a home folder has such a name
            yield pid, dict(entry.split("=", 1) for entry in re.split(r" (?=[A-Za-z_][A-Za-z0-9_]*=)", rest)[1:])

    def environment(self, pid):
        env = next((env for _, env in self.ps("-p", str(pid))), {})
        if "HOME" not in env and "PATH" not in env:   # macOS hides it for protected programs; that is not an unset CLAUDE_CONFIG_DIR
            raise OSError(f"the environment of process {pid} is not shown")
        return env

    def homes(self, name="CLAUDE_CONFIG_DIR"):
        return [(pid, env[name]) for pid, env in self.ps("-x") if name in env]

    def uses(self, env, home):
        """By the text, which names the item: another name for the same folder, ~/.claude by its path too, has another login."""
        if "CLAUDE_SECURESTORAGE_CONFIG_DIR" in env:
            return False
        folder = env.get("CLAUDE_CONFIG_DIR")
        return not folder if home == SEAT else folder == str(home)


def user():
    """The item's account name, by Claude's rule."""
    name = os.environ.get("USER") or getpwuid(os.getuid()).pw_name
    if not re.fullmatch(r"[^\s'\"\\]+", name):
        raise ValueError(f"cannot use the Keychain for the user name {name!r}")
    return name


STORE = Keychain() if sys.platform == "darwin" else Files()
