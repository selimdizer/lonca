"""The per-project notice logs `leads --notices` shows (~/.local/state/lonca/notices/<project>.log)."""
import fcntl, json, os, re, tempfile, time

NOTICES = os.path.expanduser("~/.local/state/lonca/notices")
WEEK = 7 * 86400


def notice_file(project):
    return os.path.join(NOTICES, re.sub(r"[^A-Za-z0-9._-]", "_", project) + ".log")


def notice_load(path):
    """The usable entries of a log: a line that is not an object with a numeric `at`, or a log that cannot be read, is skipped."""
    out = []
    try:
        lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return out
    for l in lines:
        try:
            e = json.loads(l)
        except ValueError:
            continue
        if isinstance(e, dict) and isinstance(e.get("at"), (int, float)) and not isinstance(e["at"], bool) and 0 <= e["at"] < 4e9:
            for k in ("id", "from", "state", "text"):
                e[k] = str(e.get(k, ""))
            if "projects" in e and not (isinstance(e["projects"], list) and all(isinstance(x, str) and x not in ("", "-") for x in e["projects"])):
                continue   # not a list of project names: the entry is not ours
            e["seen"] = [x for x in e["seen"] if isinstance(x, str)] if isinstance(e.get("seen"), list) else []
            out.append(e)
    return out


def notice_edit(project, change):
    """change(entries) -> entries, under a lock; entries older than a week are dropped."""
    if project in ("", "-"):
        raise ValueError("no notices for a session outside every project")
    os.makedirs(NOTICES, exist_ok=True)
    with open(os.path.join(NOTICES, ".lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = notice_file(project)
        entries = notice_load(path)
        entries = [e for e in change(entries) if time.time() - e["at"] < WEEK]
        fd, tmp = tempfile.mkstemp(dir=NOTICES)
        with os.fdopen(fd, "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in entries))
        os.replace(tmp, path)
        seen = os.path.join(NOTICES, ".seen")   # a mark older than a notice can live is of no use; an odd entry is left alone
        try:
            for t in os.listdir(seen):
                folder = os.path.join(seen, t)
                if os.path.islink(folder) or not os.path.isdir(folder):
                    continue
                for f in os.listdir(folder):
                    mark = os.path.join(folder, f)
                    if os.path.isfile(mark) and not os.path.islink(mark) and time.time() - os.lstat(mark).st_mtime > WEEK:
                        os.unlink(mark)
        except OSError:
            pass
