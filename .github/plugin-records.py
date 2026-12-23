#!/usr/bin/env python3
"""Claude's plugin records (installed_plugins.json) of folders that are gone: `lonca prune-plugins`, and each worktree removal drops its own.
Everything runs in a throwaway HOME."""
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from fixture_home import temporary_home
from lead_shell import lead_shell

SRC = Path(__file__).resolve().parent.parent


def main(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "LONCA", "GIT_"))}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), LONCA_PLUGIN_LOCK_WAIT="1")
    plugins = home / ".claude/plugins"
    file, lock = plugins / "installed_plugins.json", plugins / "installed_plugins.json.lock"
    here, gone, sibling = home / "here", home / "gone", home / "gone-not"
    plugins.mkdir(parents=True)
    here.mkdir()
    sibling.mkdir()

    def record(path, version="1.0.0", scope="local"):
        return {"scope": scope, "version": version, "installPath": str(plugins / "cache/m/p" / version), **({"projectPath": str(path)} if path else {})}

    kept = [record(None, scope="user"), record(here), record(sibling)]
    full = {"version": 2, "plugins": {"p@m": [*kept, record(gone), record(gone / "sub")], "é@m": [record(gone)]}, "later": {"key": 1}}

    def reset(data=full):
        for f in plugins.iterdir():
            f.rmdir() if f.is_dir() else f.unlink()
        file.write_text(json.dumps(data, indent=2, ensure_ascii=False))
        file.chmod(0o640)

    def lonca(*args, **extra):
        return subprocess.run([sys.executable, SRC / "bin/lonca", "prune-plugins", *args], env={**env, **extra}, cwd=home, capture_output=True, text=True)

    def forget(path):
        return subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_plugins; print(lonca_plugins.forget(sys.argv[2]) or '')",
                               SRC / "bin", path], env=env, capture_output=True, text=True, check=True).stdout.strip()

    read = lambda: json.loads(file.read_text())

    # no file: nothing to do, nothing created
    r = lonca()
    assert r.returncode == 0 and "no plugin records" in r.stdout and not list(plugins.iterdir()), (r.stdout, r.stderr)
    assert forget(gone) == "" and not list(plugins.iterdir())

    # a dry run names the folders and changes nothing
    reset()
    before = file.read_bytes()
    r = lonca("--dry-run")
    assert r.returncode == 0 and "would remove 3 " in r.stdout and str(gone) in r.stdout and str(here) not in r.stdout, r.stdout
    assert file.read_bytes() == before and [f.name for f in plugins.iterdir()] == [file.name]

    # the prune: only records whose folder is gone; the rest of the file as it was, a backup of the old one, no lock or temp file left
    r = lonca()
    assert r.returncode == 0 and "removed 3 " in r.stdout, (r.stdout, r.stderr)
    assert read() == {"version": 2, "plugins": {"p@m": kept}, "later": {"key": 1}}, read()
    assert file.stat().st_mode & 0o777 == 0o640
    backup, = [f for f in plugins.iterdir() if f != file]
    assert backup.read_bytes() == before and str(backup) in r.stdout, r.stdout
    r = lonca()   # again: nothing left, no second backup
    assert r.returncode == 0 and "no plugin records" in r.stdout and len(list(plugins.iterdir())) == 2, r.stdout

    # one removed worktree: its records and those below it, not other gone folders and not a sibling whose name starts the same
    reset({"version": 2, "plugins": {"p@m": [*kept, record(gone), record(gone / "sub"), record(home / "other")]}})
    assert "dropped 2 " in forget(gone)
    assert read()["plugins"]["p@m"] == [*kept, record(home / "other")], read()
    assert forget(here) == "" and record(here) in read()["plugins"]["p@m"]   # a folder that is still there keeps its record

    # a lock Claude holds is respected: nothing changes, and the prune says so
    reset()
    lock.mkdir()
    r = lonca()
    assert r.returncode == 1 and "lock" in r.stderr and "Traceback" not in r.stderr and lock.is_dir() and file.read_bytes() == before, (r.stdout, r.stderr)
    assert "kept" in forget(gone) and file.read_bytes() == before
    lock.rmdir()

    # a holder that was killed blocks nobody for good: like Claude, a lock folder untouched for 10 s is taken over
    holder = subprocess.Popen([sys.executable, "-c", "import sys, time; sys.path.insert(0, sys.argv[1]); import lonca_plugins as p\n"
                               "with p.claude_lock(p.records_file()): print('held', flush=True); time.sleep(60)", SRC / "bin"],
                              env=env, stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline() == "held\n"
    holder.kill()
    holder.wait()
    holder.stdout.close()
    assert lock.is_dir()   # nothing released it
    r = lonca()
    assert r.returncode == 1 and lock.is_dir() and file.read_bytes() == before, (r.stdout, r.stderr)   # too young to tell from a live one
    aged = time.time() - 9
    os.utime(lock, (aged, aged))
    r = lonca(LONCA_PLUGIN_LOCK_WAIT="5")   # turns 10 s old while the prune waits
    assert r.returncode == 0 and "removed 3 " in r.stdout and not lock.exists(), (r.stdout, r.stderr)

    # another process takes the stale lock over just before we act on it: its fresh lock stays and nothing changes
    reset()
    lock.mkdir()
    os.utime(lock, (0, 0))
    r = subprocess.run([sys.executable, "-c", '''import os, sys
sys.path.insert(0, sys.argv[1])
import lonca_plugins as p
lock, swapped = str(p.records_file()) + ".lock", []
def late(call):
    def wrapped(*args, **kw):
        if not swapped:
            swapped.append(1)
            os.rename(lock, lock + ".old")
            os.mkdir(lock)
        return call(*args, **kw)
    return wrapped
os.rmdir, os.utime = late(os.rmdir), late(os.utime)
try:
    p.prune()
except ValueError as error:
    print(len(swapped), error)
''', SRC / "bin"], env=env, capture_output=True, text=True)
    assert r.stdout.startswith("1 Claude's lock") and lock.is_dir() and file.read_bytes() == before, (r.stdout, r.stderr)

    # many processes find the same stale lock: one at a time holds it (each system call is slowed to widen every window)
    reset()
    taker = '''import os, random, sys, time
sys.path.insert(0, sys.argv[1])
import lonca_plugins as p
def slow(call):
    def wrapped(*args, **kw):
        time.sleep(random.random() / 200)
        return call(*args, **kw)
    return wrapped
for name in ("stat", "rmdir", "utime"):
    setattr(os, name, slow(getattr(os, name)))
print("ready", flush=True)
sys.stdin.readline()
with p.claude_lock(p.records_file()):
    os.close(os.open(sys.argv[2], os.O_CREAT | os.O_EXCL))   # fails when another holder is inside
    time.sleep(0.01)
    os.unlink(sys.argv[2])
'''
    for _ in range(10):
        lock.mkdir()
        os.utime(lock, (0, 0))
        takers = [subprocess.Popen([sys.executable, "-c", taker, SRC / "bin", home / "inside"], env={**env, "LONCA_PLUGIN_LOCK_WAIT": "30"},
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(8)]
        for t in takers:
            assert t.stdout.readline() == "ready\n"
        for t in takers:
            t.stdin.write("\n")
            t.stdin.flush()
        errors = [t.communicate(timeout=60)[1] for t in takers]
        assert not any(t.returncode for t in takers) and not lock.exists(), errors

    # a record written while the new file was being built is kept: the build starts over on the file as it is then
    reset()
    r = subprocess.run([sys.executable, "-c", '''import json, sys
sys.path.insert(0, sys.argv[1])
import lonca_plugins as p
split, calls, row = p.split, [], json.loads(sys.argv[2])
def racing(data, below):
    out = split(data, below)
    calls.append(1)
    if len(calls) == 1:
        data["plugins"]["p@m"].append(row)
        p.records_file().write_text(json.dumps(data))
    return out
p.split = racing
print(len(p.prune()[0]), len(calls))
''', SRC / "bin", json.dumps(record(here, "2.0.0"))], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.split() == ["3", "2"], (r.stdout, r.stderr)
    assert read()["plugins"]["p@m"] == [*kept, record(here, "2.0.0")], read()
    assert not [f.name for f in plugins.iterdir() if f.name not in (file.name, file.name + ".lonca.bak")]

    # a linked file: Claude's lock sits beside the link, not beside its target (measured on 2.1.355), and the link stays
    reset()
    target = home / "target.json"
    file.rename(target)
    file.symlink_to(target)
    lock.mkdir()
    assert lonca().returncode == 1 and target.read_bytes() == before
    lock.rmdir()
    assert "removed 3 " in lonca().stdout and file.is_symlink() and json.loads(target.read_text())["plugins"] == {"p@m": kept}
    file.unlink()

    # what this code does not know is left alone
    for text in ('{"version": 3, "plugins": {}}', "{", '{"version": 2, "plugins": {"p@m": {}}}', "[]"):
        file.write_text(text)
        r = lonca()
        assert r.returncode == 1 and "Traceback" not in r.stderr and file.read_text() == text and not lock.exists(), (text, r.stdout, r.stderr)

    # a folder that cannot be looked at is not gone
    if os.getuid():
        shut = home / "shut"
        (shut / "repo").mkdir(parents=True)
        reset({"version": 2, "plugins": {"p@m": [record(shut / "repo")]}})
        shut.chmod(0)
        try:
            assert "no plugin records" in lonca().stdout
        finally:
            shut.chmod(0o700)

    # CLAUDE_CONFIG_DIR names the file; a lane may not run the prune
    reset()
    other = home / "claude2"
    shutil.copytree(plugins, other / "plugins")
    r = lonca(CLAUDE_CONFIG_DIR=str(other))
    assert "removed 3 " in r.stdout and file.read_bytes() == before, (r.stdout, r.stderr)
    r = lonca(LONCA_LANE="fixture-x")
    assert r.returncode and "lead" in r.stderr and file.read_bytes() == before, (r.stdout, r.stderr)
    print("plugin records of gone folders pruned, the rest kept; lock, backup and unknown formats respected")


if __name__ == "__main__":
    lead_shell()   # a lane running this is itself refused by the command under test
    with temporary_home() as fixture:
        main(Path(fixture).resolve())
