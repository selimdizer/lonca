#!/usr/bin/env python3
"""lonca_stuck: what lane-watch reads from a live lane's screen, its PR and its verdict files (lonca#1006, lonca#1555)."""
import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bin"))
import lonca_stuck as s

CLAUDE_PROMPT = """
 ⏺ Bash(psql -c "select 1")
╭──────────────────────────────────────────────╮
│ Bash command                                 │
│                                              │
│   for i in 1 2 3; do psql -c "explain $i"; done │
│   Run the explain loop                       │
│                                              │
│ Claude can't be sure it read this command    │
│ Do you want to proceed?                      │
│ ❯ 1. Yes                                     │
│   2. No, and tell Claude what to do instead  │
╰──────────────────────────────────────────────╯
"""
CODEX_PROMPT = """
  Would you like to run the following command?

  Reason: needs the network

  $ curl -s https://example.invalid/x

› 1. Yes, proceed (y)
  2. No, and tell Codex what to do differently (esc)
"""
OMP_PROMPT = "● bash rm -rf build\n  Allow this command? [y/N]\n"
CLAUDE_COMPACT = "Context low\n ╭─╮\n │ Auto-compact is about to run. Press Esc to cancel │\n ╰─╯\n"
CLAUDE_LIMIT = "⏺ working\n  ⎿  5-hour limit reached ∙ resets 3pm\n     Opus 4.5 · /upgrade to keep using it\n"
CLAUDE_CREDIT = "API Error: Credit balance is too low\n  claude-opus-4-5\n"
CODEX_RECONNECT = "■ stream disconnected\nReconnecting... {}/5 (429 Too Many Requests)\nGPT-6.2-Sol high · ~/w\n"
CODEX_LIMIT = "■ You've hit your usage limit. Upgrade to Pro or try again at 9:41 AM.\n  GPT-6.2-Sol high\n"
OMP_402 = "Error: 402 Payment Required: monthly premium quota exceeded for gpt-6.2-mini\n"
OMP_CAPACITY = "Error: model deepseek-v4.1-flash is at capacity, try later\n"
QUIET = "Reading the brief\n  rate limit code in src/limiter.py handles 429 for the API\n" + "x\n" * 20 + "Working (3s · esc to interrupt)\n"


def one(text, harness, kind):
    got = s.screen_issues(text, harness)
    assert [k for k, _, _ in got] == [kind], (harness, kind, got)
    return got[0]


k, sig, text = one(CLAUDE_PROMPT, "claude", "prompt")
assert 'psql -c "explain' in text or "for i in 1 2 3" in text, text
_, _, text = one(CODEX_PROMPT, "codex", "prompt")
assert "curl -s https://example.invalid/x" in text, text
_, _, text = one(OMP_PROMPT, "omp", "prompt")
assert "rm -rf build" in text, text
one(CLAUDE_COMPACT, "claude", "dialog")
one("Update available! 0.9 -> 1.0\n", "codex", "dialog")
one("Do you trust the contents of this directory?\n", "codex", "dialog")
_, _, text = one(CLAUDE_LIMIT, "claude", "quota")
assert "Opus" in text and "not retrying" in text, text
_, _, text = one(CLAUDE_CREDIT, "claude", "quota")
assert "claude-opus-4-5" in text, text
_, a, text = one(CODEX_RECONNECT.format(2), "codex", "quota")
assert "GPT-6.2-Sol" in text and "retrying itself (Reconnecting 2/5)" in text, text
assert one(CODEX_RECONNECT.format(3), "codex", "quota")[1] == a   # the count moves, the episode stays
_, _, text = one(CODEX_LIMIT, "codex", "quota")
assert "GPT-6.2-Sol" in text, text
assert "gpt-6.2-mini" in one(OMP_402, "omp", "quota")[2]
assert "deepseek-v4.1-flash" in one(OMP_CAPACITY, "omp", "quota")[2]
assert s.screen_issues(QUIET, "claude") == [] and s.screen_issues("", "codex") == []
assert s.harness_of("claude:implementer") == "claude" and s.harness_of("") == "claude"

prs = lambda **k: [dict(number=7, headRefOid="abc", isCrossRepository=False, statusCheckRollup=[{"x": 1}], mergeable="MERGEABLE", **k)]
assert s.pr_issue(prs()) is None and s.pr_issue([]) is None
assert s.pr_issue([dict(prs()[0], mergeable="CONFLICTING")])[0] == "7:abc"
assert s.pr_issue([dict(prs()[0], mergeable="UNKNOWN")]) is None          # UNKNOWN with checks: CI runs
assert "no checks" in s.pr_issue([dict(prs()[0], mergeable="UNKNOWN", statusCheckRollup=[])])[1]
assert s.pr_issue([dict(prs()[0], mergeable="CONFLICTING", isCrossRepository=True)]) is None   # a fork's PR is not the lane's

# the model comes from the lines around the hit, then the agent spec; another model named far above is not used
far = "Reviewing gpt-5 notes\n" + "x\n" * 3 + "Error: usage limit reached for opus\n"
assert "opus" in one(far, "claude", "quota")[2]
assert "model unknown" in one("Reviewing gpt-5 notes\n" + "x\n" * 6 + "Error: usage limit reached\n", "claude", "quota")[2]
assert "gpt-6.2-sol" in s.screen_issues("Error: usage limit reached\n", "codex", "codex:gpt-6.2-sol")[0][2]

# a command that looks like a secret is withheld from the message
secret = "export STRIPE_SECRET_KEY=" + "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2"
assert "sk_" not in one(f"  $ {secret}\n  Would you like to run the following command?\n", "codex", "prompt")[2]

# an idle lane whose last answer quotes such words is quiet; the real shapes are told
IDLE = ("⏺ The log says:\n  Do you want to proceed?\n  5-hour limit reached ∙ resets 3pm\n  src/a.py: usage limit reached\n"
        "  Update available! see notes\n\n╭────╮\n│ ❯ │\n╰────╯\n  ? for shortcuts\n")
assert s.screen_issues(IDLE, "claude") == [] and s.screen_issues(IDLE, "claude", blocked=False) == []
assert s.screen_issues("Would you like to run the following command?\n$ ls\n› Ask Codex to do anything\n", "codex") == []
assert s.screen_issues("Would you like to run the following command?\n$ ls\n› Ask Codex to do anything\n", "codex", blocked=True)   # hc says blocked
assert s.screen_issues("grep usage limit src\nsrc/a.py: usage limit reached\n", "claude") == []   # prose or quoted file text
hit = s.screen_issues("⎿  usage limit reached\n", "claude")
assert hit and s.confirmed(hit, "working", {})[0] == []          # still printing: wait for the next run
told, seen = s.confirmed(hit, "working", {})
assert s.confirmed(hit, "working", seen)[0] == hit and s.confirmed(hit, "idle", {})[0] == hit
assert "\x1b" not in one("Error: usage limit reached\x1b[2J\x07 now\n", "claude", "quota")[2]

import shutil
d = tempfile.mkdtemp(prefix="stuck-")
try:
    # merge-evidence appends a block per check: the file holds every round, short and full heads alike
    Path(d, "l.verify.md").write_text("VERDICT: NEEDS_WORK\nPERF: OK\nHEAD: aaa1111\n\nVERDICT: NEEDS_WORK\nPERF: OK\nHEAD: bbb2222\n\n**VERDICT: PASS**\nHEAD: ccc3333\n")
    Path(d, "l.review.md").write_text("VERDICT: NEEDS_WORK\nHEAD: aaa1111deadbeef\nVERDICT: NEEDS_WORK\nHEAD: ddd4444\n")
    heads = s.needs_work_heads(d, "l")
    assert heads == ["aaa1111", "bbb2222", "aaa1111deadbeef", "ddd4444"], heads
    assert s.rounds(heads) == 4
    assert s.rounds(heads, lambda h: h[:7]) == 3      # a short and a whole sha of one commit are one round
    assert s.needs_work_heads(d, "none") == []
finally:
    shutil.rmtree(d)

# the stuck() wiring of lane-watch, run with fakes: a read lane gets the screen checks, a hung gh leaves the PR state, the text is redacted
import json, subprocess, time, types
src = Path(__file__).resolve().parent.parent.joinpath("bin/lane-watch").read_text()
body = src[src.index("PR_MIN ="):src.index("\ndef log(lines)")]
sent, logged = [], []
def fake_run(cmd, **kw):
    if cmd[0] == "gh":
        if gh["hang"]:
            raise subprocess.TimeoutExpired(cmd, 1)
        return types.SimpleNamespace(returncode=0, stdout=json.dumps(gh["prs"]))
    sent.append(cmd[2]); return types.SimpleNamespace(returncode=0)
fsub = types.SimpleNamespace(run=fake_run, TimeoutExpired=subprocess.TimeoutExpired)
gh = {"hang": False, "prs": []}
env = dict(os=os, time=time, json=json, subprocess=fsub, lonca_stuck=s, DRY=False, HERE="/h", HC_TIMEOUT=1, hc_term=lambda n: (TERM, True),
           hc_call=lambda *a: (0, SCREEN[0], ""), lead_of=lambda r: "lead-1", log=logged.extend, git=lambda *a: types.SimpleNamespace(returncode=1, stdout=""))
exec(body, env)
TERM = {"state": "live", "status": "blocked", "labels": {"lonca.run": "/t"}}
SCREEN = ["  $ export STRIPE_SECRET_KEY=" + "sk_" + "live_" + "a1B2c3D4e5F6g7H8i9J0k1L2" + "\n  Would you like to run the following command?\n"]
rec = {"name": "read-x", "base": "-", "agent": "codex:gpt-6.2-sol", "temp": "/t", "result": "/nonexistent/x.result.md", "worktree": "/nowhere"}
env["stuck"](rec)
assert len(sent) == 1 and sent[0].startswith("STUCK: read-x") and "sk_" not in sent[0], sent   # a read lane is checked, the secret is withheld
env["stuck"](rec)
assert len(sent) == 1                                                                           # same episode: once
rec = {"name": "lane-y", "base": "main", "branch": "b", "repo": os.getcwd(), "agent": "claude:x", "temp": "/t", "result": "/nonexistent/y.result.md",
       "worktree": "/nowhere", "pr_bad": {"id": "7:abc", "since": 1}}
SCREEN[0] = ""; gh["hang"] = True
env["stuck"](rec)
assert rec["pr_bad"] == {"id": "7:abc", "since": 1} and len(sent) == 1                          # a hung gh changes nothing
gh["hang"] = False; gh["prs"] = [{"number": 7, "headRefOid": "abc", "isCrossRepository": False, "mergeable": "CONFLICTING", "statusCheckRollup": []}]
env["stuck"](rec)
assert len(sent) == 2 and "CONFLICTING" in sent[1], sent
print("stuck-lanes: OK")
