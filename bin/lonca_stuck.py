"""What makes a live lane stuck (lonca#1006, lonca#1555): pure functions for lane-watch, tested in .github/stuck-lanes.py.

Nothing here classifies screen text (a screen cannot tell an error from quoted text). The signals are structured:
  permission prompt or dialog: hc status `blocked`; one redacted screen line goes along.
  provider limit or overload: the lane's own session log, tail only: Claude transcript entry `isApiErrorMessage`, Codex rollout
    `token_count.rate_limits.rate_limit_reached_type` and the error of a failed `task_complete`, omp session message with
    `stopReason: error` and a 402/429 status or quota wording. A later real output of the agent ends the episode.
  PR CONFLICTING / UNKNOWN without checks (gh), a 3rd NEEDS_WORK round (verdict files)."""
import datetime, glob, json, os, re
from pathlib import Path
from lonca_secrets import scan_line

TAIL_BYTES = 256 * 1024   # how much of a session log is read
_BOX = re.compile(r"[│╭╮╰╯─┃┏┓┗┛▐▌]")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_PROVIDER_LIMIT = re.compile(r"limit|quota|credit|billing|capacity|overloaded|too many requests|payment", re.I)   # provider's own message field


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
    """One short line for the lead: the first of the last n screen lines, redacted and at most 200 characters (hc read shows the rest)."""
    last = [l for l in _lines(screen) if l][-n:]
    return safe(last[0], literals)[:200] if last else ""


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


def codex_session(entry):
    """The session_meta of a rollout's first line when it is a conversation of its own: not a sub-agent's thread, nor a `codex exec`
    that ran in the same folder. Else {}."""
    p = entry.get("payload") if isinstance(entry, dict) and entry.get("type") == "session_meta" else None
    if not isinstance(p, dict) or not p.get("id") or not p.get("cwd"):
        return {}
    source = p.get("source")
    return {} if source == "exec" or isinstance(source, dict) and {"subagent", "internal"} & {*source} else p


def codex_sessions(folder, since, limit=100):
    """(session id, rollout) of the Codex sessions of this folder that were written to after `since`, newest first."""
    files = [(os.path.getmtime(f), f) for f in glob.glob(f"{os.environ.get('CODEX_HOME') or Path.home() / '.codex'}/sessions/*/*/*/rollout-*.jsonl")]
    for _, path in sorted((f for f in files if f[0] >= since - 5), reverse=True)[:limit]:
        try:
            with open(path, errors="replace") as lines:
                meta = codex_session(json.loads(lines.readline()))
        except ValueError:
            continue
        if meta and os.path.realpath(meta["cwd"]) == os.path.realpath(folder):
            yield meta["id"], path


def codex_stop(entries):
    """{"at", "reset", "window"} when a Codex session's last turn ended at the account's usage limit, else None. Codex writes the limits
    first and then the failed turn. A window counts as the cause from 100 % on; without one no reset time is known (credits, a spend cap)."""
    at, limits = None, {}
    for e in entries:
        p = e.get("payload")
        if e.get("type") != "event_msg" or not isinstance(p, dict):
            continue
        if p.get("type") == "token_count":
            limits = p.get("rate_limits") or limits
        elif p.get("type") in ("task_complete", "turn_complete"):
            at = _stamp(e) if (p.get("error") or {}).get("codex_error_info") == "usage_limit_exceeded" else None
        elif p.get("type") in ("task_started", "turn_started", "user_message", "agent_message"):
            at = None
    if not at:
        return None
    full = [(w["resets_at"], name) for name in ("primary", "secondary") if isinstance(w := limits.get(name), dict)
            and (w.get("used_percent") or 0) >= 100 and isinstance(w.get("resets_at"), (int, float))]
    reset, window = max(full, default=(None, limits.get("rate_limit_reached_type")))
    return {"at": at, "reset": reset, "window": window}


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
            return next((path for _, path in codex_sessions(wt, since)), None)
        if kind != "omp":
            return None
        files = glob.glob(f"{os.environ.get('PI_CODING_AGENT_DIR') or home / '.omp/agent'}/sessions/*/*.jsonl")
        for f in sorted((f for f in files if os.path.getmtime(f) >= since - 5), key=os.path.getmtime, reverse=True)[:100]:
            with open(f, errors="replace") as fh:
                for _ in range(3):
                    try:
                        d = json.loads(fh.readline())
                    except ValueError:
                        continue
                    if d.get("type") == "session" and d.get("cwd") and os.path.realpath(d["cwd"]) == wt:
                        return f
    except OSError:
        pass
    return None


def _stamp(e):
    """Epoch seconds of a session-log entry, or None."""
    try:
        return datetime.datetime.fromisoformat(str(e.get("timestamp")).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _typed(kind, e):
    """True for a session-log entry that is input from outside: not a tool result, nor what the harness itself puts in as input."""
    if kind == "codex":
        return e.get("type") == "event_msg" and (e.get("payload") or {}).get("type") == "user_message"
    m = e.get("message") or {}
    if kind == "omp":
        return e.get("type") == "message" and m.get("role") == "user"
    if e.get("type") == "queue-operation" and e.get("operation") == "enqueue":   # typed while a turn runs
        content = e.get("content")
    elif e.get("type") == "user" and not e.get("isMeta") and not e.get("isSidechain"):
        content = m.get("content")
    else:
        return False
    if isinstance(content, list):
        content = [c for c in content if not (isinstance(c, dict) and c.get("type") == "tool_result")]
        return bool(content)
    return not str(content or "").startswith("<task-notification>")


def input_since(rec, since):
    """True when someone typed into the lane's agent after `since`, or when its session log cannot tell. Claude's log is looked up by
    worktree, not by the recorded session: `/clear` starts another one."""
    log = session_log({**rec, "session": ""})
    kind, entries = harness_of(rec.get("agent")), tail_entries(log) if log else []
    times = [t for t in map(_stamp, entries) if t]
    if not times or times[0] > since and os.path.getsize(log) > TAIL_BYTES:   # the tail does not reach back to `since`
        return True
    return any((_stamp(e) or 0) > since and _typed(kind, e) for e in entries)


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
                                     or e.get("error") in ("billing_error", "rate_limit") or _PROVIDER_LIMIT.search(text)) else None
                elif m.get("content"):
                    state = None
        elif kind == "codex":
            p = e.get("payload") or {}
            if e.get("type") != "event_msg":
                continue
            if p.get("type") == "token_count":
                r = p.get("rate_limits") or {}
                state = f"rate limit reached ({r['rate_limit_reached_type']})" if r.get("rate_limit_reached_type") else None   # a window at 100% alone is not a stop
            elif p.get("type") == "task_complete":   # a failed turn ends with its error here
                msg = str((p.get("error") or {}).get("message") or "")
                state = msg if _PROVIDER_LIMIT.search(msg) else None
            elif p.get("type") in ("agent_message", "task_started", "user_message"):
                state = None
        elif kind == "omp":
            m = e.get("message") or {}
            if e.get("type") == "message" and m.get("role") == "assistant":
                if m.get("stopReason") == "error":
                    msg = str(m.get("errorMessage") or "")
                    state = (f"{m.get('provider', '?')}/{m.get('model', '?')}: {msg}" if m.get("errorStatus") in (402, 429) or _PROVIDER_LIMIT.search(msg) else None)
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


def verdicts(run_dir, lane, kind):
    """(verdict, head) of every check in the lane's verify or review file, oldest first. merge-evidence appends a block per check, so
    the file holds the whole history: each VERDICT line pairs with the first HEAD line after it."""
    out, verdict = [], None
    try:
        with open(f"{run_dir}/{lane}.{kind}.md", errors="replace") as f:
            lines = [l.strip().strip("*").strip() for l in f]
    except OSError:   # unreadable or missing: no verdicts
        return out
    for l in lines:
        if l.startswith("VERDICT:"):
            verdict = l[8:].strip()
        elif l.startswith("HEAD:") and verdict:
            if l[5:].strip():
                out.append((verdict, l[5:].strip()))
            verdict = None
    return out


def needs_work_heads(run_dir, lane):
    """Every head with a NEEDS_WORK verdict in the lane's verify and review files."""
    return [head for kind in ("verify", "review") for verdict, head in verdicts(run_dir, lane, kind) if verdict == "NEEDS_WORK"]


def ci_state(pr):
    """"failed", "running" or "passed" for a PR's checks (gh's statusCheckRollup: check runs and commit statuses); None without checks."""
    said = [str(c.get("state") or (c.get("conclusion") if c.get("status") == "COMPLETED" else "PENDING")).upper() for c in pr.get("statusCheckRollup") or []]
    if not said:
        return None
    if set(said) - {"SUCCESS", "NEUTRAL", "SKIPPED", "STALE", "PENDING", "EXPECTED"}:
        return "failed"
    return "running" if {"PENDING", "EXPECTED"} & set(said) else "passed"
