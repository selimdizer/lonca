"""macOS for the account tests, on Linux: `--macos` on a test's command line, or FAKE_MACOS=1.

Every Python below the test then sees sys.platform "darwin", and its /usr/bin/security and /bin/ps -E are this file: a sitecustomize in the
test's home puts it there, so the code under test has no switch for it. An item is a file `<home>/keychain/<service>`. Files that change how
it behaves: `keychain.locked` (nobody to ask), `keychain.asks` (it waits for a password), `ps.hides` (no environment is shown)."""
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
if "--macos" in sys.argv:
    os.environ["FAKE_MACOS"] = "1"
MACOS = bool(os.environ.get("FAKE_MACOS"))
SITE = f"""import shutil, subprocess, sys, tempfile, uuid
sys.platform = "darwin"
start = subprocess.Popen.__init__
def fake(self, args, *a, **k):
    if isinstance(args, (list, tuple)) and str(args[0]) in ("/usr/bin/security", "/bin/ps"):
        args = [{sys.executable!r}, "-S", {str(Path(__file__).resolve())!r}, *args]
    start(self, args, *a, **k)
subprocess.Popen.__init__ = fake
import time
sleep = time.sleep
def short(seconds):   # Lonca's wait for Claude's Keychain cache
    if seconds < 20: return sleep(seconds)
    import os
    with open(os.path.expanduser("~/slept"), "a") as out: out.write(str(seconds) + "\\n")
time.sleep = short
"""


def install(home):
    if MACOS:
        (home / "keychain").mkdir()
        (home / "mac").mkdir()
        (home / "mac/sitecustomize.py").write_text(SITE)


def code_path(home, *folders):
    """PYTHONPATH for a Python of the test, with these folders."""
    return ":".join(map(str, [*folders, *([home / "mac"] if MACOS else [])]))


def service(folder, home):
    # The names by the design's table, not by Lonca's code.
    return "Claude Code-credentials" + ("" if folder == home / ".claude" else "-" + hashlib.sha256(str(folder).encode()).hexdigest()[:8])


def credentials(folder):
    """The file that has what is stored for a config folder: on the fake macOS its Keychain item."""
    if not MACOS:
        return folder / ".credentials.json"
    home = next(p for p in folder.parents if (p / "keychain").is_dir())
    return home / "keychain" / service(folder, home)


def rekey(old, new):
    """After a copy of a home: its folders have other paths, so their items have other names."""
    if MACOS:
        folders = [new / ".claude", *(f for f in (new / ".local/state/lonca/accounts").rglob("*/") if f.is_dir() and not f.is_symlink())]
        for folder in folders:
            item = new / "keychain" / service(old / folder.relative_to(new), old)
            if item.exists():
                item.rename(credentials(folder))
        carry = new / ".local/state/lonca/accounts/carry.json"
        if carry.exists():
            carry.write_text(carry.read_text().replace(str(old), str(new)))


def check_argv(home):
    """No login was ever on a command line."""
    if MACOS and (home / "security.calls").exists():
        calls = (home / "security.calls").read_text()
        assert not any(t in calls for t in ("at-", "rt-", "-X")), "a login on the command line"


# ---- /usr/bin/security

def lines(data):
    """As its readline(): a line longer than its buffer goes on as the next command; what has no line end is dropped."""
    while data:
        line, end, rest = data.partition(b"\n")
        if len(line) >= 4095:
            yield data[:4095]
            data = data[4095:]
        else:
            if end:
                yield line
            data = rest


def words(line):
    """As its split_line()."""
    out, word, quote, escaped = [], None, None, False
    for c in line.decode():
        if escaped:
            word, escaped = word + c, False
        elif word is None:
            if not c.isspace():
                quote, word = (c, "") if c in "'\"" else (None, "")
                if not quote:
                    word, escaped = ("", True) if c == "\\" else (c, False)
        elif c == "\\":
            escaped = True
        elif c == quote or not quote and c.isspace():
            out.append(word)
            word = None
        else:
            word += c
    return out + ([word] if word is not None else [])


def security(home, command, *args):
    flags, given = set(), {}
    args = list(args)
    while args:
        flag = args.pop(0)
        if flag == "-U" or flag == "-w" and command == "find-generic-password":
            flags.add(flag)
        else:
            given[flag] = args.pop(0)
    if given.get("-a") != os.environ.get("USER") or "-s" not in given:
        return 44
    item = home / "keychain" / given["-s"]
    adds = command == "add-generic-password"
    if not adds and not item.exists():
        print("security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain.", file=sys.stderr)
        return 44
    if adds or "-w" in flags or command == "delete-generic-password":
        if (home / "keychain.asks").exists():
            time.sleep(60)
        if (home / "keychain.locked").exists():
            return 36
    if adds:
        if item.exists() and "-U" not in flags:
            return 45
        new = item.with_name(f".new-{os.getpid()}")
        new.write_bytes(bytes.fromhex(given["-X"]) if "-X" in given else given["-w"].encode())
        new.chmod(0o600)
        new.replace(item)
    elif command == "delete-generic-password":
        item.unlink()
    elif "-w" in flags:
        data = item.read_bytes()
        print(data.decode() if all(32 <= b < 127 for b in data) else data.hex())
    else:
        print(f'keychain: "login.keychain-db"\n    "mdat"<timedate>=0x00  "{time.strftime("%Y%m%d%H%M%S", time.gmtime(item.stat().st_mtime))}Z\\000"')
    return 0


def ps(home, *args):
    """`ps -E`: arguments and environment of this user's processes, separated by spaces."""
    pids = [args[args.index("-p") + 1]] if "-p" in args else [p.name for p in Path("/proc").glob("[0-9]*")]
    for pid in pids:
        try:
            shown = [Path(f"/proc/{pid}/{name}").read_bytes() for name in ("cmdline", "environ")]
        except OSError:
            continue
        if (home / "ps.hides").exists():
            shown.pop()
        sys.stdout.buffer.write(pid.rjust(5).encode() + b" " + b" ".join(shown).replace(b"\0", b" ").replace(b"\n", b"\\012") + b"\n")


def main(program, *args):
    home = Path(os.environ["HOME"])
    if program == "/bin/ps":
        return ps(home, *args)
    with open(home / "security.calls", "a") as calls:
        calls.write(json.dumps(args) + "\n")
    if args != ("-i",):
        return security(home, *args)
    code = 0
    for line in lines(sys.stdin.buffer.read()):
        given = words(line)
        code = security(home, *given) if given and re.fullmatch(r"(add|find|delete)-generic-password", given[0]) else 1 if given else code
    return code


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
