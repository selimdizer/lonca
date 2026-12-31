"""lonca tasks: the project's work list, one Markdown file per task in `<project root>/.lonca/tasks/` (closed ones in `done/`).

  lonca tasks [--all] [--projects] [--json] [WORDS]   open tasks, or those whose title and text have every word; --all: closed ones too
  lonca tasks --left-out                              what was left out on purpose: open tasks whose title starts with "Left out:"
  lonca tasks show ID                                 one task, open or closed (shop#44, or 44)
  lonca tasks add TITLE [--priority P3] [--body-file F|-]   prints the new id
  lonca tasks set ID STATUS [--note WHY]              todo, doing, waiting, review or done
  lonca tasks import-kanzo --board SLUG [--dry-run]   a Kanzo board's cards as tasks with the same numbers; Kanzo is only read
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import unicodedata

from lonca_ledger import BIN, atomic_at, clean, flat, hidden_from_git, indented, ledger_folder, owner_project, read_at, subfolder, text_of

TASKS = ".lonca/tasks"
STATUSES = ("waiting", "doing", "review", "todo", "done")   # in the order they are listed
NUMBERED = re.compile(r"([0-9]+)(?:-.*)?\.md")
FIELD = re.compile(r"([A-Za-z_][\w-]*):(?:\s+(.*))?")
KNOWN = ("id", "title", "status", "priority", "tags", "url", "created", "closed_by", "unmerged")


def title_of(value):
    if value.startswith('"'):
        return json.loads(value)   # what `add` writes: a double-quoted YAML string reads as JSON
    if len(value) > 1 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def parse(name, data):
    """One task file as a dict; ValueError says why it cannot be read. `lines` is the file as it is, for an edit that keeps the rest."""
    lines = data.decode().split("\n")
    end = next((i for i, line in enumerate(lines) if i and line.rstrip() == "---"), None)
    if lines[0].rstrip() != "---" or end is None:
        raise ValueError("no header between two --- lines")
    found = {}
    for i, line in enumerate(lines[1:end], 1):
        match = FIELD.fullmatch(line.rstrip())
        if match and match[1] in KNOWN:
            if match[1] in found:
                raise ValueError(f"{match[1]} is there twice")
            found[match[1]] = (i, (match[2] or "").strip())
    value = {key: flat(text) for key, (_, text) in found.items()}
    number = NUMBERED.fullmatch(name)
    if not number:
        raise ValueError("the file name does not start with the task's number")
    if not re.fullmatch(r"[^\s#]+#0*" + str(int(number[1])), value.get("id", "")):
        raise ValueError("the id is missing or is not the number in the file name")
    if value.get("status") not in STATUSES:
        raise ValueError(f"the status {value.get('status', '')!r} is not one of {', '.join(STATUSES)}")
    try:
        title = flat(title_of(found["title"][1]))
    except (KeyError, ValueError, TypeError):
        title = ""
    if not title:
        raise ValueError("the title is missing or its quotes do not match")
    log = log_lines(lines, end)
    entries = [flat(line[2:]) for line in lines[log[0]:log[1]] if line.startswith("- ")] if log else []
    return {"id": value["id"], "title": title, "status": value["status"], "priority": value.get("priority") or None,
            "tags": value.get("tags", "").replace(",", " ").split(), "url": value.get("url") or None, "created": value.get("created") or None,
            "last": entries[-1] if entries else None, "number": int(number[1]), "lines": lines, "header_end": end,
            "closed_by": value.get("closed_by", "").split(), "unmerged": value.get("unmerged", "").split(), "at": {key: i for key, (i, _) in found.items()}}


def log_lines(lines, header_end):
    """(first, end) of the entries under the last `## Log`, without the blank lines after them; None when there is no log."""
    start = next((i for i in range(len(lines) - 1, header_end, -1) if lines[i].rstrip() == "## Log"), None)
    if start is None:
        return None
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    return start + 1, end


def add_log(task, text):
    lines = task["lines"]
    eol = "\r" if lines[0].endswith("\r") else ""
    entry = [line + eol for line in f"- {datetime.now():%Y-%m-%d %H:%M} {indented(text)}".split("\n")]
    log = log_lines(lines, task["header_end"])
    if log:
        lines[log[1]:log[1]] = entry
        return
    while not lines[-1].strip():
        lines.pop()
    lines += [eol, "## Log" + eol, *entry, ""]


def set_field(task, key, value):
    line = f"{key}: {flat(value)}"
    match = FIELD.fullmatch(line)
    if not match or match[1] != key:
        raise ValueError(f"not a header key: {flat(key)!r}")
    lines, eol = task["lines"], "\r" if task["lines"][0].endswith("\r") else ""
    if key in task["at"]:
        lines[task["at"][key]] = line + eol
    else:
        lines.insert(task["header_end"], line + eol)
        task["header_end"] += 1


def local(stamp):
    """GitHub's and Kanzo's UTC time as the log writes it."""
    return f"{datetime.strptime(stamp, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).astimezone():%Y-%m-%d %H:%M}"


@contextmanager
def shelves(root, create=True):
    """The task folders under the lock of `.lonca`: [(open descriptor, path)] for the open and the closed tasks. A reader passes
    create=False and gets no `done` when nothing was closed yet."""
    with ledger_folder(root) as lonca:
        folders = []
        try:
            folders.append((subfolder(lonca, root / TASKS, create), root / TASKS))
            try:
                folders.append((subfolder(folders[0][0], root / TASKS / "done", create), root / TASKS / "done"))
            except FileNotFoundError:
                if create:
                    raise
            yield folders
        finally:
            for fd, _ in folders:
                os.close(fd)


def names_in(fd):
    # Opened anew for each listing: on btrfs a descriptor lists only what was there when it was opened or last rewound.
    fresh = os.open(".", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
    try:
        return sorted(os.listdir(fresh))
    finally:
        os.close(fresh)


def load(folders):
    """(tasks, broken) of both folders. Every .md file is in one of the two lists."""
    tasks, broken = [], []
    for fd, folder in folders:
        for name in names_in(fd):
            if name.startswith(".") or not name.endswith(".md"):
                continue
            place = {"fd": fd, "path": folder / name}
            try:
                tasks.append({**parse(name, read_at(fd, folder / name) or b""), **place})
            except (ValueError, OSError) as error:
                number = NUMBERED.fullmatch(name)
                why = "not UTF-8 text" if isinstance(error, UnicodeDecodeError) else flat(str(error))
                broken.append({"error": why, "number": int(number[1]) if number else 0, **place})
    return tasks, broken


def shelve(folders):
    """The status decides the folder: also repairs a run that died between the write and the move, and a status edited by hand."""
    for task in load(folders)[0]:
        fd, folder = folders[task["status"] == "done"]
        if fd != task["fd"] and task["path"].name not in names_in(fd):
            os.rename(task["path"].name, task["path"].name, src_dir_fd=task["fd"], dst_dir_fd=fd)


def find(folders, ref):
    prefix, _, number = ref.rpartition("#")
    if not re.fullmatch(r"[0-9]+", number):
        raise ValueError(f"expected an id like shop#44, got {flat(ref)!r}")
    tasks, broken = load(folders)
    hits = [t for t in tasks if t["number"] == int(number) and (not prefix or t["id"].rpartition("#")[0].casefold() == prefix.casefold())]
    hits += [b for b in broken if b["number"] == int(number)]
    if not hits:
        raise ValueError(f"no task {flat(ref)} in {folders[0][1]}")
    if len(hits) > 1:
        raise ValueError(f"{flat(ref)} has {len(hits)} files: " + ", ".join(str(hit["path"]) for hit in hits))
    if "error" in hits[0]:
        raise ValueError(f"{hits[0]['path']} is broken: {hits[0]['error']}")
    return hits[0]


def update(root, ref, by, decide):
    """The one place that changes a task's status. decide(task), under the lock, gives (status, note, {header key: value}).
    The same status without a note, or None, changes no status."""
    with shelves(root) as folders:
        task = find(folders, ref)
        before = list(task["lines"])
        status, note, fields = decide(task)
        if status and (status != task["status"] or note.strip()):
            add_log(task, f"{by}: {status}" + (f", {note.strip()}" if note.strip() else ""))
            fields = {**fields, "status": status}
        for key, value in fields.items():
            set_field(task, key, value)
        if task["lines"] != before:
            atomic_at(task["fd"], task["path"], "\n".join(task["lines"]).encode())
        shelve(folders)
    return task["id"]


def file_name(number, title):
    words = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower())
    return f"{number}-{words[:60].strip('-')}".rstrip("-") + ".md"


def new_text(fields, body):
    """A task file from (key, value) pairs; empty values are left out."""
    header = [f"{key}: {value}" for key, value in fields if value]
    return "\n".join(["---", *header, "---", *([clean(body).strip("\n")] if body.strip() else []), ""])


def prefix_of(root):
    p = subprocess.run([BIN / "lonca-project", "--task-prefix", root], capture_output=True, text=True)
    if p.returncode:
        raise ValueError(p.stderr.strip() or f"cannot read the task prefix of {root}")
    return p.stdout.rstrip("\n")


def own_prefix(root):
    """The project's prefix, refused while another registered project has the same one."""
    from lonca_registry import registered
    prefix = prefix_of(root)
    for other in registered():
        try:
            taken = other != root.resolve() and prefix_of(other).casefold() == prefix.casefold()
        except ValueError:   # a project that cannot be read has no prefix, and does not stop this one
            continue
        if taken:
            raise ValueError(f"{other} also has the task prefix {prefix}: set another task_prefix in {root}'s .lonca.toml")
    return prefix


def add(root, title, priority, body):
    prefix = own_prefix(root)
    with shelves(root) as folders:
        shelve(folders)
        number = max((int(m[1]) for fd, _ in folders for m in map(NUMBERED.fullmatch, names_in(fd)) if m), default=0) + 1
        text = new_text([("id", f"{prefix}#{number}"), ("title", json.dumps(title, ensure_ascii=False)), ("status", "todo"),
                         ("priority", priority), ("created", f"{datetime.now():%Y-%m-%d %H:%M}")], body)
        atomic_at(folders[0][0], folders[0][1] / file_name(number, title), text.encode())
    return f"{prefix}#{number}"


def listing(root, words, closed, left_out=False):
    """(tasks, broken) of a project to show; reading creates no folder. left_out: only those whose title starts with `Left out:`."""
    if not (root / TASKS).is_dir():
        return [], []
    with shelves(root, create=False) as folders:
        tasks, broken = load(folders)
    words = [word.casefold() for word in words]
    shown = [t for t in tasks if (closed or t["status"] != "done") and (not left_out or t["title"].casefold().startswith("left out:"))
             and all(word in (t["id"] + " " + t["title"] + "\n" + "\n".join(t["lines"])).casefold() for word in words)]
    return sorted(shown, key=lambda t: (STATUSES.index(t["status"]), t["number"])), broken


def detail(task):
    pull = re.search(r"/pull/([0-9]+)", task["url"] or "")
    return "  ".join(filter(None, [task["priority"], f"PR {pull[1]}" if pull else task["url"],
                                   task["last"] if task["status"] == "waiting" else None]))


def show_list(roots, args):
    projects = []
    for root in roots:
        try:
            tasks, broken = listing(root, args.words, args.all, args.left_out)
        except (ValueError, OSError) as error:
            tasks, broken = [], [{"path": root / TASKS, "error": flat(str(error))}]
        projects.append({"root": str(root), "tasks": tasks, "broken": broken})
    if args.json:
        fields = ("id", "title", "status", "priority", "tags", "url", "created", "last")
        print(json.dumps({"projects": [{"root": p["root"], "tasks": [{**{f: t[f] for f in fields}, "file": str(t["path"])} for t in p["tasks"]],
                                        "broken": [{"file": str(b["path"]), "error": b["error"]} for b in p["broken"]]} for p in projects]}, indent=2))
        return
    tasks = sorted((t for p in projects for t in p["tasks"]), key=lambda t: STATUSES.index(t["status"]))
    wide = max((len(t["id"]) for t in tasks), default=0)
    for t in tasks:
        print(f"{t['status']:<7}  {t['id']:<{wide}}  {t['title']}  {detail(t)}".rstrip())
    broken = [b for p in projects for b in p["broken"]]
    for b in broken:
        print(f"broken   {flat(str(b['path']))}: {b['error']}")
    if not tasks and not broken:
        print(f"No {'' if args.all else 'open '}tasks{' match' if args.words or args.left_out else ''}.")


def main(argv):
    action = argv.pop(0) if argv and argv[0] in ("show", "add", "set", "import-kanzo") else "list"
    parser = argparse.ArgumentParser(prog="lonca tasks" + ("" if action == "list" else f" {action}"), description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    if action == "list":
        parser.add_argument("--all", action="store_true", help="closed tasks too")
        parser.add_argument("--projects", action="store_true", help="every registered project (not in a lane)")
        parser.add_argument("--json", action="store_true")
        parser.add_argument("--left-out", action="store_true", help='what was left out on purpose: titles that start with "Left out:"')
        parser.add_argument("words", nargs="*")
    elif action == "add":
        parser.add_argument("title")
        parser.add_argument("--priority", help="P0 (first) to P9")
        parser.add_argument("--body-file", metavar="FILE", help="the text from a file, - for stdin")
    elif action == "import-kanzo":
        parser.add_argument("--board", required=True, metavar="SLUG")
        parser.add_argument("--dry-run", action="store_true", help="print what would be written, and what does not map")
    else:
        parser.add_argument("id")
    if action == "set":
        parser.add_argument("status", choices=STATUSES)
        parser.add_argument("--note", default="", help="why, for the task's log")
    args = parser.parse_args(argv)
    from lonca_registry import files_board, in_lane, registered
    if (action in ("add", "set") or action == "import-kanzo" and not args.dry_run) and in_lane():
        parser.error("only the lead changes the task list; a lane puts new work in its report")
    if action == "list" and args.projects:
        if in_lane():
            parser.error("only the lead or the owner lists every project")
        return show_list(sorted(registered()), args)
    root = owner_project(parser, Path.cwd())[1]
    if action == "list":
        if args.left_out and not files_board(root):   # an empty answer would read as "nothing was left out"
            parser.error(f'{root} does not keep its work list here. On Kanzo the list is its open cards whose title starts with "Left out:" (list_tasks). '
                         'With board = "none" there is no list: each line went to the owner at once, in the questions ledger or a report')
        return show_list([root], args)
    if action == "show":
        if not (root / TASKS).is_dir():
            parser.error(f"no tasks in {root}")
        with shelves(root, create=False) as folders:
            task = find(folders, args.id)
        print(clean("\n".join(task["lines"]).replace("\r\n", "\n")).strip())
        return
    if action == "add" and not files_board(root):
        parser.error(f'{root} does not keep its work list here, and a new task could get the number of a Kanzo card. '
                     'Import the board (lonca tasks import-kanzo), then set board = "files" in .lonca.toml')
    hidden_from_git(parser, root, TASKS)
    if action == "import-kanzo":
        from lonca_kanzo_import import import_kanzo
        return import_kanzo(root, args.board, args.dry_run)
    if action == "set":
        print(update(root, args.id, "lonca tasks set", lambda task: (args.status, args.note, {})))
        return
    title = flat(args.title)
    if not title:
        parser.error("the title is empty")
    if args.priority and not re.fullmatch(r"P[0-9]", args.priority):
        parser.error("--priority is P0 to P9")
    print(add(root, title, args.priority, text_of(parser, args.body_file) if args.body_file else ""))
