"""What a lane's DONE is checked against: git and the files it names, not its own text (lonca#1552). Used by `lane-done`
(the lane runs it before it reports) and by lane-watch (once the result file is 10 min old and nobody ran it)."""
import fnmatch, json, os, re, subprocess
from pathlib import Path
from lonca_secrets import declared, scan_diff, scan_text
from lonca_registry import SANDBOX_PLACEHOLDERS, lane_watch_path, read_state, save, state_lock, timeout_from_env


def fix_items(path):
    """Numbered lines in a fix request, using the same line boundaries as lane's grep."""
    with open(path, encoding="utf-8", errors="replace", newline="\n") as file:
        return [line.strip() for line in file if re.match(r"[ \t\r\v\f]*[0-9]+[.)][ \t\r\v\f]", line)]


def update_state(rec, **fields):
    path = lane_watch_path(rec)
    with state_lock(path):
        save(path, {**read_state(path), **fields})


GIT_TIMEOUT = timeout_from_env("LONCA_GIT_TIMEOUT", 20)   # seconds one git call may take


def _git(wt, *a, ok=(0,)):
    """stdout of a git call; None when it failed or did not answer in GIT_TIMEOUT."""
    try:
        r = subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True, errors="replace", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode in ok else None


def lane_span(wt, head, start, base):
    """The tree to compare, and the commit from which to count work on the lane."""
    common = _git(wt, "merge-base", f"origin/{base}", head)
    if not start or _git(wt, "merge-base", "--is-ancestor", start, head) is None:
        return common, common
    if not common or _git(wt, "merge-base", "--is-ancestor", common, start) is not None:
        return start, start
    if _git(wt, "merge-base", "--is-ancestor", start, common) is not None:
        return common, start
    # An existing lane branch can already have work at launch. Join both baselines, so neither those changes nor
    # the incoming base appear in the diff. A conflicted virtual merge still has a tree to compare the resolution to.
    merged = _git(wt, "merge-tree", "--write-tree", "--no-messages", start, common, ok=(0, 1))
    return merged.splitlines()[0] if merged else None, start


def brief_paths(brief):
    """The patterns of the brief's `Paths:` line; None when it has none."""
    try:
        for line in open(brief):
            if line.lower().startswith("paths:"):
                return [p for p in (t.strip("`,;. ") for t in line.split(":", 1)[1].split()) if p and p != "and"]
    except OSError:
        pass
    return None


def no_push(brief):
    """True when the brief says the lane does not push (`Push: no`)."""
    try:
        return any(re.match(r"push:\s*no\b", l, re.I) for l in open(brief))
    except OSError:
        return False


def check(rec):
    """(failures, warnings) for the lane's current state; a failure is something the lead would otherwise find out later."""
    fails, warns = [], []
    wt, branch, base = rec.get("worktree", ""), rec.get("branch", ""), rec.get("base") or "main"
    try:
        text = Path(rec["result"]).read_text(errors="replace")
    except OSError:
        return ["no result file"], []
    state = read_state(lane_watch_path(rec))
    temp = rec.get("temp") or os.environ.get("TMPDIR", "")   # the lane's own TMPDIR is its record's temp folder
    if "\ufffd" in text:
        warns.append("the result is not valid UTF-8: scanned with replacement characters")
    ours = [p for p in (wt, temp, str(Path(rec["result"]).parent)) if p]
    words = text.replace("${TMPDIR}", temp).replace("$TMPDIR", temp)
    cited = [w.strip("`'\"()[]<>,;:.") for w in re.split(r"[\s`'\"()\[\]<>,;]+", words) if "://" not in w]   # a URL is not a file
    cited = [w for w in cited if w.endswith(".log") and "/" in w]   # a bare word is not a path
    missing = []
    for p in dict.fromkeys(cited):   # a relative path may be the worktree's, the run folder's (the result's) or the lane temp's
        found = [os.path.normpath(os.path.join(b, os.path.expanduser(p))) for b in (wt, str(Path(rec["result"]).parent), temp) if b]
        if not any(os.path.exists(f) for f in found) and any(f.startswith(o.rstrip("/") + "/") for f in found for o in ours):
            missing.append(p)   # an absolute path elsewhere (/var/log/x.log in prose) is not the lane's own output
    if missing:
        fails.append("the result cites logs that do not exist: " + ", ".join(missing[:3]))
    lits = declared(rec.get("project"), warns)   # the project's declared secrets, read now and never printed
    hits = scan_text(text, Path(rec["result"]).name, lits)
    head = _git(wt, "rev-parse", "HEAD") if branch and os.path.isdir(wt) else None
    if not head:
        if branch and os.path.isdir(wt):   # fail closed: git did not answer, so nothing about the branch was checked
            fails.append("could not read the worktree HEAD; the branch was not checked")
        if hits:
            fails.append(f"secret scan: {len(hits)} hit(s): " + ", ".join(hits[:5]))
        return fails, warns
    if _git(wt, "status", "--porcelain"):
        warns.append("uncommitted changes in the worktree")
    if state.get("round_head") == head:
        fails.append(f"fix round: no new commit since the round started ({len(state.get('round_items', []))} item(s))")
    before, since = lane_span(wt, head, rec.get("start_head"), base)
    diff = _git(wt, "diff", "-U0", before, head, "--") if before else None
    if diff is None:   # fail closed: an unread diff is not a clean one
        fails.append("secret scan could not run: git diff failed")
    hits += scan_diff(diff or "", lits)
    if hits:   # rule and place only; `lonca redact <file> <rule>` cleans a file
        fails.append(f"secret scan: {len(hits)} hit(s): " + ", ".join(hits[:5]))
    ahead = _git(wt, "rev-list", "--first-parent", "--count", f"{since}..{head}") if since else None
    if ahead is None:
        fails.append("could not count the lane's commits")
    elif ahead == "0":
        return fails, warns       # nothing committed: no push or PR expected
    # where the branch goes: its push remote (a fork flow), else its own remote, else origin
    to = _git(wt, "config", f"branch.{branch}.pushRemote") or _git(wt, "config", "remote.pushDefault") or _git(wt, "config", f"branch.{branch}.remote") or "origin"
    # the exact ref: ls-remote matches by tail, so `lane` would also find refs/heads/feat/lane
    try:
        ls = subprocess.run(["git", "-C", wt, "ls-remote", "--heads", to, f"refs/heads/{branch}"], capture_output=True, text=True, timeout=GIT_TIMEOUT)
        reached = ls.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        reached = False
    remote = next((l.split() for l in ls.stdout.splitlines() if l.split()[-1:] == [f"refs/heads/{branch}"]), []) if reached else []
    if not reached:
        warns.append(f"could not reach {to}: the push was not checked")
    elif not remote:
        if not no_push(rec.get("brief", "")):
            fails.append(f"branch {branch} is not on {to}")
    elif remote[0] != head:
        (warns if no_push(rec.get("brief", "")) else fails).append(f"{to} has {remote[0][:9]}, local HEAD is {head[:9]}")
    if not any(head.startswith(t) for t in re.findall(r"\b[0-9a-f]{7,40}\b", text.lower())):
        fails.append(f"the result does not name HEAD {head[:9]}")
    paths = _git(wt, "diff", "--name-only", before, head, "--") if before else None
    if paths is None:
        fails.append("could not list the lane's changed files")
    files = (paths or "").splitlines()
    scratch = [f for f in files if re.search(r"(^|/)\.tmp[^/]*$|\.(bak|orig)$", f)]
    if scratch:
        fails.append("scratch files committed: " + ", ".join(scratch[:3]))
    empty = _git(wt, "diff", "--diff-filter=A", "--raw", "--no-abbrev", "--no-renames", before, head, "--") if before else None
    placeholders = [l.split("\t")[-1] for l in (empty or "").splitlines() if l.split()[3:4] == ["e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"] and l.split("\t")[-1] in SANDBOX_PLACEHOLDERS]
    if placeholders:
        fails.append("empty placeholder files of Claude's Bash sandbox committed: " + ", ".join(placeholders[:5]) + " (git rm them; stage files by name, not git add -A)")
    home = str(Path.home()) + "/"
    added = [l for l in (diff or "").splitlines() if l.startswith("+") and home in l]
    if added:
        fails.append(f"{len(added)} added line(s) hold the absolute home path {home}")
    try:
        pr = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "open", "--json", "body"], cwd=wt,
                            capture_output=True, text=True, timeout=float(os.environ.get("LONCA_GH_TIMEOUT", 20)))
        bodies = json.loads(pr.stdout) if pr.returncode == 0 else None
        if bodies is not None and any(home in (p.get("body") or "") for p in bodies):
            fails.append(f"the PR body holds the absolute home path {home}")
    except (OSError, subprocess.TimeoutExpired, ValueError, AttributeError):
        bodies = None
    if bodies is None:
        warns.append("gh did not answer: the PR body was not checked")
    allowed = brief_paths(rec.get("brief", ""))
    if allowed:
        outside = [f for f in files if not any(fnmatch.fnmatch(f, p) or f.startswith(p.rstrip("/") + "/") for p in allowed)]
        if outside:
            warns.append(f"{len(outside)} file(s) outside the brief's Paths: " + ", ".join(outside[:5]))
    return fails, warns


def line(rec):
    fails, warns = check(rec)
    return ("FAIL: " + "; ".join(fails) if fails else "OK") + ("; WARN: " + "; ".join(warns) if warns else "")
