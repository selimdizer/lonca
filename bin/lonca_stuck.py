"""What makes a live lane stuck (lonca#1006, lonca#1555): pure functions for lane-watch, tested in .github/stuck-lanes.py.

The per-harness screen patterns live in one table (SCREEN). A screen issue is (kind, signature, text): the signature
stays the same while the same thing is on screen (digits such as "Reconnecting... 2/5" are left out), so lane-watch
tells the lead once per episode."""
import re
from lonca_secrets import scan_line

TAIL = 14   # a message counts only in the last non-empty lines of the screen: older ones are history

_PROMPT_Q = {   # a permission question the lane waits on; a bypass-mode lane should never show one
    "claude": r"Do you want to (proceed|make this edit|create|run|allow)|can'?t be sure it read this command|requires approval",
    "codex": r"Would you like to run the following command|Allow Codex to|approval required",
    "omp": r"\(y/n\)|\[y/N\]|Allow this (tool|command)|Approve\?",
}
_DIALOG = {
    "claude": [r"auto-?compact", r"trust the files in this folder", r"Update available|new version of Claude", r"Press Enter to continue"],
    "codex": [r"Update available!", r"Do you trust the contents of this directory", r"Press enter to continue"],
    "omp": [r"Update available", r"Press (enter|any key) to continue"],
}
_QUOTA = [   # every harness: its own wording first, then what providers send
    r"usage limit", r"(5-hour|weekly|session|daily|monthly) limit (reached|hit)", r"hit your (usage )?limit", r"limit reached",
    r"credit balance is too low", r"insufficient[ _]quota", r"quota (exceeded|exhausted)", r"out of (credits|quota)",
    r"payment required", r"\b402\b[^\n]*(quota|payment|billing|premium)", r"(error|status|http)[^\n]{0,20}\b429\b|\b429\b[^\n]{0,20}(error|too many|rate)",
    r"too many requests", r"(at|over) capacity", r"overloaded_error",
]
_RETRY = re.compile(r"(Reconnecting|Retrying)[^\n]*?(\d+)\s*/\s*(\d+)", re.I)
_MODEL = re.compile(r"\b(gpt-[\w.\-]+|claude-[\w.\-]+|opus[\w.\-]*|sonnet[\w.\-]*|haiku[\w.\-]*|fable[\w.\-]*|deepseek[\w.\-/]*|gemini[\w.\-]*)", re.I)
_BOX = re.compile(r"[│╭╮╰╯─┃┏┓┗┛▐▌]")


def harness_of(agent):
    return str(agent or "").split(":")[0] or "claude"


def _lines(text):
    return [_BOX.sub(" ", l).strip() for l in text.splitlines()]


def safe(text):
    """Screen text goes to the lead's input and a log: a line that looks like a secret (KEY=..., token=...) is withheld."""
    return "(withheld: looks like a secret)" if scan_line(text) else text


def model_near(lines, i, agent=""):
    """The model named on the hit line, else the nearest line around it (a footer or status line), else in the agent spec."""
    for d in (0, 1, -1, 2, -2, 3, -3):
        if 0 <= i + d < len(lines) and (m := _MODEL.search(lines[i + d])):
            return m.group(1)
    m = _MODEL.search(str(agent))
    return m.group(1) if m else "model unknown"


def screen_issues(text, harness, agent=""):
    """[(kind, signature, text)] for what the screen shows now: kind is prompt, dialog or quota. Whether the lane is really
    stuck (not just printing such words) is decided by `confirmed`."""
    lines = _lines(text)
    tail = [l for l in lines if l][-TAIL:]
    out = []
    q = re.compile(_PROMPT_Q.get(harness, _PROMPT_Q["claude"]), re.I)
    for i, l in enumerate(lines):
        if q.search(l) and l in tail:
            around = [x for x in lines[max(0, i - 8):i + 8] if x]
            cmd = next((x[2:].strip() for x in around if x.startswith("$ ")), "") or " ".join([x for x in lines[max(0, i - 6):i] if x][-3:])
            cmd = re.sub(r"\s+", " ", cmd)[:300] or "(command text not on screen)"
            cmd = safe(cmd)
            out.append(("prompt", "prompt:" + cmd, f"permission prompt on screen ({l[:80]}); command: {cmd}"))
            break
    for pat in _DIALOG.get(harness, []):
        hit = next((l for l in tail if re.search(pat, l, re.I)), None)
        if hit and not any(k == "prompt" for k, _, _ in out):
            out.append(("dialog", f"dialog:{pat}", f"dialog on screen: {safe(hit[:120])}"))
            break
    for pat in _QUOTA:
        hit = next((l for l in tail if re.search(pat, l, re.I)), None)
        if hit:
            nz = [l for l in lines if l]
            model = model_near(nz, len(nz) - len(tail) + tail.index(hit), agent)
            retry = _RETRY.search("\n".join(tail))
            how = (f"; {harness} is retrying itself ({retry.group(1)} {retry.group(2)}/{retry.group(3)})" if retry
                   else f"; {harness} is not retrying")
            out.append(("quota", f"quota:{harness}:{model}:{pat}", f"quota/limit message on screen for {model} ({harness}): {safe(hit[:140])}{how}"))
            break
    return out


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
            with open(f"{run_dir}/{lane}.{kind}.md") as f:
                lines = [l.strip().strip("*").strip() for l in f]
        except OSError:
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


def confirmed(issues, status, seen):
    """(issues to tell, signatures seen now). A screen with such words may be the lane's own output (a grep, a cat, a diff), so a hit
    counts when the harness is not producing output (status blocked or idle) or the same hit was already on screen at the last run."""
    now = {k: sig for k, sig, _ in issues}
    return [i for i in issues if status in ("blocked", "idle") or seen.get(i[0]) == i[1]], now


def rounds(heads, full=lambda h: h):
    """Distinct commits with a NEEDS_WORK verdict (a verify and a review of one commit are one round); full() makes a short sha whole."""
    return len({full(h) for h in heads})
