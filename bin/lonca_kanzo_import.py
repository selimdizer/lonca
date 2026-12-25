"""lonca tasks import-kanzo --board SLUG [--dry-run]: a Kanzo board's cards as task files, with their numbers. Kanzo is only read."""
import json
import re
import subprocess

from lonca_ledger import atomic_at, clean, flat
from lonca_tasks import STATUSES, TASKS, add_log, file_name, load, local, new_text, own_prefix, parse, shelves

EXPORT = "kanzo-export.json"
ISSUE = re.compile(r"https://[^/\s]+/[^/\s]+/[^/\s]+/issues/[0-9]+\b")


def exported(board):
    try:
        p = subprocess.run(["kanzo", "export", "--project", board, "--format", "json"], capture_output=True, text=True, timeout=120)
    except (FileNotFoundError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"kanzo export did not run: {error}") from None
    try:
        found = [project for project in json.loads(p.stdout)["projects"] if project["slug"] == board]
    except (ValueError, KeyError, TypeError):
        found = []
    if p.returncode or len(found) != 1:
        raise ValueError(f"kanzo export gave no board {board!r}: {p.stderr.strip()[-300:] or 'not in its output'}")
    return p.stdout, found[0]


def flag(card, key):
    """A yes/no field; an export may write it as text."""
    return str(card.get(key) or 0).strip().lower() not in ("0", "false", "no", "off")


def issue_of(card):
    """The GitHub issue an open card only mirrors: GitHub holds that work (owner, 25 December 2026)."""
    return card["url"] if card["status"] != "done" and ISSUE.match(card.get("url") or "") else None


def task_file(card, prefix):
    """(name, text) of the task file for a card; ValueError when the card does not map."""
    number, issue = card["id"], issue_of(card)
    if type(number) is not int or number < 1:
        raise ValueError("its number is not a whole number")
    if card["key"] != f"{prefix}#{number}":
        raise ValueError("its key is not the board's name and its number")
    if card["status"] not in STATUSES:   # written as it is: a second line in it would be a header line
        raise ValueError(f"the status {card['status']!r} is not one of {', '.join(STATUSES)}")
    notes = [f"Waits on: {', '.join(map(flat, card['waits_on']))}"] if card.get("waits_on") else []
    if card.get("images"):
        notes.append(f"Images left in Kanzo: {len(card['images'])}")
    title = flat(card["title"])
    text = new_text([("id", card["key"]), ("title", json.dumps(title, ensure_ascii=False)), ("status", "done" if issue else card["status"]),
                     ("priority", flat(card.get("priority") or "")), ("tags", ", ".join([*map(flat, card.get("tags") or []), *(["owner"] if flag(card, "human") else []),
                                         *(["escalated"] if flag(card, "escalated") else [])])),
                     ("url", flat(card.get("url") or "")), ("created", local(card["created_at"])), ("kanzo", card["created_at"])],
                    "\n\n".join(filter(None, [(card.get("description") or "").strip("\n"), *notes])))
    comments = card.get("comments") or []
    if comments:
        # Every line after the first is indented, so a comment cannot start an entry or a heading of its own.
        text += "\n## Log\n" + "".join(f"- {local(c['created_at'])} {flat(c['author'])}: " + "\n  ".join(clean(c["body"]).strip().splitlines()) + "\n"
                                       for c in comments)
    name = file_name(number, title)
    if issue:
        task = parse(name, text.encode())
        add_log(task, f"import-kanzo: done, GitHub holds this work: {issue}")
        text = "\n".join(task["lines"])
    parse(name, text.encode())   # what is written can be read back
    return name, text


def shared_with(root, linked):
    """Other registered projects with a repository that the board is linked to."""
    from lonca_registry import registered
    linked = {repo.lower() for repo in linked or []}
    result = []
    for other, data in sorted(registered().items()):
        for repo in data.get("repos", {}) if other != root.resolve() else ():
            p = subprocess.run(["git", "-C", repo, "remote", "get-url", "origin"], capture_output=True, text=True)
            match = re.search(r"[/:]([^/:]+/[^/]+?)(?:\.git)?/?$", p.stdout.strip())
            if match and match[1].lower() in linked:
                result.append(other)
                break
    return result


def line(card, extra=""):
    return f"  {flat(card['key'])}  {flat(card['status'])}  {flat(card['title'])}{extra}"


def import_kanzo(root, board, dry):
    prefix = own_prefix(root)
    if prefix != board:
        raise ValueError(f"the ids of this project start with {prefix}#, the board's cards with {board}#: set task_prefix = \"{board}\" in {root}'s .lonca.toml first")
    raw, project = exported(board)
    cards = project["tasks"]
    still_open = [card for card in cards if card["status"] != "done"]
    others = shared_with(root, project.get("repos"))
    if others and still_open:
        raise ValueError("\n".join([f"board {board} also belongs to {', '.join(map(str, others))}, and a card does not say whose it is. "
                                    "Nothing was written. Decide for each open card which project gets it:", *map(line, still_open)]))
    files, wrong = {}, []
    for card in cards:
        try:
            if card["id"] in files:
                raise ValueError("its number is there twice")
            files[card["id"]] = task_file(card, prefix)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            wrong.append(f"  {flat(str(card.get('key')))}: {flat(f'{type(error).__name__}: {error}' if isinstance(error, KeyError) else str(error))}")
    if wrong:
        raise ValueError("\n".join(["nothing was written; these cards do not map to a task:", *wrong]))

    def missing(folders):
        """(the cards without a file, the broken files that have a card's number). A number that another task has stops the import."""
        tasks, broken = load(folders)
        have = set()
        by_id = {card["id"]: card for card in cards}
        for task in tasks:
            card = by_id.get(task["number"])
            if card and f"kanzo: {card['created_at']}" not in [row.rstrip() for row in task["lines"][:task["header_end"]]]:
                raise ValueError(f"nothing was written; {task['path']} has the number of card {card['key']} and is not that card")
            have.add(task["number"])
        broken = [b for b in broken if b["number"] in by_id and b["number"] not in have]   # never overwritten
        have |= {b["number"] for b in broken}
        return [card for card in cards if card["id"] not in have], broken

    def result(verb, new, broken):
        if broken:
            print("Broken files with a card's number; the card is not imported. Repair the file, or move it away and import again:")
            print("\n".join(f"  {flat(str(b['path']))}: {b['error']}" for b in broken))
        print(f"{verb} {len(new)}, already there {len(cards) - len(new) - len(broken)}" + (f", broken {len(broken)}" if broken else ""))

    print(f"{board}: {len(cards)} cards: {len(still_open)} open, {len(cards) - len(still_open)} done")
    for title, rows in (("Open cards that mirror a GitHub issue, archived in done/:", [line(c, f"  {flat(c['url'])}") for c in cards if issue_of(c)]),
                        ("Escalated cards, tagged `escalated`:", [line(c) for c in cards if flag(c, "escalated")]),
                        ("Images are not copied:", [line(c, f"  {len(c['images'])} image(s)") for c in cards if c.get("images")])):
        if rows:
            print("\n".join([title, *rows]))
    if dry:
        new, broken = cards, []
        if (root / TASKS).is_dir():
            with shelves(root, create=False) as folders:
                new, broken = missing(folders)
        return result("would write", new, broken)
    with shelves(root) as folders:
        new, broken = missing(folders)
        if not (root / TASKS / EXPORT).exists():
            atomic_at(folders[0][0], root / TASKS / EXPORT, raw.encode())
        for card in new:
            name, text = files[card["id"]]
            fd, folder = folders[card["status"] == "done" or issue_of(card) is not None]
            atomic_at(fd, folder / name, text.encode())
        left, _ = missing(folders)
    if left:
        raise ValueError(f"{len(left)} cards have no file after the import: {', '.join(card['key'] for card in left)}")
    result("wrote", new, broken)
