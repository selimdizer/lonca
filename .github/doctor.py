#!/usr/bin/env python3
"""lonca doctor (lonca#332): a healthy and a broken installation in throwaway homes.

The healthy home is a clean clone in ~/lonca with install.sh links and timers; doctor must exit 0.
The broken home loses a link and a timer, has a dirty checkout ahead of origin/main, a project whose plugin is
older than the checkout and whose Codex hooks are missing; doctor must exit 1 and name each one with a fix.
Linux and macOS: the timer manager is stubbed (systemctl or launchctl).
"""
import itertools
import hashlib, json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]


def run(*args, cwd=None, env=None, ok=True):
    result = subprocess.run([*args], cwd=cwd, env=env, capture_output=True, text=True)
    if ok and result.returncode:
        raise AssertionError((args, result.returncode, result.stdout, result.stderr))
    return result


def fixture(home):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
               XDG_CACHE_HOME=str(home / ".cache"), XDG_DATA_HOME=str(home / ".local/share"))
    for key in ("LONCA", "LONCA_LANE", "LONCA_PROJECT", "HC_TERMINAL_ID", "CLAUDE_PLUGIN_ROOT", "DEJA_POLICY_FILE"):
        env.pop(key, None)
    return env


def stubs(home, env, claude_version=None, without=()):
    bin = home / "stubs"
    bin.mkdir()
    scripts = {
        "gh": '#!/bin/sh\necho "gh version 2.60.0 (2025-01-01)"\n',
        "hc": '#!/bin/sh\necho "hc 1.0.0"\n',
        "deja": "#!/bin/sh\nexit 0\n",
        "kanzo": '#!/bin/sh\nexit 0\n',
        "docker": '#!/bin/sh\necho "Docker version 27.0.0"\n',
        "codex": '#!/bin/sh\n[ "$1" = login ] && { echo "Logged in using ChatGPT"; exit 0; }\necho "codex-cli 1.0.0"\n',
        "omp": '#!/bin/sh\necho "omp/1.0.0"\n',
        "claude": '''#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:3] == ["auth", "status"]:
    print(json.dumps({"loggedIn": True})); sys.exit(0)
if sys.argv[1:] == ["--version"]:
    print("2.0.0 (Claude Code)"); sys.exit(0)
if sys.argv[1:3] == ["plugin", "list"]:
    print(json.dumps([{"id": "lonca@lonca", "scope": "local", "version": os.environ["FAKE_PLUGIN_VERSION"],
                       "projectPath": os.getcwd()}]))
    sys.exit(0)
sys.exit(1)
''',
    }
    env["FAKE_PLUGIN_VERSION"] = claude_version or "0.0.1"
    for name, body in scripts.items():
        if name in without:
            continue
        path = bin / name
        path.write_text(body)
        path.chmod(0o755)
    if sys.platform == "darwin":
        (bin / "launchctl").write_text('#!/bin/sh\nexit 0\n')
        (bin / "launchctl").chmod(0o755)
        (bin / "iostat").write_text('#!/bin/sh\nprintf "disk0\nsps tps msps\n10 2 30\n8 4 8.0\n"\n')
        (bin / "iostat").chmod(0o755)
    else:
        (bin / "systemctl").write_text('#!/bin/sh\n'
            'case "$*" in\n'
            '  "--user is-enabled "*) echo enabled ;;\n'
            '  *) exit 0 ;;\n'
            'esac\n')
        (bin / "systemctl").chmod(0o755)
    # only the stubs and the system dirs: a real hc/kanzo in the caller's PATH must not change what the installer skips
    system = [os.path.dirname(shutil.which(t)) for t in ("git", "python3", "sh") if shutil.which(t)]
    env["PATH"] = os.pathsep.join(dict.fromkeys([str(bin), *system, "/usr/bin", "/bin", "/usr/sbin", "/sbin"]))


def checkout(home, env):
    live = home / "lonca"
    shutil.copytree(SRC, live, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    run("git", "init", "-q", "-b", "main", str(live), env=env)
    run("git", "-C", str(live), "add", "-A", env=env)
    run("git", "-C", str(live), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qm", "fixture", env=env)
    run("git", "-C", str(live), "update-ref", "refs/remotes/origin/main", "HEAD", env=env)
    return live


def doctor(home, env, cwd=None):
    return run(str(home / "lonca/bin/lonca"), "doctor", env=env, cwd=cwd, ok=False)


def snapshot(home, live):
    registry = home / ".local/state/lonca/projects"
    return (run("git", "-C", str(live), "status", "--porcelain").stdout,
            {p.name: p.read_bytes() for p in registry.glob("*") if p.is_file()},
            {str(p.relative_to(home)): p.read_bytes() if p.is_file() else b"<dir>"
             for p in (home / ".local/state/lonca").rglob("*")})


def health(base):
    from unittest.mock import patch
    sys.path.insert(0, str(SRC / "bin"))
    import lonca_health as check

    assert check.linux_memory("MemTotal: 1000 kB\nMemAvailable: 250 kB\nSwapTotal: 20 kB\nSwapFree: 12 kB\n") == (75, 40)
    assert check.linux_memory("SwapTotal: 0 kB\nSwapFree: 0 kB\n") == (None, 0)
    mac = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\nAnonymous pages: 30.\n"
           "Pages purgeable: 1.\nPages wired down: 10.\nPages occupied by compressor: 1.\n")
    assert check.mac_memory(mac, "1638400", "total = 2.00G used = 512.00M free = 1.50G") == (40, 25)
    assert check.mac_io("disk0 disk1\nsps tps msps sps tps msps\n10 2 90 10 2 80\n0 0 0.0 8 4 5.7\n") == 5.7
    assert check.mac_io("disk0\nsps tps msps\n10 2 90\n") is None
    assert check.containers("1970-01-01 03:00:00 +0300 EET\n", 7200) == (1, 2)
    assert check.containers("Docker version 27\n", 7200) == (1, None)
    assert check.containers(None, 7200) == (None, None)
    assert check.orphans("100 1 S /opt/chromium --headless=new\n"
                         "100 1 S /opt/chromium --headless --type=renderer\n"
                         "100 1 S /opt/chrome\n"
                         "100 40 S /opt/chromium --headless\n"
                         "101 1 S /opt/chromium --headless\n"
                         "100 1 S node /tmp/chrome-devtools-mcp/build/src/index.js\n"
                         "100 1 S /bin/deja mcp\n"
                         "100 1 S node /tmp/example/index.js\n", 100) == (1, 2)
    cfg = base / "health-settings" / "lonca"
    cfg.mkdir(parents=True)
    (cfg / "config.toml").write_text('health_swap_pct = 82\nhealth_min_available_pct = true\ntmpdir = "/fixture/tmp"\n')
    with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg.parent)}):
        configured, invalid, tmpdir = check.config()
    assert configured["health_swap_pct"] == 82 and configured["health_min_available_pct"] == 10
    assert invalid == ["health_min_available_pct"] and tmpdir == "/fixture/tmp"
    with patch.object(check, "read_text", side_effect=[
        "some avg10=90.00 avg60=3.25 avg300=5.00 total=3\nfull avg10=82.00 avg60=1.25 avg300=2.00 total=1\n",
        "some avg60=11.60 total=42\n",
    ]):
        pressure = {m.setting: m.value for m in check.linux_pressure()}
    assert pressure == {"health_memory_some_pct": 3.25, "health_memory_full_pct": 1.25,
                        "health_io_some_pct": 11.60, "health_io_full_pct": None}
    with patch.dict(os.environ, {"XDG_CONFIG_HOME": str(cfg.parent)}):
        (cfg / "config.toml").write_text("health_bad_ticks = 3\nhealth_good_ticks = 1.5\n")
        configured, invalid, _ = check.config()
    assert configured["health_bad_ticks"] == 3 and configured["health_good_ticks"] == 2
    assert invalid == ["health_good_ticks"]

    state = base / "health"
    limits = {**check.LIMITS, **check.TICKS}
    # A single breach, including one interrupted by an unknown tick, stays quiet.
    # The first episode fails twice, waits 30 then 60 minutes, and sends once.
    # Two healthy readings must be consecutive, so an unavailable reading cannot re-arm.
    # A small btrfs volume can have low unallocated space with plenty of metadata headroom.
    from lonca_disk import BtrfsSpace, GIB
    for unallocated, used, expected in ((5, 40, False), (5, 90, False), (5, 91, True), (25, 98, False)):
        usage = BtrfsSpace(base, unallocated * GIB, used, 100, False)
        with patch.object(check, "_btrfs_mount", return_value=base), patch.object(
                check, "disk_space", return_value=(10 * GIB, usage)):
            readings_for_disk = [m for m in check.disks(str(base)) if "btrfs" in m.name]
        assert len(readings_for_disk) == 2, readings_for_disk
        assert [m.exceeded(limits) for m in readings_for_disk] == [expected, False], readings_for_disk
    latency = check.Metric("I/O latency (max disk)", 500, " ms", "health_io_ms")
    assert latency.exceeded(limits) is False and latency.exceeded({**limits, "health_io_ms": 250}) is True
    readings = (5, None, 5, 50, 5, 5, 5, 5, 5, 5, 5, 5, 50, 5, 50, None, 50, 50, 5, 5)
    with patch.object(check, "STATE", state), patch.object(check, "send_notice", side_effect=[False, False, True, True]) as notify:
        ticks = []
        for tick, available in enumerate(readings):
            sample = [check.Metric("RAM available", available, "%", "health_min_available_pct", low=True),
                      check.Metric("load/core (1m, 12 CPUs)", 5, "")]
            with patch.object(check, "report", return_value=("fixture sample", sample, limits)), patch.object(
                    check.time, "time", return_value=1000 + tick * 900):
                before = notify.call_count
                assert check.check() == 0
                if notify.call_count != before:
                    ticks.append(tick)
        assert ticks == [5, 7, 11, 19], ticks
        calls = [call.args for call in notify.call_args_list]
        assert calls[0] == calls[1] == calls[2] and calls[0][0] != calls[3][0], calls
        assert all(details == ["RAM available 5%"] for _, details in calls)
    lines = (state / "health.log").read_text().splitlines()
    assert len(lines) == len(readings) and sum("notice sent" in line for line in lines) == 2
    assert sum("notice pending" in line for line in lines) == 1 and "notice pending" in lines[5]
    print("host health readings and episode notices passed")


def healthy(base):
    home = base / "healthy"
    home.mkdir()
    env = fixture(home)
    stubs(home, env)
    live = checkout(home, env)
    env["FAKE_PLUGIN_VERSION"] = json.loads((live / ".claude-plugin/plugin.json").read_text())["version"]
    repo = home / "work/repo"
    (repo / ".codex").mkdir(parents=True)
    run("git", "init", "-q", str(repo), env=env)
    (repo / ".codex/hooks.json").write_text('{"hooks": {}}')
    registry = home / ".local/state/lonca/projects"
    registry.mkdir(parents=True, exist_ok=True)
    (registry / "fixture.json").write_text(json.dumps({
        "root": str(home / "work"), "agents": ["claude", "codex"],
        "repos": {str(repo): {"plugin": True, "ready": True}}}))
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    for name in ("lane", "ai-cleanup", "lonca-config", "merge-evidence", "lonca"):
        assert (home / ".local/bin" / name).is_symlink(), name
    state = home / ".local/state/lonca"; state.mkdir(parents=True, exist_ok=True)
    (state / "provider-limits.json").write_text(json.dumps({"codex": {"at": 1.8e9, "message": "usage limit reached", "lane": "demo-lane"}}))
    before = snapshot(home, live)
    result = doctor(home, env)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "No problems found." in result.stdout
    assert "claude: logged in" in result.stdout and "codex: Logged in using ChatGPT" in result.stdout, result.stdout
    assert "last limit notice for codex" in result.stdout and "demo-lane" in result.stdout and "usage limit reached" in result.stdout, result.stdout
    assert "omp: not configured or not installed" in result.stdout, result.stdout
    assert "lead_skip_permissions: off" in result.stdout, result.stdout
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    kept = config.read_bytes() if config.exists() else None
    for text, code, want in (("true", 0, "info   lead_skip_permissions: on"), ('"yes"', 1, "FAIL   lead_skip_permissions in")):
        config.write_text(f"lead_skip_permissions = {text}\n")
        got = doctor(home, env)
        assert got.returncode == code and want in got.stdout, (text, got.stdout, got.stderr)
    config.unlink() if kept is None else config.write_bytes(kept)
    for section in ("providers", "tools", "commands", "hooks", "timers", "~/lonca checkout", "plugin", "machine health"):
        assert section in result.stdout, section
    for name in ("lonca-health", "lonca-go-cache"):
        assert name in result.stdout
        if sys.platform == "darwin":
            import plistlib
            job = plistlib.loads((home / f"Library/LaunchAgents/dev.lonca.{name}.plist").read_bytes())
            assert job["StartInterval"] == 900, job
            assert str(home / ".local/share/mise/shims") in job["EnvironmentVariables"]["PATH"].split(":"), job
    assert "load/core (1m" in result.stdout and "disk root" in result.stdout and "orphan MCP servers" in result.stdout
    if sys.platform == "darwin":
        assert "I/O latency (max disk) 8 ms" in result.stdout, result.stdout
    assert "plugin " in result.stdout and str(repo) in result.stdout
    assert snapshot(home, live) == before, "doctor changed the checkout, the registry or the state folder"
    # a board a registered project uses and that links no repo is a FAIL with its fix; with a repo (or no match) it is fine
    kanzo = Path(env["PATH"].split(os.pathsep)[0]) / "kanzo"
    (home / "work/.lonca.toml").write_text('name = "work"\n')
    (registry / "fixture.json").unlink()   # a record is registered only under the hash of its root
    root = (home / "work").resolve()   # macOS: /var is a link, and a record counts only under its resolved root
    (registry / (hashlib.sha256(os.fsencode(str(root))).hexdigest() + ".json")).write_text(json.dumps({"root": str(root), "repos": {}}))
    for repos, other, bad in (([], "work", True), (["a/b"], "work", False), ([], "unrelated", False)):
        kanzo.write_text("#!/bin/sh\necho '" + json.dumps({"projects": [{"slug": other, "repos": repos}]}) + "'\n")
        result = doctor(home, env)
        assert ("kanzo board work has no linked repos" in result.stdout) == bad and (result.returncode == 1) == bad, (repos, other, result.stdout)
    kanzo.write_text("#!/bin/sh\nexit 0\n")
    (home / "work/.lonca.toml").unlink()
    for f in registry.glob("*.json"):
        f.rename(registry / "fixture.json")
    global_configs = {
        "opencode": (".config/opencode/opencode.json", '{"mcp":{"servers":{"kanzo":{"command":["kanzo","mcp"]}}}}'),
        "copilot": (".copilot/mcp-config.json", '{"mcpServers":{"kanzo":{"command":"kanzo","args":["mcp"]}}}'),
        "agy": (".gemini/config/mcp_config.json", '{"mcpServers":{"kanzo":{"command":"kanzo","args":["mcp"]}}}'),
        "grok": (".grok/config.toml", '[mcp_servers.kanzo]\ncommand = "kanzo"\nargs = ["mcp"]\n'),
        "pi": (".pi/agent/mcp.json", '{"mcpServers":{"kanzo":{"command":"kanzo","args":["mcp"]},'
                                    '"deja":{"command":"personal","args":["mcp"]}}}'),
    }
    for name, contents in global_configs.values():
        path = home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(contents)
    rules = home / ".copilot/copilot-instructions.md"
    result = doctor(home, env)
    assert result.returncode == 0, result.stdout
    assert "info   opencode still has global kanzo MCP" in result.stdout
    assert "unrecorded user entry" in result.stdout
    (state / "mcp-added").write_text("opencode kanzo\n")
    rules.symlink_to(live / "AGENTS.md")
    result = doctor(home, env)
    assert result.returncode == 1, (result.stdout, result.stderr)
    for agent, (name, contents) in global_configs.items():
        assert f"{agent} still has global kanzo MCP in {home / name}" in result.stdout, result.stdout
        assert (home / name).read_text() == contents
        (home / name).unlink()
    assert "pi still has global deja" not in result.stdout
    assert "lonca migrate --dry-run" in result.stdout and "FAIL   opencode still has global kanzo MCP" in result.stdout
    assert f"global Lonca link still installed at {rules}" in result.stdout and rules.is_symlink()
    rules.unlink()
    (state / "mcp-added").unlink()
    # a corrupt or wrong-shape provider-limits.json is information, never a traceback or a failure
    for text, expect in (("{not json", "provider-limits.json is unreadable"), ("[1, 2]", "provider-limits.json is unreadable"),
                         (json.dumps({"codex": "oops", "omp": {"at": "soon"}}), "has the wrong shape")):
        (state / "provider-limits.json").write_text(text)
        result = doctor(home, env)
        assert result.returncode == 0 and "Traceback" not in result.stdout + result.stderr and expect in result.stdout, (text, result.stdout, result.stderr)
    # the project around the caller: its allowed providers and each [routing] role's fallbacks, each spec marked with what the
    # report already knows (login, last limit notice) and never probed; a spec the project does not allow is listed and marked
    project = home / "work/routed"
    project.mkdir(parents=True)
    run("git", "init", "-q", str(project), env=env)
    marker = project / ".lonca.toml"
    marker.write_text('name = "routed"\nauto_merge = "low"\nrequired_checks = ["build"]\nhigh_paths = ["src/pay/*"]  # a comment\n'
                      'allowed_providers = ["github-copilot", "anthropic"]\n\n[lane.env]\nDATABASE_URL = "postgres://lane@db.invalid/none"\n\n'
                      '[resources.demo]\ncommands = ["gh workflow run deploy.yml"]\n\n[routing]\n'
                      'implementer = ["claude:implementer:sonnet:medium", "codex:gpt-5.2:high"]\nreviewer = ["omp:github-copilot/claude-opus-5.5"]\n')
    result = doctor(home, env, cwd=project)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "allowed providers here: github-copilot anthropic" in result.stdout, result.stdout
    routing = [line for line in result.stdout.splitlines() if "routing " in line]
    assert routing == ["info   routing implementer: claude:implementer:sonnet:medium (no known blocker), then codex:gpt-5.2:high (provider openai not allowed here)",
                       "info   routing reviewer: omp:github-copilot/claude-opus-5.5 (not configured)"], "\n".join(routing)
    marker.write_text('name = "routed"\n\n[routing]\nimplementerr = ["claude:implementer"]\n')
    result = doctor(home, env, cwd=project)
    assert result.returncode == 0 and "[routing] implementerr is not a lane role" in result.stdout and "Traceback" not in result.stdout + result.stderr, result.stdout


def weekly_macos(base):
    """The weekly macOS run is reported in a Lonca checkout only, and a gh that cannot answer is never a failure."""
    home = base / "weekly"
    (home / "stubs").mkdir(parents=True)
    env = fixture(home)
    env["PATH"] = f"{home / 'stubs'}{os.pathsep}{env['PATH']}"
    gh, asked = home / "stubs/gh", home / "asked"
    lonca, other = home / "clone", home / "other"
    for repo, origin in ((lonca, "git@github.com:selimdizer/lonca.git"), (other, "https://github.com/someone/lonca-fork.git")):
        run("git", "init", "-q", str(repo), env=env)
        run("git", "-C", str(repo), "remote", "add", "origin", origin, env=env)
    (lonca / ".github/workflows").mkdir(parents=True)
    (lonca / ".github/workflows/check.yml").write_text("on:\n  schedule:\n    - cron: 'x'\n")
    run("git", "-C", str(lonca), "add", ".github", env=env)

    def scheduled(days, *args):
        run("git", "-C", str(lonca), "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "schedule", *args,
            env={**env, "GIT_COMMITTER_DATE": f"@{int(time.time()) - days * 86400} +0000"})

    def row(days, conclusion, status="completed"):
        return {"createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400)), "conclusion": conclusion,
                "status": status, "url": f"https://example.invalid/{days}"}

    def report(cwd=lonca, body=None, rows=None, push="echo true"):
        asked.unlink(missing_ok=True)
        gh.write_text(f"#!/bin/sh\necho \"$*\" >> {shlex.quote(str(asked))}\n[ \"$1\" != api ] || {{ {push}; exit; }}\n" + (body or f"echo {shlex.quote(json.dumps(rows))}\n"))
        gh.chmod(0o755)
        r = run(sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_doctor as d; d.weekly_macos_check(); sys.exit(d.problems)",
                str(SRC / "bin"), cwd=cwd, env=env, ok=False)
        assert "Traceback" not in r.stderr, r.stderr
        return r.returncode, r.stdout

    scheduled(30)
    code, out = report(rows=[row(2, "success"), row(9, "failure")])
    assert code == 0 and "ok " in out, out
    query = asked.read_text()
    assert "--event schedule" in query and "--workflow check.yml" in query and "selimdizer/lonca" in query, query
    for conclusion in ("failure", "timed_out", "cancelled"):
        code, out = report(rows=[row(2, conclusion), row(9, "success")])
        assert code == 1 and conclusion in out and "https://example.invalid/2" in out, out
    code, out = report(rows=[row(0, "", "in_progress"), row(7, "failure")])   # the last finished one counts
    assert code == 1 and "https://example.invalid/7" in out, out
    code, out = report(rows=[row(0, "", "in_progress")])
    assert code == 0 and "FAIL" not in out, out
    for rows in ([row(9, "success")], []):
        code, out = report(rows=rows)
        assert code == 1 and "8 days" in out and "gh workflow enable" in out, out
    # every install is a clone of this repo: who cannot push to it is told, not failed
    for push in ("echo false", "exit 1", "exec sleep 60"):
        for rows, word in (([row(2, "failure")], "https://example.invalid/2"), ([], "8 days")):
            code, out = report(rows=rows, push=push)
            assert code == 0 and word in out and "FAIL" not in out and "fix:" not in out, (push, out)
    scheduled(1, "--amend")   # a schedule that is younger than 8 days may not have run yet
    code, out = report(rows=[])
    assert code == 0 and "FAIL" not in out, out
    for body in ("exit 4\n", "echo not json\n", "echo '[{}]'\n"):
        code, out = report(body=body)
        assert code == 0 and "not checked" in out, (body, out)
    started = time.time()
    code, out = report(body="exec sleep 60\n")
    assert code == 0 and "not checked" in out and time.time() - started < 15, out
    for cwd in (other, home):   # another project, no repository: gh is not even asked
        code, out = report(cwd=cwd, rows=[row(2, "failure")])
        assert code == 0 and not out and not asked.exists(), out
    gh.unlink()
    env["PATH"] = str(home / "stubs")
    (home / "stubs/git").symlink_to(shutil.which("git"))
    r = run(sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_doctor as d; d.weekly_macos_check(); sys.exit(d.problems)",
            str(SRC / "bin"), cwd=lonca, env=env)
    assert "not checked" in r.stdout, r.stdout
    print("weekly macOS run: reported in the Lonca repo only")


def broken(base):
    home = base / "broken"
    home.mkdir()
    env = fixture(home)
    stubs(home, env, "0.0.1")
    live = checkout(home, env)
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    (home / ".local/bin/lane").unlink()
    (home / ".local/bin/lane").symlink_to("/bin/true")
    (home / ".local/bin/tell").unlink()
    (home / ".local/bin/tell").write_text("not a link\n")
    (home / ".local/bin/lanes").unlink()
    (home / ".local/bin/lanes").mkdir()
    if sys.platform == "darwin":
        (home / "Library/LaunchAgents/dev.lonca.kanzo-sync.plist").unlink()
        (home / "Library/LaunchAgents/dev.lonca.lonca-health.plist").unlink()
        (home / "Library/LaunchAgents/dev.lonca.ai-cleanup.plist").write_text("not a plist")
    else:
        (home / ".config/systemd/user/kanzo-sync.timer").unlink()
        (home / ".config/systemd/user/lonca-health.timer").unlink()
        cleanup = home / ".config/systemd/user/ai-cleanup.timer"
        cleanup.unlink()
        cleanup.symlink_to("/etc/hostname")
        service = home / ".config/systemd/user/ai-cleanup.service"
        service.unlink()
        service.symlink_to("/etc/hostname")
    (live / "README.md").open("a").write("\nlocal edit\n")
    run("git", "-C", str(live), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "-qam", "local commit", env=env)
    run("git", "-C", str(live), "checkout", "-q", "--detach", "HEAD", env=env)
    (live / "AGENTS.md").open("a").write("\nanother local edit\n")
    repo = home / "work/repo"
    repo.mkdir(parents=True)
    run("git", "init", "-q", str(repo), env=env)
    registry = home / ".local/state/lonca/projects"
    registry.mkdir(parents=True, exist_ok=True)
    (registry / "fixture.json").write_text(json.dumps({
        "root": str(home / "work"), "agents": ["claude", "codex"],
        "repos": {str(repo): {"plugin": True, "ready": True}}}))
    result = doctor(home, env)
    rows = result.stdout.splitlines()
    index = next(i for i, row in enumerate(rows) if "lonca-health" in row and "not installed" in row)
    assert rows[index + 1].strip() == f"fix: {shlex.quote(str((live / 'install.sh').resolve()))} --yes --timers", rows[index:index+2]
    assert result.returncode == 1, (result.stdout, result.stderr)
    out = result.stdout
    missing_timer = ("launchd job dev.lonca.kanzo-sync is not installed" if sys.platform == "darwin"
                     else "timer kanzo-sync is not installed")
    for expected in ("command lane points to /bin/true", missing_timer,
                     "uncommitted change", "detached HEAD", "ahead of origin/main", "Codex hooks are missing",
                     "plugin 0.0.1 in ", "fix: ", "command tell at ", "is a file, not Lonca's link",
                     "command lanes at ", "is a folder, not Lonca's link"):
        assert expected in out, (expected, out)
    assert "last fetch" in out or "no fetch recorded" in out
    assert out.count("is on a detached HEAD") == 1 and "1 uncommitted change(s), is on a detached HEAD, is 1 ahead of origin/main" in out, out   # one finding
    assert "--yes --timers" in out and "rm " in out and "rm -r " in out
    if sys.platform != "darwin":
        assert "unit ai-cleanup.service points to /etc/hostname" in out, out
        assert "timer ai-cleanup points to /etc/hostname" in out, out
    assert out.count("FAIL") >= 6, out
    assert "No problems found." not in out
    lines = out.splitlines()
    repairs = [lines[i + 1].split("fix: ", 1)[1] for i, line in enumerate(lines)
               if "command tell at " in line or "command lanes at " in line]
    assert len(repairs) == 2, repairs
    for fix in repairs:
        run("sh", "-c", fix, env=env)
    after = doctor(home, env)
    assert "command tell" not in after.stdout and "command lanes" not in after.stdout, after.stdout
    (home / "stubs/claude").write_text("#!/bin/sh\necho 'unknown option --json' >&2\nexit 1\n")
    result = doctor(home, env)
    assert result.returncode == 1
    assert "claude plugin list failed in " in result.stdout, result.stdout
    assert "update Claude Code" in result.stdout
    assert "claude: auth status unsupported" in result.stdout and "unknown option --json" in result.stdout, result.stdout
    assert "is not installed in" not in result.stdout


def ahead(base):
    """A clean checkout with local commits: the printed fix moves them to a branch and doctor turns green."""
    home = base / "ahead"
    home.mkdir()
    env = fixture(home)
    stubs(home, env)
    live = checkout(home, env)
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    branches = []
    for round in (1, 2):
        run("git", "-C", str(live), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "-q", "--allow-empty", "-m", f"local commit {round}", env=env)
        result = doctor(home, env)
        assert result.returncode == 1 and "ahead of origin/main" in result.stdout, (result.stdout, result.stderr)
        out = result.stdout.splitlines()
        at = next(i for i, line in enumerate(out) if line.startswith("FAIL") and "ahead of origin/main" in line)
        fixes = [l.split("fix: ", 1)[1] for l in out[at + 1:at + 4]]
        assert "switch -C local-install-" in fixes[0] and "branch -f main" in fixes[1] and not any("push" in f for f in fixes), fixes
        branches.append(fixes[0].split("switch -C ", 1)[1].split(" ", 1)[0])
        for fix in fixes:
            run("sh", "-c", fix, env=env)
        result = doctor(home, env)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert run("git", "-C", str(live), "branch", "--show-current", env=env).stdout.strip() == "main"
    assert len(set(branches)) == 2, branches


def kanzo_less(base):
    """Without kanzo the installer skips its timers; doctor must not FAIL them and must say why."""
    home = base / "kanzo-less"
    home.mkdir()
    env = fixture(home)
    stubs(home, env, without=("kanzo",))
    live = checkout(home, env)
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    if sys.platform != "darwin":
        assert not (home / ".config/systemd/user/kanzo-sync.timer").exists()
    result = doctor(home, env)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "timer kanzo-sync skipped (needs kanzo)" in result.stdout, result.stdout
    assert "timer kanzo-sync is not installed" not in result.stdout


def spaced(base):
    """A HOME with a space: the printed fix lines still run when pasted."""
    home = base / "home with space"
    home.mkdir()
    env = fixture(home)
    stubs(home, env)
    live = checkout(home, env)
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    link = home / ".local/bin/lane"
    link.unlink()
    link.symlink_to("/bin/true")
    result = doctor(home, env)
    assert result.returncode == 1 and "command lane points to /bin/true" in result.stdout, result.stdout
    lines = result.stdout.splitlines()
    at = next(i for i, line in enumerate(lines) if "command lane points" in line)
    fix = lines[at + 1].split("fix: ", 1)[1]
    run("sh", "-c", fix, env=env)
    assert link.is_symlink() and link.resolve() == (live / "bin/lane").resolve()
    result = doctor(home, env)
    assert result.returncode == 0, (result.stdout, result.stderr)


def old_installer(base):
    """An older checkout without --list-links: the fix updates it, not clones over it."""
    home = base / "old-installer"
    home.mkdir()
    env = fixture(home)
    stubs(home, env)
    live = checkout(home, env)
    run("sh", str(live / "install.sh"), "--yes", "--timers", env=env)
    (live / "install.sh").write_text("#!/bin/sh\nexit 2\n")
    result = doctor(home, env)
    assert result.returncode == 1
    fix = next(line.split("fix: ", 1)[1] for line in result.stdout.splitlines()
               if "older than this doctor" in line)
    assert "pull --ff-only" in fix and "clone" not in fix, fix


def mixed_unknown():
    """A count that is half unknown is unknown: never 0, never fine, never a merge or a reset."""
    sys.path.insert(0, str(SRC / "bin"))
    from lonca_doctor import checkout_finding
    for ahead, behind in ((None, 0), (None, 2), (0, None), (2, None)):
        for where in ("main", "detached"):
            found = checkout_finding("L", where, "x", ahead, behind, "o" * 40, 0, "2026-01-01", "h" * 40, "m" * 40)
            assert found and "cannot compare with origin/main" in found[0] and "ahead" not in found[0] and "behind" not in found[0], found
            assert not any("merge" in f or "branch -f main" in f or " switch main" in f for f in found[1]), found


def checkout_states(base):
    """Every state of ~/lonca (where x ahead x behind x origin/main x dirty): exactly one finding, and following the
    printed remedies (and the by-hand steps they name) loses no commit and ends green."""
    home = base / "states"
    home.mkdir()
    env = fixture(home)
    stubs(home, env)
    template = checkout(home, env)
    shutil.move(str(template), str(home / "template"))
    run("git", "clone", "-q", "--bare", str(home / "template"), str(home / "remote.git"), env=env)   # what `remote add origin` points at
    real_git = shutil.which("git")
    n = 0

    def section(out):
        lines, found = out.splitlines(), []
        start = lines.index("~/lonca checkout")
        for l in lines[start + 1:]:
            if not l.startswith(("ok ", "info ", "FAIL ", " ")):
                break
            found.append(l)
        return found

    for where in ("main", "other", "detached"):
        for origin in (True, False):
            for ahead, behind in ((0, 0), (2, 0), (0, 2), (2, 2), (None, None)) if origin else ((None, None),):
                for dirty, has_main in itertools.product((False, True), (True,) if where == "main" else (True, False)):
                    n += 1
                    live = home / "lonca"
                    shutil.rmtree(live, ignore_errors=True)
                    shutil.copytree(home / "template", live, symlinks=True)
                    g = lambda *a: run("git", "-C", str(live), "-c", "user.name=T", "-c", "user.email=t@example.invalid", *a, env=env).stdout.strip()
                    commit = lambda name: (((live / name).write_text(name)), g("add", name), g("commit", "-qm", name))
                    if behind:
                        g("checkout", "-q", "-b", "tmp")
                        commit("o1"), commit("o2")
                        g("update-ref", "refs/remotes/origin/main", "tmp")
                        g("checkout", "-q", "main")
                        g("branch", "-q", "-D", "tmp")
                    if where == "other":
                        g("checkout", "-q", "-b", "feature")
                    if where == "detached":
                        if ahead and has_main:
                            commit("m1")   # local main holds a commit origin lacks
                        g("checkout", "-q", "--detach", "main" if not (ahead and has_main) else "main~1")
                    if ahead:
                        commit("a1"), commit("a2")
                    if not has_main:
                        g("branch", "-q", "-D", "main")   # a checkout that never had (or lost) a local main
                    if dirty:
                        (live / "AGENTS.md").open("a").write("\nlocal edit\n")
                    if not origin:
                        g("update-ref", "-d", "refs/remotes/origin/main")
                    unknown = origin and ahead is None
                    if unknown:
                        (home / "stubs/git").write_text(f'#!/bin/sh\ncase "$*" in *rev-list*) exit 128 ;; esac\nexec {real_git} "$@"\n')
                        (home / "stubs/git").chmod(0o755)
                    before = set(g("log", "--all", "--format=%H").split())
                    label = (where, ahead, behind, origin, dirty, has_main)
                    # the expectation comes from the state just built, not from doctor
                    clean = where == "main" and origin and ahead == 0 and behind == 0 and not dirty
                    expect = [word for word, wanted in (("detached HEAD", where == "detached"), ("not main", where == "other"),
                                                        ("uncommitted", dirty), ("no origin/main", not origin),
                                                        ("cannot compare", origin and ahead is None),
                                                        ("ahead of origin/main", origin and bool(ahead)),
                                                        ("behind origin/main", origin and bool(behind) and not ahead)) if wanted]
                    first = True
                    for _ in range(6):
                        out = run(str(live / "bin/lonca"), "doctor", env=env, ok=False).stdout
                        found = section(out)
                        if first:
                            first = False
                            fails = [l for l in found if l.startswith("FAIL")]
                            assert bool(fails) == (not clean), (label, found)
                            assert all(word in fails[0] for word in expect) if fails else not expect, (label, expect, found)
                        if len([l for l in found if l.startswith("FAIL")]) == 0:
                            assert any("is clean, on main and equal to origin/main" in l for l in found), (label, found)
                            break
                        assert len([l for l in found if l.startswith("FAIL")]) == 1, (label, found)
                        for l in found[[i for i, x in enumerate(found) if x.startswith("FAIL")][0] + 1:]:
                            l = l.strip()
                            if l.startswith("fix: "):
                                r = run("sh", "-c", l[5:].replace("https://github.com/selimdizer/lonca", str(home / "remote.git")), env=env, ok=False)
                                assert r.returncode == 0, (label, l, r.stderr)
                            elif "uncommitted" in found[[i for i, x in enumerate(found) if x.startswith("FAIL")][0]] and l.startswith("by hand: commit"):
                                g("add", "-A"), g("commit", "-qm", "wip")
                            elif l.startswith("by hand: find out why"):
                                (home / "stubs/git").unlink()   # the by-hand fix of the unreadable count
                            else:
                                raise AssertionError((label, l))
                    else:
                        raise AssertionError((label, "doctor did not turn green in 6 rounds", found))
                    (home / "stubs/git").unlink(missing_ok=True)
                    after = set(g("log", "--all", "--format=%H").split())
                    assert before <= after, (label, before - after)
    print(f"checkout states: {n} combinations")


if __name__ == "__main__":
    base = Path(tempfile.mkdtemp(prefix="lonca-doctor-")).resolve()
    try:
        health(base)
        healthy(base)
        weekly_macos(base)
        broken(base)
        ahead(base)
        mixed_unknown()
        if sys.platform == "darwin":   # git-only logic, and 60 states do not fit the macOS smoke job's 5 minutes
            print("SKIP checkout states (the Linux check runs them)")
        else:
            checkout_states(base)
        kanzo_less(base)
        spaced(base)
        old_installer(base)
    finally:
        shutil.rmtree(base)
    print(f"doctor passed on {sys.platform}")
