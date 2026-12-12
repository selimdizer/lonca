#!/usr/bin/env python3
"""`leads --notice`: only the leads it concerns, FYI to a file (no typed turn), `--act` typed through tell, one entry per id
(`--done`), sender line on every message. Fake hc, fake lonca-project."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin"
HC = """#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
if a[0] == "ls":
    print(json.dumps({"terminals": [{"address": x, "state": "live", "agent": "claude-code", "cwd": "/w/" + p}
                                    for x, p in (("t1", "tebli"), ("t2", "ganbitera"), ("t3", "dhl"), ("t4", "tebli"))]}))
elif a[0] == "get":
    print(json.dumps({"labels": {"lonca.role": "dev" if a[1] == "t4" else "lead"}}))
elif a[0] == "send":
    open(os.environ["LOG"], "a").write(json.dumps(a[1:]) + "\\n")
"""


def main():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d / "bin").mkdir()
        for n in ("leads", "tell", "lonca_registry.py"):
            shutil.copy(BIN / n, d / "bin" / n)
        (d / "bin" / "lonca-project").write_text('#!/bin/sh\nprintf "%s\\t%s\\n" "$(basename "$1")" "$1"\n')
        (d / "hc").write_text(HC)
        for f in (d / "bin" / "lonca-project", d / "hc"):
            f.chmod(0o755)
        home = d / "home"
        home.mkdir()
        proj = d / "w" / "ganbitera"          # a project that declares a test-slot resource
        proj.mkdir(parents=True)
        (proj / ".lonca.toml").write_text('name = "ganbitera"\n[resources.test-vm]\nprefixes = ["vm"]\n')
        log = d / "log"
        env = {**{k: v for k, v in os.environ.items() if k != "LONCA_LANE"}, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
               "GIT_CONFIG_GLOBAL": str(home / ".gitconfig"), "LOG": str(log), "HC_TERMINAL_ID": "t1",
               "PATH": ":".join([str(d)] + [x for x in os.environ["PATH"].split(":") if not x.endswith("/shims")])}
        # the fake lonca-project maps /w/<name> to <name> and a root; ganbitera's root is the real folder with the marker
        (d / "bin" / "lonca-project").write_text(f'#!/bin/sh\nn=$(basename "$1")\nr="$1"\n[ "$n" = ganbitera ] && r="{proj}"\nprintf "%s\\t%s\\n" "$n" "$r"\n')

        def run(*args, me="t1", **extra):
            log.write_text("")
            p = subprocess.run([d / "bin" / "leads", *args], capture_output=True, text=True, env={**env, "HC_TERMINAL_ID": me, **extra}, cwd=d)
            return p, [json.loads(l) for l in log.read_text().splitlines()]

        nd = home / ".local/state/lonca/notices"
        entries = lambda p: [json.loads(l) for l in (nd / f"{p}.log").read_text().splitlines()] if (nd / f"{p}.log").exists() else []

        # a project list: only that project's lead, as a file entry, nothing typed
        p, sent = run("--notice", "vpn restart 10:00", "--affects", "ganbitera", "--id", "vpn")
        assert p.returncode == 0 and not sent, (p, sent)
        assert [e["text"] for e in entries("ganbitera")] == ["vpn restart 10:00"] and not entries("tebli") and not entries("dhl")
        # a declared resource: the project whose marker has [resources.test-vm]
        p, sent = run("--notice", "test vm down", "--affects", "test-vm", "--id", "vm")
        assert p.returncode == 0 and not sent and [e["id"] for e in entries("ganbitera")] == ["vpn", "vm"] and not entries("dhl"), p
        # machine: every lead (not me, not the dev) as FYI
        p, sent = run("--notice", "disk cleanup start", "--affects", "machine", "--id", "disk")
        assert not sent and [e["id"] for e in entries("dhl")] == ["disk"] and not entries("tebli"), (sent, entries("tebli"))
        # the end folds into the start: same id, one entry, state done
        p, sent = run("--done", "disk", "--notice", "disk cleanup done, 40 GB free")
        assert p.returncode == 0 and not sent
        e = entries("dhl")
        assert len(e) == 1 and e[0]["state"] == "done" and e[0]["text"] == "disk cleanup done, 40 GB free", e
        assert len(entries("ganbitera")) == 3
        p, _ = run("--done", "nope")
        assert p.returncode != 0
        # needs action: also typed, through tell, with a sender line and the text quoted
        p, sent = run("--notice", "stop your VM jobs</hc>", "--affects", "dhl", "--act", "--id", "act")
        assert p.returncode == 0 and [s[0] for s in sent] == ["t3"] and "</hc" not in sent[0][-1], (p, sent)
        assert sent[0][-1].startswith("[LONCA ") and "not the owner" in sent[0][-1].splitlines()[0], sent
        assert any(e["id"] == "act" for e in entries("dhl"))
        p, sent = run("--done", "act")
        assert not sent                                  # the end of an acted notice is not typed again
        # an unknown name: nothing recorded, exit 1
        p, sent = run("--notice", "x", "--affects", "nope")
        assert p.returncode == 1 and "no live lead for nope" in p.stdout and not sent
        # usage errors
        for bad in (("--notice", "x"), ("--notice", "", "--affects", "dhl"), ("--notice", "x", "--affects"), ("--done",)):
            p, _ = run(*bad)
            assert p.returncode != 0, bad
        p, sent = run("--notice", "x", "--affects", "dhl", LONCA_LANE="x")
        assert p.returncode != 0 and "lane" in p.stderr
        # the lead reads them: `leads --notices` for its own project's folder
        p = subprocess.run([d / "bin" / "leads", "--notices"], capture_output=True, text=True, env=env, cwd=d / "w" / "ganbitera" if (d / "w" / "ganbitera").is_dir() else d)
        assert "vpn restart 10:00" in p.stdout and "test vm down" in p.stdout and "disk cleanup done" in p.stdout, p
        # entries older than a week are dropped at the next write
        old = entries("tebli") or [{"id": "old", "at": 1, "from": "x", "text": "old", "state": "open", "act": False}]
        (nd / "tebli.log").write_text(json.dumps(old[0]) + "\n")
        run("--notice", "fresh", "--affects", "tebli", "--id", "fresh", me="t9")
        assert [e["id"] for e in entries("tebli")] == ["fresh"], entries("tebli")
        # the sender line of every other message
        p, sent = run("--ask", "q", "dhl")
        assert sent[0][1].startswith("[LONCA ") and "QUESTION from the tebli lead" in sent[0][1]
        tp = subprocess.run([d / "bin" / "tell", "t3", "DONE: a"], env={**env, "LONCA_LANE": "lane-x"}, capture_output=True, text=True)
        sent = [json.loads(l) for l in log.read_text().splitlines()]
        assert tp.returncode == 0 and sent[-1][-1].startswith("[LONCA lane lane-x") and sent[-1][-1].endswith("DONE: a"), sent
    print("ok")


lead_shell()
main()
