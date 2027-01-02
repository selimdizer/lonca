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


def text_of(parser, name, most=None):
    """What a --…-file option names; `-` is stdin, so text written by others needs no shell quoting. A text over `most` bytes is refused,
    and no more than that is read."""
    try:
        with open(0 if name == "-" else name, "rb", closefd=name != "-") as file:
            data = file.read(-1 if most is None else most + 1)
    except OSError as e:
        parser.error(f"cannot read {name}: {e.strerror}")
    if most is not None and len(data) > most:
        parser.error(f"the text has over {most / 2**20:g} MB, the limit: keep long logs in a file and name its path")
    return data.decode(errors="replace")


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
            # O_DIRECTORY fails the same way on a link and on a file
            is_file = error.errno == errno.ENOTDIR and not stat.S_ISLNK(os.lstat(name, dir_fd=folder).st_mode)
            raise ValueError(f"{'expected a folder' if is_file else 'refusing symlink'}: {shown}") from None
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
RECOMMENDED = "Recommended: "
URGENT = "Urgent: yes"
DEFERRED, CHANGED = "Deferred: ", "Changed: "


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


def deferred_on(block):
    """The local date an open question was last put off on, None when it was not, changed since, or is urgent."""
    last = next((line for line in reversed(block) if line.startswith((DEFERRED, CHANGED))), "")
    return last[len(DEFERRED):][:10] if last.startswith(DEFERRED) and URGENT not in block else None


def puts_off(words):
    """Whether an answer is the dialog's "Decide later", in any language: the question stays open."""
    return any(flat(words).strip("\"'“” ").casefold().startswith(fixed["later"][0].casefold()) for fixed in DIGEST_WORDS.values())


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


NAME = r"[A-Za-z0-9._-]{1,40}"   # who wrote an item or a question: ASCII, so no letter only looks like another
# The fixed words of the owner's box; `language` picks one. What only the drawn box says is in hooks/digest.ts.
DIGEST_WORDS = {
    "en": {"away": "WHILE YOU WERE AWAY", "minute": ("MINUTE", "MINUTES"), "hour": ("HOUR", "HOURS"), "day": ("DAY", "DAYS"),
           "urgent": "Urgent", "results": "Results", "owner": ("owner",),
           "recommend": "I recommend:", "recommended": "(Recommended)", "more": "Also possible, type its letter:",
           "later": ("Decide later", "Asked again tomorrow"), "else": ("Something else", "Type what you want"),
           "deferred": ("{} decision put off:", "{} decisions put off:")},
    "tr": {"away": "SEN YOKKEN", "minute": ("DAKİKA",) * 2, "hour": ("SAAT",) * 2, "day": ("GÜN",) * 2,
           "urgent": "Acil", "results": "Sonuçlar", "owner": ("sahip", "sahib"),
           "recommend": "Önerim:", "recommended": "(Önerilen)", "more": "Diğer seçenekler, harfini yaz:",
           "later": ("Sonra karar vereceğim", "Yarın yeniden sorulur"), "else": ("Başka bir şey", "Ne istediğini yaz"),
           "deferred": ("Ertelenen {} karar:",) * 2},
}
TITLE_LONGEST = 72   # one row of the box in a terminal of 80 columns, with the shortest names


def is_urgent(item):
    return item["kind"] == "urgent" or item.get("urgent") is True   # `urgent` is how rows said it before they had the kind


def unfenced(text):
    """Text without the fences of code blocks: inside the owner's box, itself a code block, only their marks and language would show."""
    lines = [line.rstrip() for line in clean(text).splitlines() if not re.fullmatch(r"\s*(`{3,}|~{3,})[\w-]*\s*", line)]
    return re.sub("`{3,}", "", "\n".join(lines)).strip("\n")


def short(text, longest=TITLE_LONGEST):
    """One line of at most `longest` characters, cut between words."""
    text = flat(text)
    if len(text) <= longest:
        return text
    kept = text[:longest]   # one more than fits: a word that ends right there stays whole
    kept = kept.rsplit(" ", 1)[0] if " " in kept else kept[:-1]
    if kept.rfind("(") > max(kept.rfind(")"), 0):   # half a list of ids reads as a cut id
        kept = kept[:kept.rfind("(")]
    return kept.rstrip(" ,;:") + "…"


def item_title(item):
    """The title of a digest row; one from before titles has its first sentence."""
    if isinstance(item.get("title"), str) and flat(item["title"]):
        return short(unfenced(item["title"]))
    line = next((line for line in unfenced(item["text"]).splitlines() if line.strip()), "")
    return short(re.split(r"(?<=[.!?…])\s", flat(line), maxsplit=1)[0]) or "…"


def question(block):
    """(who asked as the ledger has it, context, options as written with their letters, the recommended one or None, the recommendation
    in words or "") of a question's block in the ledger."""
    at = asked(block)
    by = re.match(r"Asked: .*? by (.*)", block[at].rsplit(STATUS, 1)[0]) if at is not None else None
    end = next((i for i, line in enumerate(block) if line.startswith("[Answer]:")), len(block))
    why, context, options = "", [], []
    for line in block[1 if at is None else at + 1:end]:
        if line.startswith(RECOMMENDED):
            why = line[len(RECOMMENDED):]
        elif line == URGENT:
            pass
        elif re.match(r"[A-Z]\. ", line):
            options.append(line)
        elif options and line.startswith("  "):
            options[-1] += " " + line.strip()
        else:
            context.append(line.removeprefix("  "))
    options = [flat(option) for option in options if not option.startswith("X. ")]   # the question tool adds its own "Other"
    mark = " (recommended)"
    recommended = next((option.removesuffix(mark) for option in options if option.endswith(mark)), None)
    return by and by[1], "\n".join(context).strip("\n"), [option.removesuffix(mark) for option in options], recommended, why


def author(by):
    """The name of the agent or lane that wrote something; None when it is no plain name, or reads as the owner's in any language."""
    name = flat(by)
    return name if re.fullmatch(NAME, name) and not reads_as_owner(name) else None


def reads_as_owner(name):
    read_as = name.lower().replace("0", "o")
    return any(word in read_as for words in DIGEST_WORDS.values() for word in words["owner"])


def signed(by, lanes):
    """An author as it is shown: the name of one of the recorded `lanes` as it is, any other in quotes, because only its writer
    says so and no list knows every spelling of "owner". None when `add` refuses the name."""
    if by in lanes and re.fullmatch(NAME, by):
        return by
    name = author(by)
    return name and f"“{name}”"


def item_author(by, lanes):
    """The author of a digest row; a name `add` would refuse (an older row, a hand edit) stays readable, with ? for what is not plain."""
    if shown := signed(by, lanes):
        return shown
    name = re.sub(r"[^A-Za-z0-9._ -]", "?", flat(by))
    name = "?" if not name.strip("? ") or reads_as_owner(name) else name
    return f"“{name if len(name) <= 40 else name[:39] + '…'}”"
