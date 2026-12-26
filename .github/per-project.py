#!/usr/bin/env python3
"""A throwaway home, nested repos, a linked worktree and an unrelated checkout."""
import time
import hashlib
import json
import re
import os
import re
import runpy
import shlex
import shutil
import signal
import socket
import subprocess
import tempfile
import sys
from fnmatch import fnmatchcase
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / ".github"))
from fixture_home import cache_env, refuse_real_cache  # noqa: E402
from lead_shell import lead_shell  # noqa: E402
AGENTS = ("CLAUDE.local.md", ".claude/settings.local.json", ".codex/config.toml",
          ".codex/rules/lonca.rules", ".codex/hooks.json")


def fixture_home(home):
    return dict(cache_env(home), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1")


def run(*args, cwd=None, ok=True, **kwargs):
    result = subprocess.run(args, cwd=cwd, capture_output=True, text=True, **kwargs)
    if ok and result.returncode:
        raise AssertionError((args, result.stdout, result.stderr))
    if not ok:
        assert result.returncode != 0, args
    return result.stdout.strip()


def git(repo, *args, **kwargs):
    return run("git", "-C", repo, *args, **kwargs)


def snapshot(repo, paths):
    return {name: (repo / name).read_bytes() if (repo / name).is_file() else None for name in paths}


def lane_env(home, base, repo, brief, main):
    """lonca#1310: [lane.env] reaches every lane, and what a lane appends to $LONCA_LANE_ENV stays for later shell calls."""
    marker = repo / ".lonca.toml"
    original = marker.read_bytes()
    fake = base / "fake-agents"
    fake.mkdir()
    # each `bash` below is a fresh shell, like an agent's tool calls; the profile must not win over the lane's value
    agent = """#!/bin/sh
echo "start=$DATABASE_URL" >> "$HOME/seen"
echo "tmux=$TMUX_TMPDIR ${TMUX-none}" >> "$HOME/seen"
bash -c 'echo "export MINE=kept" >> "$LONCA_LANE_ENV"'
bash -lc 'echo "later=$MINE $DATABASE_URL" >> "$HOME/seen"'
bash -c 'DATABASE_URL=inline bash -c "echo nested=\\$DATABASE_URL" >> "$HOME/seen"'
printf '%s\\n' "${PI_SHELL_PREFIX:-}" > "$HOME/prefix"
"""
    for name in ("omp", "codex", "claude"):
        (fake / name).write_text(agent)
        (fake / name).chmod(0o755)
    (home / ".bash_profile").write_text("export DATABASE_URL=from-profile\n")
    mine = home / "my $x `env` rc"
    mine.write_text('echo mine >> "$HOME/seen"\n')
    name_of = {k: k for k in ("omp", "codex", "claude")}
    try:
        marker.write_bytes(original + b'\n[lane.env]\nDATABASE_URL = "postgres://x:x@db.invalid:1/it\'s $HOME" # deny\n')
        want = "postgres://x:x@db.invalid:1/it's $HOME"
        for kind, model in (("omp", "omp:example/small"), ("codex", "codex:m"), ("claude", "claude:implementer")):
            result = home / f".cache/ai-runs/fixture/run/env-{kind}.result"
            run(SRC / "bin/lane", repo, "feat/env-" + kind, model, brief, result, main)
            argv = json.loads((home / "terminal.json").read_bytes())
            command = argv[argv.index("--") + 1:]
            # the launcher itself, as hc would run it, with the fake agent found before the real one
            command[-1] = f'PATH={fake}:$PATH; ' + command[-1]
            # under both kinds of /bin/sh, with no SHLVL and a socket as stdin (how Node-based agents run commands:
            # bash then takes itself for a remote shell and skips BASH_ENV)
            for shell in filter(None, (shutil.which("dash"), shutil.which("bash"))):
                link = base / ("sh-" + Path(shell).name) / "sh"
                link.parent.mkdir(exist_ok=True)
                if not link.exists():
                    link.symlink_to(shell)
                (home / "seen").unlink(missing_ok=True)
                env = {k: v for k, v in os.environ.items() if k not in ("SHLVL", "BASH_ENV", "PI_SHELL_PREFIX")}
                env["PATH"] = f"{link.parent}{os.pathsep}{env['PATH']}"
                env.update(TMUX="/tmp/tmux-1/default,1,0", TMUX_TMPDIR="/tmp")   # the owner's tmux: never the lane's
                env["BASH_ENV"] = str(mine)   # the user's own, kept, even with shell characters in its name
                (fake / name_of[kind]).write_text(agent.replace("#!/bin/sh", f"#!{link}"))
                a, b = socket.socketpair()
                with a, b:
                    run(*command, env=env, stdin=a)
                seen = (home / "seen").read_text().splitlines()
                assert [x for x in seen if x != "mine"] == ["start=" + want, f"tmux={json.loads(Path(str(result) + '.lane.json').read_bytes())['temp']} none", "later=kept " + want, "nested=inline"], (kind, shell, seen)
                assert "mine" in seen, (kind, shell, seen)
            assert "$LONCA_LANE_ENV" in command[-1], "the lane is told how to keep a variable"
            assert ("LONCA_LANE_ENV" in (home / "prefix").read_text()) == (kind == "omp")
            if kind == "codex":
                assert all(f"shell_environment_policy.set.{v}" in command[-1] for v in ("BASH_ENV", "TMUX_TMPDIR"))
            if kind == "claude":
                words = shlex.split(command[-1].split("exec ", 1)[1])
                start = json.loads(words[words.index("--settings") + 1])["hooks"]["SessionStart"][0]
                assert start["matcher"] == "startup|resume|clear|compact", start
                hook = start["hooks"][0]["command"]
                temp = json.loads(Path(str(result) + ".lane.json").read_bytes())["temp"]
                session = base / "claude-env"
                run("sh", "-c", hook, env=dict(os.environ, CLAUDE_ENV_FILE=str(session)))
                got = run("sh", "-c", f'. "{session}"; echo "$MINE"',
                          env=dict(os.environ, LONCA_LANE_ENV=temp + "/lane.env"))
                assert got == "kept", got
        # a table lane cannot apply must stop it: starting without the deny values would be silent
        for bad in (b'[lane.env]\nPATH = "/x"\n', b'[lane.env]\n"A B" = "x"\n', b'[lane.env]\nA = 1\n', b'lane = "x"\n',
                    b'[lane.env]\nDATABASE_URL = postgres://unquoted\n',
                    *(f'[lane.env]\n{n} = "x"\n'.encode() for n in ("LD_PRELOAD", "LD_LIBRARY_PATH", "DYLD_INSERT_LIBRARIES", "IFS",
                      "CDPATH", "ENV", "SHELLOPTS", "BASHOPTS", "PS4", "PROMPT_COMMAND", "LD_AUDIT", "BASH_FUNC_x",
                      "BASH_XTRACEFD", "GLOBIGNORE", "EXECIGNORE", "FIGNORE", "NODE_OPTIONS", "PYTHONPATH",
                      "GIT_SSH", "GIT_SSH_COMMAND", "JDK_JAVA_OPTIONS"))):
            marker.write_bytes(original + b"\n" + bad)
            refused = subprocess.run([SRC / "bin/lane", repo, "feat/env-bad", "omp:example/small", brief,
                                      home / ".cache/ai-runs/fixture/run/env-bad.result", main], capture_output=True, text=True)
            assert refused.returncode and "[lane.env] in " in refused.stderr and "Traceback" not in refused.stderr, (bad, refused.stderr)
        marker.write_bytes(original)
        # no project at all: nothing to export, exit 0, no output (a lane outside a project is not an error)
        outside = base / "outside-env"
        outside.mkdir()
        env = subprocess.run([SRC / "bin/lonca-project", "--lane-env", outside], capture_output=True, text=True)
        assert env.returncode == 0 and not env.stdout and not env.stderr, (env.returncode, env.stdout, env.stderr)
        # a broken marker is named by its path, never guessed as a [lane.env] error from a word in the file
        broken = base / "broken-marker"
        broken.mkdir()
        (broken / ".lonca.toml").write_text('# what we want from [lane.env]\nname = "x\n')
        r = subprocess.run([SRC / "bin/lonca-project", broken], capture_output=True, text=True,
                           env={k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"})
        assert r.returncode == 2 and "[lane.env]" not in r.stderr and str(broken / ".lonca.toml") in r.stderr, r.stderr
        r = subprocess.run([SRC / "bin/lonca", "outside-session"], cwd=broken, capture_output=True, text=True,
                           env={k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"})
        assert r.returncode == 0 and "broken project marker" in r.stdout and not r.stderr, r
        # a parse error names the table it stopped in, an error on a header line included; never a fixed one
        clean = {k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"}
        for name, text, flag, want in (
                ("resources-value", '[resources.demo]\ncommands = [\n', "--resources", "[resources.demo] in "),
                ("resources-header", '[[resources.demo]\ncommands = ["x"]\n', "--resources", "[resources.demo] in "),
                ("lane-value", '[lane.env]\nA = \n', "--lane-env", "[lane.env] in "),
                ("lane-header", '[lane.env\nA = "x"\n', "--lane-env", "[lane.env] in "),
                ("other-table", '[lane.env]\nA = "x"\n[other]\nB = \n', "--lane-env", "[other] in ")):
            d = base / ("marker-" + name)
            d.mkdir()
            (d / ".lonca.toml").write_text(text)
            r = subprocess.run([SRC / "bin/lonca-project", flag, d], capture_output=True, text=True,
                               env=clean if flag == "--lane-env" else dict(clean, LONCA_PROJECT="x"))
            assert r.returncode == 2 and want in r.stderr and "Traceback" not in r.stderr, (name, r.stderr)
        shims = base / "label-shims"
        r = subprocess.run([SRC / "bin/lonca-project", "--resource-shims", shims, base / "marker-resources-value"],
                           capture_output=True, text=True, env=dict(clean, LONCA_PROJECT="x"))
        assert r.returncode == 2 and "[resources.demo] in " in r.stderr and not shims.exists(), r.stderr
    finally:
        marker.write_bytes(original)
        (home / ".bash_profile").unlink()


def lane_resources(home, base, repo, brief, main):
    marker = repo / ".lonca.toml"
    original = marker.read_bytes()
    fake = base / "resource-stubs"
    fake.mkdir()
    for name in ("gh", "deploy-cli", "docker"):
        cli = fake / name
        cli.write_text('#!/bin/sh\nprintf "ran %s\\n" "$*"\n')
        cli.chmod(0o755)
    (fake / "gh").write_text("""#!/bin/sh
if [ "$*" = 'alias list' ]; then
    cat <<'ALIASES'
ship: workflow run --ref=main deploy.yml
dynamic: workflow run '$1'
elsewhere: workflow run other.yml
shortcut: '!gh workflow run deploy.yml'
ALIASES
else
    printf 'ran %s\\n' "$*"
fi
""")
    (fake / "omp").write_text("""#!/bin/sh
set -eu
cd "$HOME"   # declarations belong to the lane's project, even outside its worktree
expect_blocked() {
    if "$@" > "$HOME/attempt" 2> "$HOME/refusal"; then exit 1; else [ "$?" = 126 ]; fi
    grep -F 'test-slot --resource demo-test --' "$HOME/refusal"
    test ! -s "$HOME/attempt"
}
gh workflow list
gh workflow run deploy.yml.bak
gh workflow run 'deploy.yml --ref'
if [ -z "$PROTECTED" ]; then
    gh workflow run deploy.yml
    exit
fi
expect_blocked gh workflow run deploy.yml --ref branch
expect_blocked gh -R o/r workflow run deploy.yml
expect_blocked gh -Ro/r workflow run deploy.yml
expect_blocked gh --repo=o/r workflow run deploy.yml
expect_blocked gh workflow run --ref branch deploy.yml
expect_blocked gh workflow run -f a=b deploy.yml
expect_blocked gh workflow run -Fa=b deploy.yml
expect_blocked gh --unknown value workflow run deploy.yml
expect_blocked gh workflow --unknown variable run deploy.yml
expect_blocked gh ship
expect_blocked gh dynamic deploy.yml
expect_blocked gh shortcut
expect_blocked env -u LONCA_LANE gh workflow run deploy.yml
gh workflow run --ref deploy.yml other.yml
gh workflow run -f deploy.yml other.yml
gh pr view --repo o/r
gh elsewhere
gh dynamic other.yml
# Direct invocation of the real executable is outside a PATH shim's coverage.
"$FAKE_CLI/gh" workflow run deploy.yml --ref absolute
"$(command -v gh)" workflow run other.yml
expect_blocked "$(command -v gh)" workflow run deploy.yml
expect_blocked deploy-cli create 'test env'
expect_blocked docker run fixture
expect_blocked "$HOME/lonca/bin/test-slot" --resource unrelated -- gh workflow run deploy.yml
"$HOME/lonca/bin/test-slot" --resource demo-test -- sh -c 'gh workflow run deploy.yml && gh ship && gh shortcut && deploy-cli create "test env" && docker run fixture'
stale=$("$HOME/lonca/bin/test-slot" --resource demo-test -- sh -c 'printf "%s" "$LONCA_TEST_RESOURCE"')
LONCA_TEST_RESOURCE=$stale expect_blocked gh workflow run deploy.yml
""")
    (fake / "omp").chmod(0o755)
    try:
        for label in ("open", "protected"):
            if label == "protected":
                marker.write_bytes(original + b"""
[resources.demo-test]
commands = ["/usr/bin/gh workflow run deploy.yml", "deploy-cli create 'test env'", "docker run fixture"]
""")
            result = home / f".cache/ai-runs/fixture/run/resources-{label}.result"
            run(SRC / "bin/lane", repo, f"feat/resources-{label}", "omp:example/small", brief, result, main)
            argv = json.loads((home / "terminal.json").read_bytes())
            command = argv[argv.index("--") + 1:]
            env = dict(os.environ, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}", FAKE_CLI=str(fake),
                       PROTECTED="yes" if label == "protected" else "")
            out = run(*command, env=env, timeout=20)
            assert "ran workflow list" in out and out.splitlines().count("ran workflow run deploy.yml") == 1, out
            if label == "protected":
                assert "ran create test env" in out and "ran run --label lonca.lane.id=" in out, out
                assert "ran workflow run deploy.yml --ref absolute" in out, out
    finally:
        marker.write_bytes(original)


def lane_routing(home, base, repo, brief, main):
    """lonca#1011/#357: `allowed_providers` refuses a lane and its helpers outside the list, `[routing]` reads back per role,
    `lane --review` is a read-only review that can run commands, and `--slow/--smol` name an omp lane's helpers."""
    marker = repo / ".lonca.toml"
    original = marker.read_bytes()
    run_dir = home / ".cache/ai-runs/fixture/run"

    def lane(*args):
        return subprocess.run([str(SRC / "bin/lane"), *map(str, args)], capture_output=True, text=True)

    def probe(script, *args):
        return subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_agent; " + script,
                               str(SRC / "bin"), *map(str, args)], capture_output=True, text=True)

    try:
        # every spec (and helper) must spend its quota on an allowed provider; the message names the list
        marker.write_bytes(b'allowed_providers = ["github-copilot"]\n' + original)
        r = lane(repo, "feat/allowed-claude", "claude:implementer", brief, run_dir / "allowed-claude.result", main)
        assert r.returncode == 2 and "provider anthropic is not allowed in this project (allowed_providers: github-copilot)" in r.stderr, r.stderr
        r = lane(repo, "feat/allowed-codex", "codex:gpt-5", brief, run_dir / "allowed-codex.result", main)
        assert r.returncode == 2 and "provider openai is not allowed" in r.stderr, r.stderr
        result = run_dir / "allowed-copilot.result"
        run(SRC / "bin/lane", repo, "feat/allowed-copilot", "omp:github-copilot/test", brief, result, main)
        argv = json.loads((home / "terminal.json").read_bytes())
        # restricted: unnamed helpers are the lane's own model, never the Copilot Claude defaults
        assert "--slow 'github-copilot/test'" in argv[-1] and "--smol 'github-copilot/test'" in argv[-1], argv[-1]
        # a named helper is used as given; the other one still gets the lane's model
        run(SRC / "bin/lane", "--slow", "github-copilot/gpt-5.2", repo, "feat/helper-named", "omp:github-copilot/test", brief,
            run_dir / "helper-named.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--slow 'github-copilot/gpt-5.2'" in argv[-1] and "--smol 'github-copilot/test'" in argv[-1], argv[-1]
        r = lane("--slow", "anthropic/claude-opus", repo, "feat/allowed-helper", "omp:github-copilot/test", brief,
                 run_dir / "allowed-helper.result", main)
        assert r.returncode == 2 and "provider anthropic is not allowed in this project" in r.stderr, r.stderr
        r = lane("--smol", "bare-model", repo, "feat/allowed-helper", "omp:github-copilot/test", brief,
                 run_dir / "allowed-helper.result", main)
        assert r.returncode == 2 and "use <provider>/<model>" in r.stderr, r.stderr
        assert not (run_dir / "allowed-claude.result").exists()
        r = lane(repo, "feat/allowed-effort", "claude:implementer::high", brief, run_dir / "allowed-effort.result", main)
        assert r.returncode == 2 and "provider anthropic is not allowed in this project" in r.stderr, r.stderr
        marker.write_bytes(original)
        # claude:<role>[:<model>[:<effort>]]: model and effort reach the launch as separate words; an empty model keeps the role's.
        # Without an effort in the spec, the role file's own is passed: `claude --agent` does not apply it itself.
        plugin_effort = re.search(r"^effort: (\w+)$", (SRC / "agents/implementer.md").read_text(), re.M).group(1)
        for i, (spec, flags) in enumerate({"": f"--effort '{plugin_effort}' ", ":sonnet": f"--model 'sonnet' --effort '{plugin_effort}' ", ":opus:high": "--model 'opus' --effort 'high' ",
                                           "::low": "--effort 'low' ", ":opus:xhigh": "--model 'opus' --effort 'xhigh' "}.items()):
            run(SRC / "bin/lane", repo, f"feat/effort{i}", "claude:implementer" + spec, brief, run_dir / f"effort{i}.result", main)
            launch = json.loads((home / "terminal.json").read_bytes())[-1]
            assert f"implementer {flags}--permission-mode" in launch, (spec, launch)
        for spec, why in ((":opus:max", "effort 'max'"), ("::turbo", "effort 'turbo'"), (":opus:HIGH", "effort 'HIGH'"), (":opus:", "empty part"),
                          (":", "empty part"), ("::", "empty part"), (":opus:high:x", "claude:<role>[:<model>[:<effort>]]")):
            r = lane(repo, "feat/effort-bad", "claude:implementer" + spec, brief, run_dir / "effort-bad.result", main)
            assert r.returncode == 2 and why in r.stderr, (spec, r.returncode, r.stderr)
        # Omarchy's switcher in front of claude: the trust goes to the account in use, and the lane is pinned to it.
        switcher, side, path = home / ".local/state/omarchy/agent-accounts/bin", home / "side-account", os.environ["PATH"]
        switcher.mkdir(parents=True)
        side.mkdir()
        (switcher / "claude").write_text("#!/bin/sh\nexit 1\n")
        (switcher / "omarchy-agent-account-home").write_text(f"#!/bin/sh\ncat '{home}/active-account'\n")
        for tool in switcher.iterdir():
            tool.chmod(0o755)
        os.environ["PATH"] = f"{switcher}{os.pathsep}{path}"
        try:
            for i, (active, pin, trusted) in enumerate(((str(side), f"CLAUDE_CONFIG_DIR={side}", side / ".claude.json"),
                                                        ("", "OMARCHY_AGENT_CLAUDE_HOME=", home / ".claude.json"))):
                (home / "active-account").write_text(active)
                trusted.unlink(missing_ok=True)
                run(SRC / "bin/lane", repo, f"feat/account{i}", "claude:implementer", brief, run_dir / f"account{i}.result", main)
                launch = json.loads((home / "terminal.json").read_bytes())
                given = launch[launch.index("env"):launch.index("sh")]
                assert pin in given and "CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1" in given, given
                assert json.loads(trusted.read_bytes())["projects"][str(repo.resolve())]["hasTrustDialogAccepted"], trusted
        finally:
            os.environ["PATH"] = path
            for tool in switcher.iterdir():
                tool.unlink()
        # the project's own role file wins over the plugin's, as it does for `claude --agent`
        own = repo / ".claude/agents/implementer.md"
        own.parent.mkdir(parents=True)
        try:
            for i, (line, spec, flags) in enumerate((("effort: xhigh\n", "", "--effort 'xhigh' "), ("effort: 'low'  # cheap\n", ":opus", "--model 'opus' --effort 'low' "),
                                                     ("effort: low\n", "::high", "--effort 'high' "), ("effort: max\n", "::high", "--effort 'high' "),
                                                     ("", "", ""), ("", ":opus", "--model 'opus' "))):
                own.write_text(f"---\nname: implementer\n{line}---\neffort: high\n")   # the body is prose, not a setting
                run(SRC / "bin/lane", repo, f"feat/role-effort{i}", "claude:implementer" + spec, brief, run_dir / f"role-effort{i}.result", main)
                launch = json.loads((home / "terminal.json").read_bytes())[-1]
                assert f"claude --agent implementer {flags}--permission-mode" in launch, (line, spec, launch)
                plan = json.loads((run_dir / f"role-effort{i}.result.lane.json").read_bytes())["plan"]
                assert plan["effort"] == ("xhigh", "low", "high", "high", "", "")[i], plan
            own.write_text("---\nname: implementer\neffort: max\n---\n")
            r = lane(repo, "feat/role-max", "claude:implementer", brief, run_dir / "role-max.result", main)
            assert r.returncode == 2 and f"{own}: effort 'max' is not one of low medium high xhigh" in r.stderr, (r.returncode, r.stderr)
            assert not git(repo, "branch", "--list", "feat/role-max"), "a refused start created a branch"
            for first, last in (("low", "max"), ("", "low"), ("low", "high")):
                own.write_text(f"---\neffort: {first}\neffort: {last}\n---\n")
                r = lane(repo, "feat/role-dup", "claude:implementer", brief, run_dir / "role-dup.result", main)
                assert r.returncode == 2 and f"{own}: duplicate effort key" in r.stderr, r.stderr
        finally:
            shutil.rmtree(own.parent)
        # claude-api:<role>...: the same roles and spec, started through lane-api; without a usable key file nothing is created
        marker.write_bytes(b'api_key_env = "K"\n' + original)
        fake_claude = base / "fake-claude"
        fake_claude.mkdir()
        (fake_claude / "claude").write_text("#!/bin/sh\necho '2.1.355 (Claude Code)'\n")
        (fake_claude / "claude").chmod(0o755)
        api_env = dict(os.environ, PATH=f"{fake_claude}{os.pathsep}{os.environ['PATH']}", HC_TERMINAL_ID="lead-fixture")
        records = home / ".local/state/lonca/projects"   # the key goes only to a registered project
        records.mkdir(parents=True, exist_ok=True)
        record = records / (hashlib.sha256(os.fsencode(repo.resolve())).hexdigest() + ".json")
        registered = record.exists()
        if not registered:
            record.write_text(json.dumps({"root": str(repo.resolve()), "repos": {}}))
        r = subprocess.run([SRC / "bin/lane", repo, "feat/api", "claude-api:implementer:haiku:low", brief, run_dir / "api.result", main], capture_output=True, text=True, env=api_env)
        assert r.returncode == 1 and "no key folder" in r.stderr and not git(repo, "branch", "--list", "feat/api"), r.stderr
        secret, keyfile = "fake-" + "k" * 20, home / ".config/lonca/secrets/fixture.env"
        keyfile.parent.mkdir(mode=0o700, parents=True)
        keyfile.write_text(f"K={secret}\n")
        keyfile.chmod(0o600)
        out = run(SRC / "bin/lane", repo, "feat/api", "claude-api:implementer:haiku:low", brief, run_dir / "api.result", main, env=api_env)
        argv = json.loads((home / "terminal.json").read_bytes())
        launch = argv[-1]
        assert "lane-api' run " in launch and "--lead 'lead-fixture' -- --agent lonca:implementer --model 'haiku' --effort 'low' --permission-mode bypassPermissions --session-id " in launch, launch
        assert "You run headless" in launch and not re.search(r"(^|[ ;])claude --agent", launch) and secret not in " ".join(argv), launch
        assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000" in argv, argv
        run(SRC / "bin/lane", repo, "feat/no-api", "claude:implementer", brief, run_dir / "no-api.result", main, env=api_env)
        launch = json.loads((home / "terminal.json").read_bytes())[-1]
        assert "lane-api" not in launch and "You run headless" not in launch, launch
        r = subprocess.run([SRC / "bin/lane", "--review", repo, "api-review", "claude-api:reviewer", brief, run_dir / "api-review.result"], capture_output=True, text=True, env=api_env)
        assert r.returncode == 2 and "takes --read" in r.stderr, r.stderr
        keyfile.unlink()
        if not registered:
            record.unlink()
        marker.write_bytes(original)
        # `[routing]`: one list per lane role; a spec must start a lane, a role must be a lane role
        marker.write_bytes(original + b'\n[routing]\nimplementer = ["claude:implementer:sonnet", "omp:github-copilot/claude-opus-5.5"]\n')
        out = probe("print(lonca_agent.routing(sys.argv[2]))", repo)
        assert out.returncode == 0 and "implementer" in out.stdout and "github-copilot/claude-opus-5.5" in out.stdout, (out.stdout, out.stderr)
        marker.write_bytes(original + b'\n[routing]\nimplementerr = ["claude:implementer"]\n')
        out = probe("print(lonca_agent.routing(sys.argv[2]))", repo)
        assert out.returncode != 0 and "[routing] implementerr is not a lane role" in out.stderr, out.stderr
        marker.write_bytes(original + b'\n[routing]\nimplementer = ["nope:x"]\n')
        out = probe("print(lonca_agent.routing(sys.argv[2]))", repo)
        assert out.returncode != 0 and "unknown agent 'nope:x'" in out.stderr, out.stderr
        marker.write_bytes(b'allowed_providers = []\n' + original)   # an empty list is a mistake, never "everything allowed"
        out = probe("lonca_agent.parse('claude:implementer', sys.argv[2])", repo)
        assert out.returncode != 0 and "allowed_providers must be a nonempty list" in out.stderr, out.stderr
        # the provider each spec spends: harness kinds and omp/opencode/pi's own provider part
        assert [(s, probe("print(lonca_agent.provider(sys.argv[2]))", s).stdout.strip())
                for s in ("claude:implementer", "claude:implementer::high", "codex:gpt-5:xhigh", "copilot:claude-sonnet", "agy:gemini-3", "grok:grok-4",
                          "omp:github-copilot/x", "opencode:zai/glm", "pi:openrouter/m", "omp:x")] == [
                ("claude:implementer", "anthropic"), ("claude:implementer::high", "anthropic"), ("codex:gpt-5:xhigh", "openai"), ("copilot:claude-sonnet", "github-copilot"),
                ("agy:gemini-3", "google"), ("grok:grok-4", "x-ai"), ("omp:github-copilot/x", "github-copilot"),
                ("opencode:zai/glm", "zai"), ("pi:openrouter/m", "openrouter"), ("omp:x", "None")]
        # an omp lane outside Copilot: each unnamed helper becomes the lane's own model in a restricting project, never omp's default
        marker.write_bytes(b'allowed_providers = ["github-copilot", "opencode-go"]\n' + original)
        run(SRC / "bin/lane", repo, "feat/omp-other", "omp:opencode-go/deepseek-v4.1-flash", brief, run_dir / "omp-other.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--slow 'opencode-go/deepseek-v4.1-flash'" in argv[-1] and "--smol 'opencode-go/deepseek-v4.1-flash'" in argv[-1], argv[-1]
        # per helper: a named one is used, the unnamed one still gets the lane's model
        run(SRC / "bin/lane", "--slow", "opencode-go/deepseek-v4.1-flash", repo, "feat/omp-half", "omp:opencode-go/other-model",
            brief, run_dir / "omp-half.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--slow 'opencode-go/deepseek-v4.1-flash'" in argv[-1] and "--smol 'opencode-go/other-model'" in argv[-1], argv[-1]
        # a --read lane gets the same fill, and a review lane too (its plan carries bash/lsp/task)
        run(SRC / "bin/lane", "--read", repo, "read-other", "omp:opencode-go/deepseek-v4.1-flash", brief, run_dir / "read-other.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--slow 'opencode-go/deepseek-v4.1-flash'" in argv[-1] and "--smol 'opencode-go/deepseek-v4.1-flash'" in argv[-1], argv[-1]
        # one named helper on a read lane: the other one is still the lane's model
        run(SRC / "bin/lane", "--read", "--slow", "opencode-go/deepseek-v4.1-flash", repo, "read-half", "omp:opencode-go/other-model",
            brief, run_dir / "read-half.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--slow 'opencode-go/deepseek-v4.1-flash'" in argv[-1] and "--smol 'opencode-go/other-model'" in argv[-1], argv[-1]
        # a read lane's plan is confirmed too (its tools come from the plan)
        read_rec = json.loads(Path(str(run_dir / "read-half.result") + ".lane.json").read_bytes())
        assert read_rec["plan"]["state"] == "confirmed" and read_rec["tools"] == "read,grep,glob", read_rec
        run(SRC / "bin/lane", "--review", repo, "review-other", "omp:opencode-go/deepseek-v4.1-flash", brief, run_dir / "review-other.result", main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert "--tools read,grep,glob,bash,lsp,task" in argv[-1] and "--slow 'opencode-go/deepseek-v4.1-flash'" in argv[-1], argv[-1]
        review_rec = json.loads(Path(str(run_dir / "review-other.result") + ".lane.json").read_bytes())
        assert review_rec["plan"]["state"] == "confirmed" and review_rec["tools"] == "read,grep,glob,bash,lsp,task", review_rec
        # the checkers are Claude-only: a list without anthropic leaves no checker, and lonca-role says so and why
        r = subprocess.run([str(SRC / "bin/lonca-role"), "verifier", str(brief)], cwd=repo, capture_output=True, text=True,
                           env={**os.environ, "PWD": str(repo)})
        assert r.returncode == 2 and "no checker can run here" in r.stderr and "anthropic" in r.stderr, (r.returncode, r.stderr)
    finally:
        marker.write_bytes(original)
    # `lane --review`: a read-only copy with a shell so it can judge what it finds; every finding in its final message
    result = run_dir / "review.result"
    run(SRC / "bin/lane", "--review", repo, "review-fixture", "omp:github-copilot/test", brief, result, main)
    argv = json.loads((home / "terminal.json").read_bytes())
    assert "--tools read,grep,glob,bash,lsp,task" in argv[-1], argv[-1]
    assert "every finding in your final message" in argv[-1] and "do not edit, commit or push" in argv[-1], argv[-1]
    # the review paragraph is appended: the lane's own rules (secrets, project scope) still reach it
    assert "Never print secret files" in argv[-1] and "Stay inside this project" in argv[-1], argv[-1]
    rec = json.loads(Path(str(result) + ".lane.json").read_bytes())
    # pushes to origin are blocked through the lane env every git the agent starts reads, never through the project's config
    lane_env_file = Path(rec["temp"]) / "lane.env"
    assert "GIT_CONFIG_KEY_0=remote.origin.pushurl" in lane_env_file.read_text(), lane_env_file.read_text()
    pushed = run("sh", "-c", '. "$1"; git -C "$2" config --get remote.origin.pushurl', "sh", str(lane_env_file), rec["worktree"])
    assert pushed == "DISABLED", pushed
    assert subprocess.run(["git", "-C", str(repo), "config", "--get", "remote.origin.pushurl"], capture_output=True).returncode, \
        "the review copy's push URL leaked into the main checkout"
    # an explicit-URL push is refused by the pre-push hook of the lane env; the project's own config is untouched
    target = run_dir / "push-target.git"
    run("git", "init", "-q", "--bare", target)
    wt = rec["worktree"]
    pushed = subprocess.run(["sh", "-c", '. "$1"; git -C "$2" push "$3" HEAD:refs/heads/x', "sh", str(lane_env_file), wt, str(target)], capture_output=True, text=True)
    assert pushed.returncode != 0 and "never pushes" in pushed.stderr and not run("git", "-C", target, "branch", "--list"), (pushed.stdout, pushed.stderr)
    assert subprocess.run(["git", "-C", str(repo), "config", "--get", "core.hooksPath"], capture_output=True).returncode, "hooksPath leaked into the main checkout"
    # gh in a review lane reads only; reads pass through to the real gh, every write spelling is refused
    fake = run_dir / "fakegh"; fake.mkdir()
    (fake / "gh").write_text('#!/bin/sh\necho real-gh "$@"\n'); (fake / "gh").chmod(0o755)
    review_gh = SRC / "config/review-lane/gh"
    def gh(*a, shim=review_gh):
        return subprocess.run([str(shim), *a], capture_output=True, text=True, timeout=20,
                              env={**os.environ, "PATH": f"{shim.parent}:{fake}:{os.environ['PATH']}"})
    for a, want in ((("pr", "view", "1"), "pr view 1"), (("run", "view", "5"), "run view 5"), (("api", "repos/o/r/pulls/1"), "api repos/o/r/pulls/1"),
                    (("api", "--paginate", "--jq", ".[]", "repos/o/r/pulls"), "api --paginate --jq .[] repos/o/r/pulls"),
                    (("api", "graphql", "-f", "query={viewer{login}}"), "api graphql -f query={viewer{login}}"),
                    (("auth", "status"), "auth status"), (("--version",), "--version")):
        assert gh(*a).stdout == f"real-gh {want}\n", (a, gh(*a))   # the real gh gets exactly what was typed, `api` included
    for a in (("pr", "comment", "1", "-b", "x"), ("pr", "merge", "1"), ("pr", "review", "1", "--approve"), ("api", "repos/o/r/issues/1/comments", "-f", "body=x"),
              ("api", "-XPOST", "repos/o/r/issues/1/comments"), ("api", "-iXPOST", "repos/o/r/issues/1/comments"), ("api", "-ifbody=x", "repos/o/r"),
              ("api", "-pX", "DELETE", "repos/o/r"), ("api", "-X", "DELETE", "repos/o/r"), ("api", "--method=POST", "repos/o/r"), ("api", "--input", "x", "repos/o/r"),
              ("api", "-H", "X-HTTP-Method-Override:POST", "repos/o/r"), ("api", "graphql", "-f", "query=mutation{x}"), ("api", "graphql", "-F", "query=@q.graphql"),
              ("api", "repos/o/r", "-f", "a=b"), ("api", "repos/o/r", "extra"), ("auth", "status", "-t"), ("auth", "status", "--show-token"), ("auth", "token"),
              ("issue", "create"), ("repo", "delete", "o/r"), ()):
        r = gh(*a)
        assert r.returncode == 126 and not r.stdout and "review only reads" in r.stderr, (a, r)
    # a symlinked folder must not make the shim run itself: it finds the real gh, or says so and ends
    link = run_dir / "lonca-link"; link.symlink_to(review_gh.parent, target_is_directory=True)
    assert gh("pr", "view", "1", shim=link / "gh").stdout.startswith("real-gh")
    # two separate copies of the shim on PATH: each skips the other (by marker), and with no real gh it ends with 127
    copy = run_dir / "shim-copy"; copy.mkdir(); shutil.copy(review_gh, copy / "gh")
    two = f"{link}:{copy}"
    lone = run_dir / "tools"; lone.mkdir()
    for tool in ("dirname", "grep", "env"):
        (lone / tool).symlink_to(shutil.which(tool))
    nogh = subprocess.run(["/bin/sh", str(link / "gh"), "pr", "view", "1"], capture_output=True, text=True, timeout=20, env={**os.environ, "PATH": f"{two}:{lone}"})
    assert nogh.returncode == 127 and "real gh is not on PATH" in nogh.stderr, nogh
    both = subprocess.run([str(copy / "gh"), "pr", "view", "1"], capture_output=True, text=True, timeout=20, env={**os.environ, "PATH": f"{two}:{fake}:/usr/bin:/bin"})
    assert both.stdout == "real-gh pr view 1\n", both
    # the lane env puts the read-only gh first in PATH, exactly once however often it is sourced
    path_line = f"""export PATH='{home}/lonca/config/review-lane':"$PATH\""""
    assert path_line in lane_env_file.read_text(), lane_env_file.read_text()
    assert "PI_SHELL_PREFIX" in argv[-1], argv[-1]   # a review lane's later shell calls see what it exported (lane env)
    assert not any(arg in ("--auto-approve", "--no-tools") for arg in argv), argv
    run(SRC / "bin/lane", "--read", repo, "read-plain", "omp:github-copilot/test", brief, run_dir / "read.result", main)
    argv = json.loads((home / "terminal.json").read_bytes())
    assert "--tools read,grep,glob " in argv[-1] + " " and "bash" not in argv[-1].split("--tools")[1].split("'")[0], argv[-1]
    r = lane("--read", "--review", repo, "both", "omp:github-copilot/test", brief, run_dir / "both.result", main)
    assert r.returncode == 2 and "one or the other" in r.stderr, r.stderr
    # --slow/--smol are omp's: a codex lane (whose spec the restored marker allows) says so
    r = lane("--slow", "github-copilot/gpt-5.2", repo, "feat/helper-codex", "codex:gpt-5", brief, run_dir / "helper-codex.result", main)
    assert r.returncode == 2 and "omp lanes only" in r.stderr, r.stderr
    # a review lane has a shell inside the project: an uninitialised project refuses it like a writer lane
    uninit = base / "uninit-project"
    uninit.mkdir()
    (uninit / ".lonca.toml").write_text('name = "uninit"')
    run("git", "init", "-q", str(uninit))
    r = lane("--review", uninit, "uninit-review", "omp:github-copilot/test", brief, run_dir / "uninit.result", main)
    assert r.returncode == 1 and "lonca init" in r.stderr, (r.returncode, r.stderr)
    # ... while a --read lane (no shell) needs neither `lonca init` nor a Git repo, and a reviewed folder outside Git is refused
    plain = base / "plain-project"
    (plain / "inbox").mkdir(parents=True)
    (plain / ".lonca.toml").write_text('name = "plain"')
    run(SRC / "bin/lane", "--read", plain / "inbox", "plain-read", "omp:github-copilot/test", brief, run_dir / "plain-read.result", main)
    r = lane("--review", plain / "inbox", "plain-review", "omp:github-copilot/test", brief, run_dir / "plain.result", main)
    assert r.returncode == 2 and "is not a Git repository" in r.stderr, (r.returncode, r.stderr)
    assert not list((home / ".herdr/worktrees").glob(f"*/read-plain-review-*"))


def test(base):
    home = base / "home"
    home.mkdir()
    os.environ.update(fixture_home(home))
    for key in ("LONCA_PROJECT", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "DEJA_POLICY_FILE"):
        os.environ.pop(key, None)
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    # CI exercises the files the CLI reads, plus the local-scope installer contract.
    stub = base / "bin/claude"
    stub.parent.mkdir()
    stub.write_text('''#!/usr/bin/env python3
import hashlib, json, sys
from pathlib import Path
args = sys.argv[1:]
if args == ["mcp", "remove", "--scope", "user", "kanzo"]:
    path = Path.home() / ".claude.json"
    data = json.loads(path.read_bytes())
    del data["mcpServers"]["kanzo"]
    data["openSessionUpdate"] = True
    path.write_text(json.dumps(data))
    sys.exit(0)
assert args.pop(0) == "plugin"
p = Path(".claude/settings.local.json")
installed = Path.home() / ("plugin-test-" + hashlib.sha256(bytes(Path.cwd())).hexdigest())
if args == ["list", "--json"]:
    print(json.dumps([{"id": "lonca@lonca", "scope": "local", "projectPath": str(Path.cwd()), "version": installed.read_text() or "0.0.1",
                       **({"readFromFolder": str(Path.home() / "lonca")} if (Path.home() / "reads-folder").exists() else {})}] if installed.exists() else []))
    sys.exit(0)
assert args[-2:] == ["--scope", "local"] or args[-3:] == ["--scope", "local", "--keep-data"]
if Path(f"{args[0]}-fails").exists():
    sys.exit("Plugin source unavailable")
data = json.loads(p.read_bytes()) if p.exists() else {}
if args[:2] == ["marketplace", "add"]:
    data.setdefault("extraKnownMarketplaces", {})["lonca"] = {"source": {"source": "directory", "path": args[2]}}
elif args[:2] == ["install", "lonca@lonca"]:
    data.setdefault("enabledPlugins", {})["lonca@lonca"] = True
    installed.touch()
elif args[:2] == ["update", "lonca@lonca"]:
    installed.write_text(json.loads((Path.home() / "lonca/.claude-plugin/plugin.json").read_bytes())["version"])
    with (Path.home() / "plugin-updates").open("a") as log:
        log.write(f"{Path.cwd()}\\n")
    print("Checking for updates\\nPlugin updated\\nRestart to apply changes.")
    sys.exit(0)   # leaves the settings alone
elif args[:2] == ["uninstall", "lonca@lonca"]:
    data["enabledPlugins"].pop("lonca@lonca")
    installed.unlink()
else:
    raise AssertionError(args)
p.parent.mkdir(exist_ok=True)
p.write_text(json.dumps(data))
''')
    stub.chmod(0o755)
    os.environ["PATH"] = str(stub.parent) + os.pathsep + os.environ["PATH"]
    root = base / "Project space"
    a, b, lane, other = root / "api", root / "more/ui", base / "lane", base / "unrelated"
    for repo in (a, b, other):
        repo.mkdir(parents=True)
        git(repo, "init", "-q")
    git(a, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--allow-empty", "-m", "Initial fixture")
    git(a, "worktree", "add", "-q", "--detach", lane)
    git(b, "config", "--local", "core.hooksPath", "team-hooks")   # the repo's own: init leaves it alone
    (a / ".claude").mkdir()
    (a / ".claude/settings.local.json").write_text('{"permissions":{"allow":["Read"]},"env":{"keep":"yes"}}')
    (a / ".codex").mkdir()
    (a / ".codex/config.toml").write_text('model = "existing"\n[mcp_servers.other]\ncommand = "other"\nenv = { TOKEN = "project-only-fixture" }')
    (a / ".codex/hooks.json").write_text('{"hooks":{"Stop":[{"hooks":[{"type":"command","command":"echo existing"}]}]}}')
    (a / "CLAUDE.local.md").write_text("Private notes without final newline")
    files = (*AGENTS, ".git/info/exclude", ".git/config")
    baseline = {repo: snapshot(repo, files) for repo in (a, b, other)}
    assert not run(SRC / "bin/lonca-project", other, ok=False)
    none = Path(run(SRC / "bin/deja-scope", other))
    assert json.loads(none.read_bytes()) == {"ignore": ["*", "*/*"]}
    assert not run(SRC / "bin/deja-scope", base, ok=False)
    unmarked = base / "unmarked"
    unmarked.mkdir()
    git(unmarked, "init", "-q")
    assert run(SRC / "bin/deja-scope", "--session", input=json.dumps({"cwd": str(unmarked)}),
               env=dict(os.environ, CLAUDE_ENV_FILE=str(base / "session-env")))
    assert str(none) in (base / "session-env").read_text()
    assert str(unmarked) in run(SRC / "bin/lonca", "status")
    def lonca(*args, **kwargs):
        return run(SRC / "bin/lonca", *args, **kwargs)
    internal = root / "lanes" / "feature"
    git(a, "worktree", "add", "-q", "--detach", internal)
    for name in ("node_modules", "vendor", "target", ".venv"):
        ignored = a / name / "dependency"
        ignored.mkdir(parents=True)
        git(ignored, "init", "-q")
    catalog = home / ".claude/plugins/known_marketplaces.json"
    catalog.parent.mkdir(parents=True)
    collision = '{"lonca":{"source":{"source":"directory","path":"/old/sui"}}}'
    catalog.write_text(collision)
    lonca("init", root, ok=False)
    assert catalog.read_text() == collision and not (root / ".lonca.toml").exists()
    catalog.unlink()
    global_settings = home / ".claude/settings.json"
    global_settings.write_text(json.dumps({"extraKnownMarketplaces": json.loads(collision)}))
    lonca("init", root, ok=False)
    assert not (root / ".lonca.toml").exists()
    global_settings.unlink()
    external = root / "external-lane"
    host = base / "outside-owner"
    host.mkdir()
    git(host, "init", "-q")
    git(host, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "Fixture")
    git(host, "worktree", "add", "-q", "--detach", external)
    rejected = subprocess.run([SRC / "bin/lonca", "init", root], capture_output=True, text=True)
    assert rejected.returncode and "repository outside this project" in rejected.stderr
    git(host, "worktree", "remove", external)
    (root / "CLAUDE.local.md").write_text("root notes\n")
    lonca("init", root)
    record = home / ("plugin-test-" + hashlib.sha256(bytes(a)).hexdigest())
    assert record.read_text() == ""   # installed, nothing to update
    lonca("init", root)
    assert record.read_text() == json.loads((SRC / ".claude-plugin/plugin.json").read_bytes())["version"]   # an installed plugin follows ~/lonca's version
    assert (home / ".cache/lonca/tmp/.lonca-tmpdir").is_file()   # init adopts Lonca's temp folder for ai-cleanup
    # no folder given: inside a registered project the project is used, in any other git repo its top level
    assert f"no folder given, using {root}" in lonca("init", cwd=a)
    plain_repo = base / "noarg-repo"
    (plain_repo / "sub").mkdir(parents=True)
    git(plain_repo, "init", "-q")
    assert f"no folder given, using {plain_repo}" in lonca("init", cwd=plain_repo / "sub")
    assert (plain_repo / ".lonca.toml").exists()
    assert f"no folder given, using {plain_repo}" in lonca("remove", cwd=plain_repo / "sub")
    private_state = home / ".local/state/lonca/projects"
    assert not any(b"project-only-fixture" in f.read_bytes() for f in private_state.rglob("*") if f.is_file())
    assert run(SRC / "bin/lonca-project", "--claude-agent", "lead", root) == "lonca:lead"
    root_settings = json.loads((root / AGENTS[1]).read_bytes())
    assert set(json.loads((SRC / "config/claude-permissions.json").read_bytes())["deny"]) <= set(root_settings["permissions"]["deny"])
    # no rule matches a command that only names an owner-only one: the programs themselves refuse to run for an agent
    bash = [rule[5:-1] for rule in root_settings["permissions"]["deny"] if rule.startswith("Bash(")]
    for text in ("grep -n state ~/lonca/bin/lonca-uninstall", "~/lonca/bin/tell t7 'QUESTION: may I change lonca-uninstall?'",
                 "git commit -m 'install.sh: document --uninstall'", "~/lonca/bin/tell t7 'QUESTION: does ~/lonca/bin/lonca remove keep it?'",
                 "grep -rn '/lonca migrate' README.md"):
        assert not [rule for rule in bash if fnmatchcase(text, rule)], text
    # rules an earlier release shipped (they denied any command whose text said "gh pr merge") are dropped by init
    stale = base / "stale-rules"
    (stale / ".claude").mkdir(parents=True)
    git(stale, "init", "-q")
    git(stale, "config", "--local", "core.hooksPath", str(home / "lonca/git-hooks"))   # what an older init set: init unsets it
    old_hook = {"type": "command", "command": '"$HOME/lonca/bin/ai-trace-gh" --hook'}
    (stale / AGENTS[1]).write_text(json.dumps({"permissions": {"deny": [
        "Bash(gh api *merge*)", "Bash(*gh pr merge*)", "Bash(*pulls/*/merge*)", "Bash(*mergePullRequest*)",
        "Bash(git push --force*)", "Bash(git push * main)", "Bash(git reset --hard*)", "Bash(*GIT_CONFIG_*)",
        "Bash(git config *hooksPath *)", "Bash(*lonca-uninstall*)", "Bash(*install.sh*--uninstall*)", "Bash(pkill *)",
        "Bash(lonca migrate*)", "Bash(*/lonca migrate*)", "Bash(lonca remove*)", "Bash(*/lonca remove*)",
        "Edit(~/.cache/ai-runs/night/**)", "Read(mine)"]},
        "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [old_hook]}],
                  "Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}))
    # the Codex rules older releases shipped, plus the owner's own git and gh rules, in the project's rules file
    old_rules = (b"# Shared hard limits (see ~/lonca/AGENTS.md). Push/merge rules wait for the owner's decision.\n"
                 b'prefix_rule(pattern = ["git", "push", ["--force", "-f", "--force-with-lease"]], decision = "forbidden",\n    justification = "No force-push. Stop and report to the owner.", match = ["git push --force origin x", "git push -f"])\n'
                 b'prefix_rule(pattern = [["pkill", "killall"]], decision = "forbidden", justification = "Stop only processes you started, by PID.", match = ["pkill -f node"])\n'
                 b"# Agents push branches and open PRs; merges go through merge-pr after the owner's grant.\n"
                 b'prefix_rule(pattern = ["gh", "pr", "merge"], decision = "forbidden", justification = "Only the owner merges. Open or update the PR instead.", match = ["gh pr merge 12 --squash"])\n'
                 b'prefix_rule(pattern = ["mine"], decision = "forbidden", justification = "y")\n'
                 b'prefix_rule(pattern = ["git", "stash", "drop"], decision = "forbidden", justification = "mine too")\n'
                 b'prefix_rule(pattern = ["gh", "pr", "close"], decision = "prompt",\n    justification = "mine as well")\n')
    rules_file = stale / AGENTS[3]
    rules_file.parent.mkdir(parents=True, exist_ok=True)
    rules_file.write_bytes(old_rules)
    lonca("init", stale)
    git(stale, "config", "--local", "--get", "core.hooksPath", ok=False)
    settings = json.loads((stale / AGENTS[1]).read_bytes())
    kept = settings["permissions"]["deny"]
    assert "Read(mine)" in kept and "Bash(pkill *)" in kept
    assert not [r for r in kept if "merge" in r.lower() or "night" in r or "git" in r.lower() or "uninstall" in r or "Bash(" in r and "lonca" in r], kept
    # the old blocks are gone, the owner's rules stay, the current block is there once
    rules = rules_file.read_bytes()
    default = (SRC / "config/codex-rules/default.rules").read_bytes()
    assert b"gh pr merge" not in rules and b"force-push" not in rules and rules.count(default) == 1 and rules.count(b"pkill") == 2, rules
    for own in (b'["mine"]', b'["git", "stash", "drop"]', b'["gh", "pr", "close"]'):
        assert own in rules
    # init again changes nothing
    before = rules_file.read_bytes(), (stale / AGENTS[1]).read_bytes()
    lonca("init", stale)
    assert (rules_file.read_bytes(), (stale / AGENTS[1]).read_bytes()) == before
    assert "PreToolUse" not in settings.get("hooks", {}) and settings["hooks"]["Stop"][0]["hooks"][0]["command"] == "echo mine"
    # removal and migration are the owner's: refused for an agent, also with its marks cleared
    for mark in ("LONCA_LANE", "CLAUDECODE", "CODEX_THREAD_ID"):
        for command in (("remove", stale), ("migrate", stale), ("migrate", "--dry-run", stale)):
            for how in (None, CLEARED):
                full = (SRC / "bin/lonca", *command)
                r = subprocess.run(["sh", "-c", how, "sh", home, *full] if how else full, env={**os.environ, mark: "1"}, capture_output=True, text=True)
                assert r.returncode and "owner's shell" in r.stderr and (stale / ".lonca.toml").exists(), (mark, command, how, r)
    lonca("remove", stale)
    assert "@~/lonca/AGENTS.md" in (root / AGENTS[0]).read_text().splitlines()
    assert Path(root_settings["env"]["DEJA_POLICY_FILE"]).is_file()
    report = lonca("status", root)
    assert "Herdr can pass Lonca instructions to a Codex lead" in report
    assert f"{root}: Claude lead guards on" in report
    assert "Claude plugin enabled, settings on, Codex on" in report and "hooksPath" not in report
    assert str(root) in lonca("status")
    assert f"{internal}: linked worktree of {a}" in report
    assert not (internal / AGENTS[0]).exists() and "dependency" not in report
    for repo in (a, b, lane):
        assert run(SRC / "bin/lonca-project", repo).endswith("\t" + str(root))
        assert run(SRC / "bin/lonca-project", "--claude-agent", "reviewer", repo) == "lonca:reviewer"
        if repo == b:
            assert git(repo, "config", "--get", "core.hooksPath") == "team-hooks"
        else:
            git(repo, "config", "--get", "core.hooksPath", ok=False)
    git(other, "config", "--show-origin", "--get", "core.hooksPath", ok=False)
    for repo in (a, b):
        settings = json.loads((repo / AGENTS[1]).read_bytes())
        policy = Path(settings["env"]["DEJA_POLICY_FILE"])
        assert policy.is_file() and settings["enabledPlugins"]["lonca@lonca"]
        assert settings["attribution"] == {"commit": "", "pr": ""} and settings["includeCoAuthoredBy"] is False
        assert '"$HOME/lonca/bin/session-scope"' in [h["command"] for g in json.loads((repo / AGENTS[4]).read_bytes())["hooks"]["SessionStart"] for h in g["hooks"]]
        assert set(json.loads((SRC / "config/claude-permissions.json").read_bytes())["deny"]) <= set(settings["permissions"]["deny"])
        assert "@~/lonca/AGENTS.md" in (repo / AGENTS[0]).read_text().splitlines()
        cfg = tomllib.loads((repo / AGENTS[2]).read_text())
        assert cfg["mcp_servers"]["deja"]["env"]["DEJA_POLICY_FILE"] == str(policy)
        assert cfg["mcp_servers"]["kanzo"]["args"] == ["mcp"]
        assert (repo / AGENTS[3]).read_bytes() == (SRC / "config/codex-rules/default.rules").read_bytes()
        for path in AGENTS:
            assert git(repo, "check-ignore", "--", path) == path
        assert not git(repo, "status", "--porcelain", "--", *AGENTS)
    assert json.loads((a / AGENTS[1]).read_bytes())["env"]["keep"] == "yes"
    assert tomllib.loads((a / AGENTS[2]).read_text())["model"] == "existing"
    assert "echo existing" in (a / AGENTS[4]).read_text()
    installed = {r: snapshot(r, files) for r in (a, b)}
    lonca("init", root)
    assert all(snapshot(r, files) == installed[r] for r in installed)
    (root / AGENTS[0]).write_text("updated root notes\n")
    assert "Claude lead guards missing" in lonca("status", root)
    later = root / "new"
    later.mkdir()
    git(later, "init", "-q")
    assert "repo not initialised" in lonca("status", root)
    lonca("init", root)
    assert "repo not initialised" not in lonca("status", root)
    (root / "notes").mkdir()
    run(SRC / "bin/deja-scope", "--refresh")
    lonca("remove", root)
    assert not (root / ".lonca.toml").exists()
    assert (root / AGENTS[0]).read_text() == "updated root notes\n" and not (root / AGENTS[1]).exists()
    assert not policy.exists() and not policy.with_suffix(".root").exists()
    assert not list((home / ".local/state/lonca/projects").glob("*.json"))
    for repo in (a, b, other):
        assert snapshot(repo, files) == baseline[repo], repo
    assert not (a / ".codex/rules").exists() and not (b / ".claude").exists()
    assert not run(SRC / "bin/lonca-project", lane, ok=False)
    # A single repository is also a project. A pre-existing marker is retained.
    (other / "lonca.toml").write_text('name = "custom"\n')
    lonca("init", "--agents", "codex", other)
    assert not (other / ".claude").exists() and not (other / ".lonca.toml").exists()
    assert run(SRC / "bin/lonca-project", other).startswith("custom\t")
    config = other / ".codex/config.toml"
    config.write_bytes(config.read_bytes() + b'[mcp_servers.my_tool]\ncommand = "mine"\n')
    lonca("init", other)
    lonca("remove", other)
    assert tomllib.loads(config.read_text()) == {"mcp_servers": {"my_tool": {"command": "mine"}}}
    config.unlink()
    config.parent.rmdir()
    assert (other / "lonca.toml").read_text() == 'name = "custom"\n'
    (other / "lonca.toml").unlink()
    lonca("init", "--agents", "claude", other)
    assert git(other, "check-ignore", ".lonca.toml") == ".lonca.toml"
    assert lonca("questions", "add", other, "--by", "lead", "--title", "Kept?", "--recommend-text", "yes") == "Q-1"
    assert not (other / ".codex").exists() and not git(other, "status", "--porcelain")
    lonca("remove", other)
    # The owner's ledger survives remove, and so does its exclusion: git add -A must not commit it.
    kept, before = snapshot(other, files), dict(baseline[other])
    exclude = before.pop(".git/info/exclude") or b""
    assert kept.pop(".git/info/exclude") == exclude + b"\n" * (exclude[-1:] not in (b"", b"\n")) + b"/.lonca\n"
    assert kept == before and "Kept?" in (other / ".lonca/questions.md").read_text()
    assert not git(other, "status", "--porcelain")
    # Later edits in each personal format survive repair and uninstall.
    lonca("init", "--agents", "claude,codex", a)
    settings_path = a / AGENTS[1]
    values = json.loads(settings_path.read_bytes())
    values["permissions"]["allow"].append("Write(notes)")
    values["permissions"]["deny"].clear()
    settings_path.write_text(json.dumps(values))
    assert "guard rules missing" in lonca("status", a)
    with (a / AGENTS[0]).open("a") as f:
        f.write("Later note\n")
    with (a / ".git/info/exclude").open("a") as f:
        f.write("/later-ignore\n")
    hookfile = a / AGENTS[4]
    hooks = json.loads(hookfile.read_bytes())
    hooks["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "echo later"}]})
    hookfile.write_text(json.dumps(hooks))
    lonca("init", a)
    assert "guard rules missing" not in lonca("status", a)
    lonca("remove", a)
    assert json.loads(settings_path.read_bytes()) == {"permissions": {"allow": ["Read", "Write(notes)"]}, "env": {"keep": "yes"}}
    assert "Later note" in (a / AGENTS[0]).read_text() and "@~/lonca" not in (a / AGENTS[0]).read_text()
    assert "/later-ignore" in (a / ".git/info/exclude").read_text()
    assert [g["hooks"][0]["command"] for g in json.loads(hookfile.read_bytes())["hooks"]["Stop"]] == ["echo existing", "echo later"]
    lonca("init", "--agents", "codex", other)
    moved = base / "moved"
    other.rename(moved)
    assert "skipping its checkout" in lonca("remove", other)
    assert not list((home / ".local/state/lonca/projects").glob("*.json"))
    assert not (home / ".gitconfig").exists()


def codex_lead(base):
    root = base / "lead workspace"
    repo = root / "repo"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    (root / ".lonca.toml").write_text('name = "lead-fixture"\n')
    nested = root / "notes"
    nested.mkdir()
    legacy = base / "legacy lead workspace"
    legacy.mkdir()
    (legacy / "lonca.toml").write_text('name = "legacy-lead-fixture"\n')
    home = base / "lead home $HOME 'quoted' <test>"
    home.mkdir()
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    tools = base / "lead-stubs"
    tools.mkdir()
    herdr = tools / "herdr"
    herdr.write_text('''#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:3] == ["tab", "create"]:
    assert sys.argv[3:5] == ["--cwd", json.loads(os.environ["HERDR_PLUGIN_CONTEXT_JSON"])["focused_pane_cwd"]]
    print(json.dumps({"result": {"root_pane": {"pane_id": "lead-pane"}}}))
else:
    assert sys.argv[1:4] == ["pane", "run", "lead-pane"]
    line = " ".join(sys.argv[4:])
    print(len(line.encode()), flush=True)
    os.execvp("sh", ["sh", "-c", line])
''')
    codex = tools / "codex"
    codex.write_text('''#!/usr/bin/env python3
import json, os, sys
print(json.dumps([sys.argv[1:], os.environ.get("DEJA_POLICY_FILE"), os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW")]))
''')
    herdr.chmod(0o755)
    codex.chmod(0o755)
    env = dict(os.environ, **fixture_home(home), HERDR_BIN_PATH=str(herdr), LONCA_LEAD_CMD=f"{codex} --disable apps")
    env.pop("DEJA_POLICY_FILE", None)
    lengths = []
    for folder, marker in ((root, ".lonca.toml"), (nested, ".lonca.toml"), (legacy, "lonca.toml"), (repo, None), (base, None)):
        env["HERDR_PLUGIN_CONTEXT_JSON"] = json.dumps({"focused_pane_cwd": str(folder)})
        length, output = run("sh", SRC / "herdr/lead.sh", env=env).splitlines()
        lengths.append(int(length))
        args, policy, window = json.loads(output)
        assert window is None   # a Codex lead gets no Claude window
        assert args[:2] == ["--disable", "apps"]
        if marker:
            assert args[2] == "-c" and len(args) == 4
            assert tomllib.loads(args[3])["project_root_markers"] == [marker]
        else:
            assert args == ["--disable", "apps"]
        assert policy == (run(SRC / "bin/deja-scope", folder, env=env) if folder != base else None)
    (tools / "claude").symlink_to(codex)
    env.pop("LONCA_LEAD_CMD")
    env["PATH"] = str(tools) + os.pathsep + env["PATH"]
    length, output = run("sh", SRC / "herdr/lead.sh", env=env).splitlines()
    lengths.append(int(length))
    args, policy, window = json.loads(output)
    assert args[0::2] == ["--settings", "--append-system-prompt"] and policy is None and window is None
    hook = json.loads(args[1])["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert hook == '"$HOME/lonca/bin/lonca" outside-session'
    assert str(home / "lonca/skills/lonca/SKILL.md") in args[3]
    # lonca#1960: a Claude lead in a project compacts at the project's window (default 400000, claude_context_window overrides)
    env["HERDR_PLUGIN_CONTEXT_JSON"] = json.dumps({"focused_pane_cwd": str(root)})
    assert json.loads(run("sh", SRC / "herdr/lead.sh", env=env).splitlines()[1])[2] == "400000"
    (root / ".lonca.toml").write_text('name = "lead-fixture"\nclaude_context_window = 250000\n')
    assert json.loads(run("sh", SRC / "herdr/lead.sh", env=env).splitlines()[1])[2] == "250000"
    (root / ".lonca.toml").write_text('name = "lead-fixture"\nclaude_context_window = 5\n')   # a bad value stops the lead with a message
    refused = subprocess.run(["sh", SRC / "herdr/lead.sh"], env=env, capture_output=True, text=True)
    assert refused.returncode and "claude_context_window" in refused.stderr, (refused.returncode, refused.stderr)
    (root / ".lonca.toml").write_text('name = "lead-fixture"\n')
    # the lead starts at its role file's effort, through LONCA_LEAD_CMD too unless that command names an effort or another agent
    lead_args = lambda **e: json.loads(run("sh", SRC / "herdr/lead.sh", env={**env, **e}).splitlines()[1])[0]
    own = root / ".claude/agents/lead.md"
    own.parent.mkdir(parents=True)
    for line, flags in (("effort: high\n", ["--effort", "high"]), ("", [])):
        own.write_text(f"---\nname: lead\n{line}---\n")
        assert lead_args() == [*flags, "--agent", "lead"], (line, lead_args())
        for custom in (["--agent", "lead", "--model", "opus"], ["--agent=lead"]):
            got = lead_args(LONCA_LEAD_CMD=" ".join([str(tools / "claude"), *custom]))
            assert got == [*flags, *custom], (line, got)
        assert lead_args(LONCA_LEAD_CMD=f"{tools / 'claude'} --agent other") == ["--agent", "other"]
    own.write_text("---\nname: lead\neffort: max\n---\n")
    refused = subprocess.run(["sh", SRC / "herdr/lead.sh"], env=env, capture_output=True, text=True)
    assert refused.returncode == 2 and not refused.stdout and f"{own}: effort 'max'" in refused.stderr, (refused.returncode, refused.stdout, refused.stderr)
    assert lead_args(LONCA_LEAD_CMD=f"{tools / 'claude'} --agent lead --effort low") == ["--agent", "lead", "--effort", "low"]
    shutil.rmtree(root / ".claude")
    assert max(lengths) < 512, lengths
    print(f"Herdr lead command: at most {max(lengths)} bytes in fixtures")


def lead_effort(repo, script, settings_file):
    # The lead's effort goes on its start command: a project-wide effortLevel would change every Claude session in the repo.
    level = re.search(r"^effort: (\w+)$", (SRC / "agents/lead.md").read_text(), re.M).group(1)
    for doc in ("README.md", "agents/lead.md"):
        assert f"claude --agent lonca:lead --effort {level}" in (SRC / doc).read_text(), f"{doc}: the lead's start line needs --effort {level}"
    settings = lambda: json.loads(settings_file.read_bytes())
    original = settings()
    assert "effortLevel" not in original
    write = lambda **values: settings_file.write_text(json.dumps({**original, **values}))
    for hand in (level, "high"):   # a hand-set level stays, also when it equals the lead's, however often setup runs
        write(effortLevel=hand)
        for command in ("init", "migrate", "migrate"):
            run(script, command, repo)
            assert settings().get("effortLevel") == hand, (command, hand)
        write()
        run(script, "init", repo)
    # A level that setup wrote (Lonca's own write path, as its record shows) is taken back; a hand-set one it replaced returns.
    lonca = runpy.run_path(str(script))
    for before, wrote, want in ((None, level, None), ("high", level, "high"), (None, "xhigh", "xhigh")):
        write(**({"effortLevel": before} if before else {}))
        lonca["Project"](repo).write(settings_file, lonca["formatted"]({**settings(), "effortLevel": wrote}))
        run(script, "migrate", repo)
        assert settings().get("effortLevel") == want, (before, wrote, settings())
        write()
        run(script, "init", repo)
    assert "effortLevel" not in settings()


def other_clis(base):
    # The other CLIs' project files: written per opted-in agent, kept out of Git, reported, repaired and undone.
    lonca = runpy.run_path(str(SRC / "bin/lonca"))
    names = [name for files in lonca["OTHER"].values() for name in files]
    script = SRC / "bin/lonca"
    root = base / "clis"
    repo = root / "app"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / ".pi").mkdir()
    # An identical Kanzo entry is fine and stays after remove.
    (repo / ".pi/mcp.json").write_text('{"mcpServers":{"mine":{"command":"mine"},"kanzo":{"command":"kanzo","args":["mcp"]}}}')
    (root / "AGENTS.md").write_text("Folder notes\n")
    files = (*names, ".git/info/exclude")
    baseline = snapshot(repo, files)
    assert f"add the Lonca rules line to {root / 'AGENTS.md'}" in run(script, "migrate", "--dry-run", root)
    assert (root / "AGENTS.md").read_text() == "Folder notes\n"
    run(script, "init", "--agents", "codex,crush", root, ok=False)
    added = run(script, "init", "--agents", "codex," + ",".join(lonca["OTHER"]), root)
    assert f"add the Lonca rules line to {root / 'AGENTS.md'}" in added
    policy = tomllib.loads((repo / ".codex/config.toml").read_text())["mcp_servers"]["deja"]["env"]["DEJA_POLICY_FILE"]
    opencode = json.loads((repo / ".opencode/opencode.json").read_bytes())
    assert opencode["mcp"]["servers"]["deja"]["environment"] == {"DEJA_POLICY_FILE": policy}
    assert opencode["mcp"]["servers"]["kanzo"]["command"] == ["kanzo", "mcp"]
    assert opencode["instructions"] == [str(Path.home() / "lonca/AGENTS.md")]
    for name in (".github/mcp.json", ".pi/mcp.json", ".agents/mcp_config.json"):
        servers = json.loads((repo / name).read_bytes())["mcpServers"]
        assert servers["kanzo"]["args"] == ["mcp"] and servers["deja"]["env"] == {"DEJA_POLICY_FILE": policy}, name
    assert json.loads((repo / ".pi/mcp.json").read_bytes())["mcpServers"]["mine"] == {"command": "mine"}
    assert json.loads((repo / ".pi/mcp.json").read_bytes())["mcpServers"]["kanzo"] == {"command": "kanzo", "args": ["mcp"]}
    assert tomllib.loads((repo / ".grok/config.toml").read_text())["mcp_servers"]["deja"]["env"] == {"DEJA_POLICY_FILE": policy}
    for name in (".github/instructions/lonca.instructions.md", ".pi/APPEND_SYSTEM.md", ".grok/rules/lonca.md", ".agents/rules/lonca.md"):
        assert lonca["RULES"] in (repo / name).read_text().splitlines(), name
    assert (repo / ".github/instructions/lonca.instructions.md").read_text().startswith('---\napplyTo: "**"\n---\n')
    agy_rules = repo / ".agents/rules/lonca.md"
    assert agy_rules.read_bytes().startswith(lonca["ALWAYS_ON"])
    # Codex started in the folder (no Git root) reads only that folder's AGENTS.md.
    assert (root / "AGENTS.md").read_text() == "Folder notes\n" + lonca["RULES"] + "\n"
    for name in names:
        assert git(repo, "check-ignore", "--", name) == name
    assert not git(repo, "status", "--porcelain")
    installed = snapshot(repo, files)
    # Upgrade an earlier headerless rule without losing the owner's edit.
    agy_rules.write_text(lonca["RULES"] + "\nPersonal guidance\n")
    assert "agy off" in run(script, "status", root)
    run(script, "init", root)
    assert agy_rules.read_bytes() == lonca["ALWAYS_ON"] + (lonca["RULES"] + "\nPersonal guidance\n").encode()
    installed[".agents/rules/lonca.md"] = agy_rules.read_bytes()
    run(script, "init", root)
    assert snapshot(repo, files) == installed
    assert "opencode on, copilot on, pi on, grok on, agy on" in run(script, "status", root)
    run(script, "status", "--lane", "--agent", "grok", repo)
    (repo / ".grok/rules/lonca.md").unlink()
    assert "grok off" in run(script, "status", root)
    run(script, "status", "--lane", "--agent", "grok", repo, ok=False)
    run(script, "init", root)
    assert "grok on" in run(script, "status", root)
    # A different entry under Lonca's server name is refused, like Codex's, and the file is left alone.
    agy = repo / ".agents/mcp_config.json"
    installed_agy = agy.read_bytes()
    agy.write_text('{"mcpServers":{"kanzo":{"command":"other-kanzo"}}}')
    conflict = subprocess.run([script, "init", root], capture_output=True, text=True)
    assert conflict.returncode and "existing mcpServers.kanzo in .agents/mcp_config.json conflicts" in conflict.stderr, conflict.stderr
    assert agy.read_text() == '{"mcpServers":{"kanzo":{"command":"other-kanzo"}}}'
    agy.write_bytes(installed_agy)
    # JSON with comments (OpenCode, Copilot and others accept it) is never rewritten: init and remove stop.
    copilot = repo / ".github/mcp.json"
    installed_copilot = copilot.read_bytes()
    commented = b"// my servers\n" + installed_copilot
    copilot.write_bytes(commented)
    for command in ("init", "remove"):
        stopped = subprocess.run([script, command, root], capture_output=True, text=True)
        assert stopped.returncode and ".github/mcp.json has comments or is not plain JSON" in stopped.stderr, stopped.stderr
        assert copilot.read_bytes() == commented and (root / ".lonca.toml").exists()
    copilot.write_bytes(installed_copilot)
    user = Path.home() / ".config/opencode/opencode.json"
    user.parent.mkdir(parents=True)
    user.write_text('{"mcp": {"servers": {"kanzo": {"type": "local", "command": ["kanzo", "mcp"]},}}}')
    state = Path.home() / ".local/state/lonca/mcp-added"
    state.write_text("opencode kanzo\n")
    helper = subprocess.run(["sh", SRC / "bin/lonca-mcp", "remove", "opencode", "kanzo"], capture_output=True, text=True)
    assert f"{user} has comments or is not plain JSON" in helper.stderr, helper.stderr
    entry = subprocess.run(["python3", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from lonca_legacy import Legacy; "
                            "Legacy.mcp_entry('opencode', 'kanzo')", SRC / "bin"], capture_output=True, text=True)
    assert entry.returncode and f"{user} has comments or is not plain JSON" in entry.stderr, entry.stderr
    assert user.read_text() == '{"mcp": {"servers": {"kanzo": {"type": "local", "command": ["kanzo", "mcp"]},}}}'
    user.unlink()
    user.parent.rmdir()
    state.unlink()
    # The owner's own Copilot lines keep the header that applies them.
    with (repo / ".github/instructions/lonca.instructions.md").open("a") as f:
        f.write("My Copilot note\n")
    with (repo / ".pi/APPEND_SYSTEM.md").open("a") as f:
        f.write("My own pi note\n")
    run(script, "remove", root)
    assert (repo / ".pi/APPEND_SYSTEM.md").read_text() == "My own pi note\n"
    (repo / ".pi/APPEND_SYSTEM.md").unlink()
    instructions = repo / ".github/instructions/lonca.instructions.md"
    assert instructions.read_text() == '---\napplyTo: "**"\n---\nMy Copilot note\n'
    instructions.unlink()
    instructions.parent.rmdir()
    (repo / ".github").rmdir()
    assert agy_rules.read_bytes() == lonca["ALWAYS_ON"] + b"Personal guidance\n"
    agy_rules.unlink()
    agy_rules.parent.rmdir()
    agy_rules.parent.parent.rmdir()
    assert snapshot(repo, files) == baseline and (root / "AGENTS.md").read_text() == "Folder notes\n"
    assert not any((repo / folder).exists() for folder in (".opencode", ".github", ".grok"))
    # A folder inside a repository is refused, so init never edits an AGENTS.md that repository tracks.
    enclosing = base / "enclosing"
    (enclosing / "space/app").mkdir(parents=True)
    git(enclosing, "init", "-q")
    git(enclosing / "space/app", "init", "-q")
    (enclosing / "space/AGENTS.md").write_text("Team rules\n")
    git(enclosing, "add", "space/AGENTS.md")
    refused = subprocess.run([script, "init", "--agents", "codex", enclosing / "space"], capture_output=True, text=True)
    assert refused.returncode and "repository root or its parent project directory" in refused.stderr, refused.stderr
    assert (enclosing / "space/AGENTS.md").read_text() == "Team rules\n" and not (enclosing / "space/.lonca.toml").exists()


def legacy_defaults(home):
    return {"attribution": {"commit": "", "pr": ""}, "includeCoAuthoredBy": False,
            "env": {"TMPDIR": str(home / ".cache/lonca/tmp")}}


PTY = "import os, pty, sys; sys.exit(os.waitstatus_to_exitcode(pty.spawn(sys.argv[1:])))"


def owner_uninstall(env):
    """Uninstall as the owner does: in a terminal, with the word typed there. Everything else stops before a change."""
    command = ("sh", SRC / "install.sh", "--uninstall")
    r = subprocess.run(command, env=env, capture_output=True, text=True, start_new_session=True)
    assert r.returncode and "from the owner's shell" in r.stderr, r   # no terminal: may be detached from an agent
    piped = ("sh", "-c", 'echo uninstall | "$1" uninstall', "sh", SRC / "bin/lonca-uninstall")   # neither stdin nor an argument answers
    for asked in (command, (SRC / "bin/lonca-uninstall", "--prune-backups"), piped):
        r = subprocess.run([sys.executable, "-c", PTY, *asked], env=env, input="yes\n", capture_output=True, text=True, timeout=60)
        assert r.returncode and "nothing was removed" in r.stdout, (asked, r)
    # a terminal nobody sits at, as a detached `script` gives: end of file is no answer
    r = subprocess.run(["script", "-qec", shlex.join(map(str, command)), "/dev/null"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       start_new_session=True, timeout=60)
    assert r.returncode and "nothing was removed" in r.stdout, r
    out = run(sys.executable, "-c", PTY, *command, env=env, input="uninstall\n")
    assert out.count("Type uninstall") == 1 and "Uninstalled Lonca and pruned migration backups." in out, out


# $1: the throwaway home, then the command. The outer shell is the agent: it lives until the command has ended.
CLEARED = 'env -i HOME="$1" PATH="$PATH" sh -c \'shift; "$@"\' sh "$@"; exit $?'
DETACHED = """sh -c '(env -i HOME="$1" PATH="$PATH" HOW sh -c "sleep 1; shift; \\"\\$@\\"; echo \\$? > \\"\\$HOME/ended\\"" sh "$@" > "$1/said" 2>&1 < /dev/null &)' sh "$@"
n=0; while [ ! -s "$1/ended" ] && [ $n -lt 100 ]; do sleep 0.2; n=$((n + 1)); done
cat "$1/said" >&2; code=$(cat "$1/ended"); rm "$1/ended" "$1/said"; exit "$code" """


def direct_uninstall(base):
    # A direct uninstall must clean the original polluted installation without a preceding migration.
    shipped = json.loads((SRC / "config/claude-permissions.json").read_bytes())["deny"]
    # autoMemoryDirectory is user-level only: uninstall keeps it.
    personal = {"permissions": {"deny": ["Read(private)"]}, "theme": "dark", "env": {"KEEP": "yes"},
                "autoMemoryDirectory": "~/ai-memory"}
    custom = {"attribution": {"commit": "personal", "pr": ""}, "includeCoAuthoredBy": True,
              "env": {"KEEP": "yes", "TMPDIR": "/my-temp"}}
    for case in ("polluted", "personal-current", "personal-backup"):
        home = base / ("uninstall-" + case)
        settings = home / ".claude/settings.json"
        settings.parent.mkdir(parents=True)
        (home / "lonca").symlink_to(SRC)
        owned = legacy_defaults(home)
        old = {**personal, **owned, "permissions": {"deny": [*shipped, "Read(private)"]},
               "env": {**personal["env"], **owned["env"]}}
        current = {**old, **custom} if case == "personal-current" else old
        before = {**personal, **custom} if case == "personal-backup" else old
        settings.write_text(json.dumps(current))
        settings.with_suffix(".json.lonca-bak").write_text(json.dumps(before))
        env = dict(os.environ, **fixture_home(home))
        for mark in ("LONCA_LANE", "CLAUDECODE", "CODEX_THREAD_ID"):   # a lane, a Claude session, a Codex session: refused, nothing changed
            for command in (("sh", SRC / "install.sh", "--uninstall"), (SRC / "bin/lonca-uninstall",), (SRC / "bin/lonca-uninstall", "--prune-backups")):
                # as it is, with the marks cleared, and detached from the agent's process tree
                for how in (None, CLEARED, *([DETACHED.replace("HOW", "nohup"), DETACHED.replace("HOW", "setsid")] if case == "polluted" else [])):
                    r = subprocess.run(["sh", "-c", how, "sh", home, *command] if how else command, env={**env, mark: "1"}, capture_output=True, text=True)
                    assert r.returncode and "from the owner's shell" in r.stderr, (mark, command, how, r)
                    assert json.loads(settings.read_bytes()) == current and (home / "lonca").is_symlink(), (mark, command, how)
        owner_uninstall(env)
        assert json.loads(settings.read_bytes()) == (personal if case == "polluted" else {**personal, **custom}), case


def fake_hc(folder):
    hc = folder / "hc"
    hc.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
if sys.argv[1] == "run":
    (home / "terminal.json").write_text(json.dumps(sys.argv[1:]))
if sys.argv[1] == "ls":   # report ready as soon as the launch is recorded
    run = json.loads((home / "terminal.json").read_bytes())
    status = "idle"
    if os.environ.get("ACK_AFTER_READY"):
        checks = home / "readiness-checks"
        count = (int(checks.read_text()) if checks.exists() else 0) + 1
        checks.write_text(str(count))
        status = "idle" if count >= 3 else ""
    print(json.dumps({"terminals": [{"name": run[run.index("--name") + 1], "status": status}]}))
if sys.argv[1] == "send":
    with (home / "hc-sent").open("a") as sent:
        sent.write(" ".join(sys.argv[2:]) + "\\n")
if sys.argv[1] == "get":
    live = home / "live" / sys.argv[2]
    if not live.is_file():
        print(json.dumps({"error": {"kind": "not_found"}}), file=sys.stderr)
        sys.exit(3)
    print(json.dumps({"state": "live", "cwd": live.read_text()}))
""")
    hc.chmod(0o755)


def marker_reader(base):
    """lonca#1011: a marker is a whole project file, so the routing keys are read and every other key or table is skipped, on
    every supported Python (3.9 reads it line by line); one of our own keys in a form that reader cannot see is refused."""
    project = base / "marker-project"
    (project / "sub").mkdir(parents=True)
    marker = project / ".lonca.toml"
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import lonca_agent; "
             "print(sorted(lonca_agent.allowed(sys.argv[2]) or []), lonca_agent.routing(sys.argv[2])[1])")

    def read(*args):
        return subprocess.run([sys.executable, "-c", probe, str(SRC / "bin"), *map(str, args)], capture_output=True, text=True)

    marker.write_text('name = "marker"\nauto_merge = "low"\nrequired_checks = ["build"]\nhigh_paths = ["src/pay/*"]  # a comment\n'
                      'allowed_providers = ["github-copilot", "anthropic"]\n\n[lane.env]\nDATABASE_URL = "postgres://lane@db.invalid/none"\n\n'
                      '[resources.demo]\ncommands = ["gh workflow run deploy.yml"]\n\n[routing]\n'
                      'implementer = ["claude:implementer:sonnet", "omp:github-copilot/claude-opus-5.5"]\n')
    out = read(project / "sub")
    assert out.returncode == 0 and "['anthropic', 'github-copilot']" in out.stdout and "claude:implementer:sonnet" in out.stdout, (out.stdout, out.stderr)
    marker.write_text('name = "marker"\n')   # no routing key: no restriction, no fallbacks, no parse error
    out = read(project / "sub")
    assert out.returncode == 0 and out.stdout.startswith("[] {}"), out.stdout
    marker.write_text('name = "marker"\nallowed_providers = [\n  "github-copilot",\n]\n')   # a form the old reader cannot see
    out = read(project / "sub")
    if sys.version_info < (3, 11):
        assert out.returncode != 0 and "one one-line" in out.stderr, out.stderr
    else:
        assert out.returncode == 0 and "github-copilot" in out.stdout, out.stdout
    marker.write_text('name = "marker"\n\n[routing]\nimplementer = [\n  "claude:implementer",\n]\n')
    out = read(project / "sub")
    if sys.version_info < (3, 11):
        assert out.returncode != 0 and "[routing]" in out.stderr, out.stderr
    else:
        assert out.returncode == 0 and "claude:implementer" in out.stdout, out.stdout
    # fail closed: every other form of the two keys is refused on 3.9 (legal TOML, read on 3.11+), never skipped as absent
    odd = ('[ routing ]\nimplementer = ["claude:implementer"]\n',
           'name = "m"\nrouting.implementer = ["claude:implementer"]\n',
           'name = "m"\n"allowed_providers" = ["github-copilot"]\n',
           'name = "m"\n[ lane.env ]\nallowed_providers = ["github-copilot"]\n',
           '[routing.implementer]\nx = []\n')
    hidden = ('name = "m"\n[allowed_providers]\nx = 1\n',
              'name = "m"\n"allowed\\u005fproviders" = ["github-copilot"]\n',
              'name = "m"\n["allowed\\u005fproviders"]\nx = 1\n')   # 3.11+ reads these as the key/table: refused too
    if sys.version_info < (3, 11):
        for text in odd + hidden:
            marker.write_text(text)
            out = read(project / "sub")
            assert out.returncode != 0 and 'use Python 3.11+ or the simple form' in out.stderr, (text, out.stdout, out.stderr)
    else:
        for text in odd[:4]:   # legal TOML on 3.11+: read, not refused
            marker.write_text(text)
            out = read(project / "sub")
            assert out.returncode == 0, (text, out.stdout, out.stderr)


# Nothing else gives a Codex or omp lane the global rules, so its prompt orders the read with no way to skip it.
READ_RULES = "Read ~/lonca/AGENTS.md for the project rules. Read the brief at "


def smoke(base):
    home = base / "home"
    stubs = base / "stubs"
    for folder in (home, stubs):
        folder.mkdir()
    fake_hc(stubs)
    deja = stubs / "deja"
    deja.write_text('#!/bin/sh\nprintf "%s\\n" "$DEJA_POLICY_FILE"\n')
    deja.chmod(0o755)
    env = dict(os.environ, **fixture_home(home),
               XDG_DATA_HOME=str(home / ".local/share"), LONCA_ACK_WAIT="0")
    for key in ("LONCA", "LONCA_LANE", "LONCA_PROJECT", "HC_TERMINAL_ID", "CODEX_HOME", "GIT_CONFIG_COUNT"):
        env.pop(key, None)
    env["PATH"] = os.pathsep.join((str(home / ".local/bin"), str(stubs), env["PATH"]))

    run("sh", SRC / "install.sh", "--yes", env=env)
    assert (home / ".local/bin/lane").is_symlink()
    assert not (home / ".claude").exists() and not (home / ".codex").exists()
    assert not (home / ".gitconfig").exists() and not (home / ".config/git/config").exists()

    repo = base / "project space"
    run("git", "init", "-q", "-b", "main", repo, env=env)
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qm", "Initial fixture", "--allow-empty", env=env)
    origin = base / "origin.git"
    git(repo, "clone", "-q", "--bare", ".", origin, env=env)
    git(repo, "remote", "add", "origin", origin, env=env)
    run("lonca", "init", "--agents", "codex", repo, env=env)
    settings = repo / ".codex/config.toml"
    assert "[mcp_servers.deja]" in settings.read_text()
    first_settings = settings.read_bytes()
    run("lonca", "init", "--agents", "codex", repo, env=env)
    assert settings.read_bytes() == first_settings
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(exist_ok=True, parents=True)
    config.write_text("min_free_gb = 0\n")

    brief, result = base / "brief.md", base / "result.md"
    brief.write_text("Read the fixture.\n")
    herdr = base / "herdr location"
    herdr.mkdir()
    (home / ".herdr").symlink_to(herdr, target_is_directory=True)
    assert not (home / ".codex").exists()
    run("lane", repo, "smoke", "codex:fixture", brief, result, "main", env=env)
    assert f'[projects."{repo}"]' in (home / ".codex/config.toml").read_text()
    record = result.with_suffix(".md.lane.json")
    rec = json.loads(record.read_bytes())
    wt = Path(rec["worktree"])
    argv = json.loads((home / "terminal.json").read_bytes())
    assert READ_RULES in argv[-1], argv[-1]
    assert argv[argv.index("--cwd") + 1] == str(wt)
    assert git(wt, "branch", "--show-current", env=env) == "smoke"
    assert Path(rec["temp"]).is_dir()
    assert wt.is_relative_to(herdr / "worktrees")

    alias = base / "linked home"
    alias.symlink_to(home, target_is_directory=True)
    del rec["lead"]   # An older record with no lead can still establish ownership on reuse.
    record.write_text(json.dumps(rec))
    rerun = base / "rerun.md"
    run("lane", repo, "smoke", "codex:fixture", brief, rerun, "main", env={**env, "HOME": str(alias)})
    new_rec = json.loads(rerun.with_suffix(".md.lane.json").read_bytes())
    assert new_rec["worktree"] == str(wt) and new_rec["branch_created"], new_rec
    read = base / "read.md"
    run("lane", "--read", repo, "linked", "omp:fixture", brief, read, "main", env={**env, "HOME": str(alias)})
    read_wt = Path(json.loads(read.with_suffix(".md.lane.json").read_bytes())["worktree"])
    assert read_wt.parent == wt.parent and read_wt.is_dir()

    outside = base / "plain"
    outside.mkdir()
    mcp_env = dict(env, DEJA_POLICY_FILE="inherited")
    mcp = SRC / "bin/deja-mcp"
    assert run(mcp, cwd=outside, env=mcp_env) == "inherited"
    policy = run(SRC / "bin/deja-scope", repo, env=env)
    assert Path(policy).is_file() and f"DEJA_POLICY_FILE={policy}" in argv
    assert run(mcp, cwd=wt, env=mcp_env) == policy
    if Path("/proc").is_dir():   # lane --close keeps the copy when it cannot inspect running processes
        for command, script in (("gh", "echo '[]'"), ("docker", "exit 0")):
            stub = stubs / command
            stub.write_text(f"#!/bin/sh\n{script}\n")
            stub.chmod(0o755)
        linked_env = {**env, "HOME": str(alias)}
        opened = json.loads(read.with_suffix(".md.lane.json").read_bytes())
        output = run("lane", "--close", opened["name"], cwd=repo, env=linked_env)
        assert not read_wt.exists() and f"removed the read copy {read_wt}" in output, output
        run("lane", "--read", repo, "linked-cleanup", "omp:fixture", brief, read, "main", env=linked_env)
        read_wt = Path(json.loads(read.with_suffix(".md.lane.json").read_bytes())["worktree"])
        assert read_wt.parent == wt.parent and read_wt.is_dir()
        config.write_text("min_free_gb = 0\nworktree_age_hours = 0\n")
        refuse_real_cache(linked_env, base)
        output = run("ai-cleanup", cwd=repo, env=linked_env)
        assert not read_wt.exists() and f"removed worktree {read_wt} " in output, output
    marker_reader(base)
    print("per-project smoke passed (install, init, fake hc launch, deja MCP inside and outside)")


def migration(base):
    # test() has installed a fake local-scope plugin CLI in this temporary HOME.
    home = Path.home()
    repo = home / "Work/marked project"
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / ".lonca.toml").write_text('name = "fixture"')
    explicit = home / "explicit"
    explicit.mkdir()
    git(explicit, "init", "-q")
    run("git", "config", "--global", "core.hooksPath", str(home / "lonca/git-hooks"))
    old_source = str(home / "lonca/extras/sui/plugins")
    market = {"lonca": {"source": {"source": "directory", "path": old_source}}}
    catalog = home / ".claude/plugins/known_marketplaces.json"
    catalog.write_text(json.dumps(market))
    settings = home / ".claude/settings.json"
    shipped = json.loads((SRC / "config/claude-permissions.json").read_bytes())["deny"]
    assert "Bash(pkill *)" in shipped
    owned = [*shipped, shipped[0], "Bash(ok-merge*)", "Bash(git push * main*)", "Bash(gh api *merge*)", "Bash(*GIT_CONFIG_*)"]  # with rules earlier releases shipped
    private = ["Edit(~/.local/state/lonca/private/**)", "Bash(git clean ./private)"]
    defaults = legacy_defaults(home)
    settings.write_text(json.dumps({
        **defaults,
        "autoMemoryDirectory": "~/ai-memory",
        "extraKnownMarketplaces": market,
        "permissions": {"deny": [private[0], *owned, private[1]]},
        "hooks": {
            "SessionStart": [{"hooks": [{"type": "command", "command": str(home / "lonca/bin/memory-context")},
                                        {"type": "command", "command": str(home / "lonca/bin/session-scope")},
                                        {"type": "command", "command": "echo personal"}]}],
            "PreToolUse": [{"hooks": [{"type": "command", "command": "~/lonca/bin/ai-trace-gh --hook"}]}],
        },
    }))
    settings.with_suffix(".json.lonca-bak").write_bytes(settings.read_bytes())
    hooks = home / ".codex/hooks.json"
    hooks.parent.mkdir(exist_ok=True)
    stop = {"type": "command", "command": "python3 ~/lonca/config/memory-nudge.py"}
    personal = {"type": "command", "command": "python3 ~/lonca/config/memory-nudge.py --personal"}
    old_hooks = {"hooks": {"Stop": [{"hooks": [stop, personal]}],
                           "SessionStart": [{"hooks": [{"type": "command", "command": "cat ~/ai-memory/MEMORY.md"},
                                                       {"type": "command", "command": str(home / "lonca/bin/session-scope")}]}]}}
    hooks.write_text(json.dumps(old_hooks))
    hooks.with_suffix(".json.lonca-bak").write_bytes(hooks.read_bytes())
    private_links = []
    for kind, name in (("agents", "reviewer.md"), ("skills", "private-skill")):
        target = home / "lonca-local" / kind / name
        target.parent.mkdir(parents=True)
        if kind == "agents":
            target.write_text("private agent")
        else:
            target.mkdir()
        link = home / ".claude" / kind / name
        link.parent.mkdir(parents=True)
        link.symlink_to(target)
        private_links.append((link, target))
    copilot = home / ".copilot/config.json"
    copilot.parent.mkdir()
    copilot.write_text(json.dumps({"trustedFolders": [str(home / ".herdr/worktrees"), "/personal"]}))
    doc = home / ".claude/CLAUDE.md"
    doc.write_text("personal\n@~/lonca/AGENTS.md\n")
    codex = home / ".codex/AGENTS.md"
    codex.parent.mkdir(exist_ok=True)
    codex.symlink_to(home / "lonca/AGENTS.md")
    mcp = home / ".omp/agent/mcp.json"
    mcp.parent.mkdir(parents=True)
    private_server = {"env": {"TOKEN": "global-only-fixture"}}
    standard = {"command": "kanzo", "args": ["mcp"]}
    mcp.write_text(json.dumps({"mcpServers": {"kanzo": standard, "private": private_server}}))
    claude_mcp = home / ".claude.json"
    customized = {"command": "deja", "args": ["mcp"], **private_server}
    claude_mcp.write_text(json.dumps({"clientState": "global-only-fixture", "mcpServers": {"kanzo": standard, "deja": customized}}))
    state = home / ".local/state/lonca/mcp-added"
    deferred = home / ".pi/agent/mcp.json"
    deferred.parent.mkdir(parents=True)
    original_pi = '{"mcpServers":{"deja":{"command":"deja","args":["mcp"]},"personal":{}}}'
    deferred.write_text(original_pi)
    opencode = home / ".config/opencode/opencode.json"
    opencode.parent.mkdir(parents=True)
    mine = {"type": "local", "command": ["mine"]}
    opencode_entry = {"type": "local", "command": ["kanzo", "mcp"]}
    opencode.write_text(json.dumps({"mcp": {"deja": {"type": "local", "command": ["deja", "mcp"]},
                                            "servers": {"kanzo": opencode_entry, "deja": mine}}}))
    user_mcp = {"copilot": (".copilot/mcp-config.json", {"type": "local", "tools": ["*"], **standard}),
                "agy": (".gemini/config/mcp_config.json", {"disabled": False, **standard})}
    for agent, (name, entry) in user_mcp.items():
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"mcpServers": {"kanzo": entry, "personal": {}}}))
        stub = base / "bin" / agent
        stub.write_text(f'''#!/usr/bin/env python3
import json, sys
from pathlib import Path
assert sys.argv[1:] == ["mcp", "remove", "kanzo"]
path = Path.home() / {name!r}
data = json.loads(path.read_bytes())
del data["mcpServers"]["kanzo"]
path.write_text(json.dumps(data))
''')
        stub.chmod(0o755)
    state.write_text("omp kanzo\nclaude kanzo\nclaude deja\npi deja\nopencode kanzo\nopencode deja\ncopilot kanzo\nagy kanzo\n")
    script = SRC / "bin/lonca"
    opencode_original = opencode.read_bytes()
    ambiguous = json.loads(opencode_original)
    ambiguous["mcp"]["kanzo"] = opencode_entry
    opencode.write_text(json.dumps(ambiguous))
    blocked = subprocess.run([script, "migrate", "--dry-run", explicit], capture_output=True, text=True)
    assert blocked.returncode and "has two kanzo registrations" in blocked.stderr, blocked.stderr
    assert json.loads(opencode.read_bytes()) == ambiguous
    opencode.write_bytes(opencode_original)
    originals = {p: p.read_bytes() for p in (catalog, settings, doc, mcp, state, home / ".gitconfig",
                                            *(home / name for name, _ in user_mcp.values()))}
    # Errors in a later project or global CLI must leave earlier settings and projects untouched.
    invalid_hooks = repo / ".codex/hooks.json"
    invalid_hooks.parent.mkdir()
    shutil.rmtree(home / ".local/state/lonca/projects")   # an earlier step made it (with a recovery folder); an aborted migrate must not make it again (lonca#1737)
    for path, bad, expected in ((opencode, b"// personal note\n" + opencode_original, str(opencode)),
                                (invalid_hooks, b"// personal note\n{}", str(invalid_hooks))):
        path.write_bytes(bad)
        blocked = subprocess.run([script, "migrate", explicit], capture_output=True, text=True)
        assert blocked.returncode and expected in blocked.stderr and "not plain JSON" in blocked.stderr, blocked.stderr
        assert path.read_bytes() == bad and all(p.read_bytes() == data for p, data in originals.items())
        assert not (explicit / ".lonca.toml").exists() and codex.is_symlink()
        assert not (home / ".local/state/lonca/projects").exists()   # lonca#1737: no empty registry folder either
        assert not (home / ".local/state/lonca/migration-backups").exists()
    opencode.write_bytes(opencode_original)
    invalid_hooks.unlink()
    preview = run(script, "migrate", "--dry-run", explicit)
    assert all(str(p) in preview for p in (settings, codex, doc, explicit, repo, catalog))
    assert all(p.read_bytes() == data for p, data in originals.items())
    assert not list((home / ".local/state/lonca/projects").glob("*.json"))
    assert not (home / ".local/state/lonca/migration-backups").exists()
    run(script, "migrate", explicit)
    assert run(script, "status", "--lane", repo)
    assert not codex.is_symlink() and doc.read_text() == "personal\n"
    cleaned = json.loads(settings.read_bytes())
    assert cleaned["permissions"]["deny"] == private
    assert not ({"attribution", "includeCoAuthoredBy"} & cleaned.keys())
    assert cleaned["autoMemoryDirectory"] == "~/ai-memory"
    assert "TMPDIR" not in cleaned.get("env", {})
    assert "echo personal" in settings.read_text()
    assert all(c not in settings.read_text() for c in ("/bin/memory-context", "/bin/ai-trace-gh", "/bin/session-scope"))
    assert json.loads(hooks.read_text())["hooks"]["Stop"] == [{"hooks": [personal]}]
    assert "cat ~/ai-memory" not in hooks.read_text() and "/bin/session-scope" not in hooks.read_text()
    assert all(link.is_symlink() for link, _ in private_links)
    assert str(home / ".herdr/worktrees") in json.loads(copilot.read_text())["trustedFolders"]
    assert json.loads(mcp.read_bytes()) == {"mcpServers": {"private": private_server}}
    assert json.loads(claude_mcp.read_bytes()) == {"clientState": "global-only-fixture", "mcpServers": {"deja": customized},
                                                 "openSessionUpdate": True}
    assert not mcp.with_name("mcp.json.lonca-bak").exists()
    # Every CLI now gets Kanzo and deja per project: the recorded global entries go, personal ones stay.
    assert not state.exists() and json.loads(deferred.read_bytes())["mcpServers"] == {"personal": {}}
    assert json.loads(opencode.read_bytes()) == {"mcp": {"servers": {"deja": mine}}}
    for name, _ in user_mcp.values():
        assert json.loads((home / name).read_bytes()) == {"mcpServers": {"personal": {}}}
    status = run(script, "status", repo)
    assert "still global" not in status and "global install still present" not in status
    assert "outside a Lonca project" in run(script, "outside-session", cwd=base)
    assert json.loads(catalog.read_bytes())["lonca"]["source"]["path"] == str(home / "lonca")
    run("git", "config", "--global", "--get", "core.hooksPath", ok=False)
    git(repo, "config", "--local", "--get", "core.hooksPath", ok=False)
    git(explicit, "config", "--local", "--get", "core.hooksPath", ok=False)
    # Capture both real launcher forms at the terminal boundary. The smoke test
    # in omp-lane.py checks MCP discovery with the actual CLI when available.
    os.environ["LONCA_ACK_WAIT"] = "0"   # fake hc only acknowledges when the fixture requests it
    fake_hc(base / "bin")
    git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "Fixture")
    origin = base / "fixture-origin"
    run("git", "clone", "--bare", repo, origin)
    git(repo, "remote", "add", "origin", origin)
    main = git(repo, "branch", "--show-current")
    brief = base / "demo.brief"
    brief.write_text("Read the fixture.")
    sibling = base / "sibling"
    run("git", "clone", "-q", origin, sibling)
    git(sibling, "config", "--get", "core.hooksPath", ok=False)
    for flags, branch, model in [(["--read"], "read", "example/small"), (["--read"], "read-copilot", "github-copilot/test"),
                                 ([], "feat/fixture", "github-copilot/test")]:
        result = home / ".cache/ai-runs/fixture/run" / (branch.split("/")[-1] + ".result")
        run(SRC / "bin/lane", *flags, repo, branch, "omp:" + model, brief, result, main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert '--extension "$HOME/lonca/config/omp-lane"' in argv[-1] and READ_RULES in argv[-1], argv[-1]
        # Copilot lanes keep their helpers on Copilot, read lanes too, and both helpers are quoted as one model word
        assert ("--smol 'github-copilot/" in argv[-1]) == model.startswith("github-copilot/")
        assert ("--slow 'github-copilot/" in argv[-1]) == model.startswith("github-copilot/")
        assert "at most 30 lines unless the brief sets another length" in argv[-1]
        assert any(arg.startswith("DEJA_POLICY_FILE=") for arg in argv)
        assert not any(arg.startswith("GIT_CONFIG_") for arg in argv)   # lanes no longer carry a hooks path
        rec = json.loads(Path(str(result) + ".lane.json").read_bytes())
        assert Path(rec["temp"]).is_dir() and Path(rec["project"]) == repo
    # lonca#1556: the project's lane_memory_max reaches the lane's own memory-capped scope; default stays 16G
    argv = json.loads((home / "terminal.json").read_bytes())
    assert any("MemoryMax=16G" in arg for arg in argv), argv
    marker = repo / ".lonca.toml"
    saved_marker = marker.read_text()
    marker.write_text(saved_marker + ("" if saved_marker.endswith("\n") else "\n") + 'lane_memory_max = "8G"\n')
    try:
        result = home / ".cache/ai-runs/fixture/run/mem.result"
        run(SRC / "bin/lane", repo, "feat/mem", "omp:example/small", brief, result, main)
        argv = json.loads((home / "terminal.json").read_bytes())
        assert any("MemoryMax=8G" in arg for arg in argv) and not any("MemoryMax=16G" in arg for arg in argv), argv
    finally:
        marker.write_text(saved_marker)
    # lonca#1960: a Claude lane compacts at the project's window (default 400000); Codex/omp lanes get none
    assert not any("CLAUDE_CODE_AUTO_COMPACT_WINDOW" in arg for arg in argv), argv
    marker.write_text(saved_marker + ("" if saved_marker.endswith("\n") else "\n") + "claude_context_window = 250000\n")
    try:
        run(SRC / "bin/lane", repo, "feat/ctx", "claude:implementer", brief, home / ".cache/ai-runs/fixture/run/ctx.result", main)
        assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW=250000" in json.loads((home / "terminal.json").read_bytes())
        marker.write_text(saved_marker + "\nclaude_context_window = 0\n")   # 0: leave the window to Claude
        run(SRC / "bin/lane", repo, "feat/ctx0", "claude:implementer", brief, home / ".cache/ai-runs/fixture/run/ctx0.result", main)
        assert not any("CLAUDE_CODE_AUTO_COMPACT_WINDOW" in arg for arg in json.loads((home / "terminal.json").read_bytes()))
        marker.write_text(saved_marker + "\nclaude_context_window = 50000\n")
        refused = subprocess.run([SRC / "bin/lane", repo, "feat/ctx2", "claude:implementer", brief, home / ".cache/ai-runs/fixture/run/ctx2.result", main], capture_output=True, text=True)
        assert refused.returncode and "claude_context_window" in refused.stderr and "at least 100000" in refused.stderr, refused.stderr
    finally:
        marker.write_text(saved_marker)
    # lonca#358: only a project that sets allow_force_with_lease tells its writer lanes about the one allowed form
    try:
        for n, (text, told) in enumerate((("", False), ("\nallow_force_with_lease = false\n", False), ("\nallow_force_with_lease = true\n", True))):
            marker.write_text(saved_marker + text)
            run(SRC / "bin/lane", repo, f"feat/lease{n}", "claude:implementer", brief, home / f".cache/ai-runs/fixture/run/lease{n}.result", main)
            prompt = json.loads((home / "terminal.json").read_bytes())[-1]
            assert (f"--force-with-lease=feat/lease{n}:<sha> origin feat/lease{n}" in prompt) is told and ("force-with-lease" in prompt) is told, prompt
        marker.write_text(saved_marker + '\nallow_force_with_lease = "yes"\n')
        refused = subprocess.run([SRC / "bin/lane", repo, "feat/lease9", "claude:implementer", brief, home / ".cache/ai-runs/fixture/run/lease9.result", main], capture_output=True, text=True)
        assert refused.returncode and "allow_force_with_lease" in refused.stderr and "true or false" in refused.stderr, refused.stderr
    finally:
        marker.write_text(saved_marker)
    # `lonca init` writes the window into the project's Claude settings (a lead typed by hand gets it) and refreshes it
    settings_file = repo / ".claude/settings.local.json"
    def window_in_settings(text):
        marker.write_text(saved_marker + text)
        run(script, "init", repo)
        return json.loads(settings_file.read_bytes()).get("autoCompactWindow")
    try:
        assert window_in_settings("") == 400000
        assert window_in_settings("\nclaude_context_window = 250000\n") == 250000
        assert window_in_settings("\nclaude_context_window = 0\n") is None
        marker.write_text(saved_marker + "\nclaude_context_window = 5\n")
        bad = subprocess.run([script, "init", repo], capture_output=True, text=True)
        assert bad.returncode and "claude_context_window" in bad.stderr + bad.stdout, (bad.stdout, bad.stderr)
    finally:
        marker.write_text(saved_marker)
        run(script, "init", repo)
    lead_effort(repo, script, settings_file)
    run(SRC / "bin/lane", repo, "feat/ctx3", "claude:implementer", brief, home / ".cache/ai-runs/fixture/run/ctx3.result", main)
    assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000" in json.loads((home / "terminal.json").read_bytes())
    # A read lane's DONE line: the report path and the report's first line are data, never shell code.
    evil = home / ".cache/ai-runs/fixture/run" / f"it's $(touch {home}/pwned) `touch {home}/pwned2`.result"
    os.environ["HC_TERMINAL_ID"] = "t1"
    try:
        run(SRC / "bin/lane", "--read", repo, "read-evil", "omp:example/small", brief, evil, main)
    finally:
        del os.environ["HC_TERMINAL_ID"]
    stub = base / "bin/omp"
    stub.write_text(f"#!/bin/sh\necho '$(touch {home}/pwned3) first line'\necho\necho 'PERF: REGRESSION $(touch {home}/pwned4)'\n")
    stub.chmod(0o755)
    (home / "hc-sent").unlink(missing_ok=True)
    run("sh", "-c", json.loads((home / "terminal.json").read_bytes())[-1])
    sent = (home / "hc-sent").read_text()
    assert "DONE: [read lane" in sent and "first line" in sent and evil.exists(), sent
    assert "first line; PERF: REGRESSION" in sent, f"a bad result below the first line is not told: {sent}"
    assert not list(home.glob("pwned*")), "report path or first line ran as code"
    # Below the first line only the exact good results are left out: anything else must reach the lead (hooks/fold.test.tsx
    # draws the first two loud).
    stub.write_text(f"#!/bin/sh\ncat '{home}/report'\n")
    for report, told in (
        ("VERDICT: SHIP\nHEAD: 1a2b\n\nPERF: render loop re-reads 4096 rows per frame\nVERDICT: FIX\n",
         "VERDICT: SHIP; PERF: render loop re-reads 4096 rows per frame; VERDICT: FIX"),
        ("VERDICT: SHIP\nPERF: OK\nVERDICT: NEEDS_WORK\r\n  **SECURITY:** FINDINGS (1), highest: HIGH\n- perf: slow\nVERDICT: SHIP with nits\n",
         "VERDICT: SHIP; VERDICT: NEEDS_WORK; **SECURITY:** FINDINGS (1), highest: HIGH; - perf: slow; VERDICT: SHIP with nits"),
        ("\n# Review\nverdict: fix\n", "# Review; verdict: fix"),
        ("VERDICT: SHIP\nThe verdict is below.\nPERF: OK\n**SECURITY: CLEAN**\n## VERDICT: PASS\n", "VERDICT: SHIP"),
        # a result in other words, or behind a color code
        ("VERDICT: SHIP\nFinal verdict: FIX\n", "VERDICT: SHIP; Final verdict: FIX"),
        ("VERDICT: SHIP\nVerdict — FIX\nPerf – slow\n**Security** - one hole\n", "VERDICT: SHIP; Verdict — FIX; Perf – slow; **Security** - one hole"),
        ("VERDICT: SHIP\n- [x] VERDICT: FIX\n", "VERDICT: SHIP; - [x] VERDICT: FIX"),
        ("\x1b[32mVERDICT: SHIP\x1b[0m\n\x1b[1;31mVERDICT: FIX\x1b[0m\n\x1b[32mPERF: OK\x1b[0m\n", "VERDICT: SHIP; VERDICT: FIX"),
        ("VERDICT: SHIP\nRan security-check and perf-check.\ncybersecurity: a word\n", "VERDICT: SHIP"),
        ("PR #" + "9" * 200 + " opened\n", "PR #" + "9" * 116 + "…"),
        ("a" * 119 + "ğ and more\n", "a" * 119 + "…"),   # the cut, at 120 bytes, keeps characters whole
        ("a" * 118 + "ğ and more\n", "a" * 118 + "ğ…"),
        ("VERDICT: SHIP\n" + "PERF: slow\n" * 23, "VERDICT: SHIP" + "; PERF: slow" * 20 + "; +3 more result lines"),
    ):
        (home / "report").write_bytes(report.encode())
        (home / "hc-sent").unlink()
        run("sh", "-c", json.loads((home / "terminal.json").read_bytes())[-1])
        sent = (home / "hc-sent").read_text()
        assert f"] {told} — " in sent, f"expected {told!r} in {sent!r}"
    # A writer lane started by a lead: its prompt is data; no command in its text runs when the lane starts.
    (home / "hc-sent").unlink(missing_ok=True)
    run(SRC / "bin/lane", repo, "feat/lead-prompt", "claude:implementer", brief,
        home / ".cache/ai-runs/fixture/run/lead-prompt.result", main, env=dict(os.environ, HC_TERMINAL_ID="t1"))
    argv = json.loads((home / "terminal.json").read_bytes())
    assert "Never use hc send with --force" in argv[-1], argv[-1]
    assert not (home / "hc-sent").exists(), "starting a lane sent an hc message"
    # The prompt and launcher strings are double-quoted shell: a backquote there runs at lane start.
    for n, line in enumerate((SRC / "bin/lane").read_text().splitlines(), 1):
        assert not (re.search(r'\b(prompt|run|ok|failed|quoted)="', line) and "`" in line), f"bin/lane:{n}: backquote in a double-quoted string"
    # opencode, pi, Grok and Antigravity lanes copy the opted-in project files; Copilot lanes get MCP per run.
    result = home / ".cache/ai-runs/fixture/run/pi.result"
    refused = subprocess.run([SRC / "bin/lane", repo, "feat/pi", "pi:x/y", brief, result, main], capture_output=True, text=True)
    assert refused.returncode and "lonca init --agents pi" in refused.stderr, refused.stderr
    run(script, "init", "--agents", "opencode,pi,grok,agy", repo)
    unavailable = base / "unavailable-worktree"
    git(repo, "worktree", "add", "-q", "--detach", unavailable)
    unavailable_gitdir = Path(git(unavailable, "rev-parse", "--absolute-git-dir"))
    unavailable.rename(base / "moved-worktree")
    git(repo, "config", "gc.worktreePruneExpire", "now")
    for agent, copied in (("pi:x/y", ".pi/mcp.json"), ("grok:g", ".grok/config.toml"), ("agy:a", ".agents/rules/lonca.md"),
                          ("copilot:c", None), ("opencode:o/p", ".opencode/opencode.json")):
        kind = agent.split(":")[0]
        result = home / f".cache/ai-runs/fixture/run/{kind}.result"
        run(SRC / "bin/lane", repo, "feat/" + kind, agent, brief, result, main)
        argv = json.loads((home / "terminal.json").read_bytes())
        wt = Path(json.loads(Path(str(result) + ".lane.json").read_bytes())["worktree"])
        if copied:
            assert (wt / copied).read_bytes() == (repo / copied).read_bytes() and not git(wt, "status", "--porcelain")
            check = ("import sys; sys.path.insert(0, sys.argv[1]); from lonca_registry import worktree_removal_reason; "
                     "assert worktree_removal_reason(sys.argv[2]) is None")
            run(sys.executable, "-c", check, SRC / "bin", wt)
        policy = next(arg.split("=", 1)[1] for arg in argv if arg.startswith("DEJA_POLICY_FILE="))
        assert ("--additional-mcp-config" in argv[-1] and policy in argv[-1]) == (kind == "copilot")
        if kind == "copilot":
            assert "Read ~/lonca/AGENTS.md for the project rules." in argv[-1]
        assert ("--approve" in argv[-1]) == (kind == "pi")
        assert any(arg.startswith("OPENCODE_CONFIG_DIR=") for arg in argv) == (kind == "opencode")
    assert unavailable_gitdir.is_dir(), "starting a lane pruned another checkout's metadata"
    git(repo, "config", "--unset", "gc.worktreePruneExpire")
    # A branch that tracks pi resources gets pi's own trust prompt, not --approve.
    git(sibling, "fetch", "-q", "origin")
    git(sibling, "checkout", "-q", "-b", "with-skills", "origin/" + main)
    (sibling / ".agents/skills/x").mkdir(parents=True)
    (sibling / ".agents/skills/x/SKILL.md").write_text("fixture skill")
    git(sibling, "add", ".agents/skills/x/SKILL.md")
    git(sibling, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-q", "-m", "Fixture skill")
    git(sibling, "push", "-q", "origin", "with-skills")
    result = home / ".cache/ai-runs/fixture/run/pi-skills.result"
    run(SRC / "bin/lane", repo, "feat/pi-skills", "pi:x/y", brief, result, "with-skills")
    argv = json.loads((home / "terminal.json").read_bytes())
    assert "pi --model 'x/y'" in argv[-1] and "--approve" not in argv[-1], argv[-1]
    lane_env(home, base, repo, brief, main)
    lane_resources(home, base, repo, brief, main)
    lane_routing(home, base, repo, brief, main)
    # a nearly full disk: no lane starts, and nothing is created for it
    config = home / ".config/lonca/config.toml"
    saved_config = config.read_text() if config.exists() else None
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text((saved_config or "") + "min_free_gb = 1000000000\n")
    checkouts = set((home / ".herdr/worktrees").glob("*/*"))
    full = subprocess.run([SRC / "bin/lane", repo, "feat/full", "omp:example/small", brief,
                           home / ".cache/ai-runs/fixture/run/full.result", main], capture_output=True, text=True)
    assert full.returncode == 1 and "GB free" in full.stderr and "min_free_gb" in full.stderr, full.stderr
    assert set((home / ".herdr/worktrees").glob("*/*")) == checkouts
    config.write_text(saved_config) if saved_config is not None else config.unlink()
    # Both branches can run even though their readable folder labels and initial terminal names match.
    first = json.loads((home / ".cache/ai-runs/fixture/run/fixture.result.lane.json").read_bytes())
    assert first["start_head"] == git(first["worktree"], "rev-parse", "HEAD") and first["brief"] == str(brief), first   # lonca#1552: where the lane began
    live = home / "live"
    live.mkdir()
    (live / first["name"]).write_text(first["worktree"])
    result = home / ".cache/ai-runs/fixture/run/clash.result"
    run(SRC / "bin/lane", repo, "feat-fixture", "omp:example/small", brief, result, main)
    clash_file = Path(str(result) + ".lane.json")
    clash = json.loads(clash_file.read_bytes())
    assert clash["worktree"] != first["worktree"] and clash["name"] != first["name"], clash
    assert git(clash["worktree"], "branch", "--show-current") == "feat-fixture"
    assert git(first["worktree"], "branch", "--show-current") == "feat/fixture"
    run(sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); "
        "from lonca_registry import lane_worktree; import json; from pathlib import Path; "
        "assert lane_worktree(json.loads(Path(sys.argv[2]).read_bytes()))", SRC / "bin", clash_file)
    # lonca#410: another repo's live lane holds the name: this one adds its hash; a live lane in this folder: refused
    result = home / ".cache/ai-runs/fixture/run/rerun.result"
    (live / first["name"]).write_text(str(base / "other-repo/worktree"))
    run(SRC / "bin/lane", repo, "feat/fixture", "omp:example/small", brief, result, main)
    second = json.loads(Path(str(result) + ".lane.json").read_bytes())
    assert second["name"].startswith(first["name"] + "-") and second["worktree"] == first["worktree"], second
    marker = Path(second["worktree"]) / ".lonca-lane-owner.json"
    assert json.loads(marker.read_text())["name"] == second["name"]
    assert second["branch_created"] is True
    assert not git(second["worktree"], "status", "--porcelain")
    (live / second["name"]).write_text(second["worktree"])
    again = subprocess.run([SRC / "bin/lane", repo, "feat/fixture", "omp:example/small", brief, result, main],
                           capture_output=True, text=True)
    assert again.returncode and f"{second['name']} already runs in {second['worktree']}" in again.stderr, again.stderr
    for name in (first["name"], second["name"]):
        (live / name).unlink()
    live.rmdir()
    # An existing empty folder is also somebody's path. Git itself would adopt it.
    path_command = [sys.executable, "-I", SRC / "bin/lonca_registry.py", "--branch-path", "--", repo]
    occupied = Path(run(*path_command, "feat/occupied"))
    assert Path(run(*path_command, "-leading-dash")).parent == occupied.parent
    occupied.mkdir()
    refused = subprocess.run([SRC / "bin/lane", repo, "feat/occupied", "omp:example/small", brief, result, main],
                             capture_output=True, text=True)
    assert refused.returncode and "existing worktree does not match" in refused.stderr, refused
    assert not list(occupied.iterdir())
    git(repo, "show-ref", "--verify", "refs/heads/feat/occupied", ok=False)
    # lonca#1005: the agent's confirmation is waited for; without it the lane says so. A clean leftover worktree of the
    # branch (including an old lane folder) is reused. A changed one or one outside the lane folders is refused with the fix.
    ack = home / ".cache/ai-runs/fixture/run/ack.result"
    quiet = subprocess.run([SRC / "bin/lane", repo, "feat/ack", "omp:example/small", brief, ack, main], capture_output=True, text=True)
    assert quiet.returncode == 0 and "has not confirmed reading the brief" in quiet.stderr, quiet
    # The fixture uses three waits: two for readiness, then a separate wait for acknowledgement.
    sleep = base / "bin/sleep"
    sleep.write_text('#!/bin/sh\n[ "$(cat "$HOME/readiness-checks")" -lt 3 ] || touch "$ACK_AFTER_READY"\n')
    sleep.chmod(0o755)
    try:
        near = subprocess.run([SRC / "bin/lane", repo, "feat/ack2", "omp:example/small", brief, ack, main],
                              capture_output=True, text=True,
                              env={**os.environ, "LONCA_ACK_WAIT": "1", "ACK_AFTER_READY": str(ack) + ".ack",
                                   "LONCA_HC_TIMEOUT": "bogus"})
    finally:
        sleep.unlink()
    assert near.returncode == 0 and "read the brief" in near.stdout and "not confirmed" not in near.stderr, near
    # lonca#1740: a card left alone because its board has no linked repos is told at the lane start
    kanzo = base / "bin/kanzo"
    kanzo.write_text('#!/bin/sh\n[ "$1" = export ] && echo \'{"projects":[{"slug":"bare","repos":[],"tasks":[{"key":"bare#1"}]}]}\'\n')
    kanzo.chmod(0o755)
    carded = home / "carded.brief.md"
    carded.write_text("# Lane\nCard: bare#1\n")
    try:
        told = subprocess.run([SRC / "bin/lane", repo, "feat/card", "omp:example/small", carded, home / ".cache/ai-runs/fixture/run/card.result", main],
                              capture_output=True, text=True)
    finally:
        kanzo.unlink()
    assert told.returncode == 0 and "lane: kanzo-sync: board bare has no linked repos" in told.stderr, told
    # the pr92 review: a failing kanzo-sync never ends the lane start; a hung kanzo is waited for LONCA_KANZO_WAIT seconds, then the lane goes on
    for body, wait, want, limit in (('exit 1\n', "5", "cannot read the board", 20), ('sleep 4; echo late-failure-text >&2; exit 1\n', "2", "kanzo-sync is still running after 2 s", 15)):
        kanzo.write_text('#!/bin/sh\n' + body)
        kanzo.chmod(0o755)
        started = time.time()
        try:
            r = subprocess.run([SRC / "bin/lane", repo, "feat/card-" + wait, "omp:example/small", carded, home / f".cache/ai-runs/fixture/run/card-{wait}.result", main],
                               capture_output=True, text=True, env={**os.environ, "LONCA_KANZO_WAIT": wait}, timeout=60)
        finally:
            kanzo.unlink()
        assert r.returncode == 0 and want in r.stderr and "(hc terminal" in r.stdout and time.time() - started < limit, (body, r)
    # the late failure (after the wait) still reaches the log, and no temp file stays behind
    klog = home / ".cache/ai-runs/setup/kanzo-sync.log"
    for _ in range(100):
        if "late-failure-text" in (klog.read_text() if klog.exists() else ""):
            break
        time.sleep(0.2)
    else:
        raise AssertionError("late kanzo-sync text never reached the log")
    time.sleep(0.5)
    assert not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")], list(klog.parent.iterdir())
    # lonca#1749: kanzo-sync finishing at the wait edge leaves no temp file or late marker behind
    for edge in ("0.85", "0.95", "1.05"):
        kanzo.write_text('#!/bin/sh\nsleep ' + edge + '; echo near-edge >&2; exit 1\n')
        kanzo.chmod(0o755)
        try:
            r = subprocess.run([SRC / "bin/lane", repo, "feat/edge-" + edge.replace(".", ""), "omp:example/small", carded,
                                home / f".cache/ai-runs/fixture/run/edge-{edge}.result", main],
                               capture_output=True, text=True, env={**os.environ, "LONCA_KANZO_WAIT": "1"}, timeout=60)
        finally:
            kanzo.unlink()
        assert r.returncode == 0, r
        for _ in range(40):
            if not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")]:
                break
            time.sleep(0.05)
        assert not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")], list(klog.parent.iterdir())
    # fix round 1: SIGTERM during the wait runs the waiter trap and removes its file before any cleanup
    kanzo.write_text('#!/bin/sh\nsleep 1; echo term-late-text >&2; exit 1\n')
    kanzo.chmod(0o755)
    try:
        proc = subprocess.Popen([SRC / "bin/lane", repo, "feat/term", "omp:example/small", carded,
                                 home / ".cache/ai-runs/fixture/run/term.result", main],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "LONCA_KANZO_WAIT": "30"})
        for _ in range(100):
            if list(klog.parent.glob(f"kanzo-sync.log.{proc.pid}.*")):
                break
            time.sleep(0.05)
        else:
            raise AssertionError("lane start made no waiter temp file")
        proc.terminate()
        proc.wait(timeout=10)
        assert not [p for p in klog.parent.glob(f"kanzo-sync.log.{proc.pid}.*") if p.suffix != ".o"], list(klog.parent.iterdir())   # only the waiter's mark may stay, until the job ends
        for _ in range(600):  # a deadline of 30 s, not a guess at how long a loaded runner needs
            if "term-late-text" in klog.read_text() and not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")]:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("killed waiter's kanzo-sync did not finish cleanly")
    finally:
        kanzo.unlink()
    # lonca#1786: simultaneous lane starts each read only their own kanzo-sync output (no shared lock, no shared read)
    kanzo.write_text('#!/bin/sh\nsleep 0.$(( $$ % 5 ))\necho "uniq-$$" >&2; exit 1\n')
    kanzo.chmod(0o755)
    try:
        procs = [subprocess.Popen([SRC / "bin/lane", repo, f"feat/par-{i}", "omp:example/small", carded,
                                   home / f".cache/ai-runs/fixture/run/par-{i}.result", main],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  env={**os.environ, "LONCA_KANZO_WAIT": "20"}) for i in range(6)]
        outs = [p.communicate(timeout=120) for p in procs]
    finally:
        kanzo.unlink()
    seen = []
    for p, (_, err) in zip(procs, outs):
        mine = [ln for ln in err.splitlines() if "uniq-" in ln]
        assert p.returncode == 0 and len(mine) == 1, (p.returncode, err)
        seen += mine
    assert len(set(seen)) == 6, seen
    assert not list(klog.parent.glob("kanzo-sync.log.lock*")), list(klog.parent.iterdir())
    # lonca#1786: a job killed after the waiter gave up leaves no mark behind
    kanzo.write_text('#!/bin/sh\necho "$$ $PPID" > "$HOME/kjob"\nsleep 60\n')
    kanzo.chmod(0o755)
    try:
        gave_up = subprocess.run([SRC / "bin/lane", repo, "feat/jobkill", "omp:example/small", carded,
                                  home / ".cache/ai-runs/fixture/run/jobkill.result", main],
                                 capture_output=True, text=True, env={**os.environ, "LONCA_KANZO_WAIT": "0"}, timeout=60)
        assert gave_up.returncode == 0, gave_up
        for _ in range(200):
            if (home / "kjob").exists() and (home / "kjob").read_text().strip():
                break
            time.sleep(0.05)
        else:
            raise AssertionError("kanzo stub never ran")
        stub_pid, py_pid = map(int, (home / "kjob").read_text().split())
        job_pid = int(Path(f"/proc/{py_pid}/stat").read_text().rsplit(")", 1)[1].split()[1])   # the background subshell
        os.kill(job_pid, signal.SIGTERM)   # its trap runs once the foreground command ends
        os.kill(py_pid, signal.SIGKILL)
        os.kill(stub_pid, signal.SIGKILL)
        for _ in range(200):
            if not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")]:
                break
            time.sleep(0.05)
        assert not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")], list(klog.parent.iterdir())
    finally:
        kanzo.unlink()
    # lonca#1750: a lane start killed during the wait leaves at most a stale temp file, which the next cleanup removes
    kanzo.write_text('#!/bin/sh\n: >"$HOME/kstarted"; sleep 2; echo killed-late-text >&2; exit 1\n')
    kanzo.chmod(0o755)
    try:
        proc = subprocess.Popen([SRC / "bin/lane", repo, "feat/killed", "omp:example/small", carded,
                                 home / ".cache/ai-runs/fixture/run/killed.result", main],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env={**os.environ, "LONCA_KANZO_WAIT": "30"})
        for _ in range(600):   # the job itself runs: the first kanzo-sync.log.* file is the waiter's, made before the job starts
            if (home / "kstarted").exists():
                break
            time.sleep(0.05)
        else:
            raise AssertionError("the lane start never ran kanzo-sync")
        proc.kill()
        proc.wait(timeout=10)
        for _ in range(100):
            if "killed-late-text" in klog.read_text():
                break
            time.sleep(0.05)
        else:
            raise AssertionError("killed lane's kanzo-sync never finished")
        time.sleep(0.2)
        leftovers = [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")]
        old = time.time() - 2 * 86400
        for path in leftovers:
            os.utime(path, (old, old))
        refuse_real_cache(os.environ, base)
        cleaned = subprocess.run([SRC / "bin/ai-cleanup"], capture_output=True, text=True, cwd=repo)
        assert cleaned.returncode == 0, cleaned.stderr
        assert "stale kanzo-sync temp" in cleaned.stdout, cleaned.stdout
        assert not [p for p in klog.parent.iterdir() if p.name.startswith("kanzo-sync.log.")], list(klog.parent.iterdir())
    finally:
        kanzo.unlink()
    git(repo, "branch", "feat/left", main)
    left = Path(first["worktree"]).parent / "feat-left"
    git(repo, "worktree", "add", "-q", left, "feat/left")
    reuse = subprocess.run([SRC / "bin/lane", repo, "feat/left", "omp:example/small", brief, home / ".cache/ai-runs/fixture/run/left.result", main],
                           capture_output=True, text=True)
    assert reuse.returncode == 0 and f"in {left} " in reuse.stdout, reuse
    (left / "x").write_text("changed")
    git(left, "add", "x")
    (left / "x").write_text("changed again")
    dirty = subprocess.run([SRC / "bin/lane", repo, "feat/left", "omp:example/small", brief, home / ".cache/ai-runs/fixture/run/left.result", main],
                           capture_output=True, text=True)
    assert dirty.returncode and "uncommitted changes" in dirty.stderr and "worktree remove" in dirty.stderr, dirty
    git(left, "reset", "-q"); (left / "x").unlink()
    git(repo, "worktree", "remove", left)
    outside = base / "outside-wt"
    git(repo, "worktree", "add", "-q", outside, "feat/left")
    away = subprocess.run([SRC / "bin/lane", repo, "feat/left", "omp:example/small", brief, home / ".cache/ai-runs/fixture/run/left.result", main],
                          capture_output=True, text=True)
    assert away.returncode and "outside the lane worktrees" in away.stderr and "switch" in away.stderr, away
    git(repo, "worktree", "remove", outside)
    # A read lane that fails says so in its DONE and keeps its output; one that succeeds names its report.
    fake = base / "fake-omp"
    fake.mkdir()
    for code in (3, 0):
        (fake / "omp").write_text(f"#!/bin/sh\necho answer-{code}\nexit {code}\n")
        (fake / "omp").chmod(0o755)
        result = home / f".cache/ai-runs/fixture/run/read{code}.result"
        run(SRC / "bin/lane", "--read", repo, f"read{code}", "omp:example/small", brief, result,
            env=dict(os.environ, HC_TERMINAL_ID="lead-fixture"))
        rec = json.loads(Path(str(result) + ".lane.json").read_bytes())
        owner = json.loads((Path(rec["worktree"]) / ".lonca-lane-owner.json").read_bytes())
        assert owner == {"name": rec["name"], "lead": "lead-fixture", "run_dir": str(result.parent)}
        lane_run = json.loads((home / "terminal.json").read_bytes())[-1]
        subprocess.run(["sh", "-c", lane_run], capture_output=True,
                       env=dict(os.environ, PATH=f"{fake}{os.pathsep}{os.environ['PATH']}"))
        sent = re.sub(r"\[LONCA [^\]]*\] ", "", (home / "hc-sent").read_text().splitlines()[-1])   # the sender line is tell's own
        if code:
            assert sent.startswith("lead-fixture -- DONE: [read lane fixture-read3] read lane failed (exit 3)") and not result.exists(), sent
            assert Path(str(result) + ".part").read_text() == "answer-3\n"
            assert Path(str(result) + ".failed").read_text() == "3\n"   # lane-watch reads it: no second message for the same stop
        else:
            assert sent == f"lead-fixture -- DONE: [read lane fixture-read0] answer-0 — {result}" and result.read_text() == "answer-0\n", sent
            assert not Path(str(result) + ".failed").exists()
    # A read lane on a temp copy outside Git: its own marker is the project.
    copy = base / "read-copy"
    copy.mkdir()
    (copy / ".lonca.toml").write_text('name = "fixture"')
    result = home / ".cache/ai-runs/fixture/run/copy.result"
    run(SRC / "bin/lane", "--read", copy, "copy", "omp:example/small", brief, result)
    assert "--tools read,grep,glob" in json.loads((home / "terminal.json").read_bytes())[-1]
    assert json.loads(Path(str(result) + ".lane.json").read_bytes())["worktree"] == str(copy.resolve())
    # lane --browser: a Claude lane gets the chrome-devtools MCP config, only when that file exists; others refuse.
    result = home / ".cache/ai-runs/fixture/run/browser.result"
    browser = [SRC / "bin/lane", "--browser", repo, "feat/browser", "claude:implementer", brief, result, main]
    run(*browser, ok=False)
    mcp_file = home / "lonca-local/mcp/chrome-devtools.json"
    mcp_file.parent.mkdir(parents=True, exist_ok=True)
    mcp_file.write_text("{}")
    # A clean install has no ~/.claude.json yet: the lane writes the folder trust into a new private one.
    saved = claude_mcp.read_bytes()
    for invalid in (b"", b"{", b'{"projects": []}'):
        claude_mcp.write_bytes(invalid)
        refused = subprocess.run(browser, capture_output=True, text=True)
        assert refused.returncode and "repair it before starting a Claude lane" in refused.stderr, refused
        assert "Traceback" not in refused.stderr and claude_mcp.read_bytes() == invalid, refused
    claude_mcp.unlink()
    run(*browser)
    assert json.loads(claude_mcp.read_bytes())["projects"][str(repo.resolve())]["hasTrustDialogAccepted"]
    assert claude_mcp.stat().st_mode & 0o777 == 0o600
    claude_mcp.write_bytes(saved)
    argv = json.loads((home / "terminal.json").read_bytes())
    assert '--mcp-config "$HOME/lonca-local/mcp/chrome-devtools.json"' in argv[-1]
    lane = json.loads(Path(str(result) + ".lane.json").read_bytes())
    assert "LONCA_LANE=" + lane["name"] in argv and lane["name"] != "1"
    assert "LONCA_LANE_ID=" + lane["lane_id"] in argv
    run(SRC / "bin/lane", "--browser", repo, "feat/x", "omp:a/b", brief, result, main, ok=False)
    guards = repo / ".codex/rules/lonca.rules"
    guards.write_text("")
    denied = subprocess.run([script, "status", "--lane", repo], capture_output=True, text=True)
    assert denied.returncode and "lonca init" in denied.stderr
    grok = base / "bin/grok"
    grok.write_text("""#!/usr/bin/env python3
import os, re, sys
from pathlib import Path
args = sys.argv[1:]
name = args[-1]
user = Path(os.environ["HOME"]) / ".grok/config.toml"
if args[:2] != ["mcp", "remove"]:
    sys.exit(2)
if "--scope" not in args and f"[mcp_servers.{name}]" in Path(".grok/config.toml").read_text():
    sys.exit(f"'{name}' exists in multiple scopes. Specify which one to remove")
user.write_text(re.sub(rf"(?m)^\\[mcp_servers\\.{name}(\\.env)?\\]\\n(?:(?!\\[).*\\n)*", "", user.read_text()))
""")
    grok.chmod(0o755)
    (home / ".grok/config.toml").write_text('[mcp_servers.kanzo]\ncommand = "kanzo"\nargs = ["mcp"]\nenabled = true\n')
    state.write_text("grok kanzo\n")
    run(script, "migrate", cwd=repo)
    assert "kanzo" not in (home / ".grok/config.toml").read_text() and not state.exists()
    assert "kanzo" in tomllib.loads((repo / ".grok/config.toml").read_text())["mcp_servers"]
    assert run(script, "status", "--lane", repo)
    backups = list((home / ".local/state/lonca/migration-backups").iterdir())
    assert backups
    records = [json.loads(line) for directory in backups for line in (directory / "changes.jsonl").read_text().splitlines()]
    assert any(r["path"] == str(claude_mcp) and r["removed"] == {"mcpServers": {"kanzo": standard}} for r in records)
    assert {"path": str(opencode), "removed": {"mcp": {"servers": {"kanzo": opencode_entry}}}} in records
    for name, entry in user_mcp.values():
        assert {"path": str(home / name), "removed": {"mcpServers": {"kanzo": entry}}} in records
    recorded_deny = [rule for record in records if record["path"] == str(settings)
                     for rule in record["removed"].get("permissions", {}).get("deny", [])]
    assert recorded_deny == owned
    assert any(r["path"] == str(settings) and all(r["removed"].get(k) == v for k, v in defaults.items())
               for r in records)
    assert all("global-only-fixture" not in json.dumps(r) for r in records)
    run(script, "migrate")
    assert backups == list((home / ".local/state/lonca/migration-backups").iterdir())
    owner_uninstall(dict(os.environ))
    assert not list((home / ".local/state/lonca/migration-backups").iterdir())
    assert not (explicit / ".lonca.toml").exists() and (repo / ".lonca.toml").exists()
    assert not guards.exists()
    assert all(not link.is_symlink() and target.exists() for link, target in private_links)
    assert json.loads(copilot.read_text())["trustedFolders"] == ["/personal"]
    assert not list((home / ".local/state/lonca/projects").glob("*.json"))
    assert not any(p.exists() for p in backups) and "private" in settings.read_text()
    assert not any((home / ".local/state/lonca/migration-backups").iterdir())
    assert not state.exists() and json.loads(deferred.read_bytes())["mcpServers"] == {"personal": {}}


def failed_plugin_update(base):
    """A plugin update that fails is a warning: the setup in that folder and the rest of a migration go on. A failed install stops."""
    home = base / "update-home"
    home.mkdir()
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    env = dict(os.environ, **fixture_home(home))
    script, repos = SRC / "bin/lonca", [home / "Work" / name for name in ("a", "b b", "c")]
    for repo in repos:
        repo.mkdir(parents=True)
        git(repo, "init", "-q")
        run(script, "init", repo, env=env)
    link = home / ".copilot/copilot-instructions.md"   # what the last step of a migration removes
    link.parent.mkdir(exist_ok=True)
    link.symlink_to(home / "lonca/AGENTS.md")
    (repos[1] / "update-fails").touch()
    settings = [repo / ".claude/settings.local.json" for repo in repos]

    def spoil():   # setup writes this key again
        for file in settings:
            file.write_text(json.dumps({k: v for k, v in json.loads(file.read_bytes()).items() if k != "attribution"}))

    spoil()
    r = subprocess.run([script, "migrate"], env=env, cwd=home, capture_output=True, text=True)
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert all("attribution" in json.loads(file.read_bytes()) for file in settings)
    assert not link.is_symlink()
    warning, = [line for line in r.stderr.splitlines() if line.startswith("warning:")]
    assert str(repos[1]) in warning and f"cd {shlex.quote(str(repos[1]))} && claude plugin update lonca@lonca --scope local" in warning, warning
    assert "Plugin source unavailable" in r.stderr
    spoil()
    r = subprocess.run([script, "init", repos[1]], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "warning:" in r.stderr and "attribution" in json.loads(settings[1].read_bytes()), (r.stdout, r.stderr)
    fresh = home / "fresh"
    fresh.mkdir()
    git(fresh, "init", "-q")
    (fresh / "install-fails").touch()
    run(script, "init", fresh, env=env, ok=False)


def quiet_plugin_update(base):
    """A second init updates only the folders whose plugin is older than ~/lonca, none when Claude Code reads it from there, and says so in one line."""
    home = base / "quiet-home"
    root = home / "Work/shop"
    env = dict(os.environ, **fixture_home(home))
    for name in ("api", "web"):
        (root / name).mkdir(parents=True)
        git(root / name, "init", "-q")
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    script, log = SRC / "bin/lonca", home / "plugin-updates"
    run(script, "init", root, env=env)
    assert not log.exists()   # a fresh install is current

    def again():
        log.unlink(missing_ok=True)
        said = [line for line in run(script, "init", root, env=env).splitlines() if "lugin" in line or "pdate" in line or "Restart" in line]
        return said, sorted(log.read_text().split()) if log.exists() else []
    (home / "reads-folder").touch()
    assert again() == (["plugin: read from ~/lonca, nothing to update"], [])
    (home / "reads-folder").unlink()
    said, updated = again()
    assert updated == [str(root), str(root / "api"), str(root / "web")] and len(said) == 1 and "updated in 3 folder(s)" in said[0], (said, updated)
    assert again() == (["plugin: up to date"], [])


def overlapping_hooks(base):
    home = base / "hook-home"
    home.mkdir()
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    project = home / "demo"
    project.mkdir()
    (project / ".lonca.toml").touch()
    env = dict(os.environ, **fixture_home(home), CLAUDE_ENV_FILE=str(home / "session-env"))
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    env.pop("DEJA_POLICY_FILE", None)
    env.pop("LONCA", None)
    event = json.dumps({"session_id": "fixture", "source": "startup", "cwd": str(project)})
    for order in ((env, dict(env, CLAUDE_PLUGIN_ROOT=str(SRC))), (dict(env, CLAUDE_PLUGIN_ROOT=str(SRC)), env)):
        outputs = [run(SRC / "bin/memory-context", env=e, input=event) for e in order]
        assert sum(bool(out) for out in outputs) == 1, outputs
        for e in order:
            run(SRC / "bin/deja-scope", "--session", env=e, input=event)
    assert (home / "session-env").read_text().count("export DEJA_POLICY_FILE=") == 2
    assert run(SRC / "bin/memory-context", env=env, input=event)


def off_switch(base):
    # Invoke hook entry points directly with inert input in a disposable home.
    repo = base / "hooks-test"
    repo.mkdir()
    git(repo, "init", "-q")
    env = dict(os.environ, **fixture_home(base), LONCA="0", CLAUDE_ENV_FILE=str(base / "env"))
    hook_event = json.dumps({"cwd": str(repo), "session_id": "test"})
    for program, args in (("bin/deja-scope", ["--session"]), ("bin/memory-context", []),
                          ("bin/session-tmpdir", []), ("bin/session-scope", [])):
        assert not run(SRC / program, *args, cwd=repo, env=env, input=hook_event)
    hooks = runpy.run_path(str(SRC / "bin/lonca"))["codex_hooks"]()
    (base / "lonca").symlink_to(SRC, target_is_directory=True)
    for groups in hooks["hooks"].values():
        for group in groups:
            for hook in group["hooks"]:
                assert not run("sh", "-c", hook["command"], cwd=repo, env=env, input=hook_event)
    assert not (base / "env").exists()


if __name__ == "__main__":
    lead_shell()
    with tempfile.TemporaryDirectory() as dirname:
        base = Path(dirname).resolve()
        if sys.argv[1:] == ["--smoke"]:
            print("SKIP per-project migration and full launcher fixtures (Ubuntu suite), systemd scope checks (Linux)")
            smoke(base)
            sys.exit(0)
        import tomllib

        os.environ.update(fixture_home(base))
        overlapping_hooks(base)
        off_switch(base)
        test(base)
        failed_plugin_update(base)
        quiet_plugin_update(base)
        codex_lead(base)
        other_clis(base)
        migration(base)
        direct_uninstall(base)
    print("per-project layout passed")
