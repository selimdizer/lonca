"""lonca status --json: what a project is doing, in one read; with --all every registered project, for the panel in the Herdr app
(herdr/app/mods/lonca). --all is the owner's: an agent sees its own project (lonca_registry.in_agent).

It only reads, and only on this machine: the lane records and watch state, `hc`, the leads' message inboxes, the files in each project's
`.lonca`, Kanzo's export for projects whose list is still there, and the usage numbers Codex leaves in its session files. A source that fails
is named in `problems` and never looks like an empty one."""
from concurrent.futures import ThreadPoolExecutor
import datetime
import glob
import heapq
import json
import os
import plistlib
import re
import shutil
import subprocess
import time
from pathlib import Path

from lonca_health import config, memory_use, percent
from lonca_inbox import entries, inbox_file
from lonca_ledger import BIN, DIGEST, HEADING, LEDGER, asked, blocks, digest_rows, flat, is_urgent, item_author, read, state
from lonca_registry import HOME, RUN_ROOT, STATE, lane_names, origin_of, read_state, receipts, registered, timeout_from_env
from lonca_settings import read_settings
from lonca_stuck import tail_entries, verdicts
from lonca_tasks import listing

TIMEOUT = timeout_from_env("LONCA_STATUS_TIMEOUT", 20)   # seconds one command may take
ASKED = re.compile(r"Asked: (.+?) by (.*?)(?: · Status: .*)?")
READY_HEAD = re.compile(r"(\d+):([0-9a-f]{40,64})")
INBOX_SHOWN = 3
SKIPPED_LANE = "skipped lane record "   # how `lanes` begins its line about a record it cannot read


def run(*args):
    """The finished command; ValueError when it did not answer or could not start."""
    name = Path(args[0]).name
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise ValueError(f"{name}: no answer in {TIMEOUT:g} s") from None
    except OSError as error:
        raise ValueError(f"{name}: {error.strerror}") from None


def command(*args, skipped=None):
    """The JSON a command prints; ValueError says in one line why there is none. `skipped` gets the lines about what it left out."""
    name, p = Path(args[0]).name, run(*args)
    why = (p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[-1]
    if p.returncode == 0:
        try:
            data = json.loads(p.stdout)
            if skipped is not None:
                skipped += [flat(line) for line in p.stderr.splitlines() if line.startswith((SKIPPED_LANE, "leads: skipping terminal "))]
            return data
        except ValueError:
            why = "its output is not JSON"
    raise ValueError(f"{name}: {flat(why).removeprefix(name + ': ')}")


def about(root):
    """(name, True when its work list is `lonca tasks`), as lonca-project says."""
    named, board = run(BIN / "lonca-project", root), run(BIN / "lonca-project", "--board", root)
    if named.returncode:
        raise ValueError(named.stderr.strip() or "its .lonca.toml cannot be read")
    return named.stdout.split("\t")[0], board.returncode == 0 and board.stdout.strip() == "files"


def model(agent, effort):
    """`claude:implementer:opus:high` as "opus high", `omp:provider/model` as "model"; a Claude lane on its role's model shows the role."""
    kind, _, rest = (agent or "").partition(":")
    parts = rest.split(":")
    name = (parts[1:2] or [""])[0] or parts[0] if kind == "claude" else parts[0].rpartition("/")[2]
    return " ".join(filter(None, [name or kind, effort or ("" if kind == "claude" else (parts[1:2] or [""])[0])]))


def merged():
    """The PRs merge-pr merged, as (repo, number)."""
    try:
        return set(re.findall(r" merged \[[^]]*\] (.+) #(\d+) -> ", (STATE / "merge.log").read_text()))
    except OSError:
        return set()


def head(lane):
    """The commit the lane's worktree is on; None while it works (its commit is about to change) and without a worktree."""
    if lane["state"] == "working" or not (lane["open"] or lane["ready_head"] or lane["pr_ci"]) or not os.path.isdir(lane["worktree"] or ""):
        return None
    return run("git", "-C", lane["worktree"], "rev-parse", "HEAD").stdout.strip() or None


def ready(lane, at, done):
    """The number of the lane's PR when all checks passed for the commit its worktree is on (`at`), and it is not merged.
    shortcut: a PR merged on GitHub by hand stays here until its worktree is removed; store the PR's end in the watch state when that is a nuisance."""
    if not lane["ready_head"]:
        return None
    found = READY_HEAD.fullmatch(lane["ready_head"]) if isinstance(lane["ready_head"], str) else None
    if not found:
        raise ValueError("its ready_head is not <PR>:<commit>")
    return int(found[1]) if at == found[2] and (lane["repo"], found[1]) not in done else None


def live(lane, done):
    """Whether the lane runs, waits or is paused, or left work: its worktree is there, which goes with the merge, and it was never closed or
    lane-watch saw a PR of it. shortcut: as in ready(), a PR that ended on GitHub by hand counts until its worktree is gone."""
    if lane["open"] and lane["state"] not in ("gone", "finished"):
        return True
    number = str(lane["ready_head"] or "").partition(":")[0]
    left = lane["open"] and lane["base"] != "-" or number or lane["pr_ci"]   # base "-": a read lane, which makes nothing
    return bool(left) and os.path.isdir(lane["worktree"] or "") and (lane["repo"], number) not in done


def gates(lane, at, report):
    """What the checks say about the commit the lane stopped on: its PR's CI as lane-watch last saw it, and whether the review says SHIP."""
    ci = lane["pr_ci"] if isinstance(lane["pr_ci"], dict) and at else {}
    path = Path(report or "")
    last = verdicts(path.parent, path.name.removesuffix(".result.md"), "review")[-1:] if report and at else []
    return {"ci": ci.get("state") if ci.get("head") == at else None,
            "ship": any(verdict == "SHIP" and len(sha) >= 7 and at.startswith(sha) for verdict, sha in last)}


def run_dirs(root, name):
    """Where the project's lanes report: the folders their records were registered in, and those with the project's name."""
    at = {path.parent for path, _ in receipts(root, "lane")} - {RUN_ROOT}
    return [d for d in at if RUN_ROOT in d.parents] + [RUN_ROOT / name, RUN_ROOT / root.name, root / ".lonca"]


def report_path(path, allowed):
    """The lane's report, when it lies in one of the `allowed` folders and no link leads to it: a lane writes its own record, and what it
    names here opens on the owner's screen. ValueError otherwise."""
    home = Path.home() / ".cache/ai-runs"   # as a record writes it, when a link is above it
    path = Path(path)
    if home in path.parents:
        path = RUN_ROOT / path.relative_to(home)
    if not any(folder in path.parents for folder in allowed) or path.resolve() != path:
        raise ValueError("its report is not in the project's run folders or .lonca, or is behind a link; not shown")
    return str(path)


def inbox(leads):
    """The leads' message inbox: how many they have not read, and the newest."""
    unread, rows = 0, []
    for lead in leads:
        path = inbox_file(lead)
        if path:
            found = entries(path)
            read_to = read_state(path.with_suffix(".json")).get("read", 0)
            unread += max(0, len(found) - (read_to if isinstance(read_to, int) else 0))
            rows += [{"at": row["at"], **{k: flat(str(row.get(k) or "")) for k in ("from", "kind", "text")}}
                     for row in found if isinstance(row.get("at"), (int, float))]
    return {"unread": unread, "last": heapq.nlargest(INBOX_SHOWN, rows, key=lambda row: row["at"])}


def questions(root):
    rows = []
    for _, number, block in blocks((read(root / LEDGER) or b"").decode(errors="replace")):
        if state(block) == "open":
            at = asked(block)
            found = ASKED.fullmatch(block[at]) if at is not None else None
            rows.append({"id": f"Q-{number}", "title": flat(HEADING.sub("", block[0])), "asked": found[1] if found else None,
                         "by": flat(found[2]) if found else None})
    return rows


def digest(root):
    lanes = lane_names(root)
    return [{**{k: flat(i[k]) for k in ("id", "at", "kind", "text")}, "by": item_author(i["by"], lanes), "urgent": is_urgent(i)}
            for _, i in digest_rows(read(root / DIGEST)) if i and not i.get("shown")]


def cards(repos, name, boards):
    """The project's cards in the shape of `lonca tasks`. A board belongs to the project whose repository it links; without a link, to
    the one with its name (as in kanzo-sync). A card for the owner, or one that asks the owner to look, waits."""
    names = {origin[1] for origin in (origin_of(repo, run) for repo in repos) if origin}
    linked = {b["slug"]: {repo.lower() for repo in b.get("repos") or []} for b in boards}
    mine = [b for b in boards if (names & linked[b["slug"]] if linked[b["slug"]] else b["slug"] == name)]
    return [{"id": c["key"], "title": flat(c["title"]), "status": "waiting" if c.get("human") or c.get("escalated") else c["status"],
             "priority": c.get("priority") or None, "url": c.get("url") or None, "note": None}
            for b in mine for c in b["tasks"] if c["status"] != "done"]


def machine():
    limits = config()[0]
    disk, memory = shutil.disk_usage(HOME), memory_use()[0]
    return {"disk_free_gb": round(disk.free / 1e9), "disk_low": percent(disk.used, disk.used + disk.free) >= limits["health_disk_pct"],
            "load": round(os.getloadavg()[0], 1), "memory_pct": None if memory is None else round(memory),
            "memory_low": memory is not None and 100 - memory <= limits["health_min_available_pct"]}


def next_cleanup():
    """When ai-cleanup runs next: launchd's times on a Mac, else the user timer; None when it is not scheduled."""
    plist = HOME / "Library/LaunchAgents/dev.lonca.ai-cleanup.plist"
    if plist.is_file():
        times = plistlib.loads(plist.read_bytes()).get("StartCalendarInterval") or []
        now = datetime.datetime.now()
        today = [now.replace(hour=t.get("Hour", 0), minute=t.get("Minute", 0), second=0, microsecond=0) for t in ([times] if isinstance(times, dict) else times)]
        return min((round((t if t > now else t + datetime.timedelta(days=1)).timestamp()) for t in today), default=None)
    if not shutil.which("systemctl"):
        return None
    found = re.fullmatch(r"@(\d+)", run("systemctl", "--user", "show", "ai-cleanup.timer", "-p", "NextElapseUSecRealtime", "--value", "--timestamp=unix").stdout.strip())
    return int(found[1]) if found and int(found[1]) else None


def quotas():
    """How full the fullest running window of the Codex plan is, as of Codex's last turn: it writes the numbers into its session files.
    Claude keeps none on disk, so it is not here."""
    sessions = heapq.nlargest(5, glob.glob(f"{os.environ.get('CODEX_HOME') or HOME / '.codex'}/sessions/*/*/*/rollout-*.jsonl"), key=os.path.getmtime)
    for file in sessions:
        for entry in reversed(tail_entries(file)):
            limits = entry["payload"].get("rate_limits") if isinstance(entry.get("payload"), dict) else None
            if isinstance(limits, dict):
                running = [w for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict) and isinstance(w.get("used_percent"), (int, float))
                           and isinstance(w.get("resets_at"), (int, float)) and w["resets_at"] > time.time()]
                full = max(running, key=lambda w: w["used_percent"], default=None)
                return [{"name": "Codex", "used_pct": round(full["used_percent"]), "resets": full["resets_at"], "at": round(os.path.getmtime(file))}] if full else []
    return []


def status_json(only=None):
    """Every registered project, or `only` the project at that root."""
    problems = []

    def attempt(what, empty, call, *args):
        try:
            return call(*args)
        except Exception as error:   # whatever one source does, the others still show; it is named
            problems.append(f"{what}{flat(str(error)) or type(error).__name__}")
            return empty

    damaged = []
    projects = registered(damaged)
    if only is None:
        problems += [f"registration {file}: {flat(why)}; its project may be missing here" for file, why in damaged]
    else:
        if only not in projects:
            problems.append(f"{only.name}: not a registered project, or its registration is damaged (`lonca init` there)")
        projects = {only: projects.get(only, {"repos": {}})}
    # A lead outside every registered project (setup work), or a lane of a project that is no longer registered, still shows with --all.
    folder = lambda lane: Path(lane["project"] or lane["repo"] or lane["worktree"] or lane["name"])
    skipped = []
    with ThreadPoolExecutor() as pool:
        lanes, leads = (pool.submit(attempt, "", [], lambda name=name: command(BIN / name, "--json", skipped=skipped)) for name in ("lanes", "leads"))
        known = dict(zip(projects, pool.map(lambda root: attempt(f"{root.name}: ", (root.name, None), about, root), projects)))
        lanes, leads = [lane for lane in lanes.result() if only in (None, folder(lane))], [lead for lead in leads.result() if lead["role"] == "lead"]
        heads = dict(zip((id(lane) for lane in lanes), pool.map(lambda lane: attempt(f"{folder(lane).name}: lane {flat(lane['name'])}: ", None, head, lane), lanes)))
    if only:   # a record nobody can read names no project; the folder it lies in does
        own = tuple(f"{SKIPPED_LANE}{folder}/" for folder in attempt(f"{only.name}: lanes: ", [], run_dirs, only, known[only][0]))
        skipped = [line for line in skipped if line.startswith(own)]
    problems += sorted(skipped)
    boards = [] if all(files for _, files in known.values()) or not shutil.which("kanzo") else attempt("", [], lambda: command("kanzo", "export", "--format", "json")["projects"])
    done, result = merged(), []

    def led(leads):
        return {"leads": [{"address": lead["address"], **{k: flat(lead[k] or "") for k in ("agent", "status", "doing")}} for lead in leads],
                "inbox": attempt("inbox: ", {"unread": 0, "last": []}, inbox, leads)}

    def row(lane, titles):
        report = reports.get(id(lane))
        return {**{k: lane[k] for k in ("address", "state", "stuck", "stuck_since", "started")}, "name": flat(lane["name"]), "model": flat(model(lane["agent"], lane["effort"])),
                "title": next((titles[c] for c in (lane["card"] or lane["part_of"] or "").split() if c in titles), None),
                "report": report, **gates(lane, heads[id(lane)], report)}

    for root in [*projects, *({folder(lane) for lane in lanes if lane["open"]} - set(projects))]:
        name, on_files = known.get(root, (root.name, None))
        every = [lane for lane in lanes if folder(lane) == root]
        own = [lane for lane in every if live(lane, done)]
        shown = {id(lane) for lane in own}
        allowed = attempt(f"{name}: lanes: ", [], run_dirs, root, name)
        numbers = {id(lane): attempt(f"{name}: lane {flat(lane['name'])}: ", None, ready, lane, heads[id(lane)], done) for lane in own}
        reports = {id(lane): attempt(f"{name}: lane {flat(lane['name'])}: ", None, report_path, lane["result"] or "", allowed)
                   for lane in own if lane["state"] == "report" or numbers[id(lane)]}
        tasks, broken = [], []
        if on_files:
            tasks, broken = attempt(f"{name}: tasks: ", ([], []), listing, root, [], False)
            tasks = [{**{k: t[k] for k in ("id", "title", "status", "priority", "url")}, "note": waiting_note(t)} for t in tasks]
        elif root in projects:
            tasks = attempt(f"{name}: kanzo: ", [], cards, projects[root]["repos"], name, boards)
        problems += [f"{name}: {b['path'].name}: {b['error']}" for b in broken]
        titles = {t["id"]: t["title"] for t in tasks}
        result.append({
            "name": name, "root": str(root),
            "questions": attempt(f"{name}: questions: ", [], questions, root),
            "ready": [{"pr": numbers[id(lane)], "lane": flat(lane["name"]), "report": reports[id(lane)]} for lane in own if numbers[id(lane)]],
            **led([lead for lead in leads if lead["root"] == str(root)]),
            "lanes": [row(lane, titles) for lane in own],
            # A checker's copy has no terminal, so nothing says that it runs; it is over once the copy is gone.
            "closed": [{"name": flat(lane["name"]), "model": flat(model(lane["agent"], lane["effort"]))} for lane in every
                       if id(lane) not in shown and not (lane["check_of"] and os.path.isdir(lane["worktree"] or ""))],
            "digest": attempt(f"{name}: digest: ", [], digest, root),
            "tasks": [t for t in tasks if t["status"] != "todo"], "todo": sum(t["status"] == "todo" for t in tasks)})
    outside = [lead for lead in leads if lead["root"] not in {p["root"] for p in result}] if only is None else []
    if outside:
        result.append({"name": None, "root": None, "questions": [], "ready": [], "lanes": [], "closed": [], "digest": [], "tasks": [], "todo": 0, **led(outside)})
    settings = attempt("config.toml: ", {}, read_settings, ("language",))
    return {"version": json.loads((BIN.parent / ".claude-plugin/plugin.json").read_bytes())["version"], "at": round(time.time()),
            "language": settings.get("language", "en"), "machine": attempt("machine: ", None, machine),
            "cleanup": attempt("cleanup time: ", None, next_cleanup), "quotas": attempt("Codex usage: ", [], quotas),
            "projects": sorted(result, key=lambda p: (p["name"] is None, (p["name"] or "").casefold())), "problems": problems}


def waiting_note(task):
    """Why a task waits: the end of its last log line, without the time and who wrote it."""
    found = re.search(r": waiting, (.+)", task["last"] or "") if task["status"] == "waiting" else None
    return found[1] if found else None
