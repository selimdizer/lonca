#!/usr/bin/env python3
"""`leads --ask`: one message per live lead, project filter, asker skipped, file input, exit codes. Fake hc, fake lonca-project."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "bin" / "leads"
HC = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[0] == "ls":
    print(json.dumps({"terminals": [{"address": x, "state": "live", "agent": "claude-code", "cwd": "/w/" + p}
                                    for x, p in (("t1", "tebli"), ("t2", "ganbitera"), ("t3", "dead"), ("t4", "tebli"))]}))
elif a[0] == "get":
    role = {"t1": "lead", "t2": "lead", "t3": "lead", "t4": "dev"}[a[1]]
    print(json.dumps({"labels": {"lonca.role": role}}))
elif a[0] == "send":
    if a[1] == "t3":
        sys.exit("gone")
    open(os.environ["LOG"], "a").write(json.dumps(a[1:]) + "\\n")
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "bin").mkdir()
        shutil.copy(SRC, d / "bin" / "leads")
        (d / "bin" / "lonca-project").write_text('#!/bin/sh\nprintf "%s\\t\\n" "$(basename "$1")"\n')
        (d / "hc").write_text(HC)
        for f in (d / "bin" / "lonca-project", d / "hc"):
            f.chmod(0o755)
        log = d / "log"
        env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "LOG": str(log), "HC_TERMINAL_ID": "t1"}

        def run(*args, me="t1"):
            log.write_text("")
            p = subprocess.run([d / "bin" / "leads", *args], capture_output=True, text=True, env={**env, "HC_TERMINAL_ID": me})
            return p, [json.loads(l) for l in log.read_text().splitlines()]

        p, sent = run("--ask", "who touched X?")
        assert p.returncode == 0 and [s[0] for s in sent] == ["t2"], (p, sent)      # not me (t1), not the dev (t4)
        assert "QUESTION from the tebli lead: who touched X?" in sent[0][1] and 'hc send t1 "ANSWER from ganbitera: ..."' in sent[0][1]
        p, sent = run("--ask", "q", "ganbitera", "nope")
        assert p.returncode == 0 and "no live lead for nope" in p.stdout and len(sent) == 1, p.stdout
        p, sent = run("--ask", "q", "nope")
        assert p.returncode == 1 and not sent and "no live lead for nope" in p.stdout
        p, sent = run("--ask", "q", "dead")                                          # hc send fails: not counted as sent
        assert p.returncode == 1 and "failed to send" in p.stdout
        qf = d / "q.txt"
        qf.write_text("line one\nline two with \"quotes\" and $(x)\n")
        p, sent = run("--ask-file", str(qf), me="t9")
        assert p.returncode == 0 and {s[0] for s in sent} == {"t1", "t2"}, (p, sent)
        assert "from the owner's setup session: line one" in sent[0][1] and "$(x)" in sent[0][1]
        p, _ = run("--ask-file", str(d / "missing"))
        assert p.returncode != 0 and "cannot read" in p.stderr
        p, _ = run("--ask", "q", me="")
        assert p.returncode != 0 and "HC_TERMINAL_ID" in p.stderr
        p, _ = run("--json")
        assert json.loads(p.stdout)
    print("ok")


main()
