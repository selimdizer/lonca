"""What a lane's DONE is checked against: git and the files it names, not its own text (lonca#1552). Used by `lane-done`
(the lane runs it before it reports) and by lane-watch (once the result file is 10 min old and nobody ran it)."""
import fnmatch, json, os, re, subprocess
from pathlib import Path
from lonca_registry import STATE, key, read_state, save, state_lock


def state_path(rec):
    return STATE / "activity" / key(rec["project"]) / "watch" / (key(rec["temp"]) + ".json")


def update_state(rec, **fields):
    path = state_path(rec)
    with state_lock(path):
        save(path, {**read_state(path), **fields})


def _git(wt, *a):
    r = subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def brief_paths(brief):
    """The patterns of the brief's `Paths:` line; None when it has none."""
    try:
        for line in open(brief):
            if line.lower().startswith("paths:"):
                return [p for p in (t.strip("`,;. ") for t in line.split(":", 1)[1].split()) if p and p != "and"]
    except OSError:
        pass
    return None


def check(rec):
    """(failures, warnings) for the lane's current state; a failure is something the lead would otherwise find out later."""
    fails, warns = [], []
    wt, branch, base = rec.get("worktree", ""), rec.get("branch", ""), rec.get("base") or "main"
    try:
        text = Path(rec["result"]).read_text(errors="replace")
    except OSError:
        return ["no result file"], []
    state = read_state(state_path(rec))
    missing = [p for p in dict.fromkeys(re.findall(r"(?:~|/[\w.-]+)(?:/[\w.@+-]+)*\.log\b", text))
               if not os.path.exists(os.path.expanduser(p))]
    if missing:
        fails.append("the result cites logs that do not exist: " + ", ".join(missing[:3]))
    head = _git(wt, "rev-parse", "HEAD") if branch and os.path.isdir(wt) else None
    if not head:
        return fails, warns
    if _git(wt, "status", "--porcelain"):
        warns.append("uncommitted changes in the worktree")
    if state.get("round_head") == head:
        fails.append("fix round: no new commit since the round started")
    ahead = _git(wt, "rev-list", "--count", f"origin/{base}..HEAD")
    if ahead in (None, "0"):
        return fails, warns       # nothing committed: no push or PR expected
    remote = (_git(wt, "ls-remote", "--heads", "origin", branch) or "").split()
    if not remote:
        fails.append(f"branch {branch} is not on origin")
    elif remote[0] != head:
        fails.append(f"origin has {remote[0][:9]}, local HEAD is {head[:9]}")
    if not any(head.startswith(t) for t in re.findall(r"\b[0-9a-f]{7,40}\b", text)):
        fails.append(f"the result does not name HEAD {head[:9]}")
    files = (_git(wt, "diff", "--name-only", f"origin/{base}...HEAD") or "").splitlines()
    scratch = [f for f in files if re.search(r"(^|/)\.tmp[^/]*$|\.(bak|orig)$", f)]
    if scratch:
        fails.append("scratch files committed: " + ", ".join(scratch[:3]))
    home = str(Path.home()) + "/"
    added = [l for l in (_git(wt, "diff", "-U0", f"origin/{base}...HEAD") or "").splitlines() if l.startswith("+") and home in l]
    if added:
        fails.append(f"{len(added)} added line(s) hold the absolute home path {home}")
    pr = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "open", "--json", "body"], cwd=wt, capture_output=True, text=True)
    try:
        if any(home in (p.get("body") or "") for p in json.loads(pr.stdout)):
            fails.append(f"the PR body holds the absolute home path {home}")
    except (ValueError, AttributeError):
        pass                      # no gh or no PR: nothing to read
    allowed = brief_paths(rec.get("brief", ""))
    if allowed:
        outside = [f for f in files if not any(fnmatch.fnmatch(f, p) or f.startswith(p.rstrip("/") + "/") for p in allowed)]
        if outside:
            warns.append(f"{len(outside)} file(s) outside the brief's Paths: " + ", ".join(outside[:5]))
    return fails, warns


def line(rec):
    fails, warns = check(rec)
    return ("FAIL: " + "; ".join(fails) if fails else "OK") + ("; WARN: " + "; ".join(warns) if warns else "")
