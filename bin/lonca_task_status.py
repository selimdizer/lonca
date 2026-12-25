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
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from lonca_done import update_state
from lonca_ledger import flat, shown_in_git
from lonca_registry import files_board, lane_key, lane_watch_path, read_lane_record, read_state, records, registered, timeout_from_env
from lonca_tasks import TASKS, local, update

TICK = 600   # seconds between two runs of lane-watch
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


def state_of(rec):
    """The lane's watch state. Its `task_pr` is the open PR its tasks are in review for, `task_waiting` when it asked its open question."""
    return read_state(lane_watch_path(rec))


def started(rec):
    # the note makes a log line where the status stays: closed_without_pr() reads there that a lane has the task, not the owner
    move(rec, lambda task, part: ("doing", "lane started" if task["status"] == "doing" else "", {}))


def resumed(rec):
    update_state(rec, task_settled=False, task_waiting=0)
    status = "review" if state_of(rec).get("task_pr") else "doing"
    move(rec, lambda task, part: (None if task["status"] == "done" else status, "", {}))


def waiting(rec, message):
    """The lane asked its lead something, or is blocked."""
    if tasks_of(rec):
        update_state(rec, task_waiting=time.time())
        move(rec, lambda task, part: (None if task["status"] == "done" else "waiting", message, {}))


def answered(rec):
    """The lane goes on after a question."""
    if tasks_of(rec):
        update_state(rec, task_waiting=0)
        status = "review" if state_of(rec).get("task_pr") else "doing"
        move(rec, lambda task, part: (status if task["status"] == "waiting" else None, "", {}))


def answered_there(rec, term):
    """Someone typed the answer into the lane's own terminal: it began to work after its question, and still does a full tick later."""
    status = term.get("status")
    since, asked = (term.get("status_ms") or 0) / 1000, state_of(rec).get("task_waiting") or 0
    if asked and (status.get("state") if isinstance(status, dict) else status) == "working" and asked < since <= time.time() - TICK:
        answered(rec)


def pr_opened(rec, url, asks=False):
    """The lane has an open PR. asks: the lane may still wait for an answer, and then so does the task."""
    again, merged_since = state_of(rec).get("task_pr") == url, []

    def decide(task, part):
        if url in task["closed_by"]:   # GitHub answered before the merge
            merged_since.append(url)
            return None, "", {}
        if task["status"] == "done":
            return None, "", {}
        fields = {"url": url} if not task["url"] or "/pull/" in task["url"] else {}   # a link to something else is the owner's
        if url in task["unmerged"]:   # reopened on GitHub
            fields["unmerged"] = " ".join(u for u in task["unmerged"] if u != url)
        # the log says it where `url` is the owner's link (with the lane, as another repository can have the same number), and another command may have written it since `again` was read
        seen = again or task["url"] == url or (task["last"] or "").endswith(f" lane {rec['name']}: review, {pull(url)}")
        if asks and task["status"] == "waiting" or task["status"] == "review" and seen:
            return None, "", fields
        return "review", pull(url), fields

    # Before the tasks, while pr_ended() writes them first and then clears this: whichever comes second sees the other. Also when one
    # task cannot be written: lane-watch would log the PR in the others at every run.
    update_state(rec, task_pr=url)
    move(rec, decide)
    if merged_since:
        clear_pr(rec, url)


def reported(rec):
    """The lane sent its DONE. When GitHub does not answer, lane-watch finds the PR."""
    if not tasks_of(rec):
        return
    try:
        p = subprocess.run(["gh", "pr", "list", "--head", rec["branch"], "--state", "open", "--json", "url,isCrossRepository"], cwd=rec["worktree"],
                           capture_output=True, text=True, timeout=timeout_from_env("LONCA_GH_TIMEOUT", 20))
        urls = [pr["url"] for pr in json.loads(p.stdout) if not pr["isCrossRepository"]] if p.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        urls = None
    if urls:
        update_state(rec, task_waiting=0)
        pr_opened(rec, urls[0])
    elif urls is not None:
        answered(rec)


def pull(url):
    return f"PR {url.rsplit('/', 1)[-1]}"


def clear_pr(rec, url):
    if state_of(rec).get("task_pr") == url:
        update_state(rec, task_pr="")


def pr_ended(rec, url, closed_at=None, reopened_only=False):
    """The lane's PR merged, or was closed without a merge at `closed_at`. reopened_only: it counts only for a task that saw this PR
    closed without a merge before."""
    def decide(task, part):
        key = "unmerged" if closed_at else "closed_by"
        if url in task[key] or reopened_only and url not in task["unmerged"]:
            return None, "", {}
        fields = {key: " ".join([*task[key], url])}
        since = re.match(r"\d{4}-\d\d-\d\d \d\d:\d\d", task["last"] or "")
        # another lane or the owner moved it since; "in review" for this very PR is no newer news
        newer = closed_at and since and since[0] > local(closed_at) and (task["status"], task["url"]) != ("review", url)
        if task["status"] == "done" or newer:
            return None, "", fields
        if closed_at:
            return "todo", f"{pull(url)} closed without a merge", fields
        return ("todo", f"{pull(url)} merged, a part of this task", fields) if part else ("done", f"{pull(url)} merged", fields)

    ok = move(rec, decide)
    clear_pr(rec, url)
    return ok


def began(rec):
    """When the lane started, as GitHub writes a time. A PR that ended before it belongs to earlier work on the branch."""
    return f"{datetime.fromtimestamp(rec.get('started', 0), timezone.utc):%Y-%m-%dT%H:%M:%SZ}"


def had_pr(rec, prs):
    return any(pr["state"] == "OPEN" or pr["closedAt"] >= began(rec) for pr in prs)


def number_of(ref):
    """An id as the task list compares it: SHOP#044 is shop#44."""
    prefix, _, number = ref.rpartition("#")
    return prefix.casefold(), number.lstrip("0")


def worked_on(rec):
    """The tasks that another open lane of the project has."""
    return {number_of(ref) for _, other in records(registered())
            if other["project"] == rec["project"] and lane_key(other) != lane_key(rec)
            and os.path.isdir(other["worktree"]) and not state_of(other).get("closed")
            for ref, _ in tasks_of(other)}


def closed_without_pr(rec):
    """The lane was closed and never had a PR. False also while another open lane has one of its tasks: look again when that one is
    over, or the task stays `doing` with nobody on it. A task whose last log line is not a lane's was moved by the owner since."""
    held = []

    def decide(task, part):
        busy = number_of(task["id"]) in worked_on(rec)   # under the task's lock: a lane that starts later writes its `doing` after this
        held.append(busy)
        by_lane = re.match(r"[\d-]+ [\d:]+ lane \S+: ", task["last"] or "")
        over = by_lane and task["status"] in ("doing", "waiting") and not busy
        return ("todo" if over else None), "lane closed without a PR", {}

    return move(rec, decide) and not any(held)


def follow(rec, prs):
    """What GitHub says about the lane's PRs; False when a task could not be written. One that ended before the lane started
    belongs to earlier work on the branch, one that was open by then is what the lane works on until its DONE, and a closed
    one next to an open one was replaced."""
    still_open = any(pr["state"] == "OPEN" for pr in prs)
    ok = True
    for pr in sorted(prs, key=lambda pr: pr["number"]):
        if pr["state"] == "OPEN":
            if pr["createdAt"] >= began(rec) and state_of(rec).get("task_pr") != pr["url"]:
                pr_opened(rec, pr["url"], asks=True)
            continue
        if pr["closedAt"] < began(rec):
            continue
        if pr["state"] == "MERGED":
            ok = pr_ended(rec, pr["url"]) and ok
        elif not still_open:
            ok = pr_ended(rec, pr["url"], pr["closedAt"]) and ok
    return ok


def merged(repo, branch, url):
    """merge-pr merged this PR. A lane whose tasks are settled (closed, and none of its PRs open) is over: another PR on a branch of
    that name is not its work. The PR its tasks are in review for is, also when GitHub's list missed it."""
    common = subprocess.run(["git", "-C", repo, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True).stdout.strip()
    for _, rec in records(registered()):
        if rec["repo"] == str(Path(common).parent) and rec["branch"] == branch:
            seen = state_of(rec)
            pr_ended(rec, url, reopened_only=seen.get("task_settled") is True and seen.get("task_pr") != url)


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
