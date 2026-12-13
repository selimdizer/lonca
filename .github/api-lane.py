#!/usr/bin/env python3
"""Headless API lanes (lonca#1558): .lonca.toml settings, key file checks, budget and credit stops, key handling. Stub `claude`, no real key."""
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
KEY = "sk-test-" + "x" * 8   # lonca:allow-secret (a stub's value)

STUB = r'''#!/usr/bin/env python3
import json, os, sys
mode = open(os.environ["STUB_DIR"] + "/mode").read().strip()
open(os.environ["STUB_DIR"] + "/seen", "w").write(json.dumps({"argv": sys.argv[1:], "key": os.environ.get("ANTHROPIC_API_KEY"), "scrub": os.environ.get("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB")}))
print(json.dumps({"type": "system", "subtype": "init", "session_id": "s1"}))
res = {"type": "result", "subtype": "success", "is_error": False, "result": "the report", "total_cost_usd": 0.5, "session_id": "s1"}
if mode == "over": res["total_cost_usd"] = 7.25
if mode == "budget": res.update(subtype="error_max_budget_usd", is_error=True, total_cost_usd=5.0)
if mode == "turns": res.update(subtype="error_max_turns", is_error=True)
if mode == "credit": res.update(is_error=True, api_error_status=402, result="Credit balance is too low")
print(json.dumps(res))
sys.exit(0 if mode in ("ok", "over") else 1)
'''


def main():
    base = Path(tempfile.mkdtemp(prefix="api-lane."))
    try:
        home, stubs, bin_ = base / "home", base / "stub", base / "bin"
        for d in (home, stubs, bin_):
            d.mkdir()
        for n in ("lane-api", "lonca-project"):
            shutil.copy(SRC / "bin" / n, bin_ / n)
        (stubs / "claude").write_text(STUB)
        (stubs / "claude").chmod(0o755)
        (bin_ / "tell").write_text('#!/bin/sh\nprintf "%s|%s\\n" "$1" "$2" >> "$STUB_DIR/tell"\n')
        (bin_ / "tell").chmod(0o755)
        proj = base / "proj"
        proj.mkdir()
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
                   STUB_DIR=str(stubs), PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
        for v in ("ANTHROPIC_API_KEY", "LONCA_PROJECT"):
            env.pop(v, None)
        run = lambda *a: subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True, env=env, cwd=proj)
        api = lambda *a: run(bin_ / "lane-api", *a)
        mode = lambda m: (stubs / "mode").write_text(m)

        # settings: absent key name, defaults, custom caps, bad value
        (proj / ".lonca.toml").write_text('name = "demo"\n')
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.returncode == 2 and "api_key_env" in r.stderr, r
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "ANTHROPIC_API_KEY_DEMO"\n')
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.stdout == f"{home}/.config/lonca/secrets/demo.env\tANTHROPIC_API_KEY_DEMO\t5.0\t200\n", r
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = 2.5\napi_max_turns = 30\n')
        assert run(bin_ / "lonca-project", "--api", proj).stdout.endswith("\tK\t2.5\t30\n")
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = -1\n')
        assert run(bin_ / "lonca-project", "--api", proj).returncode == 2
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = 2.5\napi_max_turns = 30\n')

        # key file: missing, too wide, wrong name, ok
        keyfile = home / ".config/lonca/secrets/demo.env"
        r = api("check", proj)
        assert r.returncode == 1 and "no key file" in r.stderr, r
        keyfile.parent.mkdir(parents=True)
        keyfile.write_text(f"K={KEY}\n")
        keyfile.chmod(0o640)
        r = api("check", proj)
        assert r.returncode == 1 and "mode 600" in r.stderr and KEY not in r.stderr + r.stdout, r
        keyfile.chmod(0o600)
        keyfile.write_text("OTHER=1\n")
        r = api("check", proj)
        assert r.returncode == 1 and "K is not set" in r.stderr, r
        keyfile.write_text(f"OTHER=1\nexport K='{KEY}'\n")
        r = api("check", proj)
        assert r.returncode == 0 and KEY not in r.stdout, r

        # a good run: the key only in claude's env, limits and stream-json in argv, stream in the log, no key anywhere else
        log = base / "stream.jsonl"
        mode("ok")
        r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--log", log, "--", "--agent", "implementer", "the prompt")
        assert r.returncode == 0 and "the report" in r.stdout, r
        seen = json.loads((stubs / "seen").read_text())
        assert seen["key"] == KEY and seen["scrub"] == "1", seen
        a = seen["argv"]
        assert a[:1] == ["-p"] and a[a.index("--max-budget-usd") + 1] == "2.5" and a[a.index("--max-turns") + 1] == "30", a
        assert a[a.index("--output-format") + 1] == "stream-json" and "--verbose" in a and a[-1] == "the prompt" and KEY not in " ".join(a), a
        assert '"subtype": "success"' in log.read_text() and KEY not in log.read_text() + r.stdout + r.stderr
        assert oct(log.stat().st_mode & 0o777) == "0o600"
        assert not (stubs / "tell").exists(), "a good run sends no notice"
        ans = base / "answer"
        assert api("run", proj, "--answer", ans, "--", "p").returncode == 0 and ans.read_text() == "the report\n"

        # stops: each sends exactly one notice to the lead
        for m, code, word in (("over", 3, "reached the cap"), ("budget", 3, "reached the cap"), ("turns", 3, "max-turns"), ("credit", 4, "no API credit"), ("crash", 1, "claude failed")):
            (stubs / "tell").unlink(missing_ok=True)
            mode(m)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--log", log, "--", "p")
            assert r.returncode == code, (m, r)
            sent = (stubs / "tell").read_text().splitlines()
            assert len(sent) == 1 and sent[0].startswith("t7h|API lane demo-x stopped:") and word in sent[0] and KEY not in sent[0], (m, sent)
        (stubs / "tell").unlink(missing_ok=True)
        r = api("run", proj, "--answer", ans, "--", "p")
        assert r.returncode == 1 and not (stubs / "tell").exists() and "claude failed" in r.stderr, r   # no lead: stderr only
    finally:
        shutil.rmtree(base)
    print("api lane tests passed")


main()
