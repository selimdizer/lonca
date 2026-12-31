"""What a lane's DONE is checked against: git and the files it names, not its own text (lonca#1552). Used by `lane-done`
(the lane runs it before it reports) and by lane-watch (once the result file is 10 min old and nobody ran it)."""
import fnmatch, json, os, re, subprocess
from pathlib import Path
from lonca_secrets import declared, scan_diff, scan_text
from lonca_registry import lane_watch_path, read_state, save, state_lock, timeout_from_env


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


LEFT_OUT = re.compile(r"(#*)[\s*_\d.)-]*left out on purpose[*_]*\s*(?:[:.(—–-](.*))?", re.I)   # a heading or a label, not prose
# What ends the section whatever it looks like: the other sections of a report, and a checker's result lines
NEXT = re.compile(r"[\s#*_\d.)]*(?:not verified|lessons|open questions|(?:non-)?blocking)[*_]*\s*(?:[:—–-].*)?|\**(?:VERDICT|PERF|SECURITY|HEAD):.*", re.I)
TITLE = re.compile(r"(#+)\s.*|\*\*[^*]+\*\*:?")
BULLET = re.compile(r"(?:[-*+]|\d+[.)])\s")
RULE = re.compile(r"[-*_=|:\s]*")   # a horizontal rule, an empty bullet, a blank line
NONE = re.compile(r"[\W_]*none[\W_]*", re.I)
FENCE = re.compile(r"(`{3,}|~{3,})(.*)")
UNDER_HEADER = re.compile(r"(?=.*\|)(?=.*-)[-|:\s]+")   # the line between a table's header row and its rows
UNSAID = 'the "Left out on purpose" section is missing or empty'   # merge-evidence's words at the merge; lane-watch knows them


def unfenced(text):
    """The lines outside code blocks: an example in one is no part of the report. Indented by 4 or more from the text of the
    list item it is in, a line is no fence, and after a blank line it is code itself: no label."""
    fence, out, item, code, blank = "", [], 0, False, True
    for line in text.splitlines():
        words, far = line.strip(), len(line.expandtabs(4)) - len(line.expandtabs(4).lstrip())
        if words and not fence:
            item = min(item, far)   # where the text of the list item starts that this line is in
        deep = far - item >= 4
        mark = not deep and FENCE.match(words)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            continue
        if mark:
            fence = mark[1]
            continue
        if words:
            code = deep and (blank or code)
            if not deep and (bullet := BULLET.match(words)):
                item = far + bullet.end()
        blank = not words
        if not (code and LEFT_OUT.fullmatch(words)):
            out.append(line)
    return out


def entries(lines, at, match):
    """How many entries the section has whose label is line `at` (as LEFT_OUT read it); None when it is empty."""
    indent = lambda line: len(line) - len(line.lstrip())
    own, level, inline = lines[at], len(match[1]), (match[2] or "").strip(" *_")
    if NONE.fullmatch(inline):
        return 0
    # beside a list the label's own text is one more entry, not when it introduces the list: "(accepted limits)", "two things:"
    beside = bool(inline) and own.strip()[match.start(2) - 1] != "(" and not inline.endswith(":")
    started, depth, titles, bullets, plain = False, None, 0, 0, 0
    for i in range(at + 1, len(lines)):
        raw, line = lines[i], lines[i].strip()
        if RULE.fullmatch(line):
            continue
        if "|" in line and "|" not in lines[i - 1] and i + 1 < len(lines) and UNDER_HEADER.fullmatch(lines[i + 1].strip()):
            continue   # a table's header row
        title, bullet = TITLE.fullmatch(line), BULLET.match(line)
        ends = (LEFT_OUT.fullmatch(line) or not bullet and NEXT.fullmatch(line)
                or title and (not level or title[1] and len(title[1]) <= level)
                or bullet and BULLET.match(own.strip()) and indent(raw) <= indent(own))   # the label is itself in a list
        if ends or not started and inline and not level and not bullet:   # "Left out on purpose: x" is whole unless a list follows
            break
        if not started and NONE.fullmatch(line):
            return 0
        started = True
        if title:
            titles += 1
        elif titles:   # it belongs to the title above it
            continue
        elif bullet:
            depth = indent(raw) if depth is None else depth
            bullets += indent(raw) <= depth
        else:
            plain += 1
    return titles + (bullets or plain) + (beside and bool(titles or bullets)) or (1 if inline else None)


def left_out(text):
    """(how many entries "Left out on purpose" has, None), 0 for "none"; (None, why) when the report has no such section or an empty one."""
    lines = unfenced(text)
    found = [entries(lines, i, match) for i, line in enumerate(lines) if (match := LEFT_OUT.fullmatch(line.strip()))]
    if not found:
        return None, 'the report has no "Left out on purpose" section: add one, a line each with what, who meets it, why and the cure, or "none"'
    said = [n for n in found if n is not None]
    return (sum(said), None) if said else (None, 'the "Left out on purpose" section is empty: write "none" when nothing was')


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
    if unsaid := left_out(text)[1]:
        fails.append(unsaid)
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
    """The check in one line; `left out: N` is how many entries the lead has to give a place."""
    fails, warns = check(rec)
    try:
        count = left_out(Path(rec["result"]).read_text(errors="replace"))[0]
    except OSError:
        count = None
    return ("FAIL: " + "; ".join(fails) if fails else "OK") + ("; WARN: " + "; ".join(warns) if warns else "") + (
        "" if count is None else f"; left out: {count}")
