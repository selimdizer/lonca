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

d = tempfile.mkdtemp(prefix="stuck-")
w = lambda name, v, h: Path(d, name).write_text(f"VERDICT: {v}\nHEAD: {h}\n")
w("l.verify.md", "NEEDS_WORK", "aaa1111")
assert s.needs_work_heads(d, "l") == ["verify:aaa1111"]
w("l.review.md", "NEEDS_WORK", "aaa1111")
seen = s.needs_work_heads(d, "l")
assert len(seen) == 2 and s.rounds(seen) == 1        # verify + review of one head: one round
w("l.verify.md", "NEEDS_WORK", "bbb2222"); w("l.review.md", "SHIP", "bbb2222")
seen = sorted(set(seen) | set(s.needs_work_heads(d, "l")))
assert s.rounds(seen) == 2
w("l.verify.md", "PASS", "ccc3333"); w("l.review.md", "NEEDS_WORK", "ccc3333")
assert s.rounds(sorted(set(seen) | set(s.needs_work_heads(d, "l")))) == 3
assert s.needs_work_heads(d, "none") == []
print("stuck-lanes: OK")
