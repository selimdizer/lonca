#!/usr/bin/env python3
"""The 12 Dec survey's small fixes (lonca#1556): `kanzo-sync set` takes the card's Kanzo slug, not the Lonca project
name; memory-context follows the group the memory index assigns to the folder; `bin/rmtemp` removes only a directory it
is allowed to remove; a project's `lane_memory_max` reaches the lane's systemd scope."""
import hashlib, json, os, select, shutil, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from fixture_home import outside_temp_command, temporary_home

SRC = Path(__file__).resolve().parents[1]


def fixture_env(home):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
               XDG_CACHE_HOME=str(home / ".cache"))
    for k in ("LONCA", "LONCA_LANE", "LONCA_PROJECT", "CLAUDE_ENV_FILE", "CLAUDE_PLUGIN_ROOT"):
        env.pop(k, None)
    return env


def run(*args, cwd=None, env=None, ok=True, input=None):
    r = subprocess.run(args, cwd=cwd, env=env, input=input, capture_output=True, text=True)
    if ok and r.returncode:
        raise AssertionError(f"{args} failed ({r.returncode}): {r.stderr}")
    return r


KANZO = r'''#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:2] == ["export"]:
    override = os.path.join(os.environ["HOME"], "export-override")
    if os.path.exists(override):
        sys.stdout.write(open(override).read())
        sys.exit(int(os.environ.get("EXPORT_EXIT", "0")))
    print(json.dumps({"projects": [{"slug": "dhl", "repos": ["DHL/Form"], "tasks": [{"key": "dhl#12"}, {"key": "dhl#13"}]}, {"slug": "other", "repos": ["o/o"], "tasks": [{"key": "other#1"}]}, {"slug": "bare", "repos": [], "tasks": [{"key": "bare#1"}, {"key": "bare#2"}]}]}))
    sys.exit(0)
if sys.argv[1:2] != ["mcp"]:
    sys.exit(2)
for line in sys.stdin:
    message = json.loads(line)
    if "id" not in message:
        continue
    if message.get("method") == "initialize":
        result = {"result": {"protocolVersion": "2025-06-18", "capabilities": {},
                             "serverInfo": {"name": "kanzo", "version": "0"}}}
    else:
        args = message["params"]["arguments"]
        with open(os.path.join(os.environ["HOME"], "kanzo-calls"), "a") as calls:
            calls.write(json.dumps(args) + "\n")
        if args.get("id") in ("dhl#12", "bare#1", "dhl#13", "loc#1"):
            result = {"result": {"content": [{"type": "text", "text": "ok"}]}}
        else:
            result = {"result": {"content": [{"type": "text", "text": "no such task"}], "isError": True}}
    print(json.dumps({"jsonrpc": "2.0", "id": message["id"], **result}), flush=True)
'''


def project(home, group, name=None, marker=".lonca.toml"):
    """A registered Lonca project whose marker (name defaults to its folder) is `group/name`."""
    root = home / "Work" / group / (name or group)
    root.mkdir(parents=True)
    (root / marker).write_text(f'name = "{name}"\n' if name else "")
    registry = home / ".local/state/lonca/projects"
    registry.mkdir(parents=True, exist_ok=True)
    (registry / (hashlib.sha256(os.fsencode(str(root))).hexdigest() + ".json")).write_text(
        json.dumps({"root": str(root), "repos": {}}))
    return root


def stubs(home, names):
    folder = home / "stubs"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in names.items():
        (folder / name).write_text(text)
        (folder / name).chmod(0o755)
    return folder


def kanzo_set(home):
    """The brief names the card's Kanzo slug (dhl#12); the folder's Lonca project may have another name."""
    project(home, "DHL/x-digital-form")   # Lonca project "x-digital-form", board project "dhl"
    folder = stubs(home, {"kanzo": KANZO, "gh": "#!/bin/sh\nexit 0\n"})
    env = fixture_env(home)
    env["PATH"] = f"{folder}{os.pathsep}{env['PATH']}"
    script = SRC / "bin/kanzo-sync"
    repo = home / "lane-repo"
    run("git", "init", "-q", str(repo), env=env)
    run("git", "-C", str(repo), "remote", "add", "origin", "git@github.com:dhl/form.git", env=env)   # the board links DHL/Form
    calls = home / "kanzo-calls"
    r = run(script, "set", "dhl#12", "doing", str(repo), env=env, ok=False)
    assert r.returncode == 0, r.stderr
    assert [json.loads(line) for line in calls.read_text().splitlines()] == [{"id": "dhl#12", "status": "doing"}]
    r = run(script, "set", "dhl#99", "doing", str(repo), env=env, ok=False)
    assert r.returncode and "dhl#99 left alone: no such card" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = run(script, "set", "dhl#12", env=env, ok=False)
    assert r.returncode and "usage: kanzo-sync set" in r.stderr, r.stderr
    # another project's card, and a checkout with no origin, stay untouched with one line
    before = calls.read_text()
    for card, where in (("other#1", repo), ("dhl#12", home)):
        r = run(script, "set", card, "doing", str(where), env=env, ok=False)
        assert r.returncode == 0 and f"{card} left alone" in r.stdout, (r.stdout, r.stderr)
    assert calls.read_text() == before
    # a board with no linked repos is refused (one line per board); several cards share one board read; each is judged alone
    r = run(script, "set-all", "doing", str(repo), "dhl#12", "bare#1", "bare#2", "other#1", "dhl#13", env=env, ok=False)
    assert r.returncode == 0 and "other#1 left alone" in r.stdout and r.stdout.count("board bare has no linked repos") == 1, (r.stdout, r.stderr)
    assert [json.loads(l)["id"] for l in calls.read_text().splitlines()[len(before.splitlines()):]] == ["dhl#12", "dhl#13"]
    # a path origin matches the board's path entry by resolved path
    local = home / "local-origin"
    run("git", "init", "-q", str(local), env=env)
    run("git", "-C", str(local), "remote", "add", "origin", str(home / "src/../src-repo"), env=env)
    (home / "export-override").write_text(json.dumps({"projects": [{"slug": "loc", "repos": [str(home / "src-repo")], "tasks": [{"key": "loc#1"}]}]}))
    r = run(script, "set", "loc#1", "doing", str(local), env=env, ok=False)
    assert r.returncode == 0 and "left alone" not in r.stdout, (r.stdout, r.stderr)
    # an unreadable board is one line on stderr and a non-zero exit, never a traceback
    for text, code in (("", "0"), ("not json", "0"), ('{"projects": 3}', "0"), ("", "1")):
        (home / "export-override").write_text(text)
        r = run(script, "set", "dhl#12", "doing", str(repo), env={**env, "EXPORT_EXIT": code}, ok=False)
        assert r.returncode and "cannot read the board" in r.stderr and "Traceback" not in r.stderr, (text, r.stderr)
    (home / "export-override").unlink()


def memory_group(home):
    """The memory index may give a folder's notes to another group (DHL's repos share the dhl group)."""
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    repository = home / "Work/DHL/x-digital-form"
    repository.mkdir(parents=True)
    (repository / ".lonca.toml").write_text("")   # name: the folder's
    memory = home / "ai-memory"
    (memory / "dhl").mkdir(parents=True)
    (memory / "dhl/INDEX.md").write_text("# DHL memory index\nnotes\n")
    (memory / "MEMORY.md").write_text(
        "# Memory index\n\n## DHL\n- 24 notes; index `dhl/INDEX.md` (loaded automatically in ~/Work/DHL/** sessions "
        "and their lane worktrees; read it first there).\n")
    env = fixture_env(home)
    event = json.dumps({"cwd": str(repository), "session_id": "fix"})
    r = run(SRC / "bin/memory-context", env=env, input=event)
    assert "DHL memory index" in r.stdout and "no memory group" not in r.stdout, r.stdout
    # its own group wins when the index gives it one
    (memory / "x-digital-form").mkdir()
    (memory / "x-digital-form/INDEX.md").write_text("# X memory index\n")
    r = run(SRC / "bin/memory-context", env=env, input=event)
    assert "X memory index" in r.stdout and "DHL" not in r.stdout, r.stdout
    # no group and no claim: the message still names the project's own group
    (memory / "x-digital-form/INDEX.md").unlink()
    (memory / "x-digital-form").rmdir()
    (memory / "dhl/INDEX.md").unlink()
    (memory / "dhl").rmdir()
    r = run(SRC / "bin/memory-context", env=env, input=event)
    assert "has no memory group yet" in r.stdout and "x-digital-form" in r.stdout, r.stdout
    # two groups claiming the same folder: a warning names both and the alphabetical winner is loaded
    (memory / "dhl").mkdir()
    (memory / "dhl/INDEX.md").write_text("# DHL memory index\n")
    (memory / "other").mkdir()
    (memory / "other/INDEX.md").write_text("# other memory index\n")
    lines = (memory / "MEMORY.md").read_text()
    (memory / "MEMORY.md").write_text(lines + "- 1 note; index `other/INDEX.md` (loaded automatically in ~/Work/DHL/** sessions).\n")
    r = run(SRC / "bin/memory-context", env=env, input=event)
    assert "claimed by groups dhl, other" in r.stdout and "using dhl" in r.stdout, r.stdout
    assert "DHL memory index" in r.stdout and "other memory index" not in r.stdout, r.stdout


def rmtemp(home):
    """`bin/rmtemp` removes a directory only when it is a temp, ours, no mount point and unused, and only where
    ai-cleanup may sweep: a cache folder is not a deletion target except Lonca's own tmpdir."""
    with temporary_home() as fixture:
        outside_root = Path(fixture).resolve()
        temp = outside_root / "cache"
        tmpdir = temp / "lonca/tmp"
        tmpdir.mkdir(parents=True)
        config = home / ".config/lonca"
        config.mkdir(parents=True)
        (config / "config.toml").write_text(f'tmpdir = "{tmpdir}"\n')
        env = dict(fixture_env(home), XDG_CACHE_HOME=str(temp))
        doomed = tmpdir / "lane-rm"
        doomed.mkdir()
        (doomed / "file").write_text("x")
        r = run(SRC / "bin/rmtemp", str(doomed), env=env, ok=False)   # no .lonca-tmpdir marker: ai-cleanup would not sweep it
        assert r.returncode and ".lonca-tmpdir" in r.stderr and doomed.is_dir(), r.stderr
        (tmpdir / ".lonca-tmpdir").touch()
        r = run(SRC / "bin/rmtemp", str(doomed), env=env, ok=False)
        assert r.returncode == 0 and not doomed.exists(), r.stderr
        outside = outside_root / "keep"
        outside.mkdir()
        r = run(*outside_temp_command(outside_root, SRC / "bin/rmtemp", outside), env=env, ok=False)
        assert r.returncode and "not under a temp root" in r.stderr and outside.is_dir(), r.stderr
        r = run(SRC / "bin/rmtemp", str(temp), env=env, ok=False)   # the root itself is not strictly inside it
        assert r.returncode and temp.is_dir(), r.stderr
        (temp / "some-state").mkdir()
        r = run(SRC / "bin/rmtemp", str(temp / "some-state"), env=env, ok=False)   # cache folder, not Lonca's tmpdir
        assert r.returncode and "cache folder" in r.stderr and (temp / "some-state").is_dir(), r.stderr
        runs = home / ".cache/ai-runs/run1"
        runs.mkdir(parents=True)
        r = run(SRC / "bin/rmtemp", str(runs), env=env, ok=False)   # ai-cleanup's protected run records
        assert r.returncode and "ai-cleanup would not sweep it" in r.stderr and runs.is_dir(), r.stderr
        target = outside_root / "target"
        target.mkdir()
        (tmpdir / "link").symlink_to(target)
        for given in (tmpdir / "link", Path(str(tmpdir / "link") + "/")):
            r = run(SRC / "bin/rmtemp", str(given), env=env, ok=False)
            assert r.returncode and "symlink" in r.stderr and target.is_dir(), (given, r.stderr)
        assert (tmpdir / "link").is_symlink()
        real = tmpdir / "real"
        (real / "sub").mkdir(parents=True)
        (tmpdir / "dirlink").symlink_to(real)
        r = run(SRC / "bin/rmtemp", str(tmpdir / "dirlink/sub"), env=env, ok=False)
        assert r.returncode and "symlink on the way" in r.stderr and (real / "sub").is_dir(), r.stderr
        (tmpdir / "parent").mkdir()
        r = run(SRC / "bin/rmtemp", str(tmpdir / "parent/.."), env=env, ok=False)   # not a literal path
        assert r.returncode and "literal path" in r.stderr and (tmpdir / "parent").is_dir(), r.stderr
        plain = tmpdir / "file.txt"
        plain.write_text("x")
        r = run(SRC / "bin/rmtemp", str(plain), env=env, ok=False)
        assert r.returncode and plain.is_file(), r.stderr
        busy = tmpdir / "busy"
        busy.mkdir()
        holder = subprocess.Popen([sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read()"],
                                  cwd=busy, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            assert select.select([holder.stdout], [], [], 10)[0] and holder.stdout.readline().strip() == "ready"
            r = run(SRC / "bin/rmtemp", str(busy), env=env, ok=False)
            assert r.returncode and "process uses it" in r.stderr and busy.is_dir(), r.stderr
        finally:
            holder.stdin.close()
            holder.wait(timeout=10)
            holder.stdout.close()


def fallback_home(home):
    with patch("fixture_home.getpwuid", side_effect=KeyError):
        rmtemp(home)
    fallback = tempfile.TemporaryDirectory(dir=home)
    with patch("fixture_home.getpwuid", return_value=SimpleNamespace(pw_dir=str(home))), \
         patch("fixture_home.tempfile.TemporaryDirectory", side_effect=[PermissionError(), fallback]), \
         temporary_home() as fixture:
        assert Path(fixture).parent == home


def claude_context_window(home):
    """lonca#1960: `lonca-project --context-window` gives 400000 unless the marker sets an integer of at least 100000."""
    root = home / "proj"
    root.mkdir()
    marker = root / ".lonca.toml"
    env = fixture_env(home)
    fallback = ("import runpy, sys; sys.modules['tomllib'] = None; sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")   # Python < 3.11 reads the key by hand
    def window(old=False):
        flags = ("--context-window", root)
        return run(sys.executable, "-c", fallback, SRC / "bin/lonca-project", *flags, env=env, ok=False) if old else \
            run(SRC / "bin/lonca-project", *flags, env=env, ok=False)
    def window_outside():
        bare = home / "bare"
        bare.mkdir(exist_ok=True)
        return run(SRC / "bin/lonca-project", "--context-window", bare, env=env, ok=False)
    for old in (False, True):
        marker.write_text('name = "p"\n')
        assert window(old).stdout.strip() == "400000"
        marker.write_text('name = "p"\nclaude_context_window = 250000  # tokens\n')
        assert window(old).stdout.strip() == "250000"
        for text, want in (("400_000", "400000"), ("+250000", "250000"), ("0", "")):   # as tomllib: underscores and a sign are integers; 0 sets nothing
            marker.write_text(f'name = "p"\nclaude_context_window = {text}\n')
            r = window(old)
            assert r.returncode == 0 and r.stdout.strip() == want, (old, text, r.stdout, r.stderr)
        assert window_outside().returncode == 0 and not window_outside().stdout   # no marker: no output, exit 0 like --memory-max
        for bad in ("99999", '"400k"', "true", "1.5e5", "0400", "400__000", "400_", "_400"):
            marker.write_text(f'name = "p"\nclaude_context_window = {bad}\n')
            r = window(old)
            assert r.returncode and "claude_context_window" in r.stderr and "Traceback" not in r.stderr, (old, bad, r.stderr)
    print("claude_context_window: default, override and refusals read")


def force_with_lease(home):
    """lonca#358: `lonca-project --force-with-lease` prints true only for the boolean; off without the key or a marker."""
    root = home / "proj"
    root.mkdir()
    env = fixture_env(home)
    fallback = ("import runpy, sys; sys.modules['tomllib'] = None; sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")   # Python < 3.11 reads the key by hand
    for start in ((), (sys.executable, "-c", fallback)):
        def read():
            return run(*start, SRC / "bin/lonca-project", "--force-with-lease", root, env=env, ok=False)
        (root / ".lonca.toml").unlink(missing_ok=True)
        assert read().returncode == 0 and not read().stdout
        for text, want in (("", ""), ("allow_force_with_lease = false", ""), ("allow_force_with_lease = true  # amend", "true"),
                           ("[lane]\nallow_force_with_lease = true", "")):
            (root / ".lonca.toml").write_text(f'name = "p"\n{text}\n')
            r = read()
            assert r.returncode == 0 and r.stdout.strip() == want, (start, text, r.stdout, r.stderr)
        for bad in ('"true"', "1"):
            (root / ".lonca.toml").write_text(f'name = "p"\nallow_force_with_lease = {bad}\n')
            r = read()
            assert r.returncode and "true or false" in r.stderr and "Traceback" not in r.stderr, (start, bad, r.stderr)
    print("allow_force_with_lease: off by default, on only for true")


def lane_memory_max(home):
    """`lonca-project --memory-max` reads the marker's cap and refuses a typo instead of silently using 16G."""
    root = home / "proj"
    root.mkdir()
    marker = root / ".lonca.toml"
    marker.write_text('name = "p"\n')
    env = fixture_env(home)
    r = run(SRC / "bin/lonca-project", "--memory-max", root, env=env)
    assert r.returncode == 0 and not r.stdout, (r.stdout, r.stderr)
    marker.write_text('name = "p"\nlane_memory_max = "8G"\n')
    assert run(SRC / "bin/lonca-project", "--memory-max", root, env=env).stdout.strip() == "8G"
    for bad in ("8GB", "0", "-1G", "800 M"):
        marker.write_text(f'name = "p"\nlane_memory_max = "{bad}"\n')
        r = run(SRC / "bin/lonca-project", "--memory-max", root, env=env, ok=False)
        assert r.returncode and "lane_memory_max" in r.stderr and "Traceback" not in r.stderr, (bad, r.stderr)
    marker.write_text('name = "p"\nlane_memory_max = 8\n')
    r = run(SRC / "bin/lonca-project", "--memory-max", root, env=env, ok=False)
    assert r.returncode and "lane_memory_max" in r.stderr, r.stderr
    # Python < 3.11 has no tomllib: a bare value must still be an error, a quoted one still read
    fallback = ("import runpy, sys; sys.modules['tomllib'] = None; sys.argv = sys.argv[1:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
    def old_python(*flags):
        return run(sys.executable, "-c", fallback, SRC / "bin/lonca-project", *flags, root, env=env, ok=False)
    r = old_python("--memory-max")
    assert r.returncode and "lane_memory_max" in r.stderr and "Traceback" not in r.stderr, r.stderr
    marker.write_text('name = "p"\nlane_memory_max = "8G"\n')
    r = old_python("--memory-max")
    assert r.returncode == 0 and r.stdout.strip() == "8G", (r.stdout, r.stderr)
    marker.write_text('name = "p"\n[lane]\nlane_memory_max = 8\n')
    for r in (run(SRC / "bin/lonca-project", "--memory-max", root, env=env, ok=False), old_python("--memory-max")):
        assert r.returncode == 0 and not r.stdout and not r.stderr, r
    for quoted in ('"a#b"', "'a#b'"):
        marker.write_text(f"name = {quoted}  # x\n")
        r = old_python()
        assert r.returncode == 0 and r.stdout.strip() == f"a#b\t{root}", r
    marker.write_text('name = "a\\"b"\n')   # an escaped quote is read, not dropped
    r = old_python()
    assert r.returncode == 0 and r.stdout.strip() == f'a"b\t{root}', r
    marker.write_text('name = """a\nb"""\n')   # a multi-line string is refused, not read as the folder name
    r = old_python()
    assert r.returncode and "name" in r.stderr and "single-line" in r.stderr and "Traceback" not in r.stderr, r


def old_python_config(home):
    """lonca-config reads the same values without tomllib (Python < 3.11): only a bare true/false is a boolean, and only a table ends the top level."""
    env = fixture_env(home)
    config = Path(env["XDG_CONFIG_HOME"]) / "lonca/config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    fallback = ("import runpy, sys; sys.modules['tomllib'] = None; sys.path.insert(0, sys.argv[1]); sys.argv = sys.argv[2:]; "
                "runpy.run_path(sys.argv[0], run_name='__main__')")
    def read(text):
        config.write_text(text)
        return run(sys.executable, "-c", fallback, SRC / "bin", SRC / "bin/lonca-config", "tmpdir", "none", env=env, ok=False)
    for text, want in (('tmpdir = "/x/untrue"', "/x/untrue"), ("tmpdir = '/false/true'  # true", "/false/true"), ('tmpdir = ["/a/true", "b"]', "/a/true\nb"),
                       ("tmpdir = true", "true"), ("tmpdir = false # x", "false"), ('[t]\ntmpdir = "/x"', "none"),
                       ('other = [\n  ["a", "]"], # ]\n  ["b"]\n]\ntmpdir = "/x"', "/x"), ('other = [\n["b"]\n]\n["t"]\ntmpdir = "/x"', "none"),
                       ('other = [ # [\n[1],\n]\n[[t]]\ntmpdir = "/x"', "none")):
        r = read(text + "\n")
        assert r.returncode == 0 and r.stdout.strip() == want, (text, r.stdout, r.stderr)
    # what this reader cannot follow is refused, never silently skipped
    for text in ('notes = """\n[t]\n"""\ntmpdir = "/x"', 'other = [\n"""]""",\n]\ntmpdir = "/x"', "tmpdir = True"):
        r = read(text + "\n")
        assert r.returncode and "invalid TOML" in r.stderr and "Traceback" not in r.stderr, (text, r.stdout, r.stderr)


def claude_settings(home):
    """`lonca-project --claude-agent` names a malformed or null settings file instead of a traceback."""
    root = home / "proj"
    (root / ".claude").mkdir(parents=True)
    (root / ".lonca.toml").write_text('name = "p"\n')
    env = fixture_env(home)
    for text in ("{", "null", "[]", '{"enabledPlugins": null}'):
        (root / ".claude/settings.local.json").write_text(text)
        r = run(SRC / "bin/lonca-project", "--claude-agent", "lead", root, env=env, ok=False)
        assert r.returncode == 2 and "settings.local.json" in r.stderr and "Traceback" not in r.stderr, (text, r.stderr)


def detached_status(home):
    """A detached shell dying before it writes its status makes the harness fail immediately."""
    fixture = home / "lead-test.py"
    fixture.write_text("""import os, signal, sys
sys.path.insert(0, sys.argv[1])
import lead_shell
lead_shell.agent_session = lambda: "a test"
lead_shell.lead_shell()
os.kill(os.getppid(), signal.SIGKILL)
""")
    env = fixture_env(home)
    env.pop("LONCA_LEAD_SHELL", None)
    r = subprocess.run([sys.executable, fixture, SRC / ".github"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 1 and "detached test shell exited without its status" in r.stderr, r


# rmtemp fixtures need a known system temp root, not the calling lane's own TMPDIR.
base = Path(tempfile.mkdtemp(dir="/tmp")).resolve()
try:
    for t in (kanzo_set, memory_group, rmtemp, fallback_home, claude_context_window, force_with_lease, lane_memory_max, old_python_config, claude_settings, detached_status):
        home = base / t.__name__
        home.mkdir()
        t(home)
        print("ok", t.__name__)
finally:
    shutil.rmtree(base)
