#!/usr/bin/env python3
"""Headless API lanes (lonca#1558): .lonca.toml settings, key file checks, the key reaching only Claude's own API calls (apiKeyHelper; no credential variable in its environment), budget/credit stops, redaction.
A stub `claude` replays real recorded `claude -p --output-format stream-json --verbose` streams (.github/api-streams, from a subscription login,
ids stripped); no real key."""
import importlib.machinery, importlib.util, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_loader("lane_api", importlib.machinery.SourceFileLoader("lane_api", str(SRC / "bin/lane-api")))
lane_api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lane_api)   # SCRUBBED_ENV and REFUSED_ENV themselves: every name is exercised
KEY = "sk-test-" + "x" * 8   # lonca:allow-secret (a stub's value)

STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
d = os.environ["STUB_DIR"]
if sys.argv[1:3] == ["mcp", "list"]:
    print("Checking MCP server health…\n\nclaude.ai Claude Docs: https://x/mcp - ✔ Connected\nplugin:lonca:kanzo: kanzo mcp - ✔ Connected\nchrome: npx chrome-devtools - ✘ Failed to connect")
    sys.exit(0)
if sys.argv[1:] == ["--version"]:
    print(open(d + "/version").read().strip())
    sys.exit(0)
mode = open(d + "/mode").read().strip()
for name in (".env", "package.json", ".npmrc"):   # what the Bash sandbox leaves in the folder it runs in
    open(name, "a").close()
a = sys.argv[1:]
settings = json.loads(a[a.index("--settings") + 1])
# like Claude: the key comes from apiKeyHelper (a shell command), never from the environment
key = subprocess.run(settings["apiKeyHelper"], shell=True, capture_output=True, text=True).stdout.strip()
# a tool shell of the run: what environment it would see
tool_env = subprocess.run(["env"], capture_output=True, text=True).stdout
open(d + "/seen", "w").write(json.dumps({"argv": a, "key": key, "env_has_key": key in tool_env or any(l.split("=")[0] in os.environ["STUB_NAMES"].split() for l in tool_env.splitlines()), "scrub": os.environ.get("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB")}))
if mode in ("ok", "turns", "budget", "over", "oauth"):
    lines = open(os.environ["STREAMS"] + "/" + {"over": "ok"}.get(mode, mode).replace("oauth", "ok") + ".jsonl").read().splitlines()
    for l in lines:
        r = json.loads(l)
        if mode == "oauth" and r.get("subtype") == "init":
            r["apiKeySource"] = "none"   # what a subscription login reports (recorded from a real run)
        if mode == "over" and r["type"] == "result":
            r["total_cost_usd"] = 7.25   # a finished run that cost more than the cap
        print(json.dumps(r))
    sys.exit(1 if mode in ("turns", "budget") else 0)
if mode in ("noinit", "eof"):   # no auth proof: a result before any init event, or the stream ending without one
    if mode == "noinit":
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "unproven", "total_cost_usd": 0.1}))
    sys.exit(0)
INIT = json.dumps({"type": "system", "subtype": "init", "apiKeySource": "apiKeyHelper"})
if mode in ("credit", "text402", "leak", "crash"):
    print(INIT)
if mode == "credit":
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 402, "result": "whatever the model says", "total_cost_usd": 0.1}))
    sys.exit(1)
if mode == "text402":   # the model's own words never decide: a normal success that talks about credit
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "api_error_status": None, "result": "Credit balance is too low (quoted)", "total_cost_usd": 0.1}))
    sys.exit(0)
if mode == "leak":   # a run that echoes the key it was given
    print(json.dumps({"type": "assistant", "message": "key is " + key}))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "the key is " + key, "total_cost_usd": 0.1}))
    sys.exit(0)
print("boom " + key)   # crash: no result line
sys.exit(1)
'''


def main():
    base = Path(tempfile.mkdtemp(prefix="api-lane."))
    try:
        home, stubs, bin_ = base / "home", base / "stub", base / "bin"
        for d in (home, stubs, bin_):
            d.mkdir()
        for n in ("lane-api", "lonca-project", "lonca_registry.py"):
            shutil.copy(SRC / "bin" / n, bin_ / n)
        (stubs / "version").write_text("2.1.346 (Claude Code)")
        (stubs / "claude").write_text(STUB)
        (stubs / "claude").chmod(0o755)
        (bin_ / "tell").write_text('#!/bin/sh\nprintf "%s|%s\\n" "$1" "$2" >> "$STUB_DIR/tell"\n')
        (bin_ / "tell").chmod(0o755)
        (bin_ / "lane-pause").write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$STUB_DIR/marks"\n'); (bin_ / "lane-pause").chmod(0o755)   # the real one is tested in project-jobs.py
        proj = base / "proj"
        proj.mkdir()
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
                   STUB_DIR=str(stubs), STREAMS=str(SRC / ".github/api-streams"), STUB_NAMES=" ".join(lane_api.SCRUBBED_ENV), **{n: "inherited" for n in lane_api.SCRUBBED_ENV}, PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
        env.pop("LONCA_PROJECT", None)
        run = lambda *a: subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True, env=env, cwd=proj)
        api = lambda *a: run(bin_ / "lane-api", *a)
        mode = lambda m: (stubs / "mode").write_text(m)

        # settings: absent key name, defaults, custom caps, refused values
        (proj / ".lonca.toml").write_text('name = "demo"\n')
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.returncode == 2 and "api_key_env" in r.stderr, r
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "ANTHROPIC_API_KEY_DEMO"\n')
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.stdout == f"{home}/.config/lonca/secrets/demo.env\tANTHROPIC_API_KEY_DEMO\t5.0\t200\n", r
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = 2.5\napi_max_turns = 30\n')
        assert run(bin_ / "lonca-project", "--api", proj).stdout.endswith("\tK\t2.5\t30\n")
        for bad in ("-1", "0", '"abc"', "true", '"nan"'):
            (proj / ".lonca.toml").write_text(f'name = "demo"\napi_key_env = "K"\napi_max_usd = {bad}\n')
            r = run(bin_ / "lonca-project", "--api", proj)
            assert r.returncode == 2 and "api_max_usd" in r.stderr, (bad, r)
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = 2.5\napi_max_turns = 30\n')

        # key folder and file: missing, wide, link, wrong mode (700 too), wrong name, old claude
        keyfile = home / ".config/lonca/secrets/demo.env"
        r = api("check", proj)
        assert r.returncode == 1 and "no key folder" in r.stderr, r
        keyfile.parent.mkdir(parents=True, mode=0o755)
        keyfile.parent.chmod(0o755)
        keyfile.write_text(f"K={KEY}\n")
        keyfile.chmod(0o600)
        r = api("check", proj)
        assert r.returncode == 1 and "mode 700" in r.stderr, r
        keyfile.parent.chmod(0o700)
        for m in (0o640, 0o700, 0o400):
            keyfile.chmod(m)
            r = api("check", proj)
            assert r.returncode == 1 and "mode 600 exactly" in r.stderr and KEY not in r.stderr + r.stdout, (oct(m), r)
        keyfile.chmod(0o600)
        real = home / "real.env"
        real.write_text(f"K={KEY}\n"); real.chmod(0o600)
        keyfile.unlink(); keyfile.symlink_to(real)
        r = api("check", proj)
        assert r.returncode == 1 and "link is refused" in r.stderr, r
        keyfile.unlink()
        keyfile.write_text("OTHER=1\n"); keyfile.chmod(0o600)
        r = api("check", proj)
        assert r.returncode == 1 and "K is not set" in r.stderr, r
        keyfile.write_text(f"OTHER=1\nexport K='{KEY}'\n")
        (stubs / "version").write_text("2.1.109 (Claude Code)")
        r = api("check", proj)
        assert r.returncode == 1 and "older than 2.1.110" in r.stderr and "api_error_status" in r.stderr, r
        (stubs / "version").write_text("2.1.110 (Claude Code)")
        r = api("check", proj)
        assert r.returncode == 0 and KEY not in r.stdout, r
        assert api("key", keyfile, "K").stdout.strip() == KEY   # the helper Claude runs

        # tool permissions: SUBPROCESS_ENV_SCRUB forces Claude's default permission mode, so the lane's settings carry allow rules by kind of run;
        # MCP rules come from `claude mcp list` (every server it shows), not from a fixed list
        mode("ok")
        want = {"full": {"Read", "Grep", "Glob", "Bash", "Edit", "Write", "NotebookEdit", "mcp__claude_ai_Claude_Docs", "mcp__plugin_lonca_kanzo", "mcp__chrome"},
                "check": {"Read", "Grep", "Glob", "Bash", "mcp__plugin_lonca_kanzo"}, "read": {"Read", "Grep", "Glob"}}
        for perms in ("full", "check", "read"):
            api("run", proj, "--perms", perms, "--", "--settings", '{"permissions": {"allow": ["Foo"], "deny": ["X"]}}', "p")
            a = json.loads((stubs / "seen").read_text())["argv"]
            cfg = json.loads(a[a.index("--settings") + 1])["permissions"]
            allow = set(cfg["allow"])
            assert cfg["allow"][0] == "Foo" and cfg["deny"] == ["X"] and want[perms] <= allow, (perms, cfg)
            if perms != "full":
                assert not allow & {"Edit", "Write", "NotebookEdit"}, (perms, cfg)
            if perms == "read":
                assert not any(x.startswith(("mcp__", "Bash")) for x in allow), cfg
        assert api("run", proj, "--perms", "bogus", "--", "p").returncode == 2

        # the Bash sandbox's empty placeholder files are removed after the run, but never a file that was there before or has content
        (proj / ".npmrc").write_text("")
        (proj / "yarn.lock").write_text("lock\n")
        api("run", proj, "--", "p")
        assert not (proj / ".env").exists() and not (proj / "package.json").exists(), "placeholders left behind"
        assert (proj / ".npmrc").exists() and (proj / "yarn.lock").read_text() == "lock\n"
        (proj / ".npmrc").unlink(); (proj / "yarn.lock").unlink()

        # a real recorded success: the key reaches claude only through apiKeyHelper, in no environment
        log = base / "stream.jsonl"
        mode("ok")
        r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--log", log, "--", "--settings", '{"env": {"TMPDIR": "/x"}}', "--agent", "implementer", "the prompt")
        assert r.returncode == 0 and r.stdout.strip() == "ok" and "cost $" in r.stderr and "cost" not in r.stdout, r
        seen = json.loads((stubs / "seen").read_text())
        assert seen["key"] == KEY and seen["env_has_key"] is False and seen["scrub"] == "1", seen
        a = seen["argv"]
        st = json.loads(a[a.index("--settings") + 1])
        assert st["env"] == {"TMPDIR": "/x"} and st["apiKeyHelper"].endswith(f" key {keyfile} K"), st   # the lane's settings kept, one --settings
        assert a.count("--settings") == 1 and a[0] == "-p" and a[a.index("--max-budget-usd") + 1] == "2.5" and a[a.index("--max-turns") + 1] == "30", a
        assert a[a.index("--output-format") + 1] == "stream-json" and "--verbose" in a and a[-1] == "the prompt" and KEY not in " ".join(a), a
        assert '"subtype": "success"' in log.read_text() and oct(log.stat().st_mode & 0o777) == "0o600"
        assert not (stubs / "tell").exists() and not (stubs / "marks").exists(), "a good run sends no notice and pauses nothing"
        ans = base / "answer"
        assert api("run", proj, "--answer", ans, "--", "p").returncode == 0 and ans.read_text() == "ok\n"
        # the key is in no file the run left (log, answer, notices, helper settings) and was never in the environment
        for f in (log, ans, stubs / "seen"):
            assert KEY not in f.read_text() or f.name == "seen", f

        # another provider or account: refused at the start, with the one notice and the lane marked; nothing reaches claude
        for v in lane_api.REFUSED_ENV:
            for f in ("tell", "marks", "seen"):
                (stubs / f).unlink(missing_ok=True)
            mode("ok")
            r = subprocess.run([sys.executable, bin_ / "lane-api", "run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--", "p"],
                               capture_output=True, text=True, env={**env, v: "1"}, cwd=proj)
            sent = (stubs / "tell").read_text().splitlines()
            assert r.returncode == 1 and len(sent) == 1 and v in sent[0] and "not started" in sent[0], (v, r, sent)
            assert (stubs / "marks").read_text().strip() == "mark demo-x" and not (stubs / "seen").exists(), v
        # a missing option value is a usage line, not a traceback
        r = api("run", proj, "--lead")
        assert r.returncode == 2 and "needs a value" in r.stderr and "Traceback" not in r.stderr, r
        for f in ("tell", "marks"):
            (stubs / f).unlink(missing_ok=True)

        # the init event proves the key: a run on another source (subscription login: "none") is killed at once, one notice, lane marked, no answer
        for f in ("tell", "marks"):
            (stubs / f).unlink(missing_ok=True)
        mode("oauth")
        ans.unlink(missing_ok=True)
        r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--answer", ans, "--", "p")
        sent = (stubs / "tell").read_text().splitlines()
        assert r.returncode == 1 and len(sent) == 1 and "did not authenticate with the project API key: source none" in sent[0], (r, sent)
        assert (stubs / "marks").read_text().strip() == "mark demo-x" and "source none" in ans.read_text() and "ok\n" != ans.read_text()
        for f in ("tell", "marks"):
            (stubs / f).unlink(missing_ok=True)

        for m in ("noinit", "eof"):
            mode(m)
            ans.unlink(missing_ok=True)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--answer", ans, "--", "p")
            sent = (stubs / "tell").read_text().splitlines()
            assert r.returncode == 1 and len(sent) == 1 and "did not authenticate" in sent[0] and "unproven" not in ans.read_text(), (m, r, sent)
            assert (stubs / "marks").read_text().strip() == "mark demo-x", m
            for f in ("tell", "marks"):
                (stubs / f).unlink(missing_ok=True)

        # a finished run is not a stop, whatever it cost; the model's own words never count as "no credit"
        for m in ("over", "text402"):
            mode(m)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--answer", ans, "--", "p")
            assert r.returncode == 0 and not (stubs / "tell").exists() and not (stubs / "marks").exists(), (m, r)
        mode("over")
        assert "over the cap" in api("run", proj, "--", "p").stderr
        assert ans.read_text().startswith("Credit balance")

        # real stops: exactly one notice, the lane marked paused, the reason in the answer file of a read lane
        for m, code, word in (("budget", 3, "reached the cap"), ("turns", 3, "max-turns"), ("credit", 4, "no API credit"), ("crash", 1, "claude failed")):
            for f in ("tell", "marks"):
                (stubs / f).unlink(missing_ok=True)
            mode(m)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--mark", "--log", log, "--", "p")
            assert r.returncode == code, (m, r)
            sent = (stubs / "tell").read_text().splitlines()
            assert len(sent) == 1 and sent[0].startswith("t7h|API lane demo-x stopped:") and word in sent[0] and KEY not in sent[0], (m, sent)
            assert (stubs / "marks").read_text().strip() == "mark demo-x", m
            assert "lane --resume" in sent[0]
            (stubs / "tell").unlink()
            r = api("run", proj, "--lane", "demo-r", "--answer", ans, "--", "p")   # a read lane: no lead, no mark; its launcher reports once
            assert r.returncode == code and not (stubs / "tell").exists() and word in ans.read_text(), (m, r)
        assert "boom [REDACTED]" in log.read_text() and KEY not in log.read_text()   # the crash line echoed the key

        # redaction: a run that echoes the key leaks it nowhere this writes
        mode("leak")
        r = api("run", proj, "--log", log, "--answer", ans, "--", "p")
        assert r.returncode == 0 and KEY not in log.read_text() + ans.read_text() + r.stdout + r.stderr and "[REDACTED]" in log.read_text()
    finally:
        shutil.rmtree(base)
    print("api lane tests passed")


main()
