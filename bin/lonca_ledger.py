"""What the files in a project's `.lonca` folder share (questions, digest, tasks): clean text, the lock, the git refusal, whole-file writes."""
from contextlib import contextmanager
import errno
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import time

BIN = Path(__file__).resolve().parent
LOCK_TIMEOUT = 30
LEDGER = ".lonca/questions.md"
DIGEST = ".lonca/digest.jsonl"


def clean(text):
    # Ledger text comes from agents and lanes: printable only, so nothing hides or fakes a line.
    return "".join(c if c.isprintable() or c == "\n" else " " for c in text)


def flat(text):
    return " ".join(clean(text).split())


def indented(text):
    # Lines after the first are indented, so free text never starts a line the parser reads.
    return "\n  ".join(line.strip() for line in clean(text).strip().splitlines())


def owner_project(parser, folder):
    p = subprocess.run([BIN / "lonca-project", folder], capture_output=True, text=True)
    if p.returncode == 3:
        parser.error(f"not in a Lonca project: {folder.resolve()}")
    if p.returncode:
        parser.error(p.stderr.strip() or f"cannot resolve the project of {folder.resolve()}")
    name, root = p.stdout.rstrip("\n").split("\t")
    return name, Path(root)


def shown_in_git(root, name):
    ignored = subprocess.run(["git", "-C", root, "check-ignore", "-q", "--", name],
                             capture_output=True, text=True, env=dict(os.environ, LC_ALL="C"))
    return bool(ignored.returncode) and "not a git repository" not in ignored.stderr


def hidden_from_git(parser, root, name):
    if shown_in_git(root, name):
        parser.error(f"{root / name} would show in git; ask the owner or lead to run lonca init {shlex.quote(str(root))}")


def text_of(parser, name):
    """What a --…-file option names; `-` is stdin, so text written by others needs no shell quoting."""
    try:
        return (sys.stdin.buffer.read() if name == "-" else Path(name).read_bytes()).decode(errors="replace")
    except OSError as e:
        parser.error(f"cannot read {name}: {e.strerror}")


@contextmanager
def ledger_folder(root):
    """The project's `.lonca` folder as an open descriptor, locked. The digest and the questions are read and written relative
    to it, so a link put in the folder's place after a check leads nowhere."""
    folder = root / ".lonca"
    top = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fd = subfolder(top, folder)
    finally:
        os.close(top)
    try:
        deadline = time.monotonic() + LOCK_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise ValueError(f"{folder} stayed locked for {LOCK_TIMEOUT} s by another lonca command; try again")
                time.sleep(0.1)
        yield fd
    finally:
        os.close(fd)


def subfolder(parent, path, create=True):
    """The folder `path` names in the opened `parent`, as an open descriptor; made when missing, refused when it is a link."""
    if create:
        try:
            os.mkdir(path.name, 0o700, dir_fd=parent)
        except FileExistsError:
            pass
    return open_at(parent, path.name, os.O_RDONLY | os.O_DIRECTORY, path)


def open_at(folder, name, flags, shown):
    try:
        return os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=folder)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise ValueError(f"refusing symlink: {shown}") from None
        raise


def read_at(folder, path):
    """The bytes of the ledger `path` names in the opened `folder`, None when there is none."""
    try:
        fd = open_at(folder, path.name, os.O_RDONLY | os.O_NONBLOCK, path)   # not blocking: a pipe is refused below
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f"expected a regular file: {path}")
        return file.read()


def atomic_at(folder, path, data):
    """atomic() for a ledger in the opened `folder`."""
    name = f".{path.name}.{os.urandom(8).hex()}"
    try:
        with os.fdopen(open_at(folder, name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, path), "wb") as out:
            out.write(data)
        os.replace(name, path.name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        try:
            os.unlink(name, dir_fd=folder)
        except FileNotFoundError:
            pass
        raise


def plain(path):
    # A checkout can contain symlinks to other repos or to the user's home.
    if path.resolve() != path:
        raise ValueError(f"refusing symlink: {path}")
    if path.exists() and not path.is_file():
        raise ValueError(f"expected a regular file: {path}")
    return path


def read(path):
    return path.read_bytes() if plain(path).exists() else None


HEADING = re.compile(r"## Q-(\d+)\. ")
STATUS = " · Status: "


def blocks(text):
    """(start line, id, lines) for every '## Q-n.' heading; its block runs to the next heading."""
    lines = text.splitlines()
    starts = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := HEADING.match(line))]
    ends = [i for i, _ in starts[1:]] + [len(lines)]
    return [(i, n, lines[i:end]) for (i, n), end in zip(starts, ends)]


def asked(block):
    return next((i for i, line in enumerate(block) if line.startswith("Asked: ")), None)


def state(block):
    # A block missing its Asked line or status still shows as open rather than vanishing.
    i = asked(block)
    return block[i].rsplit(STATUS, 1)[1].strip() if i is not None and STATUS in block[i] else "open"


def digest_rows(data):
    """[(line, item)] of the digest's bytes; item None for a line that is not one."""
    rows = []
    for line in (data or b"").splitlines():
        try:
            i = json.loads(line)
            good = re.fullmatch(r"D-[0-9]+", i["id"]) and all(isinstance(i[k], str) for k in ("at", "kind", "by", "text"))
        except (ValueError, TypeError, KeyError):
            good = False
        rows.append((line, i if good else None))
    return rows
