#!/usr/bin/env python3
"""bin/lane-trust writes a repo's folder trust into the .claude.json of the account the lane runs on, while Claude processes write that file.
Everything runs in a throwaway HOME."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from fixture_home import temporary_home

SRC = Path(__file__).resolve().parent.parent

# Claude Code's own write, as measured on 2.1.355: mkdir <file>.lock, read, write <file>.tmp.<pid>.<hex>, rename, rmdir.
CLAUDE = '''import json, os, sys, time
file, name, count = sys.argv[1], sys.argv[2], int(sys.argv[3])
for n in range(count):
    while True:
        try:
            os.mkdir(file + ".lock")
            break
        except FileExistsError:
            time.sleep(0.002)
    data = json.load(open(file))
    data["claude"][f"{name}-{n}"] = n
    time.sleep(0.002)
    tmp = f"{file}.tmp.{os.getpid()}.0123456789ab"
    with open(tmp, "w") as out:
        json.dump(data, out)
    os.rename(tmp, file)
    os.rmdir(file + ".lock")
    time.sleep(0.004)
'''


def main(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "LONCA", "GIT_"))}
    env.pop("OMARCHY_AGENT_CLAUDE_HOME", None)
    env.update(HOME=str(home), LONCA_PLUGIN_LOCK_WAIT="1")
    file, lock = home / ".claude.json", home / ".claude.json.lock"
    command = lambda root: [sys.executable, SRC / "bin/lane-trust", root]
    trust = lambda root, **extra: subprocess.run(command(root), env={**env, **extra}, cwd=home, capture_output=True, text=True)
    read = lambda: json.loads(file.read_text())
    names = lambda: sorted(f.name for f in home.iterdir())
    trusted = {"hasTrustDialogAccepted": True}

    # a clean install: a new private file
    r = trust("/repo")
    assert r.returncode == 0 and read() == {"projects": {"/repo": trusted}}, r.stderr
    assert file.stat().st_mode & 0o777 == 0o600 and names() == [".claude.json"], names()

    # another account: Claude reads the file in that folder, and the lane is pinned to it
    side = home / "side"
    side.mkdir()
    r = trust("/side", CLAUDE_CONFIG_DIR=str(side))
    assert r.returncode == 0 and r.stdout == f"CLAUDE_CONFIG_DIR={side}\n", (r.stdout, r.stderr)
    assert json.loads((side / ".claude.json").read_text()) == {"projects": {"/side": trusted}} and "/side" not in read()["projects"]
    # a resumed headless lane names the folder its session is in: that one, whatever is active; the main account's stays implicit
    (side / ".claude.json").unlink()
    for folder, active, pin, file_ in ((side, {}, f"CLAUDE_CONFIG_DIR={side}\n", side / ".claude.json"),
                                       (home / ".claude", {"CLAUDE_CONFIG_DIR": str(side)}, "OMARCHY_AGENT_CLAUDE_HOME=\n", file)):
        r = subprocess.run([*command("/kept"), folder], env={**env, **active}, capture_output=True, text=True)
        assert r.returncode == 0 and r.stdout == pin and json.loads(file_.read_text())["projects"]["/kept"] == trusted, (r.stdout, r.stderr)
    (side / ".claude.json").unlink()
    side.rmdir()

    # the rest of the file stays, a cut-off emoji in a prompt too, and so does its mode
    file.write_text('{"note": "\\ud83d", "projects": {"/repo": {"history": ["é"]}}}')
    file.chmod(0o640)
    r = trust("/repo")
    assert r.returncode == 0 and read() == {"note": "\ud83d", "projects": {"/repo": {"history": ["é"], **trusted}}}, r.stderr
    assert file.stat().st_mode & 0o777 == 0o640

    # Claude holds the lock: a new repo is refused and nothing changes; one that is trusted already needs no lock
    before = file.read_bytes()
    lock.mkdir()
    r = trust("/new")
    assert r.returncode == 1 and "lock" in r.stderr and "Traceback" not in r.stderr, (r.returncode, r.stderr)
    assert file.read_bytes() == before and names() == [".claude.json", ".claude.json.lock"], names()
    assert trust("/repo").returncode == 0 and lock.is_dir()
    os.utime(lock, (time.time() - 11,) * 2)   # its holder died
    assert trust("/new").returncode == 0 and not lock.exists() and read()["projects"]["/new"] == trusted

    # a linked file: Claude locks beside the link and keeps the link (measured on 2.1.355)
    target = home / "target.json"
    file.rename(target)
    file.symlink_to(target)
    assert trust("/linked").returncode == 0 and file.is_symlink() and json.loads(target.read_text())["projects"]["/linked"] == trusted
    file.unlink()
    target.rename(file)

    # a killed Lonca write leaves its temporary file: the next start removes that one, never Claude's, a fresh one or a look-alike
    mine, keep = ".claude.json.lonca-tmp-ab_12xyz", [".claude.json.tmp.97672.26078fb105d9", ".claude.json.lonca-tmp-freshone", ".claude.json.lonca-20261225",
                                               ".claude.json.lonca-tmp-20261225.bak", ".claude.json.lonca.bak", "x.claude.json.lonca-tmp-ab_12xyz"]
    for name in (mine, *keep):
        (home / name).write_text("{}")
        if name != ".claude.json.lonca-tmp-freshone":
            os.utime(home / name, (0, 0))
    assert trust("/repo").returncode == 0
    assert names() == sorted([".claude.json", *keep]), names()
    for name in keep:
        (home / name).unlink()

    # Claude processes and lane starts write at once: no write is lost
    file.write_text(json.dumps({"claude": {}, "padding": ["x" * 100] * 3000}))
    writers = [subprocess.Popen([sys.executable, "-c", CLAUDE, file, f"c{i}", "40"]) for i in range(3)]
    lanes = []
    for batch in range(5):
        started = [subprocess.Popen(command(f"/r{batch}-{i}"), env={**env, "LONCA_PLUGIN_LOCK_WAIT": "30"}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for i in range(4)]
        lanes += [(p, p.communicate(timeout=60)[1]) for p in started]
    assert not any(w.wait(timeout=60) for w in writers)
    assert not any(p.returncode for p, _ in lanes), [error for _, error in lanes]
    data = read()
    lost = [k for k in (f"c{i}-{n}" for i in range(3) for n in range(40)) if k not in data["claude"]]
    lost += [k for k in (f"/r{b}-{i}" for b in range(5) for i in range(4)) if k not in data.get("projects", {})]
    assert not lost, f"{len(lost)} of 140 writes lost: {lost[:5]}"
    assert names() == [".claude.json"], names()
    print("lane-trust: trust written under Claude's lock, no write lost, only Lonca's own stale temporary files removed")


if __name__ == "__main__":
    with temporary_home() as fixture:
        main(Path(fixture).resolve())
