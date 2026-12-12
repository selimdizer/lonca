"""What makes a live lane stuck (lonca#1006, lonca#1555): pure functions for lane-watch, tested in .github/stuck-lanes.py.

Nothing here classifies screen text (a screen cannot tell an error from quoted text). The signals are structured:
  permission prompt or dialog: hc status `blocked`; the last screen lines go along as context (redacted).
  quota / credit / usage limit: the lane's own session log, tail only: Claude transcript entry `isApiErrorMessage`, Codex rollout
    `token_count.rate_limits.rate_limit_reached_type` (or a used_percent of 100) and the error of a failed `task_complete`, omp session message with
    `stopReason: error` and a 402/429 status or quota wording. A later real output of the agent ends the episode.
  PR CONFLICTING / UNKNOWN without checks (gh), a 3rd NEEDS_WORK round (verdict files)."""
import glob, json, os, re
from pathlib import Path
from lonca_secrets import scan_line

TAIL_BYTES = 256 * 1024   # how much of a session log is read
_BOX = re.compile(r"[│╭╮╰╯─┃┏┓┗┛▐▌]")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_QUOTA = re.compile(r"limit|quota|credit|billing|capacity|overloaded|too many requests|payment", re.I)   # on the provider's own message field


def harness_of(agent):
    return str(agent or "").split(":")[0] or "claude"


def _lines(text):
    """The screen's lines without box drawing and control characters (they would type into the lead's input)."""
    return [_CTRL.sub(" ", _BOX.sub(" ", l)).strip() for l in text.splitlines()]


def safe(text, literals=()):
    """Text from a screen or a log goes to the lead's input and a log: control characters go; a line that looks like a secret, or holds one of
    the project's declared secret values (`literals`, from lonca_secrets.declared), is withheld."""
    text = re.sub(r"\s+", " ", _CTRL.sub(" ", str(text))).strip()[:300]
    return "(withheld: looks like a secret)" if scan_line(text, literals) else text


def blocked_context(screen, n=8, literals=()):
    """The last n lines of a blocked terminal's screen, each redacted, as one line for the lead."""
    return " | ".join(safe(l, literals) for l in [l for l in _lines(screen) if l][-n:])


def tail_entries(path, size=TAIL_BYTES):
    """JSON objects of the last `size` bytes of a JSONL file (a cut first line is dropped); [] when missing or unreadable."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            end = f.tell()
            f.seek(max(0, end - size))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out = []
    for n, l in enumerate(raw):
        if n == 0 and end > size:
            continue
        try:
            d = json.loads(l)
        except ValueError:
            continue
        if isinstance(d, dict):
            out.append(d)
    return out


def _newest(paths, since=0):
    paths = [p for p in paths if os.path.getmtime(p) >= since - 5]
    return max(paths, key=os.path.getmtime, default=None)


def session_log(rec):
    """The lane agent's session file (None when it cannot be told). Claude: the id `lane` set at start, else the newest file of the
    worktree's folder; Codex and omp: the newest session since the lane started whose recorded working folder is the worktree."""
    kind, wt, since = str(rec.get("agent", "")).split(":")[0], os.path.realpath(rec.get("worktree", "/")), rec.get("started", 0)
    home = Path.home()
    try:
        if kind == "claude":
            root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects"
            if rec.get("session"):
                return _newest(glob.glob(f"{root}/*/{glob.escape(rec['session'])}.jsonl"))
            return _newest(glob.glob(f"{root}/{re.sub('[^A-Za-z0-9]', '-', wt)}/*.jsonl"), since)
        if kind == "codex":
            files, key = glob.glob(f"{os.environ.get('CODEX_HOME') or home / '.codex'}/sessions/*/*/*/rollout-*.jsonl"), "session_meta"
        elif kind == "omp":
            files, key = glob.glob(f"{os.environ.get('PI_CODING_AGENT_DIR') or home / '.omp/agent'}/sessions/*/*.jsonl"), "session"
        else:
            return None
        for f in sorted((f for f in files if os.path.getmtime(f) >= since - 5), key=os.path.getmtime, reverse=True)[:100]:
            with open(f, errors="replace") as fh:
                for _ in range(3):
                    try:
                        d = json.loads(fh.readline())
                    except ValueError:
                        continue
                    d = d.get("payload", d) if d.get("type") == key else {}
                    if d.get("cwd") and os.path.realpath(d["cwd"]) == wt:
                        return f
    except OSError:
        pass
    return None


def limit_message(kind, entries):
    """The provider's own message when the agent's latest state is a quota, credit or usage-limit error, else None. A real output of the
    agent after the error ends the episode."""
    state = None
    for e in entries:
        if kind == "claude":
            if e.get("type") == "assistant":
                m = e.get("message") or {}
                text = " ".join(c.get("text", "") for c in m.get("content") or [] if isinstance(c, dict))
                if e.get("isApiErrorMessage") is True:
                    state = text if (e.get("apiError") == "usage_limit_reached" or e.get("apiErrorStatus") in (402, 429, 529)
                                     or e.get("error") in ("billing_error", "rate_limit") or _QUOTA.search(text)) else None
                elif m.get("content"):
                    state = None
        elif kind == "codex":
            p = e.get("payload") or {}
            if e.get("type") != "event_msg":
                continue
            if p.get("type") == "token_count":
                r = p.get("rate_limits") or {}
                full = [w for w in (r.get("primary"), r.get("secondary")) if isinstance(w, dict) and (w.get("used_percent") or 0) >= 100]
                state = (f"rate limit reached ({r.get('rate_limit_reached_type') or 'a window is at 100%'})"
                         if r.get("rate_limit_reached_type") or full else None)
            elif p.get("type") == "task_complete":   # a failed turn ends with its error here
                msg = str((p.get("error") or {}).get("message") or "")
                state = msg if _QUOTA.search(msg) else None
            elif p.get("type") in ("agent_message", "task_started", "user_message"):
                state = None
        elif kind == "omp":
            m = e.get("message") or {}
            if e.get("type") == "message" and m.get("role") == "assistant":
                if m.get("stopReason") == "error":
                    msg = str(m.get("errorMessage") or "")
                    state = (f"{m.get('provider', '?')}/{m.get('model', '?')}: {msg}" if m.get("errorStatus") in (402, 429) or _QUOTA.search(msg) else None)
                else:
                    state = None
    return safe(state) if state else None


def pr_issue(prs):
    """(PR number:head, reason) of a pushed PR that cannot go on (CONFLICTING, or mergeable UNKNOWN with 0 checks), else None. prs: gh pr list JSON."""
    for p in prs:
        if p.get("isCrossRepository"):
            continue
        m = p.get("mergeable")
        if m == "CONFLICTING":
            return f"{p['number']}:{p.get('headRefOid', '')}", f"PR #{p['number']} is CONFLICTING with its base"
        if m == "UNKNOWN" and not p.get("statusCheckRollup"):
            return f"{p['number']}:{p.get('headRefOid', '')}", f"PR #{p['number']} has mergeable UNKNOWN and no checks (CI did not start)"
    return None


def needs_work_heads(run_dir, lane):
    """Every head with a NEEDS_WORK verdict in the lane's verify and review files. merge-evidence appends a block per check, so the
    file holds the whole history: each VERDICT line pairs with the first HEAD line after it."""
    out = []
    for kind in ("verify", "review"):
        try:
            with open(f"{run_dir}/{lane}.{kind}.md", errors="replace") as f:
                lines = [l.strip().strip("*").strip() for l in f]
        except OSError:   # unreadable or missing: no verdicts
            continue
        verdict = None
        for l in lines:
            if l.startswith("VERDICT:"):
                verdict = l[8:].strip()
            elif l.startswith("HEAD:") and verdict:
                if verdict == "NEEDS_WORK" and l[5:].strip():
                    out.append(l[5:].strip())
                verdict = None
    return out


def rounds(heads, full=lambda h: h):
    """Distinct commits with a NEEDS_WORK verdict (a verify and a review of one commit are one round); full() makes a short sha whole."""
    return len({full(h) for h in heads})
