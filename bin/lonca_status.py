"""lonca status --json: what every registered project is doing, in one read, for the panel in the Herdr app (herdr/app/mods/lonca).

It only reads, and only on this machine: the lane records and watch state, `hc`, the files in each project's `.lonca`, and Kanzo's export for
projects whose list is still there. A source that fails is named in `problems` and never looks like an empty one."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from lonca_health import config, memory_use, percent
from lonca_ledger import BIN, DIGEST, HEADING, LEDGER, asked, blocks, digest_rows, flat, read, state
from lonca_registry import HOME, STATE, files_board, origin_of, registered
from lonca_settings import read_settings
from lonca_tasks import listing

TIMEOUT = 30
ASKED = re.compile(r"Asked: (.+?) by (.*?)(?: · Status: .*)?")


def command(*args):
    """The JSON a command prints; ValueError says in one line why there is none."""
    name = Path(args[0]).name
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT)
        if p.returncode == 0:
            return json.loads(p.stdout)
        why = (p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[-1]
    except subprocess.TimeoutExpired:
        why = f"no answer in {TIMEOUT} s"
    except OSError as error:
        why = error.strerror
    except ValueError:
        why = "its output is not JSON"
    raise ValueError(f"{name}: {flat(why).removeprefix(name + ': ')}")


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


def ready(lane, done):
    """The number of the lane's PR when all checks passed for the commit its worktree is on, and it is not merged.
    shortcut: a PR merged on GitHub by hand stays here until its worktree is removed; store the PR's end in the watch state when that is a nuisance."""
    number, _, head = (lane["ready_head"] or "").partition(":")
    if not head or lane["state"] == "working" or (lane["repo"], number) in done or not os.path.isdir(lane["worktree"] or ""):
        return None
    p = subprocess.run(["git", "-C", lane["worktree"], "rev-parse", "HEAD"], capture_output=True, text=True)
    return int(number) if p.stdout.strip() == head else None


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
    return [{**{k: flat(i[k]) for k in ("id", "at", "kind", "by", "text")}, "urgent": i.get("urgent") is True}
            for _, i in digest_rows(read(root / DIGEST)) if i and not i.get("shown")]


def cards(repos, name, boards):
    """The project's cards in the shape of `lonca tasks`. A board belongs to the project whose repository it links; without a link, to
    the one with its name (as in kanzo-sync). A card for the owner, or one that asks the owner to look, waits."""
    names = {origin[1] for origin in map(origin_of, repos) if origin}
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


def status_json():
    problems = []

    def attempt(what, empty, call, *args):
        try:
            return call(*args)
        except (OSError, ValueError, KeyError, TypeError) as error:
            problems.append(f"{what}{flat(str(error)) or type(error).__name__}")
            return empty

    projects = registered()
    with ThreadPoolExecutor() as pool:
        lanes, leads = pool.submit(attempt, "", [], command, BIN / "lanes", "--json"), pool.submit(attempt, "", [], command, BIN / "leads", "--json")
        named = dict(zip(projects, pool.map(lambda root: subprocess.run([BIN / "lonca-project", root], capture_output=True, text=True), projects)))
        on_files = dict(zip(projects, pool.map(files_board, projects)))
        lanes, leads = lanes.result(), leads.result()
    names = {root: p.stdout.split("\t")[0] for root, p in named.items() if p.returncode == 0}
    problems += [f"{root.name}: {flat(p.stderr) or 'its .lonca.toml cannot be read'}" for root, p in named.items() if p.returncode]
    boards = [] if all(on_files.values()) or not shutil.which("kanzo") else attempt("", [], lambda: command("kanzo", "export", "--format", "json")["projects"])
    done, result = merged(), []
    # A lead outside every registered project (setup work), or a lane of a project that is no longer registered, still shows.
    folder = lambda lane: Path(lane["project"] or lane["repo"] or lane["worktree"] or lane["name"])
    for root in [*projects, *({folder(lane) for lane in lanes if lane["open"]} - set(projects))]:
        name = names.get(root, root.name)
        own = [lane for lane in lanes if folder(lane) == root]
        tasks, broken = [], []
        if on_files.get(root):
            tasks, broken = attempt(f"{name}: tasks: ", ([], []), listing, root, [], False)
            tasks = [{**{k: t[k] for k in ("id", "title", "status", "priority", "url")}, "note": waiting_note(t)} for t in tasks]
        elif root in projects:
            tasks = attempt(f"{name}: kanzo: ", [], cards, projects[root]["repos"], name, boards)
        problems += [f"{name}: {b['path'].name}: {b['error']}" for b in broken]
        titles = {t["id"]: t["title"] for t in tasks}
        result.append({
            "name": name, "root": str(root),
            "questions": attempt(f"{name}: questions: ", [], questions, root),
            "ready": [{"pr": number, "lane": lane["name"], "report": lane["result"]} for lane in own if (number := ready(lane, done))],
            "leads": [{k: lead[k] for k in ("address", "agent", "status", "doing")} for lead in leads if lead["project"] == name and lead["role"] == "lead"],
            "lanes": [{**{k: lane[k] for k in ("name", "address", "state", "stuck", "started")}, "model": model(lane["agent"], lane["effort"]),
                       "title": next((titles[c] for c in (lane["card"] or lane["part_of"] or "").split() if c in titles), None),
                       "report": lane["result"] if lane["state"] == "report" else None} for lane in own if lane["open"]],
            "digest": attempt(f"{name}: digest: ", [], digest, root),
            "tasks": [t for t in tasks if t["status"] != "todo"], "todo": sum(t["status"] == "todo" for t in tasks)})
    outside = [lead for lead in leads if lead["role"] == "lead" and lead["project"] not in {p["name"] for p in result}]
    if outside:
        result.append({"name": None, "root": None, "questions": [], "ready": [], "lanes": [], "digest": [], "tasks": [], "todo": 0,
                       "leads": [{k: lead[k] for k in ("address", "agent", "status", "doing")} for lead in outside]})
    settings = attempt("config.toml: ", {}, read_settings, ("language",))
    return {"version": json.loads((BIN.parent / ".claude-plugin/plugin.json").read_bytes())["version"], "at": round(time.time()),
            "language": settings.get("language", "en"), "machine": attempt("machine: ", None, machine),
            "projects": sorted(result, key=lambda p: (p["name"] is None, (p["name"] or "").casefold())), "problems": problems}


def waiting_note(task):
    """Why a task waits: the end of its last log line, without the time and who wrote it."""
    found = re.search(r": waiting, (.+)", task["last"] or "") if task["status"] == "waiting" else None
    return found[1] if found else None
