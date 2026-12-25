"""The status of a lane's tasks, set by Lonca's own commands in a project with `board = "files"`; no agent writes one.

One function per event moves every task the lane's record names. A failure prints one line and stops neither the lane nor the merge.
Only a lane start (or `lonca tasks set`) reopens a `done` task. A task's header keeps the PRs whose end it has seen, so each counts
once and a task reopened by hand stays open: `closed_by` the merged ones, `unmerged` those closed without a merge.

  lonca_task_status.py task|part-of <brief>              the ids a brief names, for `lane`
  lonca_task_status.py started|resumed <lane record>     for `lane`
  lonca_task_status.py merged <repo> <branch> <PR url>   for `merge-pr`
"""
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import re
import subprocess
import sys

from lonca_done import update_state
from lonca_ledger import flat, shown_in_git
from lonca_registry import files_board, read_lane_record, records, registered
from lonca_tasks import TASKS, local, update

ID = r"[A-Za-z][A-Za-z0-9_.-]*#\d+"
files_board = lru_cache(maxsize=None)(files_board)


def named(brief, label):
    """The ids directly after the label ("Task: x#1, y#2"); a sentence ("Task: x#1 is not used") names none."""
    try:
        text = Path(brief).read_text(errors="replace")
    except OSError:
        return []
    found = re.finditer(rf"(?<![A-Za-z]){label}:((?:(?:[ \t,;/]|[ \t]and[ \t])*{ID})+)(?![ \t]+[A-Za-z]|[\w#-])", text)
    return list(dict.fromkeys(ref for match in found for ref in re.findall(ID, match[1])))


def tasks_of(rec):
    """[(id, whether the lane does only a part of it)]; none for a lane that only reads and in a project with another board."""
    refs = [(ref, False) for ref in rec.get("card", "").split()] + [(ref, True) for ref in rec.get("part_of", "").split()]
    return refs if refs and rec.get("base") != "-" and files_board(rec["project"]) else []


def move(rec, decide):
    """update() for each task of the lane, with decide(task, part); False when one could not be written."""
    root, ok = Path(rec["project"]), True
    for ref, part in tasks_of(rec):
        try:
            if not (root / TASKS).is_dir():
                raise ValueError(f"no tasks in {root}")
            if shown_in_git(root, TASKS):
                raise ValueError(f"{root / TASKS} would show in git; run lonca init")
            update(root, ref, f"lane {rec['name']}", lambda task: decide(task, part))
        except (OSError, ValueError) as error:
            print(f"lonca tasks: {ref} not changed: {flat(str(error))}", file=sys.stderr)
            ok = False
    return ok


def started(rec):
    move(rec, lambda task, part: ("doing", "", {}))


def resumed(rec):
    update_state(rec, task_settled=False)
    move(rec, lambda task, part: (None if task["status"] == "done" else "doing", "", {}))


def pr_ended(rec, url, closed_at=None):
    """The lane's PR merged, or was closed without a merge at `closed_at`."""
    pull = f"PR {url.rsplit('/', 1)[-1]}"

    def decide(task, part):
        key = "unmerged" if closed_at else "closed_by"
        if url in task[key]:
            return None, "", {}
        fields = {key: " ".join([*task[key], url])}
        since = re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d", task["last"] or "")
        if task["status"] == "done" or closed_at and since and since[0] > local(closed_at):   # another lane or the owner moved it since
            return None, "", fields
        if closed_at:
            return "todo", f"{pull} closed without a merge", fields
        return ("todo", f"{pull} merged, a part of this task", fields) if part else ("done", f"{pull} merged", fields)

    return move(rec, decide)


def follow(rec, prs):
    """What GitHub says about the lane's PRs; False when a task could not be written. One that ended before the lane started
    belongs to earlier work on the branch, and a closed one next to an open one was replaced."""
    still_open = any(pr["state"] == "OPEN" for pr in prs)
    began = f"{datetime.fromtimestamp(rec.get('started', 0), timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
    ok = True
    for pr in sorted(prs, key=lambda pr: pr["number"]):
        if pr["state"] == "OPEN" or pr["closedAt"] < began:
            continue
        if pr["state"] == "MERGED":
            ok = pr_ended(rec, pr["url"]) and ok
        elif not still_open:
            ok = pr_ended(rec, pr["url"], pr["closedAt"]) and ok
    return ok


def merged(repo, branch, url):
    common = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True).stdout.strip()
    for _, rec in records(registered()):
        if rec["repo"] == str(Path(common).parent) and rec["branch"] == branch:
            pr_ended(rec, url)


def main(action, *args):
    if action in ("task", "part-of"):
        parts = named(args[0], "Part of")
        print(" ".join(parts if action == "part-of" else [ref for ref in named(args[0], "(?:Task|Card)s?") if ref not in parts]))
    elif action == "merged":
        merged(*args)
    elif rec := read_lane_record(Path(args[0])):
        {"started": started, "resumed": resumed}[action](rec)


if __name__ == "__main__":
    main(*sys.argv[1:])
