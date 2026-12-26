#!/usr/bin/env python3
"""lonca_stuck: what lane-watch reads from a live lane's screen, its PR and its verdict files (lonca#1006, lonca#1555)."""
import json, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import lonca_stuck as s

def j(*rows):
    return [json.loads(json.dumps(r)) for r in rows]


# Claude transcript, shape captured from a real session: a synthetic assistant entry with isApiErrorMessage
claude_err = {"type": "assistant", "isApiErrorMessage": True, "apiError": "usage_limit_reached",
              "message": {"model": "<synthetic>", "role": "assistant", "content": [{"type": "text", "text": "You've hit your 5-hour limit · resets 4pm (Europe/Istanbul)"}]}}
claude_credit = {"type": "assistant", "isApiErrorMessage": True, "error": "billing_error", "apiErrorStatus": 400,
                 "message": {"model": "<synthetic>", "role": "assistant", "content": [{"type": "text", "text": "Credit balance is too low"}]}}
claude_ok = {"type": "assistant", "message": {"model": "claude-opus-5", "role": "assistant", "content": [{"type": "text", "text": "done"}]}}
claude_quote = {"type": "assistant", "message": {"model": "claude-opus-5", "role": "assistant",
                "content": [{"type": "text", "text": "The log says: usage limit reached, credit balance is too low"}]}}
assert "5-hour limit" in s.limit_message("claude", j(claude_ok, claude_err))
assert "Credit balance is too low" in s.limit_message("claude", j(claude_ok, claude_credit))
assert s.limit_message("claude", j(claude_err, claude_ok)) is None            # the agent produced output again: episode over
assert s.limit_message("claude", j(claude_ok, claude_quote)) is None          # a transcript that merely quotes the words
assert s.limit_message("claude", j({"type": "assistant", "isApiErrorMessage": True, "message": {"content": [{"type": "text", "text": "Request timed out"}]}})) is None

# Codex rollout: token_count with rate_limits (shape captured from a real rollout), error events
def tc(**r):
    return {"type": "event_msg", "payload": {"type": "token_count", "rate_limits": {"primary": {"used_percent": 28.0}, "secondary": None,
            "credits": {"has_credits": False, "balance": "0"}, "rate_limit_reached_type": None, **r}}}
assert s.limit_message("codex", j(tc())) is None                               # credits balance 0 alone is not a stop
assert "workspace_member_usage_limit_reached" in s.limit_message("codex", j(tc(rate_limit_reached_type="workspace_member_usage_limit_reached")))
assert s.limit_message("codex", j(tc(primary={"used_percent": 100.0}))) is None   # a full window while the agent keeps working (real rollouts)
assert s.limit_message("codex", j(tc(rate_limit_reached_type="x"), {"type": "event_msg", "payload": {"type": "agent_message", "message": "hi"}})) is None
def tcomplete(msg):   # shape captured from a real rollout: a failed turn ends with its error here
    return {"type": "event_msg", "payload": {"type": "task_complete", "turn_id": "t1", "last_agent_message": None,
            "error": {"message": msg, "codex_error_info": "other"}, "duration_ms": 704}}
assert "usage limit" in s.limit_message("codex", j(tcomplete("You've hit your usage limit. Try again at 9:41 AM.")))
assert s.limit_message("codex", j(tcomplete("unexpected status 401 Unauthorized: Missing bearer"))) is None   # an error, but not a limit
assert s.limit_message("codex", j(tcomplete("You've hit your usage limit"), {"type": "event_msg", "payload": {"type": "task_started"}})) is None
assert s.limit_message("codex", j({"type": "event_msg", "payload": {"type": "agent_message", "message": "usage limit reached"}})) is None

# omp session message (shape captured from a real session)
omp_err = {"type": "message", "message": {"role": "assistant", "content": [], "provider": "github-copilot", "model": "claude-opus-5.5",
           "stopReason": "error", "errorStatus": 402, "errorMessage": "402 You have exceeded your monthly quota retry-after-ms=789248854"}}
omp_400 = {"type": "message", "message": {"role": "assistant", "stopReason": "error", "errorStatus": 400, "errorMessage": "400 blocked by organization policy"}}
omp_ok = {"type": "message", "message": {"role": "assistant", "stopReason": "stop", "content": [{"type": "text", "text": "x"}]}}
assert "github-copilot/claude-opus-5.5" in s.limit_message("omp", j(omp_ok, omp_err))
assert s.limit_message("omp", j(omp_400)) is None and s.limit_message("omp", j(omp_err, omp_ok)) is None
assert s.limit_message("grok", j(omp_err)) is None

# a blocked lane: the screen end goes along as context, redacted, control characters gone
secret = "export STRIPE_SECRET_KEY=" + "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
ctx = s.blocked_context(f"│ {secret} \x1b[2J\x07 │\n│ Do you want to proceed? │\n│ ❯ 1. Yes │\n")
assert s.blocked_context("│ $ ls \x1b[2J\x07 -la │\n│ Do you want to proceed? │\n") .startswith("$ ls")
assert len(ctx) <= 200 and "sk_" not in ctx and "\x1b" not in ctx and "withheld" in ctx, ctx
assert "plain-declared-value" not in s.blocked_context("echo plain-declared-value\nProceed?\n", literals=[("project-secret:X", "plain-declared-value")])

# tail reading: bounded, tolerant of a cut first line, a bad line and a missing file
import json, os, shutil, tempfile
tmp = tempfile.mkdtemp(prefix="stuck-")
try:
    f = Path(tmp, "x.jsonl")
    f.write_text("junk\n" + json.dumps({"a": 1}) + "\n" + "not json\n" + json.dumps({"b": 2}) + "\n")
    assert s.tail_entries(f) == [{"a": 1}, {"b": 2}] or s.tail_entries(f)[-1] == {"b": 2}
    f.write_text(json.dumps({"old": "x" * 500}) + "\n" + json.dumps({"new": 1}) + "\n")
    assert s.tail_entries(f, 100) == [{"new": 1}]
    assert s.tail_entries(Path(tmp, "missing.jsonl")) == []
    f.write_bytes(b"\xff\xfe\n" + json.dumps({"ok": 1}).encode() + b"\n")
    assert {"ok": 1} in s.tail_entries(f)

    # finding the session file of a lane
    home = Path(tmp, "home"); wt = Path(tmp, "wt"); wt.mkdir()
    os.environ["HOME"] = str(home)
    for var in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR"):
        os.environ.pop(var, None)
    proj = home / ".claude/projects/some-folder"; proj.mkdir(parents=True)
    (proj / "sid-1.jsonl").write_text("{}\n")
    assert s.session_log({"agent": "claude:x", "worktree": str(wt), "session": "sid-1"}).endswith("sid-1.jsonl")
    assert s.session_log({"agent": "claude:x", "worktree": str(wt), "session": "nope"}) is None
    cx = home / ".codex/sessions/2026/12/12"; cx.mkdir(parents=True)
    (cx / "rollout-a-1.jsonl").write_text(json.dumps({"type": "session_meta", "payload": {"id": "1", "cwd": str(wt)}}) + "\n")
    (cx / "rollout-b-2.jsonl").write_text(json.dumps({"type": "session_meta", "payload": {"id": "2", "cwd": "/elsewhere"}}) + "\n")
    assert s.session_log({"agent": "codex:x", "worktree": str(wt), "started": 0}).endswith("rollout-a-1.jsonl")
    om = home / ".omp/agent/sessions/dir"; om.mkdir(parents=True)
    (om / "t_1.jsonl").write_text(json.dumps({"type": "title"}) + "\n" + json.dumps({"type": "session", "id": "1", "cwd": str(wt)}) + "\n")
    assert s.session_log({"agent": "omp:x", "worktree": str(wt), "started": 0}).endswith("t_1.jsonl")
    assert s.session_log({"agent": "omp:x", "worktree": "/other", "started": 0}) is None
finally:
    shutil.rmtree(tmp)

prs = lambda **k: [dict(number=7, headRefOid="abc", isCrossRepository=False, statusCheckRollup=[{"x": 1}], mergeable="MERGEABLE", **k)]
assert s.pr_issue(prs()) is None and s.pr_issue([]) is None
assert s.pr_issue([dict(prs()[0], mergeable="CONFLICTING")])[0] == "7:abc"
assert s.pr_issue([dict(prs()[0], mergeable="UNKNOWN")]) is None          # UNKNOWN with checks: CI runs
assert "no checks" in s.pr_issue([dict(prs()[0], mergeable="UNKNOWN", statusCheckRollup=[])])[1]
assert s.pr_issue([dict(prs()[0], mergeable="CONFLICTING", isCrossRepository=True)]) is None   # a fork's PR is not the lane's

d = tempfile.mkdtemp(prefix="stuck-")
try:
    # merge-evidence appends a block per check: the file holds every round, short and full heads alike
    Path(d, "l.verify.md").write_text("VERDICT: NEEDS_WORK\nPERF: OK\nHEAD: aaa1111\n\nVERDICT: NEEDS_WORK\nPERF: OK\nHEAD: bbb2222\n\n**VERDICT: PASS**\nHEAD: ccc3333\n")
    Path(d, "l.review.md").write_text("VERDICT: NEEDS_WORK\nHEAD: aaa1111deadbeef\nVERDICT: NEEDS_WORK\nHEAD: ddd4444\n")
    heads = s.needs_work_heads(d, "l")
    assert heads == ["aaa1111", "bbb2222", "aaa1111deadbeef", "ddd4444"], heads
    assert s.needs_work_heads(d, "none") == []
finally:
    shutil.rmtree(d)

run = lambda conclusion, status="COMPLETED": {"status": status, "conclusion": conclusion}
for checks, want in (([], None), ([run("SUCCESS"), run("SKIPPED"), {"state": "SUCCESS"}], "passed"), ([run("SUCCESS"), run("", "IN_PROGRESS")], "running"),
                     ([run("SUCCESS"), {"state": "PENDING"}], "running"), ([run("TIMED_OUT"), run("", "QUEUED")], "failed"), ([{"state": "ERROR"}], "failed")):
    assert s.ci_state({"statusCheckRollup": checks}) == want, (checks, want)

# the stuck() wiring of lane-watch, run with fakes: a read lane is checked, a hung gh leaves the PR state, the message is redacted
import subprocess, time, types
from functools import lru_cache
src = Path(__file__).resolve().parent.parent.joinpath("bin/lane-watch").read_text()
body = (src[src.index("def gh_pr("):src.index("\ndef ready(")]
        + src[src.index("PR_MIN ="):src.index("\ndef log(lines)")])
sent, logged = [], []
def fake_run(cmd, **kw):
    if cmd[0] == "gh":
        assert kw["timeout"] == 1
        gh["reads"] += 1
        if gh["hang"]:
            raise subprocess.TimeoutExpired(cmd, 1)
        return types.SimpleNamespace(returncode=0, stdout=json.dumps(gh["prs"]))
    sent.append(cmd[2]); return types.SimpleNamespace(returncode=0)
fsub = types.SimpleNamespace(run=fake_run, TimeoutExpired=subprocess.TimeoutExpired)
gh = {"hang": False, "prs": [], "reads": 0}
LOG = [None]
class Stuck(types.SimpleNamespace):
    session_log = staticmethod(lambda rec: LOG[0])
fake_stuck = types.SimpleNamespace(**{k: getattr(s, k) for k in dir(s) if not k.startswith("__")})
fake_stuck.session_log = lambda rec: LOG[0]
import lonca_secrets, lonca_registry
STATE_DIR = Path(tempfile.mkdtemp(prefix="stuck-state-"))
env = dict(headless=lambda r: r["agent"].startswith("claude-api:"), STATE=STATE_DIR, save=lonca_registry.save, read_state=lonca_registry.read_state, state_lock=lonca_registry.state_lock, watch_literals=lonca_secrets.declared, lru_cache=lru_cache, os=os, time=time, json=json, subprocess=fsub, lonca_stuck=fake_stuck, DRY=False, HERE="/h", GH_TIMEOUT=1, hc_term=lambda n: (TERM, True),
           hc_call=lambda *a: (0, SCREEN[0], ""), lead_of=lambda r: "lead-1", log=logged.extend, git=lambda *a: types.SimpleNamespace(returncode=1, stdout=""))
exec(body, env)
TERM = {"state": "live", "status": "blocked", "labels": {"lonca.run": "/t"}}
SCREEN = ["  " + secret + "\n  Would you like to run the following command?\n"]
rec = {"name": "read-x", "base": "-", "agent": "codex:gpt-6.2-sol", "temp": "/t", "result": "/nonexistent/x.result.md", "worktree": "/nowhere"}
env["stuck"](rec)
assert len(sent) == 1 and sent[0].startswith("STUCK: read-x") and "blocked" in sent[0] and "sk_" not in sent[0], sent   # a read lane too, secret withheld
env["stuck"](rec)
assert len(sent) == 1                                   # same episode: once
rec["paused"] = True; env["stuck"](rec)
rec.update(paused=False, resumed_at=1); env["stuck"](rec)
assert len(sent) == 2                                   # blocked immediately after resume is a new episode
TERM["status"] = "working"; env["stuck"](rec)
TERM["status"] = "blocked"; env["stuck"](rec)
assert len(sent) == 3                                   # unblocked, then blocked again: a new episode
TERM["status"] = "working"
d2 = tempfile.mkdtemp(prefix="stuck-")
try:   # the session log of a lane that merely quotes the words: quiet; one with the error entry: told once, with the provider's message
    lg = Path(d2, "t.jsonl")
    project = Path(d2, "project")
    project.mkdir()
    (project / ".lonca.toml").write_text('name = "test"\nsecrets = ["./values.txt"]\n')
    literal = "a locally declared test value"
    (project / "values.txt").write_text(literal + "\n")
    rec["project"] = str(project)
    lg.write_text(json.dumps(claude_quote) + "\n"); LOG[0] = str(lg)
    rec["agent"] = "claude:x"; env["stuck"](rec)
    assert len(sent) == 3, sent
    err = j(claude_err)[0]
    err["message"]["content"][0]["text"] += " " + literal
    lg.write_text(json.dumps(claude_ok) + "\n" + json.dumps(err) + "\n")
    env["stuck"]({**rec, "agent": "claude-api:x"})   # an API lane's stop is its own notice, and never the subscription's limit in `lonca doctor`
    assert len(sent) == 3 and not (STATE_DIR / "provider-limits.json").exists(), sent
    env["stuck"](rec); env["stuck"](rec)
    assert len(sent) == 4 and "provider limit or overload" in sent[-1], sent
    assert literal not in sent[-1] and "withheld" in sent[-1]
    first = rec["stuck_since"]["limit"]
    rec["stuck_since"]["limit"] = first - 500; rec["screen_told"]["limit"] = "said before"; env["stuck"](rec); sent.pop()
    assert rec["stuck_since"]["limit"] == first - 500, rec   # other words about the same stop
    kept = json.loads((STATE_DIR / "provider-limits.json").read_text())   # `lonca doctor` shows the last limit notice per provider
    assert list(kept) == ["claude"] and kept["claude"]["lane"] == "read-x" and "withheld" in kept["claude"]["message"] and literal not in json.dumps(kept), kept
finally:
    shutil.rmtree(d2)
shutil.rmtree(STATE_DIR)
LOG[0] = None
aged = {"id": "7:abc", "since": time.time() - 360}
rec = {"name": "lane-y", "base": "main", "branch": "b", "repo": os.getcwd(), "agent": "claude:x", "temp": "/t", "result": "/nonexistent/y.result.md",
       "worktree": "/nowhere", "pr_bad": aged}
TERM["status"] = "idle"
gh["hang"] = True
env["stuck"](rec)
assert rec["pr_bad"] == aged and len(sent) == 4                          # a hung gh changes nothing
env["branch_prs"].cache_clear()
gh["hang"] = False
gh["prs"] = [{"number": 7, "baseRefName": "main", "headRefOid": "abc", "state": "OPEN", "isCrossRepository": False,
              "mergeable": "CONFLICTING", "statusCheckRollup": []}]
assert env["lane_prs"](rec["repo"], rec["branch"], rec["base"]) == gh["prs"]   # the READY lookup primes the shared snapshot
env["stuck"](rec)
assert gh["reads"] == 2 and len(sent) == 5 and "CONFLICTING" in sent[-1], sent
assert rec["pr_ci"] == {"head": "abc", "state": None} and rec["stuck_since"] == {"pr": aged["since"]}, rec   # the panel shows how long, not since when it was told
for status in ("working", None):
    TERM["status"] = status
    env["stuck"](dict(rec, screen_told={}))
    assert len(sent) == 5, sent
TERM["status"] = "working"
env["stuck"](rec)
assert "pr_bad" not in rec
for status in ("idle", {"state": "done"}):
    TERM["status"] = status
    env["stuck"](rec)
    assert len(sent) == 5, sent   # work ended recently, so a new wait starts
TERM["status"] = "idle"
rec["pr_bad"]["since"] -= 360
env["stuck"](rec)
assert len(sent) == 6 and "CONFLICTING" in sent[-1], sent
assert rec["stuck_since"]["pr"] == rec["pr_bad"]["since"] != aged["since"], rec   # a new episode, a new clock
# a lane whose terminal is gone (or not its own) gets no repeated-finding notice, even with three NEEDS_WORK rounds on file
nd = tempfile.mkdtemp(prefix="stuck-")
try:
    Path(nd, "z.verify.md").write_text("".join(f"VERDICT: NEEDS_WORK\nHEAD: {c * 7}\n" for c in "abc"))
    n_before = len(sent)
    mk = lambda: dict(name="gone", base="main", agent="claude:x", temp="/t", result=f"{nd}/z.result.md", worktree="/nowhere")
    TERM["state"] = "finished"
    env["stuck"](mk())
    assert len(sent) == n_before                        # terminal gone: nothing
    TERM["state"] = "live"
    env["stuck"](mk())
    assert len(sent) == n_before + 1 and "NEEDS_WORK" in sent[-1], sent[n_before:]
    TERM["state"] = "live"
finally:
    shutil.rmtree(nd)
print("stuck-lanes: OK")
