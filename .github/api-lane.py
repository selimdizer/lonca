#!/usr/bin/env python3
"""Headless API lanes (lonca#1558): .lonca.toml settings, key file checks, the key reaching only Claude's own API calls (apiKeyHelper; no credential variable in its environment), every end of a run pausing its lane, budget/credit stops, redaction.
A stub `claude` replays real recorded `claude -p --output-format stream-json --verbose` streams (.github/api-streams, from a subscription login,
ids stripped); no real key."""
import hashlib, importlib.machinery, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_loader("lane_api", importlib.machinery.SourceFileLoader("lane_api", str(SRC / "bin/lane-api")))
lane_api = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lane_api)   # SCRUBBED_ENV and REFUSED_ENV themselves: every name is exercised
KEY = "sk-test-" + "x" * 8   # lonca:allow-secret (a stub's value)

STUB = r'''#!/usr/bin/env python3
import json, os, subprocess, sys
d = os.environ["STUB_DIR"]
if sys.argv[1:] == ["--version"]:
    print(open(d + "/version").read().strip())
    sys.exit(0)
mode = open(d + "/mode").read().strip()
a = sys.argv[1:]
settings = json.loads(a[a.index("--settings") + 1])
# like Claude: the key comes from apiKeyHelper (a shell command), never from the environment
key = subprocess.run(settings["apiKeyHelper"], shell=True, capture_output=True, text=True).stdout.strip()
# a tool shell of the run: what environment it would see
tool_env = subprocess.run(["env"], capture_output=True, text=True).stdout
open(d + "/seen", "w").write(json.dumps({"argv": a, "key": key, "env_has_key": key in tool_env or any(l.split("=")[0] in os.environ["STUB_NAMES"].split() for l in tool_env.splitlines()), "scrub": os.environ.get("CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"), "logins": os.environ.get("CLAUDE_SECURESTORAGE_CONFIG_DIR")}))
if mode in ("ok", "turns", "budget", "over", "oauth", "credit400"):
    lines = open(os.environ["STREAMS"] + "/" + {"over": "ok"}.get(mode, mode).replace("oauth", "ok").replace("credit400", "credit") + ".jsonl").read().splitlines()
    for l in lines:
        r = json.loads(l)
        if mode == "oauth" and r.get("subtype") == "init":
            r["apiKeySource"] = "none"   # what a subscription login reports (recorded from a real run)
        if mode == "over" and r["type"] == "result":
            r["total_cost_usd"] = 7.25   # a finished run that cost more than the cap
        print(json.dumps(r))
    sys.exit(1 if mode in ("turns", "budget", "credit400") else 0)
if mode in ("noinit", "eof"):   # no auth proof: a result before any init event, or the stream ending without one
    if mode == "noinit":
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "unproven", "total_cost_usd": 0.1}))
    sys.exit(0)
INIT = json.dumps({"type": "system", "subtype": "init", "apiKeySource": "apiKeyHelper", "session_id": "sid-of-the-run"})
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
if mode.startswith("live"):   # the owner's live test: a Bash tool and a PreToolUse hook that write down their environment, and a transcript
    print(INIT)
    for name in ("bash-env.txt", "hook-env.txt"):
        if mode != "live-nohook" or name != "hook-env.txt":
            open(os.environ["TMPDIR"] + "/" + name, "w").write(tool_env + (key if mode == "live-leak" and name == "hook-env.txt" else ""))
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    for name, text in (("projects/x/sid-of-the-run.jsonl", "{}"), ("debug/log.txt", key if mode == "live-debug" else "")):
        os.makedirs(os.path.dirname(config + "/" + name), exist_ok=True)
        open(config + "/" + name, "w").write(text)
    if mode == "live-argv":
        subprocess.run([sys.executable, "-c", "import time; time.sleep(3)", key])
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok", "total_cost_usd": 0.02}))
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
        for f in (SRC / "bin/lane-api", SRC / "bin/lonca-project", *(SRC / "bin").glob("*.py")):
            shutil.copy(f, bin_ / f.name)
        (stubs / "version").write_text("2.1.346 (Claude Code)")
        (stubs / "claude").write_text(STUB)
        (stubs / "claude").chmod(0o755)
        (bin_ / "tell").write_text('#!/bin/sh\nprintf "%s|%s\\n" "$1" "$2" >> "$STUB_DIR/tell"\n')
        (bin_ / "tell").chmod(0o755)
        # the real one is tested in project-jobs.py. `spent` says what the file holds: all runs, this session's last total
        (bin_ / "lane-pause").write_text('#!/bin/sh\ncase $1 in spent) exec cat "$STUB_DIR/spent" ;; esac\nprintf "%s\\n" "$*" >> "$STUB_DIR/marks"\n[ "$1" = began ] || cat "$STUB_DIR/known"\n')
        (bin_ / "lane-pause").chmod(0o755)
        (stubs / "spent").write_text("0 0\n")
        proj = base / "proj"
        proj.mkdir()
        env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"),
                   STUB_DIR=str(stubs), STREAMS=str(SRC / ".github/api-streams"), STUB_NAMES=" ".join(lane_api.SCRUBBED_ENV), **{n: "inherited" for n in lane_api.SCRUBBED_ENV}, PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
        env.pop("LONCA_PROJECT", None)
        run = lambda *a: subprocess.run([sys.executable, *map(str, a)], capture_output=True, text=True, env=env, cwd=proj)
        api = lambda *a: run(bin_ / "lane-api", *a)
        mode = lambda m: (stubs / "mode").write_text(m)
        known = lambda k: (stubs / "known").write_text(k + "\n")   # what `lane-pause ended` answers
        known("told")

        def paused(session, *cost):   # the lane was paused exactly once, with this session, the start of the run, its cost and the session's total
            name, lane, sid, since, *usd = (stubs / "marks").read_text().rstrip("\n").split("\n")[-1].split(" ")
            return ((name, lane, sid) == ("ended", "demo-x", session) and time.time() - 120 < float(since) <= time.time() and (not cost or usd == [*cost])
                    and (stubs / "marks").read_text().count("ended ") == 1)

        def register(root):   # what `lonca init` leaves behind
            root, records = Path(root).resolve(), home / ".local/state/lonca/projects"
            records.mkdir(parents=True, exist_ok=True)
            (records / (hashlib.sha256(os.fsencode(root)).hexdigest() + ".json")).write_text(json.dumps({"root": str(root), "repos": {}}))

        # settings: absent key name, defaults, custom caps, refused values
        (proj / ".lonca.toml").write_text('name = "demo"\n')
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.returncode == 2 and "api_key_env" in r.stderr, r
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "ANTHROPIC_API_KEY_DEMO"\n')
        # the name picks the key file, so it counts only for a project the owner set up, and only while no other one has it
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.returncode == 2 and "is not set up as a Lonca project" in r.stderr and not r.stdout, r
        register(proj)
        r = run(bin_ / "lonca-project", "--api", proj)
        assert r.stdout == f"{home}/.config/lonca/secrets/demo.env\tANTHROPIC_API_KEY_DEMO\t5.0\t200\t20.0\n", r
        inner = proj / "vendored"   # a repo inside it that brings its own marker
        inner.mkdir()
        (inner / ".lonca.toml").write_text('name = "demo"\napi_key_env = "ANTHROPIC_API_KEY_DEMO"\n')
        assert run(bin_ / "lonca-project", "--api", inner).returncode == 2
        shutil.rmtree(inner)
        twin = base / "twin"
        twin.mkdir()
        (twin / ".lonca.toml").write_text('name = "Demo"\napi_key_env = "ANTHROPIC_API_KEY_DEMO"\n')
        register(twin)
        for d in (proj, twin):
            r = run(bin_ / "lonca-project", "--api", d)
            assert r.returncode == 2 and "both named" in r.stderr and str(proj) in r.stderr and str(twin) in r.stderr and not r.stdout, r
        shutil.rmtree(twin)
        (proj / ".lonca.toml").write_text('name = "demo"\napi_key_env = "K"\napi_max_usd = 2.5\napi_max_turns = 30\n')
        assert run(bin_ / "lonca-project", "--api", proj).stdout.endswith("\tK\t2.5\t30\t10.0\n")
        # the key is the folder's own project's, also when a session of another project (LONCA_PROJECT) asks
        r = subprocess.run([bin_ / "lonca-project", "--api", proj], capture_output=True, text=True, env={**env, "LONCA_PROJECT": "other"})
        assert "/secrets/demo.env\t" in r.stdout, r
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

        # a real recorded success: the key reaches claude only through apiKeyHelper, in no environment
        log = base / "stream.jsonl"
        mode("ok")
        r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--log", log, "--", "--settings", '{"env": {"TMPDIR": "/x"}}', "--agent", "implementer", "--session-id", "sid-asked", "the prompt")
        assert r.returncode == 0 and r.stdout.strip() == "ok" and "cost $" in r.stderr and "cost" not in r.stdout and str(log) in r.stderr and KEY not in r.stdout + r.stderr, r
        seen = json.loads((stubs / "seen").read_text())
        assert seen["key"] == KEY and seen["env_has_key"] is False and seen["scrub"] == "0", seen
        assert seen["logins"] == str(keyfile.parent / "claude-api") and oct(os.stat(seen["logins"]).st_mode & 0o777) == "0o700", seen   # never the subscription login in ~/.claude
        a = seen["argv"]
        st = json.loads(a[a.index("--settings") + 1])
        # the lane's own env, and every other credential or provider blank: a settings file cannot put one back
        assert st["env"] == {"TMPDIR": "/x", **dict.fromkeys(lane_api.SCRUBBED_ENV + lane_api.REFUSED_ENV, "")}, st
        assert st["apiKeyHelper"].endswith(f" key {keyfile} K"), st   # the lane's settings kept, one --settings
        assert a.count("--settings") == 1 and a[0] == "-p" and a[a.index("--max-budget-usd") + 1] == "2.5" and a[a.index("--max-turns") + 1] == "30", a
        assert a[a.index("--output-format") + 1] == "stream-json" and "--verbose" in a and a[-1] == "the prompt" and KEY not in " ".join(a), a
        assert '"subtype": "success"' in log.read_text() and oct(log.stat().st_mode & 0o777) == "0o600"
        recorded = next(json.loads(l)["session_id"] for l in log.read_text().splitlines() if '"init"' in l)
        assert not (stubs / "tell").exists() and paused(recorded), "a good run pauses its lane, and the lead has its DONE already"
        # a run that ended without a word to the lead: one notice; a lane the lead closed: none, however the run ended
        for m, k, notices in (("ok", "silent", 1), ("ok", "closed", 0), ("crash", "closed", 0)):
            (stubs / "marks").unlink()
            mode(m); known(k)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--log", log, "--", "p")
            sent = (stubs / "tell").read_text().splitlines() if (stubs / "tell").exists() else []
            assert len(sent) == notices and (not sent or "without a report" in sent[0]) and (stubs / "marks").exists(), (m, k, r, sent)
            (stubs / "tell").unlink(missing_ok=True)
        known("told")
        mode("ok")
        ans = base / "answer"
        assert api("run", proj, "--answer", ans, "--", "p").returncode == 0 and ans.read_text() == "ok\n"
        # the key is in no file the runs left but its own (the stub notes in `seen` what the helper gave it)
        for f in base.rglob("*"):
            assert f in (keyfile, real, stubs / "seen") or not f.is_file() or KEY not in f.read_text(errors="replace"), f

        # another provider or account: refused at the start, with the one notice and the lane marked; nothing reaches claude
        for v in lane_api.REFUSED_ENV:
            for f in ("tell", "marks", "seen"):
                (stubs / f).unlink(missing_ok=True)
            mode("ok")
            r = subprocess.run([sys.executable, bin_ / "lane-api", "run", proj, "--lead", "t7h", "--lane", "demo-x", "--", "--resume", "sid-asked", "p"],
                               capture_output=True, text=True, env={**env, v: "1"}, cwd=proj)
            sent = (stubs / "tell").read_text().splitlines()
            assert r.returncode == 1 and len(sent) == 1 and v in sent[0] and "not started" in sent[0], (v, r, sent)
            assert paused("sid-asked") and not (stubs / "seen").exists(), v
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
        r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--answer", ans, "--", "p")
        sent = (stubs / "tell").read_text().splitlines()
        assert r.returncode == 1 and len(sent) == 1 and "did not authenticate with the project API key: source none" in sent[0], (r, sent)
        assert (stubs / "marks").exists() and "source none" in ans.read_text() and "ok\n" != ans.read_text()
        for f in ("tell", "marks"):
            (stubs / f).unlink(missing_ok=True)

        for m in ("noinit", "eof"):
            mode(m)
            ans.unlink(missing_ok=True)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--answer", ans, "--", "p")
            sent = (stubs / "tell").read_text().splitlines()
            assert r.returncode == 1 and len(sent) == 1 and "did not authenticate" in sent[0] and "unproven" not in ans.read_text(), (m, r, sent)
            assert (stubs / "marks").exists(), m
            for f in ("tell", "marks"):
                (stubs / f).unlink(missing_ok=True)

        # a finished run is not a stop, whatever it cost; the model's own words never count as "no credit"
        for m in ("over", "text402"):
            mode(m)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--answer", ans, "--", "p")
            assert r.returncode == 0 and not (stubs / "tell").exists(), (m, r)
        mode("over")
        assert "over the cap" in api("run", proj, "--", "p").stderr
        assert ans.read_text().startswith("Credit balance")

        # real stops: exactly one notice, the lane marked paused, the reason in the answer file of a read lane
        for m, code, word in (("budget", 3, "reached the cap"), ("turns", 3, "max-turns"), ("credit", 4, "no API credit"), ("credit400", 4, "no API credit"), ("crash", 1, "claude failed")):
            for f in ("tell", "marks"):
                (stubs / f).unlink(missing_ok=True)
            mode(m)
            r = api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--log", log, "--", "p")
            assert r.returncode == code, (m, r)
            sent = (stubs / "tell").read_text().splitlines()
            assert len(sent) == 1 and sent[0].startswith("t7h|API lane demo-x stopped:") and word in sent[0] and KEY not in sent[0], (m, sent)
            assert paused("sid-of-the-run") if m in ("credit", "crash") else (stubs / "marks").exists(), m
            assert "lane --resume" in sent[0] and KEY not in r.stdout + r.stderr, r
            (stubs / "tell").unlink(); (stubs / "marks").unlink()
            r = api("run", proj, "--answer", ans, "--", "p")   # a read lane: no lane to pause, no lead; its launcher reports once
            assert r.returncode == code and not (stubs / "tell").exists() and not (stubs / "marks").exists() and word in ans.read_text(), (m, r)
        assert "boom [REDACTED]" in log.read_text() and KEY not in log.read_text()   # the crash line echoed the key

        # the lane's budget: a run gets what is left of it at most, its own cost is the session's total minus what that was before, and an
        # unknown cost is said to be unknown; nothing starts once it is spent, until the cap is raised
        def budget(spent):
            for f in ("tell", "marks", "seen"):
                (stubs / f).unlink(missing_ok=True)
            (stubs / "spent").write_text(spent + "\n")
            return api("run", proj, "--lead", "t7h", "--lane", "demo-x", "--", "p")
        mode("credit")   # its result: a session total of 0.1
        r = budget("9 0.05")
        seen, sent = json.loads((stubs / "seen").read_text())["argv"], (stubs / "tell").read_text()
        assert seen[seen.index("--max-budget-usd") + 1] == "1.0" and "Spent $0.05" in sent and paused("sid-of-the-run", "0.05", "0.1"), (seen, sent)
        # a total below the last one: Claude did not restore the session's cost, so all of it is this run's
        budget("9 3")
        assert "Spent $0.10" in (stubs / "tell").read_text() and paused("sid-of-the-run", "0.1", "0.1"), (stubs / "marks").read_text()
        assert re.search(r"^began demo-x [\d.]+ 1\.0$", (stubs / "marks").read_text(), re.M)
        mode("crash")
        assert budget("0 0").returncode == 1 and paused("sid-of-the-run", "-", "-")
        r = budget("10 3")
        sent = (stubs / "tell").read_text().splitlines()
        assert r.returncode == 1 and len(sent) == 1 and "spent $10.00 of its $10.00 (api_max_usd_lane)" in sent[0] and not (stubs / "seen").exists(), (r, sent)
        r = api("check", proj, "demo-x")
        assert r.returncode == 1 and "api_max_usd_lane" in r.stderr and api("check", proj).returncode == 0, r
        with (proj / ".lonca.toml").open("a") as f:
            f.write("api_max_usd_lane = 11\n")
        assert api("check", proj, "demo-x").returncode == 0
        (stubs / "spent").write_text("0 0\n")

        # redaction: a run that echoes the key leaks it nowhere this writes
        mode("leak")
        r = api("run", proj, "--log", log, "--answer", ans, "--", "p")
        assert r.returncode == 0 and KEY not in log.read_text() + ans.read_text() + r.stdout + r.stderr and "[REDACTED]" in log.read_text()

        # bin/lane-api-livetest, with a fake key and stub `lane`, `lonca`, `hc` and `claude`: PASS only when both dumps exist and the key is nowhere
        shutil.copy(SRC / "bin/lane-api-livetest", bin_ / "lane-api-livetest")
        (home / "lonca").symlink_to(base)
        (bin_ / "lonca").write_text(f'''#!{sys.executable}
import hashlib, json, os, sys
if sys.argv[1] == "init":
    root = os.path.realpath(sys.argv[2])
    open(os.path.expanduser("~/.local/state/lonca/projects/") + hashlib.sha256(root.encode()).hexdigest() + ".json", "w").write(json.dumps({{"root": root, "repos": {{}}}}))
''')
        (bin_ / "lane").write_text(f'''#!/bin/sh
if [ "$1" = --close ]; then rm -r "$(cat "$STUB_DIR/temp")"; exit 0; fi
t=$(mktemp -d "$STUB_DIR/temp.XXXXXX"); echo "$t" > "$STUB_DIR/temp"
printf '{{"name": "live-lane", "temp": "%s", "worktree": "%s", "project": "%s"}}' "$t" "$1" "$1" > "$5.lane.json"
[ -z "$STUB_ACCOUNT" ] || export CLAUDE_CONFIG_DIR="$STUB_ACCOUNT"   # the pin `lane` gives the terminal, and what `lane-pause began` keeps of it
'{sys.executable}' -c 'import json, os, sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r
r.save(r.lane_watch_path(json.load(open(sys.argv[2]))), {{"claude_home": os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")}})' "$(dirname "$0")" "$5.lane.json"
LONCA_LANE=live-lane TMPDIR=$t "$(dirname "$0")/lane-api" run "$1" --lane live-lane --log "$t/api-stream.jsonl" -- p
touch "$STUB_DIR/over"
''')
        (stubs / "hc").write_text('#!/bin/sh\n[ "$1" = get ] || exit 0\n[ -e "$STUB_DIR/over" ] && echo \'{"state": "finished"}\' || echo \'{"state": "live"}\'\n')
        for f in (bin_ / "lane", bin_ / "lonca", stubs / "hc"):
            f.chmod(0o755)
        live_env = {k: v for k, v in env.items() if k not in ("LONCA_LANE", "HC_TERMINAL_ID")}
        live = lambda **more: subprocess.run([sys.executable, bin_ / "lane-api-livetest"], capture_output=True, text=True, env={**live_env, **more}, cwd=home)
        r = live()
        assert r.returncode and "LIVETEST_KEY=" in r.stderr and not (home / ".cache/ai-runs").exists(), r   # no key file: it says how to make one
        live_key, key_file = "fake-live-" + "z" * 20, keyfile.parent / "lonca-api-livetest.env"
        key_file.write_text(f"LIVETEST_KEY={live_key}\n"); key_file.chmod(0o600)
        r = live(LONCA_LANE="x")
        assert r.returncode and "never a lane" in r.stderr, r
        # the account the lane ran in: another one's folder (its transcripts behind a link, as Omarchy shares them) is searched instead of ~/.claude
        side, shared = home / "side-account", home / "shared-projects"
        side.mkdir(); shared.mkdir()
        (side / "projects").symlink_to(shared)
        for account, m, word in ((side, "live", f"nowhere in {side}"), (side, "live-debug", f"{side}/debug/log.txt: revoke it"), ("", "live-debug", f"{home}/.claude/debug/log.txt: revoke it")):
            mode(m)
            (stubs / "over").unlink(missing_ok=True)
            r = live(STUB_ACCOUNT=str(account))
            assert word in r.stdout and (r.returncode == 0) == (m == "live") and live_key not in r.stdout + r.stderr, (account, m, r)
            shutil.rmtree(home / ".cache/ai-runs/lonca-api-livetest")
        (shared / "x/other.jsonl").write_text(live_key)
        mode("live"); (stubs / "over").unlink()
        r = live(STUB_ACCOUNT=str(side))
        assert r.returncode and "projects/x/other.jsonl: revoke it" in r.stdout, r
        shutil.rmtree(home / ".cache/ai-runs/lonca-api-livetest")
        for m, passed, word in (("live", True, "PASS: "), ("live-leak", False, "hook-env.txt: revoke it"), ("live-nohook", False, "the PreToolUse hook left no environment dump"),
                                ("live-argv", False, "IN THE PROCESS LIST"), ("oauth", False, "did not use the key file"), ("budget", False, "did not end well")):
            mode(m)
            (stubs / "over").unlink(missing_ok=True)
            r = live()
            assert (r.returncode == 0) == passed and word in r.stdout and ("PASS" in r.stdout) == passed and live_key not in r.stdout + r.stderr, (m, r)
            runs = home / ".cache/ai-runs/lonca-api-livetest"
            assert bool(list(runs.iterdir())) != passed, m   # a pass cleans up, a failure keeps the evidence
            shutil.rmtree(runs)
    finally:
        shutil.rmtree(base)
    print("api lane tests passed")


main()
