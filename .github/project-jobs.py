#!/usr/bin/env python3
"""Exercise job boundaries without registering a real project or contacting a service."""
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import shlex
import shutil
from pathlib import Path
import subprocess
import tempfile
import time
from fixture_home import cache_env, outside_temp_command, refuse_real_cache, temporary_home

from lead_shell import lead_shell  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin"
LANE_N = secrets.token_hex(4)
LANE = f"lane-demo-{LANE_N}"


def disk_pressure(home):
    """Use real statfs and fake btrfs output, independently of the test host's filesystem."""
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True)
    stubs = home / "bin"
    stubs.mkdir()
    btrfs = stubs / "btrfs"
    btrfs.write_text('#!/bin/sh\n[ "$LC_ALL" = C ] && [ "$#" = 4 ] && [ "$*" = "filesystem usage -b $HOME" ] || exit 2\n'
                     'printf "usage\\n" >> "$HOME/btrfs-calls"\nprintf "unprivileged overview only\\n" >&2\ncat "$HOME/btrfs-usage"\n')
    btrfs.chmod(0o755)
    env = dict(os.environ, **cache_env(home), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
               PATH=f"{stubs}{os.pathsep}{os.environ['PATH']}")
    script = """import runpy, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, sys.argv[1])
from lonca_disk import check_lane, disk_space
with patch('lonca_disk._btrfs_mount', return_value=Path.home() if sys.argv[2] == 'btrfs' else None):
    if sys.argv[3] == 'lane':
        check_lane(sys.argv[4], [Path.home()])
    elif sys.argv[3] == 'probe':
        from types import SimpleNamespace
        with patch('lonca_disk.shutil.disk_usage', return_value=SimpleNamespace(free=1234)):
            free, usage = disk_space(Path.home())
        assert free == 1234
        if usage:
            print(usage.unallocated, usage.metadata_used, usage.metadata_total)
    else:
        sys.argv = [str(Path(sys.argv[1]) / sys.argv[3]), *sys.argv[4:]]
        runpy.run_path(sys.argv[0], run_name='__main__')
"""

    def run(*args, fs="btrfs"):
        refuse_real_cache(env, home)
        return subprocess.run(["python3", "-c", script, str(BIN), fs, *args],
                              cwd=home, env=env, text=True, capture_output=True)

    def usage(unallocated, metadata):
        (home / "btrfs-usage").write_text(f"Overall:\n    Device unallocated:\t{unallocated}\n"
                                        "    Metadata ratio: 2.00\nData,single: Size:2000, Used:1800 (90.00%)\n"
                                        f"{metadata}\n   /dev/example\t2000\n")

    high = "Metadata,DUP: Size: 900, Used: 850 (94.44%)\nMetadata,single: Size:100, Used:80 (80.00%)"
    usage(0, high)
    refused = run("lane", "0")   # independent of the statfs gate
    warning = "btrfs disk pressure"
    assert refused.returncode == 1 and warning in refused.stderr and "93.0%" in refused.stderr, refused
    assert "btrfs balance start -dusage=10 -musage=5" in refused.stderr and "btrfsmaintenance" in refused.stderr, refused
    probe = run("probe")
    assert probe.returncode == 0 and probe.stdout.strip() == "0 930 1000", probe
    calls = home / "btrfs-calls"
    calls.write_text("")
    status = run("lonca", "status")
    assert status.returncode == 0 and status.stdout.count(warning) == 1, status
    assert calls.read_text().splitlines() == ["usage"]
    cleanup = run("ai-cleanup")
    assert cleanup.returncode == 0 and cleanup.stdout.count(warning) == 1, cleanup
    log = home / ".cache/ai-runs/setup/cleanup.log"
    assert log.read_text().count(warning) == 1, log.read_text()
    # Use the file descriptor's mount ID rather than choosing an earlier mount over the same path.
    mount_probe = r"""
import os, sys
from pathlib import Path
from unittest.mock import mock_open, patch
sys.path.insert(0, sys.argv[1])
from lonca_disk import _btrfs_mount
mounts = '51 1 0:8 / /some\\040mount rw - ext4 dev rw\n52 1 0:9 / /some\\040mount rw - btrfs dev rw\n'
with patch('lonca_disk.os.open', return_value=4) as start, patch('lonca_disk.os.close') as close, \
     patch('lonca_disk.Path.read_text', autospec=True, return_value='mnt_id:\t52\n') as fdinfo, \
     patch('lonca_disk.open', mock_open(read_data=mounts)):
    assert _btrfs_mount('/some mount/dir') == Path('/some mount')
    start.assert_called_once_with('/some mount/dir', os.O_PATH)
    fdinfo.assert_called_once_with(Path('/proc/self/fdinfo/4'))
    close.assert_called_once_with(4)
"""
    subprocess.run(["python3", "-c", mount_probe, str(BIN)], env=env, check=True)
    for unallocated, metadata in ((20 * 2**30, high), (0, "Metadata,DUP: Size:1000, Used:899 (89.90%)"),
                                  (0, "Metadata,DUP: Size:1000, Used:900 (90.00%)"), (0, "no metadata"),
                                  ("unknown", high), (0, high + "\nMetadata,RAID1: truncated")):
        usage(unallocated, metadata)
        allowed = run("lane", "0")
        assert allowed.returncode == 0 and warning not in allowed.stderr, allowed
    assert not run("probe").stdout
    full = run("lane", "1000000000")
    assert full.returncode == 1 and "min_free_gb" in full.stderr, full
    (home / "btrfs-usage").unlink()   # btrfs exits nonzero
    failed_probe = run("lane", "0")
    assert failed_probe.returncode == 0 and not failed_probe.stderr, failed_probe
    usage(0, high)
    assert not run("probe", fs="ext4").stdout
    config.write_text("min_unallocated_gb = 25\n")
    usage(20 * 2**30, high)
    raised = run("lane", "0")
    assert raised.returncode == 1 and "min_unallocated_gb 25" in raised.stderr, raised
    config.write_text('min_unallocated_gb = "many"\n')   # a bad value is reported everywhere, not ignored by some
    for args in (("lane", "0"), ("lonca", "status"), ("ai-cleanup",)):
        bad = subprocess.run(["python3", "-c", script, str(BIN), "btrfs", *args], cwd=home, env=env, text=True, capture_output=True)
        assert "min_unallocated_gb" in bad.stdout + bad.stderr, (args, bad)
    config.write_text("min_unallocated_gb = 0\n")
    for args in (("lane", "0"), ("lonca", "status"), ("ai-cleanup",)):
        disabled = run(*args)
        assert disabled.returncode == 0 and warning not in disabled.stdout + disabled.stderr, disabled
    assert log.read_text().count(warning) == 1, log.read_text()


def check(home):
    env = dict(os.environ, **cache_env(home),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1")
    env.pop("LONCA_PROJECT", None)
    env.pop("LONCA_LANE", None)   # the harness plays a lead's shell: no lane variable (`lane --close` refuses one, tested below); main() gives it no lane ancestor either
    env["PATH"] = os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if os.path.basename(p) != "shims")
    logs = home / "calls"
    stubs = home / "bin"
    stubs.mkdir()
    for name in ("gh", "hc", "kanzo", "claude", "deja"):
        cli = stubs / name
        # `hc ls` answers (no live terminals) and is not logged: ai-cleanup asks it before every sweep
        cli.write_text('#!/bin/sh\n' + ("""[ "$1" = ls ] && { echo '{"terminals":[]}'; exit 0; }\n""" if name == "hc" else "")
                       + 'echo invoked >> "$HOME/calls"\nexit 1\n')
        cli.chmod(0o755)
    env["PATH"] = str(stubs) + os.pathsep + env["PATH"]

    def run(program, *args, **kwargs):
        if any("ai-cleanup" in str(part) for part in (program, *args)):
            refuse_real_cache(env, home)
        done = subprocess.run([program, *args], cwd=home, env=env, text=True, capture_output=True, **kwargs)
        assert done.returncode == 0, (program, args, done.stdout, done.stderr)   # show why a program failed
        return done.stdout

    (home / "lonca").symlink_to(BIN.parent)
    for name in ("lane-watch", "ai-cleanup", "memory-review", "kanzo-sync", "monthly-card"):
        run(BIN / name)
    run(BIN / "ai-cleanup", "--go-cache-only")
    run(BIN / "project-job", "kanzo-backup")
    memory = home / "ai-memory"
    memory.mkdir()
    run("git", "-C", memory, "init", "-q")
    (memory / "MEMORY.md").write_text("fixture")
    run(BIN / "project-job", "ai-memory-commit")
    run(BIN / "project-job", "ai-memory-commit")
    assert run("git", "-C", memory, "rev-list", "--count", "HEAD").strip() == "1"
    assert run("git", "-C", memory, "show", "HEAD:MEMORY.md") == "fixture"
    assert not logs.exists() and not (home / ".local/state/lonca").exists()

    backups = home / ".local/state/lonca/migration-backups"
    create_backup = """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lonca_legacy import Legacy
legacy = Legacy()
legacy.backup(Path.home() / ".gitconfig", {"core.hooksPath": "fixture"})
print(legacy.directory)
"""
    backup = Path(run("python3", "-c", create_backup, str(BIN)).splitlines()[-1])
    receipt = backup / "changes.jsonl"
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert json.loads(receipt.read_bytes())["removed"] == {"core.hooksPath": "fixture"}
    old_layout = backups / "tmp12345678"
    (old_layout / "filesystem").mkdir(parents=True)
    foreign = backups / "personal"
    foreign.mkdir()
    recent = backups / "migration-87654321"
    recent.mkdir()
    (recent / "changes.jsonl").touch()
    for folder in (backup, old_layout, foreign):
        os.utime(folder, (1, 1))
    assert str(backup) in run(BIN / "ai-cleanup", "--dry-run") and backup.exists()
    run(BIN / "ai-cleanup")
    assert not backup.exists() and not old_layout.exists() and recent.exists() and foreign.exists()

    root = home / "project"
    root.mkdir()
    run("git", "-C", root, "init", "-q")
    (root / ".lonca.toml").write_text('name = "test"')
    registry = home / ".local/state/lonca/projects"
    registry.mkdir(parents=True)
    digest = hashlib.sha256(os.fsencode(root)).hexdigest()
    common = root / ".git"
    st = common.stat()
    (registry / (digest + ".json")).write_text(json.dumps({"root": str(root), "repos": {str(root): {
        "ready": True, "common": str(common), "identity": [st.st_dev, st.st_ino]}}}))
    temp = home / ".cache/lonca/tmp"
    temp.mkdir(parents=True)
    other = temp / "session-personal"
    other.mkdir()
    event = json.dumps({"cwd": str(root), "session_id": "fixture"})
    env["CLAUDE_ENV_FILE"] = str(home / "session-env")
    env.pop("TMPDIR", None)
    run(BIN / "session-tmpdir", input=event)
    owned = Path((home / "session-env").read_text().strip().split("=", 1)[1])
    assert owned.parent == temp and owned.exists()
    # temp already held another session's dir: session-tmpdir does not mark it; only an explicit adoption does
    assert not (temp / ".lonca-tmpdir").exists()
    assert "has no .lonca-tmpdir; run `lonca init`" in run(BIN / "ai-cleanup", "--dry-run", "--tmp-age-hours", "0")
    assert f"marking {temp}" in run(BIN / "tmpdir-marker", "--adopt") and (temp / ".lonca-tmpdir").is_file()
    # a new or empty folder is marked by the implicit call; a non-empty one is not
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    fresh = home / "fresh-tmp"
    for folder, marked in ((fresh, True), (fresh / "x", True)):
        config.write_text(f'tmpdir = "{folder}"\n')
        run(BIN / "tmpdir-marker")
        assert (folder / ".lonca-tmpdir").exists() == marked
    (home / "docs").mkdir()
    (home / "docs/report.txt").write_text("mine")
    config.write_text(f'tmpdir = "{home / "docs"}"\n')
    run(BIN / "tmpdir-marker")
    assert not (home / "docs/.lonca-tmpdir").exists()
    # --adopt marks only a folder strictly inside a temp or cache folder (even an empty one); other folders need --force
    # (`lonca init --adopt-tmpdir`); a shared temp folder, HOME or anything holding them is never marked.
    with temporary_home() as fixture:
        elsewhere = Path(fixture).resolve()
        adopt = lambda *args: run(*outside_temp_command(elsewhere, BIN / "tmpdir-marker", *args))
        for folder, files in ((elsewhere, True), (elsewhere / "empty", False)):
            folder.mkdir(exist_ok=True)
            if files:
                (folder / "report.txt").write_text("mine")
            config.write_text(f'tmpdir = "{folder}"\n')
            assert "not marking" in adopt("--adopt") and not (folder / ".lonca-tmpdir").exists()
        assert "marking" in adopt("--adopt", "--force") and (elsewhere / "empty/.lonca-tmpdir").exists()
        run(BIN / "tmpdir-marker")   # the implicit call (lane, session-tmpdir) still marks an empty folder
        (elsewhere / "report.txt").unlink()
        run(BIN / "tmpdir-marker")
        assert (elsewhere / ".lonca-tmpdir").exists() is False   # it holds the empty/ folder now
    for broad in (home / ".cache", home, "/var/tmp", "/tmp"):
        Path(broad).mkdir(exist_ok=True)
        config.write_text(f'tmpdir = "{broad}"\n')
        assert "not marking" in run(BIN / "tmpdir-marker", "--adopt", "--force"), broad
        assert not (Path(broad) / ".lonca-tmpdir").exists(), broad
    # what ai-cleanup refuses is never marked, --force or not: "/", run records, a registered project
    for refused in ("/", home / ".cache/ai-runs/x", root / "inner-tmp"):
        config.write_text(f'tmpdir = "{refused}"\n')
        assert "not marking" in run(BIN / "tmpdir-marker", "--adopt", "--force"), refused
    assert not (root / "inner-tmp/.lonca-tmpdir").exists()
    # TMPDIR pointing at the tmpdir itself does not make the adoption refuse it
    config.write_text(f'tmpdir = "{home / ".cache/tmpdir-env"}"\n')
    subprocess.run([str(BIN / "tmpdir-marker"), "--adopt"], env=dict(env, TMPDIR=str(home / ".cache/tmpdir-env")), check=True)
    assert (home / ".cache/tmpdir-env/.lonca-tmpdir").exists()
    # a marker that is a dangling symlink is left alone, not followed
    (home / ".cache/tmpdir-env/.lonca-tmpdir").unlink()
    (home / ".cache/tmpdir-env/.lonca-tmpdir").symlink_to(home / "nowhere")
    res = subprocess.run([str(BIN / "tmpdir-marker"), "--adopt"], env=env, capture_output=True, text=True)
    assert res.returncode == 0 and not (home / "nowhere").exists() and "is a symlink" in res.stdout, res
    assert "is a symlink" in run(BIN / "ai-cleanup", "--dry-run"), "ai-cleanup names the symlink"
    (home / ".cache/tmpdir-env/.lonca-tmpdir").unlink()
    config.write_text(f'tmpdir = "{home / ".cache/inside-root"}"\n')
    assert "marking" in run(BIN / "tmpdir-marker", "--adopt") and (home / ".cache/inside-root/.lonca-tmpdir").exists()
    config.unlink()
    assert str(owned) in run(BIN / "ai-cleanup", "--dry-run", "--tmp-age-hours", "0")
    # A single unavailable directory must not stop the rest of the sweep or lose its receipt.
    run(BIN / "session-tmpdir", input=json.dumps({"cwd": str(root), "session_id": "second"}))
    second = Path((home / "session-env").read_text().strip().splitlines()[-1].split("=", 1)[1])
    sweep = """import runpy, shutil, sys
from pathlib import Path
from unittest.mock import patch
program, unavailable = sys.argv[1:]
sys.path.insert(0, str(Path(program).parent))
sys.argv = [program, "--tmp-age-hours", "0"]
rmtree = shutil.rmtree
def remove(path):
    if path.name == unavailable:
        raise PermissionError("temporary fixture error")
    return rmtree(path)
with patch("shutil.rmtree", remove):
    runpy.run_path(program, run_name="__main__")
"""
    out = run("python3", "-c", sweep, BIN / "ai-cleanup", owned.name)
    assert "could not remove" in out and owned.is_dir() and not second.exists()
    assert "temporary fixture error" in (home / ".cache/ai-runs/setup/cleanup.log").read_text()
    run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    assert not owned.exists() and not other.exists()   # an unrecorded old dir in the temp dir is swept too
    # A name or path alone never proves ownership of a replacement directory: it is not swept as a recorded
    # folder (and its receipt stays) but only as an idle entry of the temp dir.
    run(BIN / "session-tmpdir", input=event)
    owned = Path((home / "session-env").read_text().strip().splitlines()[-1].split("=", 1)[1])
    owned.rename(home / "previous-directory")
    owned.mkdir()
    out = run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    assert f"removed {owned} (unused for 0h in the temp dir)" in out and "recorded temp" not in out and not owned.exists(), out
    envdirs = {k: temp / ("env-" + k) for k in ("TMPDIR", "GOCACHE", "npm_config_cache", "UV_CACHE_DIR")}
    laneterm = temp / "idle-lane-temp"
    for d in [*envdirs.values(), laneterm, temp / "vh-config1", temp / "busy-dir", temp / f"claude-{os.getuid()}"]:
        d.mkdir()
    (temp / "rep-1.txt").write_text("log")
    # an idle lane's TMPDIR is in no process: only its terminal's lonca.run label protects it
    hc = stubs / "hc"
    hc_real = hc.read_text()
    hc.write_text("#!/bin/sh\ncase \"$1\" in ls) echo '{\"terminals\":[{\"address\":\"t1\",\"state\":\"live\"}]}';;"
                  f" get) echo '{{\"labels\":{{\"lonca.run\":\"{laneterm}\"}}}}';; *) exit 1;; esac\n")
    holder = subprocess.Popen(["sleep", "30"], cwd=temp / "busy-dir")
    envholder = subprocess.Popen(["sleep", "30"], env=dict(os.environ, **{k: str(d) for k, d in envdirs.items()}))
    try:
        dry = run(BIN / "ai-cleanup", "--dry-run", "--tmp-age-hours", "0")
        assert str(temp / "vh-config1") in dry and (temp / "vh-config1").exists()   # --dry-run removes nothing
        out = run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    finally:
        holder.terminate(); holder.wait(); envholder.terminate(); envholder.wait()
        hc.write_text(hc_real)
    assert all(d.is_dir() for d in envdirs.values()), out   # a live process's TMPDIR and cache dirs are in use
    assert laneterm.is_dir() and (temp / "busy-dir").is_dir() and (temp / f"claude-{os.getuid()}").is_dir(), out
    assert not (temp / "vh-config1").exists() and not (temp / "rep-1.txt").exists(), out
    # One fresh file deep inside keeps its whole tree; the rest of the old trees go (age 6 s, tree built 8 s ago).
    for name in ("keep-tree", "drop-tree"):
        (temp / name / "a/b").mkdir(parents=True)
        (temp / name / "a/b/f").write_text("x")
    time.sleep(8)
    (temp / "keep-tree/a/b/f").write_text("fresh")
    run(BIN / "ai-cleanup", "--tmp-age-hours", "0.0014")
    assert (temp / "keep-tree/a/b/f").exists() and not (temp / "drop-tree").exists()
    # A tmpdir that is not a dedicated folder is never swept.
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    victim = home / "victim"
    victim.write_text("keep")
    os.utime(victim, (1, 1))
    for bad in ("", "~", "relative/dir", home, home.parent, home / ".cache", home / ".cache/ai-runs", root, root / "inside",
                "/var/tmp", "/tmp", "/"):
        config.write_text(f'tmpdir = "{bad}"\n')
        out = run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
        assert "not swept" in out and victim.exists(), (bad, out)
    config.unlink()
    # An unreadable subtree is not judged idle: wait past the age after the chmod, so only onerror keeps it.
    locked = temp / "locked-tree"
    (locked / "sub").mkdir(parents=True)
    (locked / "sub/f").write_text("x")
    os.chmod(locked / "sub", 0)
    time.sleep(3)
    try:
        run(BIN / "ai-cleanup", "--tmp-age-hours", "0.0005")
        assert (locked / "sub").exists()
    finally:
        os.chmod(locked / "sub", 0o700)
    # Paths compared canonically: a symlinked tmpdir, a live process's TMPDIR and a lane label named through the link.
    link = home / "linktmp"
    link.symlink_to(temp)
    config = home / ".config/lonca/config.toml"
    config.write_text(f'tmpdir = "{link}"\n')
    for name in ("viaenv", "vialabel", "plain"):
        (temp / name).mkdir()
    hc = stubs / "hc"
    hc.write_text("#!/bin/sh\ncase \"$1\" in ls) echo '{\"terminals\":[{\"address\":\"t1\",\"state\":\"live\"}]}';;"
                  f" get) echo '{{\"labels\":{{\"lonca.run\":\"{link}/vialabel\"}}}}';; *) exit 1;; esac\n")
    envholder = subprocess.Popen(["sleep", "30"], env=dict(os.environ, TMPDIR=str(link / "viaenv")))
    try:
        time.sleep(1)
        out = run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    finally:
        envholder.terminate(); envholder.wait()
    assert (temp / "viaenv").is_dir() and (temp / "vialabel").is_dir() and not (temp / "plain").exists(), out
    # `hc ls` failing means live lanes are unknown: nothing is swept.
    hc.write_text("#!/bin/sh\nexit 1\n")
    (temp / "plain").mkdir()
    assert "hc is missing or did not answer" in run(BIN / "ai-cleanup", "--tmp-age-hours", "0") and (temp / "plain").is_dir()
    hc.write_text(hc_real)
    # No hc on PATH is the same: live lanes are unknown, nothing is swept.
    nohc = dict(env, PATH=os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not (Path(p) / "hc").exists()))
    assert not shutil.which("hc", path=nohc["PATH"])
    out = subprocess.run([str(BIN / "ai-cleanup"), "--tmp-age-hours", "0"], env=nohc, capture_output=True, text=True)
    assert "hc is missing or did not answer" in out.stdout + out.stderr and (temp / "plain").is_dir()
    # lane exports TMPDIR=<tmpdir>: that must neither stop the sweep nor the adoption
    (temp / "viatmpdir").mkdir()
    res = subprocess.run([str(BIN / "ai-cleanup"), "--tmp-age-hours", "0"], env=dict(env, TMPDIR=str(temp)), capture_output=True, text=True)
    assert not (temp / "viatmpdir").exists(), res
    (temp / "plain").mkdir(exist_ok=True)
    # hc missing, null terminals or an unreadable answer is "unknown", never "no terminals" (ai-cleanup closes and sweeps nothing)
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); from lonca_registry import hc_terminals, hc_term\n"
             "print(hc_terminals(), hc_term('t1'))")
    nohc_out = subprocess.run(["python3", "-c", probe, str(BIN)], env=nohc, capture_output=True, text=True).stdout
    assert nohc_out.strip() == "([], False) ({}, False)", nohc_out
    hc.write_text("#!/bin/sh\necho '{\"terminals\":null}'\n")   # a null list is unknown too
    assert "hc is missing or did not answer" in run(BIN / "ai-cleanup", "--tmp-age-hours", "0") and (temp / "plain").is_dir()
    hc.write_text(hc_real)
    # A folder without the marker is never swept, whatever the deny list says.
    (temp / ".lonca-tmpdir").unlink()
    assert "has no .lonca-tmpdir" in run(BIN / "ai-cleanup", "--tmp-age-hours", "0") and (temp / "plain").is_dir()
    (temp / ".lonca-tmpdir").touch()
    assert not (temp / "plain").exists() or "removed" in run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    # A bind mount inside an entry (same device) is not emptied. The tree is built inside the namespace so
    # its owner matches; the test fails without the mount guard. Needs user namespaces.
    src = home / "mount-source"
    src.mkdir()
    (src / "precious").write_text("x")
    if subprocess.run(["unshare", "-Urm", "true"], capture_output=True).returncode == 0:
        out = run("unshare", "-Urm", "sh", "-c", f'mkdir -p "{temp}/mnt-tree/inner" "{temp}/mnt-control" && mount --bind "{src}" "{temp}/mnt-tree/inner"'
                  f' && exec "{BIN}/ai-cleanup" --tmp-age-hours 0')
        # the control sibling is removed in the same run, so a sweep that silently did nothing cannot pass
        assert not (temp / "mnt-control").exists(), out
        assert (src / "precious").exists() and (temp / "mnt-tree").exists(), out
    else:
        print("SKIP: user namespaces are refused here; the nested-mount test did not run")
    config.unlink()
    # Go's build cache over go_cache_max_gb loses its least recently used entries (only <hex64>-a / -d, files or directories).
    gocache = home / "gocache"
    go = stubs / "go"
    cfg = home / ".config/lonca/config.toml"
    (home / ".config/lonca").mkdir(parents=True, exist_ok=True)
    cleanup_log = home / ".cache/ai-runs/setup/cleanup.log"

    def entry(i, ext, age_h, kind):   # kind: "dir" (as Go writes executables/data), "file"
        name = f"{i:064x}-{ext}"
        f = gocache / name[:2] / name
        if kind == "dir":
            f.mkdir()
            (f / "data").write_bytes(b"x" * 400_000)
            os.utime(f / "data", (time.time() - age_h * 3600,) * 2)
        else:
            f.write_bytes(b"x" * 400_000)
        os.utime(f, (time.time() - age_h * 3600,) * 2)
        return name

    def fresh_cache(cache_path=None):
        shutil.rmtree(gocache, ignore_errors=True)
        for i in range(256):
            (gocache / f"{i:02x}").mkdir(parents=True)
        (gocache / "README").write_text("Go cache")
        (gocache / "trim.txt").write_text("1")
        go.write_text(f'#!/bin/sh\necho "{cache_path or gocache}"\n')
        go.chmod(0o755)
        cfg.write_text("go_cache_max_gb = 0.001\n")

    def names():
        return sorted(x.name for d in gocache.iterdir() if d.is_dir() and not d.is_symlink() for x in d.iterdir())

    # The guard of these tests: a cache outside the fixture stops the run, whichever way it is named.
    with tempfile.TemporaryDirectory() as real:
        for leak in ({"XDG_CACHE_HOME": real}, {"GOCACHE": real}, {"PATH": f"{real}{os.pathsep}{env['PATH']}"}):
            if "PATH" in leak:
                (Path(real) / "go").write_text(f'#!/bin/sh\necho "{real}"\n')
                (Path(real) / "go").chmod(0o755)
            try:
                refuse_real_cache({**env, **leak}, home)
            except SystemExit as refused:
                assert "refusing to run ai-cleanup" in str(refused), refused
            else:
                raise AssertionError(f"a cache outside the fixture was accepted: {leak}")

    # normal trim: 24 h floor, mixed dir/file entries, non-entries and a symlinked subdir are never touched
    fresh_cache()
    outside = home / "outside"
    outside.mkdir()
    (outside / f"{99:064x}-d").write_bytes(b"x" * 400_000)
    os.utime(outside / f"{99:064x}-d", (1, 1))
    shutil.rmtree(gocache / "ff")
    (gocache / "ff").symlink_to(outside)
    old = [entry(i, "d" if i % 2 else "a", 24 * (10 - i), "dir" if i < 2 else "file") for i in range(4)]
    new = entry(9, "d", 0.1, "dir")
    (gocache / new[:2] / "keep.txt").write_bytes(b"x" * 400_000)
    (gocache / new[:2] / "abcd-d").write_bytes(b"x" * 400_000)   # suffix alone is not an entry name
    dry = run(BIN / "ai-cleanup", "--dry-run")
    assert "would trim Go build cache" in dry and len(names()) == 7, dry
    out = run(BIN / "ai-cleanup")
    assert "trimmed Go build cache" in out and " h floor" not in out, out
    assert names() == sorted([old[3], new, "keep.txt", "abcd-d"]), names()
    assert (outside / f"{99:064x}-d").exists() and (gocache / "trim.txt").read_text() == "1"
    assert "Go build cache" in cleanup_log.read_text()
    # one summary line per run in the state folder: what was removed, the Go cache before -> after, errors; last 500 lines kept
    summary = home / ".local/state/lonca/cleanup.log"
    last = summary.read_text().splitlines()[-1]
    assert re.search(r"removed \d+, go cache [\d.]+ -> [\d.]+ GB, warnings \d+, errors 0$", last), last
    # Large entries can land outside the old 8-shard sample. A cache-only tick sees them and
    # does not sweep temp files, query Docker, or touch the registry's cleanup state.
    fresh_cache()
    skewed = [entry((1 << 248) + i, "d", 72 + i, "file") for i in range(4)]
    assert not logs.exists()
    assert "would trim Go build cache" in run(BIN / "ai-cleanup", "--go-cache-only", "--dry-run")
    assert names() == sorted(skewed) and last == summary.read_text().splitlines()[-1]
    out = run(BIN / "ai-cleanup", "--go-cache-only")
    assert "trimmed Go build cache" in out and "temp dir" not in out and "worktree" not in out, out
    assert names() == sorted(skewed[:2]) and not logs.exists(), (names(), out)
    assert "go cache " in summary.read_text().splitlines()[-1]
    dry = run(BIN / "ai-cleanup", "--go-cache-only", "--dry-run")
    assert not dry and names() == sorted(skewed[:2]), dry
    before = summary.read_bytes(), cleanup_log.read_bytes()
    assert not run(BIN / "ai-cleanup", "--go-cache-only")
    cfg.write_text("go_cache_max_gb = 0\n")
    assert not run(BIN / "ai-cleanup", "--go-cache-only")
    assert before == (summary.read_bytes(), cleanup_log.read_bytes())

    fresh_cache()
    old_names = [entry(i, "d", 72 + i, "file") for i in range(4)]
    with open(home / ".cache/ai-runs/setup/cleanup.flock", "a") as sweep_lock:
        fcntl.flock(sweep_lock, fcntl.LOCK_EX)
        assert "trimmed Go build cache" in run(BIN / "ai-cleanup", "--go-cache-only")
    assert len(names()) < len(old_names)
    fresh_cache()
    old_names = [entry(i, "d", 72 + i, "file") for i in range(4)]
    with open(home / ".local/state/lonca/go-cache.lock", "a") as cache_lock:
        fcntl.flock(cache_lock, fcntl.LOCK_EX)
        before = summary.read_bytes()
        assert not run(BIN / "ai-cleanup", "--go-cache-only") and summary.read_bytes() == before
        out = run(BIN / "ai-cleanup")
        assert "kept worktree" in out and "skipped (cache check already running)" in summary.read_text().splitlines()[-1]
    assert names() == sorted(old_names)

    fresh_cache()
    unreadable = entry(10, "d", 96, "dir")
    mounted = entry(11, "d", 96, "dir")
    [entry(i, "d", 72 + i, "file") for i in range(4)]
    faults = """import sys, runpy
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
walk = cache.tree_entries
unreadable, mounted = sys.argv[2:]
def fixture(path, st, **parent):
    if path.endswith(unreadable):
        raise PermissionError("cache scan fixture")
    yield from walk(path, st, **parent)
    if path.endswith(mounted):
        yield None, SimpleNamespace(st_dev=st.st_dev + 1)
cache.tree_entries = fixture
sys.argv = ["ai-cleanup", "--go-cache-only"]
runpy.run_path(str(cache.BIN / "ai-cleanup"), run_name="__main__")
"""
    out = run("python3", "-c", faults, BIN, unreadable, mounted)
    assert "trimmed Go build cache" in out and len(names()) < 6 and {unreadable, mounted} <= set(names()), out
    assert "skipped 1 cross-device children, 1 entries" in summary.read_text().splitlines()[-1]
    fresh_cache()
    # a warning (btrfs pressure here) counts as a warning, not as an error
    run("python3", "-c", "import sys, runpy; bin_dir = sys.argv[1]; sys.path.insert(0, bin_dir); import lonca_disk; "
        "lonca_disk.btrfs_warning = lambda raw: 'btrfs pressure'; sys.argv = ['ai-cleanup']; "
        "runpy.run_path(bin_dir + '/ai-cleanup', run_name='__main__')", BIN)
    last = summary.read_text().splitlines()[-1]
    assert re.search(r"warnings 1, errors 0$", last), last
    summary.write_text("old\n" * 600)
    run(BIN / "ai-cleanup")
    lines = summary.read_text().splitlines()
    assert len(lines) == 500 and lines[0] == "old" and "go cache" in lines[-1], (len(lines), lines[-1])
    cleanup_log.write_text("# old\n" * 600)
    run(BIN / "ai-cleanup")
    assert len(cleanup_log.read_text().splitlines()) <= 500   # the verbose log is bounded the same way
    run(BIN / "ai-cleanup", "--dry-run")
    assert len(summary.read_text().splitlines()) == 500   # a dry run writes nothing
    # A cache consisting entirely of fresh outputs can still be blocked by the age floor.
    fresh_cache()
    kept = [entry(i, "d", 0.1, "dir") for i in range(3)]
    assert "left alone" in run(BIN / "ai-cleanup") and len(names()) == 3
    # The timer explains an unenforceable cap once an hour without removing entries.
    fake_cache_clock = """import sys, runpy, time
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
now = float(sys.argv[2])
cache.time = SimpleNamespace(time=lambda: now, monotonic=time.monotonic)
sys.argv = ["ai-cleanup", "--go-cache-only"]
runpy.run_path(str(cache.BIN / "ai-cleanup"), run_name="__main__")
"""
    check_at = time.time()
    before = summary.read_bytes()
    assert "left alone" in run("python3", "-c", fake_cache_clock, BIN, str(check_at))
    first = summary.read_bytes()
    assert first != before and b"(age floor)" in first.splitlines()[-1] and len(names()) == 3
    # Go can refresh the entries during the elapsed hour.
    for name in kept:
        os.utime(gocache / name[:2] / name, (check_at + 3599,) * 2)
    assert not run("python3", "-c", fake_cache_clock, BIN, str(check_at + 3599))
    assert summary.read_bytes() == first
    assert "left alone" in run("python3", "-c", fake_cache_clock, BIN, str(check_at + 3600))
    assert summary.read_bytes() != first and len(names()) == 3
    # Entries in a single hour window still go in precise LRU order, including subsecond ages.
    # All are newer than 24 h, so they go only as far as the cap needs; the newest output is less than an hour old.
    fresh_cache()
    now_ns = time.time_ns()
    recent = [entry(i, "d", 4, "file") for i in range(15)]
    for i, name in enumerate(recent):
        ts = now_ns - (4 * 3600 * 10**9 + i * 10**6 if i else 1800 * 10**9)
        os.utime(gocache / name[:2] / name, ns=(ts, ts))
    sizes = [(gocache / name[:2] / name).stat().st_blocks * 512 for name in recent]
    cap = sum(sizes) * 0.75
    cfg.write_text(f"go_cache_max_gb = {cap / 2**30}\n")
    out = run(BIN / "ai-cleanup", "--go-cache-only")
    remaining = names()
    assert "2 h floor" in out and remaining and remaining == recent[:len(remaining)], (out, remaining)
    kept_bytes = sum(sizes[:len(remaining)])
    assert kept_bytes <= cap < kept_bytes + sizes[len(remaining)], (out, kept_bytes)
    # Far over the cap, the safe floor still wins. An mtime can be an hour behind the last use, so 2 h unused means 3 h old.
    fresh_cache()
    cfg.write_text("go_cache_max_gb = 0.0001\n")
    ages = {age: entry(i, "d", age, "file") for i, age in enumerate((0.5, 1.5, 2.9, 3.1, 30))}
    assert "trimmed Go build cache" in run(BIN / "ai-cleanup", "--go-cache-only")
    assert names() == sorted(ages[age] for age in (0.5, 1.5, 2.9)), names()
    # Both floors are settings; a bad value stops the trim.
    cfg.write_text("go_cache_max_gb = 0.0001\ngo_cache_safe_floor_hours = 1\n")
    assert "trimmed Go build cache" in run(BIN / "ai-cleanup", "--go-cache-only")
    assert names() == sorted(ages[age] for age in (0.5, 1.5)), names()
    fresh_cache()
    [entry(i, "d", 10 + i, "file") for i in range(6)]
    cfg.write_text("go_cache_max_gb = 0.001\ngo_cache_floor_hours = 5\n")
    out = run(BIN / "ai-cleanup", "--go-cache-only")
    assert "trimmed" in out and " h floor" not in out and len(names()) == 2, (out, names())   # 80% of the cap
    cfg.write_text('go_cache_max_gb = 0.0001\ngo_cache_safe_floor_hours = "soon"\n')
    out = run(BIN / "ai-cleanup", "--go-cache-only")
    assert "go_cache_safe_floor_hours" in out and "not a number" in out and len(names()) == 2, out

    # A build that uses an old entry while the trim deletes: the entry stays and can be opened.
    race = """import os, sys
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
scan, cutoff, used, deleting = cache.cache_entries, cache.lru_cutoff, [], False
def measured(*args):
    global deleting
    found = cutoff(*args)
    deleting = True
    return found
def reader(*args):
    for found in scan(*args):
        if deleting and not used:
            path = os.path.join(sys.argv[2], found[0].name[:2], found[0].name)
            os.utime(path)          # Go's markUsed, after the trim read the old mtime
            used.append(path)
        yield found
cache.lru_cutoff, cache.cache_entries = measured, reader
print(cache.go_cache_trim(print, False, cache_only=True))
assert open(used[0], "rb").read(1) == b"x"
"""
    fresh_cache()
    [entry(i, "d", 72 + i, "file") for i in range(8)]
    out = run("python3", "-c", race, BIN, gocache)
    assert "trimmed Go build cache" in out and len(names()) < 8, out

    # The shard is swapped for a symlink while the trim deletes: nothing behind the link goes, the opened shard is still trimmed.
    swap = """import os, sys
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
shard, moved, decoy = sys.argv[2:]
scan, cutoff, deleting, swapped = cache.cache_entries, cache.lru_cutoff, False, False
def measured(*args):
    global deleting
    found = cutoff(*args)
    deleting = True
    return found
def swapping(*args):
    global swapped
    for found in scan(*args):
        if deleting and not swapped:
            os.rename(shard, moved)
            os.symlink(decoy, shard)
            swapped = True
        yield found
cache.lru_cutoff, cache.cache_entries = measured, swapping
print(cache.go_cache_trim(print, False, cache_only=True))
assert swapped
"""
    fresh_cache()
    [entry(i, "d", 72 + i, "file") for i in range(6)]
    program = entry(6, "d", 240, "dir")
    (gocache / "00" / program / "sub").mkdir()
    (gocache / "00" / program / "sub/link").symlink_to(outside)
    os.utime(gocache / "00" / program, (time.time() - 240 * 3600,) * 2)
    moved, decoy = home / "moved-shard", home / "decoy-shard"
    decoy.mkdir()
    for f in (gocache / "00").iterdir():
        if f.is_file():
            os.link(f, decoy / f.name)   # the same inode, so only the way to it tells the two apart
    behind = sorted(f.name for f in decoy.iterdir())
    out = run("python3", "-c", swap, BIN, gocache / "00", moved, decoy)
    assert sorted(f.name for f in decoy.iterdir()) == behind, out
    left = {f.name for f in moved.iterdir()}
    assert "trimmed Go build cache" in out and "could not" not in out and left < {*behind, program} and program not in left, (out, left)
    assert (outside / f"{99:064x}-d").exists()

    # The same with the cache folder itself, by a link or by another real folder: the shards the trim has yet to open are those of the opened one.
    for n, by_link in enumerate((True, False)):
        fresh_cache()
        for i in range(6):
            name = f"{i:02x}{i:062x}-d"   # one entry in each of six shards
            (gocache / name[:2] / name).write_bytes(b"x" * 400_000)
            os.utime(gocache / name[:2] / name, (time.time() - (72 + i) * 3600,) * 2)
        moved, decoy = home / f"moved-cache-{n}", home / f"decoy-cache-{n}"
        shutil.copytree(gocache, decoy, copy_function=os.link)
        behind = sorted(f.name for f in decoy.rglob("*-d"))
        out = run("python3", "-c", swap if by_link else swap.replace("os.symlink(", "os.rename("), BIN, gocache, moved, decoy)
        assert sorted(f.name for f in (decoy if by_link else gocache).rglob("*-d")) == behind and len(behind) == 6, (by_link, out)
        left = len(list(moved.rglob("*-d")))
        assert "trimmed Go build cache" in out and "could not" not in out and left == 2, (by_link, out, left)   # 80% of the cap
        if by_link:
            gocache.unlink()

    # The cache folder is replaced before it is opened: the folder that was opened has to be a Go cache itself.
    fresh_cache()
    [entry(i, "d", 72 + i, "file") for i in range(6)]
    before_open = """import os, sys
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
path, moved, other = sys.argv[2:]
real = os.path.realpath
def swapping(name, **options):
    found = real(name, **options)
    if str(name) == path and not os.path.exists(moved):
        os.rename(path, moved)
        os.rename(other, path)
    return found
os.path.realpath = swapping
print(cache.go_cache_trim(print, False, cache_only=True))
assert os.path.exists(moved)
"""
    moved, other = home / "moved-early", home / "no-cache"
    shutil.copytree(gocache, other, ignore=shutil.ignore_patterns("README"))
    out = run("python3", "-c", before_open, BIN, gocache, moved, other)
    assert "not an existing Go cache" in out and len(names()) == 6 and len(list(moved.rglob("*-d"))) == 6, (out, names())

    # A path no system call takes is reported like any other bad one, and the run goes on.
    cfg.write_text('gocache = "/a\\u0000b"\n')
    out = run("python3", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_go_cache as c; print(c.go_cache_trim(print, False))", BIN)
    assert "not trimmed" in out and out.splitlines()[-1] == "error" and "\0" not in out, out

    # An executable entry that another user owns (sudo go run), or that holds such a folder, cannot be emptied:
    # it is never tried, and reported once a day.
    fresh_cache()
    foreign, nested = entry(3, "d", 240, "dir"), entry(4, "d", 240, "dir")
    [entry(i, "d", 72 + i, "file") for i in range(3)]
    foreign_run = """import os, runpy, stat, sys
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import lonca_go_cache as cache
foreign, nested, measure, walk = *sys.argv[2:], cache.allocated, cache.tree_entries
def theirs(st):
    return SimpleNamespace(st_mode=stat.S_IFDIR, st_blocks=st.st_blocks, st_dev=st.st_dev, st_ino=st.st_ino, st_uid=os.geteuid() + 1)
def allocated(found, st, skipped, shard):
    return measure(found, theirs(st) if found.name == foreign else st, skipped, shard)
def tree(path, st, **parent):
    yield from walk(path, st, **parent)
    if path.endswith(nested):
        yield None, theirs(st)
cache.allocated, cache.tree_entries = allocated, tree
sys.argv = ["ai-cleanup", "--go-cache-only"]
runpy.run_path(str(cache.BIN / "ai-cleanup"), run_name="__main__")
"""
    out = run("python3", "-c", foreign_run, BIN, foreign, nested)
    assert "2 entries owned by another user" in out and "could not remove" not in out and "trimmed" in out, out
    assert {foreign, nested} <= set(names()), names()
    entry(5, "d", 240, "file"), entry(6, "d", 240, "file")
    out = run("python3", "-c", foreign_run, BIN, foreign, nested)
    assert "trimmed" in out and "could not" not in out, out

    # not trimmed, and why: GOCACHE off, no README, a malformed cap; no go at all says nothing
    fresh_cache()
    entry(0, "d", 100, "file"), entry(1, "d", 100, "file"), entry(2, "d", 100, "file")
    go.write_text('#!/bin/sh\necho off\n')
    assert "not an existing Go cache" in run(BIN / "ai-cleanup") and len(names()) == 3
    fresh_cache()
    entry(0, "d", 100, "file"), entry(1, "d", 100, "file"), entry(2, "d", 100, "file")
    (gocache / "README").unlink()
    assert "not an existing Go cache" in run(BIN / "ai-cleanup") and len(names()) == 3
    (gocache / "README").write_text("Go cache")
    cfg.write_text('go_cache_max_gb = "50GB"\n')
    out = run(BIN / "ai-cleanup")
    assert "go_cache_max_gb" in out and "not a number" in out and len(names()) == 3 and "not a number" in cleanup_log.read_text(), out
    assert "go cache error, warnings 0, errors 1; Go build cache not trimmed" in summary.read_text().splitlines()[-1], summary.read_text()[-300:]
    cfg.write_text("go_cache_max_gb = 0.001\n")
    nogo = dict(env, PATH=os.pathsep.join(p for p in env["PATH"].split(os.pathsep) if not (Path(p) / "go").exists()))
    done = subprocess.run([str(BIN / "ai-cleanup")], env=nogo, capture_output=True, text=True)
    assert done.returncode == 0 and "Go build cache" not in done.stdout and len(names()) == 3, done
    assert "go cache skipped (no go)," in summary.read_text().splitlines()[-1], summary.read_text()[-200:]
    # a symlinked GOCACHE is followed to the real cache; the `gocache` config key wins over `go env`
    link = home / "gocache-link"
    link.symlink_to(gocache)
    fresh_cache(link)
    entry(0, "d", 100, "file"), entry(1, "d", 100, "file"), entry(2, "d", 100, "file")
    assert "trimmed Go build cache" in run(BIN / "ai-cleanup") and len(names()) < 3
    fresh_cache("/nonexistent")
    entry(0, "d", 100, "file"), entry(1, "d", 100, "file"), entry(2, "d", 100, "file")
    cfg.write_text(f'go_cache_max_gb = 0.001\ngocache = "{gocache}"\n')
    assert "trimmed Go build cache" in run(BIN / "ai-cleanup") and len(names()) < 3
    cfg.write_text("go_cache_max_gb = 0\n")   # off
    fresh_cache()
    entry(0, "d", 100, "file"), entry(1, "d", 100, "file"), entry(2, "d", 100, "file")
    cfg.write_text("go_cache_max_gb = 0\n")
    assert "Go build cache" not in run(BIN / "ai-cleanup") and len(names()) == 3
    cfg.unlink()
    go.unlink()
    shutil.rmtree(gocache)
    link.unlink()
    # A second run at once does nothing.
    lock = open(home / ".cache/ai-runs/setup/cleanup.flock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    assert "another run is in progress" in run(BIN / "ai-cleanup")
    lock.close()
    # Every timer's schedule is one the macOS installer reads.
    import ast, re as _re
    source = (BIN / "launchd-units").read_text()
    fn = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "calendar")
    scope = {"re": _re}
    exec(compile(ast.Module([fn], []), "calendar", "exec"), scope)
    for timer in (BIN.parent / "config/systemd").glob("*.timer"):
        line = next((l for l in timer.read_text().splitlines() if l.startswith("OnCalendar=")), None)
        if line:
            assert scope["calendar"](line.split("=", 1)[1]), timer
    assert scope["calendar"]("*-*-* 00,06:15") == [{"Hour": 0, "Minute": 15}, {"Hour": 6, "Minute": 15}]

    encoded = re.sub(r"[^a-zA-Z0-9]", "-", str(root))
    folder = home / ".claude/projects" / encoded
    folder.mkdir(parents=True)
    def event_for(cwd, text):
        return json.dumps({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cwd": str(cwd),
                           "type": "user", "message": {"content": text}})
    nested = root / "other-project"
    nested.mkdir()
    (nested / ".lonca.toml").touch()
    (folder / "fixture.jsonl").write_text("\n".join([event_for(root, "inside sample"), event_for(home, "outside sample"),
                                                    event_for(nested, "unregistered nested sample")]))
    run(BIN / "memory-review", "--dry-run")
    summary, = (home / ".cache/ai-runs/setup/history-mining").glob("review-*.md")
    assert "inside sample" in summary.read_text() and "outside sample" not in summary.read_text() and "nested sample" not in summary.read_text()
    assert not logs.exists()

    # A second linked checkout of the same repo has no lane receipt.
    run("git", "-C", root, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--allow-empty", "-m", "Fixture")
    wt_base = home / ".herdr/worktrees" / (home.name + "-project")
    wt = wt_base / "feat-demo"
    personal = wt_base / "personal"
    wt_base.mkdir(parents=True)
    run("git", "-C", root, "worktree", "add", "-qb", "feat/demo", wt)
    run("git", "-C", root, "worktree", "add", "-qb", "personal", personal)
    result = home / ".cache/ai-runs/test/demo/result"
    result.parent.mkdir(parents=True)
    lane_temp = temp / "lane-demo-private"
    lane_temp.mkdir()
    demo_id = run(BIN / "lane-record", LANE, wt, "", "fixture", "main", result, "", "feat/demo", root, root, lane_temp).strip()
    other_id = secrets.token_hex(16)
    oid = run("git", "-C", wt, "rev-parse", "HEAD").strip()
    # A merged PR can have a newer head than this checkout, with neither commit on main (e.g. a squash).
    run("git", "-C", root, "update-ref", "refs/heads/main", oid)
    revisions = []
    for _ in range(2):
        run("git", "-C", wt, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "--allow-empty", "-m", "Review revision")
        revisions.append(run("git", "-C", wt, "rev-parse", "HEAD").strip())
    run("git", "-C", wt, "reset", "--keep", revisions[0])
    prs = [{"headRefName": "feat/demo", "headRefOid": "f" * 40, "number": 1, "state": "MERGED",
            "baseRefName": "main", "isCrossRepository": False, "url": "https://github.example/own/repo/pull/1"}]
    gh = stubs / "gh"
    gh.write_text("#!/bin/sh\n"
                  f'test "$*" = "api --hostname github.example repos/own/repo/compare/{revisions[0]}...{"f" * 40} --jq .merge_base_commit.sha" '
                  f'&& {{ echo "{revisions[0]}"; exit 0; }}\n'
                  "echo '" + json.dumps(prs) + "'\n")
    # docker ps rows: container ID, name, lane ID label, Compose project label
    (stubs / "docker").write_text("#!/bin/sh\n" + f'case "$1 $2 $3" in "ps -a --no-trunc") printf "1\\tc-lane\\t{demo_id}\\t\\n'
                                  f'2\\tc-other\\t{other_id}\\t\\n3\\tc-compose\\t\\tlonca-run-{demo_id}\\n4\\tc-mine\\t\\t\\n'
                                  f'5\\tc-legacy\\t\\tlonca-lane-{LANE}\\n6\\tc-other-compose\\t\\tlonca-run-{other_id}\\n" ;;\n'
                                  f'"ps -a --format") printf "c-legacy\\t\\t\\tlonca-lane-{LANE}\\n" ;; esac\n')
    (stubs / "docker").chmod(0o755)
    cleanup_config = home / ".config/lonca/config.toml"
    dry = run(BIN / "ai-cleanup", "--dry-run")
    assert f"kept worktree {wt}:" in dry and "24h" in dry, dry
    # `lonca cleanup-merged` reuses these checks but does not wait out the activity age, and sweeps nothing else.
    dry = run(BIN / "lonca", "cleanup-merged", "--dry-run", root)
    assert f"would remove worktree {wt}" in dry and f"kept worktree {personal}: its PR is not merged" in dry, dry
    assert "temp dir" not in dry and "recorded run" not in dry and wt.exists(), dry
    assert [l.split()[3] for l in dry.splitlines() if l.startswith("would remove container")] == ["c-lane", "c-compose"], dry
    assert "legacy resources" not in dry and "network" not in dry, dry   # only what belongs to the lane it removes
    (wt / "untracked").write_text("x")   # the dry run says what a real run does: an unsaved file keeps the worktree
    dry = run(BIN / "lonca", "cleanup-merged", "--dry-run", root)
    assert f"kept worktree {wt}: dirty worktree" in dry and "would remove container" not in dry, dry
    kept = run(BIN / "lonca", "cleanup-merged", root)
    assert f"kept worktree {wt}: dirty worktree" in kept and wt.exists(), kept
    last_cleanup = (home / ".local/state/lonca/cleanup.log").read_text().splitlines()[-1]
    assert "removed 0, go cache n/a," in last_cleanup, last_cleanup
    (wt / "untracked").unlink()
    (home / "unreg").mkdir()
    (home / "unreg/.lonca.toml").write_text('name = "unreg"')   # a marker, but never `lonca init`ed
    nope = subprocess.run([BIN / "lonca", "cleanup-merged", "--dry-run", str(home / "unreg")], capture_output=True, text=True, env=env)
    assert nope.returncode and "not a registered Lonca project" in nope.stderr + nope.stdout, nope
    cleanup_config.write_text("worktree_age_hours = 0\n")
    dry = run(BIN / "ai-cleanup", "--dry-run")
    assert f"would remove worktree {wt}" in dry and f"kept worktree {personal}" in dry, dry
    assert "owner record missing" in dry and wt.exists(), dry
    gone = [line.split()[3] for line in dry.splitlines() if line.startswith("would remove container")]
    assert gone == ["c-lane", "c-compose"], dry   # only the closing lane's: its label or its reserved compose project
    assert f"legacy resources of {LANE} left for manual cleanup: container c-legacy" in dry, dry
    # A worktree in use by a process is kept, regardless of PR state and hc availability.
    nohc_stubs = home / "stubs-nohc"   # every fake CLI (gh answers the closed PRs) except hc
    nohc_stubs.mkdir()
    for cli in stubs.iterdir():
        if cli.name != "hc":
            (nohc_stubs / cli.name).symlink_to(cli)
    nohc_path = os.pathsep.join([str(nohc_stubs)] + [p for p in env["PATH"].split(os.pathsep) if p != str(stubs) and not (Path(p) / "hc").exists()])
    sitter = subprocess.Popen(["sleep", "30"], cwd=wt)
    try:
        time.sleep(1)
        res = subprocess.run([str(BIN / "ai-cleanup"), "--dry-run"], env=dict(env, PATH=nohc_path), capture_output=True, text=True)
    finally:
        sitter.terminate(); sitter.wait()
    assert res.returncode == 0 and "Traceback" not in res.stdout + res.stderr and "closed lane" not in res.stdout, res
    assert f"kept worktree {wt}: a process uses it" in res.stdout, res
    assert wt.exists()

    # All linked worktrees are discovered, including detached ones outside ~/.herdr.
    remote = home / "cleanup.git"
    run("git", "init", "-q", "--bare", remote)
    run("git", "-C", remote, "symbolic-ref", "HEAD", "refs/heads/main")
    run("git", "-C", root, "remote", "add", "cleanup", str(remote))
    run("git", "-C", root, "push", "cleanup", "main")
    old_head = run("git", "-C", personal, "rev-parse", "HEAD").strip()
    copies = {n: temp / n for n in ("detached copy", "detached local", "pushed", "dirty", "locked", "stale",
                                   "removed", "ignored-env", "ignored-local", "ignored-build", "open-clean")}
    for name, path in copies.items():
        run("git", "-C", root, "worktree", "add", "-q",
            *(["--detach"] if name.startswith("detached ") else ["-b", name]), path, old_head)
    (common / "info/exclude").write_text(".env*\n/local-settings/\n/node_modules/\n")
    for worktree, file in (("ignored-env", "node_modules/package/.env.local"),
                           ("ignored-local", "local-settings/preferences"),
                           ("ignored-build", "node_modules/package/index.js")):
        ignored = copies[worktree] / file
        ignored.parent.mkdir(parents=True)
        ignored.touch()
        assert not run("git", "-C", copies[worktree], "status", "--porcelain")
    run("git", "-C", copies["detached local"], "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--allow-empty", "-m", "Local-only detached work")
    run("git", "-C", copies["stale"], "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--allow-empty", "-m", "Work absent from server")
    stale_head = run("git", "-C", copies["stale"], "rev-parse", "HEAD").strip()
    run("git", "-C", root, "push", "cleanup", "pushed", "dirty", "locked", "stale",
        "ignored-env", "ignored-local", "ignored-build", "open-clean")
    run("git", "-C", root, "fetch", "cleanup")
    run("git", "-C", root, "push", "cleanup", "--delete", "stale")
    run("git", "-C", root, "update-ref", "refs/remotes/cleanup/stale", stale_head)
    (copies["dirty"] / "untracked").touch()
    run("git", "-C", root, "worktree", "lock", copies["locked"])
    missing_admin = Path(run("git", "-C", copies["removed"], "rev-parse", "--absolute-git-dir").strip())
    copies["removed"].rename(home / "moved-cleanup-fixture")
    run("git", "-C", root, "config", "gc.worktreePruneExpire", "now")
    (home / ".config/lonca/config.toml").write_text("worktree_age_hours = 0\n")
    open_prs = [{**prs[0], "headRefName": name, "headRefOid": old_head, "state": "OPEN"}
                for name in ("ignored-env", "open-clean")]
    gh.write_text("#!/bin/sh\necho '" + json.dumps(open_prs) + "'\n")
    out = run(BIN / "ai-cleanup", "--dry-run")
    assert f"kept worktree {copies['ignored-env']}: ignored local data" in out, out
    assert f"kept worktree {copies['ignored-local']}: ignored local data" in out, out
    assert f"would remove worktree {copies['open-clean']}" in out, out

    unknown = home / "unknown"
    run("git", "-C", home, "init", "-q", unknown)
    (unknown / ".lonca.toml").touch()
    run("git", "-C", unknown, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
        "commit", "--allow-empty", "-m", "Fixture")
    unknown_tree = temp / "nested" / "unknown-worktree"
    unknown_tree.parent.mkdir()
    run("git", "-C", unknown, "worktree", "add", "-qb", "panel", unknown_tree)
    unknown_common = unknown / ".git"
    unknown_stat = unknown_common.stat()
    unknown_receipt = registry / (hashlib.sha256(os.fsencode(unknown)).hexdigest() + ".json")
    unknown_receipt.write_text(json.dumps({"root": str(unknown), "repos": {str(unknown): {
        "ready": True, "common": str(unknown_common), "identity": [unknown_stat.st_dev, unknown_stat.st_ino]}}}))
    git_stub = stubs / "git"
    git_stub.write_text('#!/bin/sh\nif [ "$PWD" = "$HOME/unknown" ] && [ "$1 $2" = "worktree list" ]; then\n'
                        '  if [ -f "$HOME/wrong-primary" ]; then\n'
                        '    printf "worktree %s\\000\\000" "$HOME/not-the-primary"; exit 0\n'
                        '  fi\n'
                        '  exit 1\nfi\n'
                        f'exec "{shutil.which("git", path=env["PATH"])}" "$@"\n')
    git_stub.chmod(0o755)
    disposable = temp / "disposable"
    disposable.mkdir()
    prunable_state = home / ".local/state/lonca/cleanup-prunable.json"
    prunable_state.write_text(json.dumps({str(unknown): [str(unknown_tree)], str(home / "unregistered"): []}))
    # A rate limit removes PR evidence. Independently backed-up clean trees remain eligible.
    gh.write_text("#!/bin/sh\necho 'HTTP 403: API rate limit exceeded' >&2\nexit 1\n")
    out = run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    assert all(not copies[n].exists() for n in ("detached copy", "pushed", "ignored-build", "open-clean")), out
    assert all(copies[n].exists() for n in ("dirty", "locked", "stale", "detached local", "ignored-env", "ignored-local")), out
    assert f"kept worktree {wt}: no merged PR" in out and wt.exists(), out
    assert missing_admin.is_dir(), out
    assert f"kept worktree {copies['removed']}: missing or unverified worktree directory" in out, out
    assert str(copies["removed"]) not in run(BIN / "ai-cleanup"), "missing checkout should be logged only once"
    assert f"could not list worktrees of {unknown}" in out and unknown_tree.is_dir() and not disposable.exists(), out
    assert set(json.loads(prunable_state.read_text())) == {str(root), str(unknown)}
    (home / "wrong-primary").touch()
    out = run(BIN / "ai-cleanup", "--dry-run")
    assert f"skipped worktrees of {unknown}: primary checkout does not match" in out, out
    git_stub.unlink()
    unknown_receipt.unlink()
    assert "refs/heads/pushed" in run("git", "-C", root, "show-ref"), out
    assert "refs/heads/feat/demo" in run("git", "-C", root, "show-ref"), out
    assert not personal.exists() and "refs/heads/personal" in run("git", "-C", root, "show-ref"), out

    owned_tree = wt_base / "owned"
    run("git", "-C", root, "worktree", "add", "-qb", "owned", owned_tree, revisions[0])
    owned_temp = temp / "lane-owned"
    owned_temp.mkdir()
    run(BIN / "lane-record", "lane-owned", owned_tree, "lead-1", "fixture", "main",
        result.parent / "owned", "", "owned", root, root, owned_temp, "1")
    prs.append({**prs[0], "headRefName": "owned", "headRefOid": revisions[1], "number": 2})
    gh.write_text("#!/bin/sh\necho '" + json.dumps(prs[1:]) + "'\n")
    claude_records = home / ".claude/plugins/installed_plugins.json"

    def plugin_records(*folders):
        claude_records.parent.mkdir(parents=True, exist_ok=True)
        claude_records.write_text(json.dumps({"version": 2, "plugins": {"p@m": [{"scope": "local", "projectPath": str(f)} for f in folders]}}))

    def plugin_paths():
        return [row["projectPath"] for row in json.loads(claude_records.read_text())["plugins"]["p@m"]]

    plugin_records(owned_tree, root)
    out = run(BIN / "ai-cleanup")
    assert not owned_tree.exists() and "deleted lane branch owned" in out, out
    assert plugin_paths() == [str(root)] and "dropped 1 plugin record(s)" in out, (plugin_paths(), out)
    assert set(json.loads(prunable_state.read_text())) == {str(root)}
    assert "refs/heads/owned" not in run("git", "-C", root, "show-ref"), out
    # lonca#1956: a lane that marks someone else's branch as its own creation in its record does not get it deleted
    borrowed_tree, borrowed_temp = wt_base / "borrowed", temp / "lane-borrowed"
    run("git", "-C", root, "worktree", "add", "-qb", "borrowed", borrowed_tree, revisions[0])
    borrowed_temp.mkdir()
    run(BIN / "lane-record", "lane-borrowed", borrowed_tree, "lead-1", "fixture", "main",
        result.parent / "borrowed", "", "borrowed", root, root, borrowed_temp, "0")
    borrowed = result.parent / "borrowed.lane.json"
    borrowed.write_text(json.dumps({**json.loads(borrowed.read_text()), "branch_created": True}))
    gh.write_text("#!/bin/sh\necho '" + json.dumps([{**prs[-1], "headRefName": "borrowed", "number": 3}]) + "'\n")
    out = run(BIN / "ai-cleanup")
    assert not borrowed_tree.exists() and "deleted lane branch" not in out, out
    assert "refs/heads/borrowed" in run("git", "-C", root, "show-ref"), out
    run("git", "-C", root, "remote", "remove", "cleanup")
    for bad in (wt, wt / "inside"):   # a worktree, or a folder in one, is not a dedicated temp dir
        (home / ".config/lonca/config.toml").write_text(f'tmpdir = "{bad}"\n')
        assert "not swept" in run(BIN / "ai-cleanup", "--dry-run", "--tmp-age-hours", "0"), bad
    (home / ".config/lonca/config.toml").unlink()

    run("git", "-C", root, "remote", "add", "origin", "https://example.invalid/own/repo.git")
    tasks = [{"key": "test#" + str(i), "title": name, "status": "doing",
              "url": "https://example.invalid/" + name + "/issues/1"} for i, name in enumerate(("own/repo", "other/no"))]
    # the board "renamed" is found by its linked repo (the registered project is called "test"); "test" itself has
    # no repos and is found by name; "orphan" is linked to nothing registered and is skipped with one line
    board = {"projects": [{"slug": "renamed", "repos": ["own/repo", "other/no"], "tasks": tasks},
                          {"slug": "test", "repos": [], "tasks": [{"key": "test#9", "title": "by name", "status": "doing",
                                                                    "url": "https://example.invalid/own/repo/issues/1"},
                                                                   {"key": "test#10", "title": "reopened", "status": "doing", "url": "https://example.invalid/own/repo/issues/1",
                                                                    "comments": [{"body": "issue closed (own/repo#1)", "author": "kanzo-sync"}]},
                                                                   {"key": "test#11", "title": "marker typed by someone else", "status": "doing", "url": "https://example.invalid/own/repo/issues/1",
                                                                    "comments": [{"body": "issue closed (own/repo#1)", "author": "claude-code"}]}]},
                          {"slug": "orphan", "repos": ["else/where"], "tasks": [{"key": "orphan#1", "title": "x", "status": "doing",  # lonca:allow-secret (a Kanzo card key, not a credential)
                                                                                  "url": "https://example.invalid/own/repo/issues/1"}]}]}
    # export prints the board; `mcp` answers update_task/add_comment and logs them to kanzo-calls; add_comment fails once
    # (kanzo-fail-once file), or always (kanzo-fail-always file)
    (home / "board.json").write_text(json.dumps(board))
    (stubs / "kanzo").write_text('''#!/usr/bin/env python3
import json, os, sys
home = os.environ["HOME"]
if sys.argv[1:] == ["export", "--format", "json"]:
    sys.stdout.write(open(home + "/board.json").read()); sys.exit(0)
if sys.argv[1:] != ["mcp"]:
    sys.exit(1)
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "kanzo", "version": "0"}}
    if m["method"] == "tools/call":
        a = m["params"]
        open(home + "/kanzo-calls", "a").write(json.dumps([a["name"], a["arguments"]]) + "\\n")
        fail = a["name"] == "add_comment" and (os.path.exists(home + "/kanzo-fail-always") or (os.path.exists(home + "/kanzo-fail-once") and not os.remove(home + "/kanzo-fail-once")))
        result = {"content": [{"type": "text", "text": "no" if fail else "ok"}], "isError": bool(fail)}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)
''')
    gh.write_text("""#!/bin/sh
echo "$*" >> "$HOME/calls"
case "$*" in
  "auth status") echo "Logged in to example.invalid account fixture" ;;
  *" user") echo '{"login":"fixture"}' ;;
  *"/issues/1") echo '{"state":"closed"}' ;;
  *) echo '[]' ;;
esac
""")
    out = run(BIN / "kanzo-sync", "--dry-run")
    assert "own/repo#1" in out and "other/no" not in logs.read_text()
    assert "test#10: doing -> done" not in out and "test#10: issue closed (own/repo#1): card was reopened" in out, out
    assert "test#11: doing -> done" in out and "test#11: issue closed (own/repo#1): card was reopened" not in out, out   # lonca#1739
    assert "test#0: doing -> done" in out and "test#9: doing -> done" in out and "orphan#1: doing" not in out, out
    assert out.count("kanzo board orphan: linked to no registered checkout; skipped") == 1, out
    # a comment that fails once is retried; one that keeps failing is logged (the comment is the "closed for this PR" marker)
    (stubs / "kanzo").chmod(0o755)
    calls_file = home / "kanzo-calls"
    (home / "kanzo-fail-once").write_text("")
    out = run(BIN / "kanzo-sync")
    comments = [json.loads(l)[1]["body"] for l in calls_file.read_text().splitlines() if json.loads(l)[0] == "add_comment"]
    assert comments[0] == comments[1] and "comment not added" not in out, (comments, out)
    calls_file.unlink(); (home / "kanzo-fail-always").write_text("")
    out = run(BIN / "kanzo-sync")
    assert "comment not added" in out and "may close the card again" in out, out
    (home / "kanzo-fail-always").unlink(); calls_file.unlink()
    # lonca#1751: the record of closed cards is state, not comments; a reopened card stays open whatever anyone comments
    closed_state = home / ".local/state/lonca/kanzo-sync-closed.json"
    assert "test#0" in json.loads(closed_state.read_text()), closed_state
    # lonca#1787: an unreadable record is kept aside and rebuilt from the marker comments, not read as `{}`
    good = closed_state.read_text()
    closed_state.write_text('{"test#0": ["PR merged (x/y#1)"')
    run(BIN / "kanzo-sync", "--dry-run")
    assert closed_state.read_text().startswith('{"test#0": ["PR merged'), "a dry run must not touch the file"
    out = run(BIN / "kanzo-sync")
    aside = list(closed_state.parent.glob("kanzo-sync-closed.json.bad.*"))
    assert len(aside) == 1 and aside[0].read_text().startswith('{"test#0": ["PR merged') and "kept as" in out, (aside, out)
    assert "test#0" in json.loads(closed_state.read_text()), closed_state.read_text()
    for n in range(5):   # only the newest 3 kept files stay
        closed_state.write_text("{broken")
        run(BIN / "kanzo-sync")
        time.sleep(1.1)
    assert len(list(closed_state.parent.glob("kanzo-sync-closed.json.bad.*"))) == 3, list(closed_state.parent.iterdir())
    for stale in closed_state.parent.glob("kanzo-sync-closed.json.bad.*"):
        stale.unlink()
    # records are never pruned: a record of a card this run does not see stays (the file is shared by every board)
    closed_state.write_text(json.dumps({**json.loads(good), "other-board#1": ["PR merged (x/y#1)"]}))
    run(BIN / "kanzo-sync")
    kept = json.loads(closed_state.read_text())
    assert "other-board#1" in kept and "test#0" in kept and "test#10" in kept, kept
    board = json.loads((home / "board.json").read_text())
    tasks = board["projects"][1]["tasks"]
    for t in tasks:
        if t["key"] == "test#10":
            t["comments"] = []                       # erased marker: still reopened from state
        elif t["key"] == "test#11":
            t["comments"] = [{"body": "issue closed (own/repo#1)", "author": "kanzo-sync"}]
    tasks.append({"key": "test#12", "title": "forged marker", "status": "doing", "url": "https://example.invalid/own/repo/issues/1",
                  "comments": [{"body": "issue closed (own/repo#1)", "author": "kanzo-sync"}]})
    (home / "board.json").write_text(json.dumps(board))
    out = run(BIN / "kanzo-sync", "--dry-run")
    assert "test#10: doing -> done" not in out and "test#10: issue closed (own/repo#1): card was reopened" in out, out
    assert "test#12: doing -> done" in out and "test#12: issue closed (own/repo#1): card was reopened" not in out, out
    # overlapping runs merge per card under the state lock; "PR open" is never a closed record
    for mark, key, url in (("A", "test#20", "https://example.invalid/own/repo/issues/1"),
                           ("B", "test#21", "https://example.invalid/own/repo/issues/1"),
                           ("open", "test#22", "https://example.invalid/own/repo/pull/2")):
        b = {"projects": [{"slug": "renamed", "repos": ["own/repo"], "tasks": [
            {"key": key, "title": mark, "status": "doing", "url": url}]}]}
        (home / f"board-{mark}.json").write_text(json.dumps(b))
    (stubs / "kanzo").write_text('''#!/usr/bin/env python3
import json, os, sys, time
home = os.environ["HOME"]; mark = os.environ["MARK"]
if sys.argv[1:] == ["export", "--format", "json"]:
    sys.stdout.write(open(f"{home}/board-{mark}.json").read()); sys.exit(0)
if sys.argv[1:] != ["mcp"]:
    sys.exit(1)
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m:
        continue
    result = {"protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "kanzo", "version": "0"}}
    if m["method"] == "tools/call":
        a = m["params"]
        if mark in ("A", "B") and a["name"] == "update_task":
            open(f"{home}/writer-{mark}", "w").write("")
            end = time.time() + 10
            while not all(os.path.exists(f"{home}/writer-{w}") for w in ("A", "B")) and time.time() < end:
                time.sleep(0.02)
        result = {"content": [{"type": "text", "text": "ok"}]}
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": result}), flush=True)
''')
    (stubs / "kanzo").chmod(0o755)
    (stubs / "gh").write_text("""#!/bin/sh
case "$*" in
  "auth status") echo "Logged in to example.invalid account fixture" ;;
  *" user") echo '{"login":"fixture"}' ;;
  *"/issues/1") echo '{"state":"closed"}' ;;
  *"/issues/2") echo '{"state":"open","pull_request":{}}' ;;
  *) echo '[]' ;;
esac
""")
    (stubs / "gh").chmod(0o755)
    writers = [subprocess.Popen([str(BIN / "kanzo-sync")], env={**env, "MARK": m}, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE) for m in ("A", "B")]
    for p in writers:
        o, e = p.communicate(timeout=20)
        assert p.returncode == 0 and "Traceback" not in o + e, (o, e)
    recorded = json.loads(closed_state.read_text())
    assert "test#20" in recorded and "test#21" in recorded, recorded
    opened = subprocess.run([str(BIN / "kanzo-sync")], env={**env, "MARK": "open"}, text=True, capture_output=True)
    assert opened.returncode == 0 and "test#22: doing -> review" in opened.stdout, (opened.stdout, opened.stderr)
    recorded = json.loads(closed_state.read_text())
    assert "test#22" not in recorded and "test#20" in recorded and "test#21" in recorded, recorded   # a run that sees only this board leaves A's and B's records alone
    # the brief's cards: "Card:" mid-line, a "Cards:" list, duplicates once, other `x#1` text ignored
    brief = home / "cards.brief.md"
    brief.write_text("# Lane\nDo it first. Card: lonca#1554.\nCards: lonca#1006; lonca#1555 / foo#9 (any separator)\nDiscard: bar#3\nCard: lonca#1554\nCard: baz#4 is NOT used\nCard: lonca#1554, then prose qux#5\nCard: ex#6 and ex#7\n")
    assert run(BIN / "kanzo-sync", "cards", brief).split() == ["lonca#1554", "lonca#1006", "lonca#1555", "foo#9", "ex#6", "ex#7"], run(BIN / "kanzo-sync", "cards", brief)
    brief.write_text("no card here\n")
    assert run(BIN / "kanzo-sync", "cards", brief).strip() == ""

    # Read lanes on temp copies: watched when the copy's marker names a registered project, else not.
    (stubs / "hc").write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
import time
terms = json.loads((home / "terms.json").read_text())
with open(home / "hc.calls", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
# a kill lands `kill.delay` seconds later (the real one is async); until then the terminal stays live
killed = json.loads((home / "killed.json").read_text()) if (home / "killed.json").exists() else {}
delay = float((home / "kill.delay").read_text()) if (home / "kill.delay").exists() else 0
def landed(t):
    at = max((killed.get(t.get(k), 0) for k in ("address", "name")), default=0)
    return dict(t, state="finished") if at and time.time() >= at + delay else t
if (home / "hang").exists() and " ".join(sys.argv[1:3]) == (home / "hang").read_text():
    time.sleep(30)   # an hc call that never answers (the caller's timeout ends it)
if sys.argv[1] == "run" and (home / "run.py").exists():   # `hc run` starts the terminal: the fake one appears only now
    code = (home / "run.py").read_text(); (home / "run.py").unlink(); exec(code)
if sys.argv[1] == "send" and (home / "send.sleep").exists():
    time.sleep(float((home / "send.sleep").read_text()))
if sys.argv[1:3] == ["send", "sess-1"] and " STALE:" in sys.argv[-1]:
    deadline = time.monotonic() + 40
    while (home / "stale-send.hold").exists():
        assert time.monotonic() < deadline, "test did not release STALE delivery"
        time.sleep(0.02)
if sys.argv[1] == "send" and (home / "send.fail").exists():   # hc says the terminal is gone
    print(json.dumps({"error": {"kind": "not_found", "message": "no terminal"}}), file=sys.stderr)
    sys.exit(3)
if sys.argv[1] == "send" and (home / "send.blocked").exists():
    sys.exit(9)
if sys.argv[1] == "kill":
    killed[sys.argv[2]] = time.time(); (home / "killed.json").write_text(json.dumps(killed))
    if (home / "killhook.py").exists():
        exec((home / "killhook.py").read_text())
if sys.argv[1] == "kill" and (home / "statefile").exists():
    state = Path((home / "statefile").read_text())
    (home / "kill.state").write_text(state.read_text() if state.exists() else "")
if sys.argv[1:3] == ["get", (home / "hook.name").read_text() if (home / "hook.name").exists() else "race-lane"] and (home / "hook.py").exists():
    code = (home / "hook.py").read_text(); (home / "hook.py").unlink(); exec(code)
if sys.argv[1] == "ls" and "--json" in sys.argv:   # `lanes` asks for --all
    print(json.dumps({"terminals": [{"address": "lead-1", "agent": "claude", "state": "live", "cwd": terms["lead-cwd"]}] + [landed(t) for t in terms.get("extra", [])]}))
elif sys.argv[1] == "get" and sys.argv[2] == "lead-1":
    print(json.dumps({"labels": {"lonca.role": "lead"}, "foreground": {"cwd": terms["lead-cwd"]}}))
elif sys.argv[1] == "get":
    if sys.argv[2] not in terms:   # what hc says about a terminal that does not exist
        print(json.dumps({"error": {"kind": "not_found", "message": "no terminal"}}), file=sys.stderr)
        sys.exit(3)
    print(json.dumps(landed(dict(terms[sys.argv[2]], name=sys.argv[2]))))
""")
    terms = home / "terms.json"
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    def state_of(temp_dir):
        key = lambda p: hashlib.sha256(os.fsencode(p)).hexdigest()
        return home / ".local/state/lonca/activity" / key(root) / "watch" / (key(temp_dir) + ".json")

    lanes = {}
    for lane, name in (("copy-ours", "test"), ("copy-stranger", "stranger")):
        copy = home / "copies" / lane / "src"
        copy.mkdir(parents=True)
        (copy / ".lonca.toml").write_text(f'name = "{name}"')
        result = home / ".cache/ai-runs" / name / lane / "read.result.md"
        result.parent.mkdir(parents=True)
        ltemp = temp / ("lane-" + lane)
        ltemp.mkdir()
        run(BIN / "lane-record", lane, copy, "lead-1", "omp:fixture", "-", result, "", "", copy, copy, ltemp)
        lanes[lane] = result
    calls = home / "hc.calls"
    gh_before = logs.read_text()
    working = {"state": "live", "status": "working"}
    terms.write_text(json.dumps({"lead-cwd": str(root), "copy-ours": working, LANE: working}))
    out = run(BIN / "lane-watch")
    assert "STALLED: copy-ours" not in out and "STALLED: copy-stranger" not in out
    assert "copy-stranger" not in calls.read_text()
    copy_marker = home / "copies/copy-ours/src/.lonca.toml"
    saved_marker = copy_marker.read_bytes()
    notice = "UNWATCHED: copy-ours"
    copy_state = state_of(temp / "lane-copy-ours")
    copy_state.parent.mkdir(parents=True, exist_ok=True)
    copy_state.write_text(json.dumps({"paused": True}))
    for _ in range(2):  # a repaired copy rejoins the watcher and may report a later break
        before = len(calls.read_text())
        copy_marker.write_bytes(b"\xff")
        out = run(BIN / "lane-watch")
        assert out.count(notice) == 1 and "its temporary copy no longer resolves" in out, out
        assert notice not in run(BIN / "lane-watch")
        sent = calls.read_text()[before:]
        assert sum(line.startswith("send lead-1 -- ") and notice in line for line in sent.splitlines()) == 1, sent
        assert "get copy-ours" not in sent, sent  # uncertain copy identity must not drive terminal or worktree actions
        copy_marker.write_bytes(saved_marker)
        assert notice not in run(BIN / "lane-watch")
        assert json.loads(copy_state.read_text()) == {"paused": True}

    # The receipt still identifies the owner of a valid copy even when its own marker cannot be read.
    owner_marker = root / ".lonca.toml"
    saved_owner = owner_marker.read_bytes()
    owner_marker.write_bytes(b"\xff")
    before = len(calls.read_text())
    out = run(BIN / "lane-watch")
    assert notice + " — its registered project's marker could not be resolved." in out, out
    assert notice not in run(BIN / "lane-watch")
    assert notice not in calls.read_text()[before:]
    assert json.loads(copy_state.read_text()).get("unwatched_pending")
    owner_marker.write_bytes(saved_owner)
    copy_marker.write_bytes(b"\xff")
    assert notice in run(BIN / "lane-watch")   # now the registered lead can be verified
    copy_marker.write_bytes(saved_marker)
    assert notice not in run(BIN / "lane-watch")
    copy_state.unlink()
    for result in lanes.values():
        result.write_text("report")
        os.utime(result, (time.time() - 700, time.time() - 700))
    terms.write_text(json.dumps({"lead-cwd": str(root), "copy-ours": {"state": "finished"}, LANE: working,
                                 "copy-stranger": {"state": "finished"}}))
    out = run(BIN / "lane-watch")
    assert "removed the finished terminal of read lane copy-ours" in out and "READY" not in out
    assert "rm copy-ours" in calls.read_text().splitlines() and "copy-stranger" not in calls.read_text()
    assert "pr list --head" not in logs.read_text()[len(gh_before):]   # a read lane has no PR to check
    # STUCK notices through the real lane-watch and its state file: blocked, clear, blocked again = two notices (a nested value shared with
    # the saved state once made the reset invisible and the second notice never came)
    sres = home / ".cache/ai-runs/test/stuck-read/result"
    sres.parent.mkdir(parents=True)
    stemp = temp / "lane-stuck-read"
    stemp.mkdir()
    run(BIN / "lane-record", "stuck-read", root, "lead-1", "codex:fixture", "-", sres, "", "", root, root, stemp)
    def tick(status):
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: working, "stuck-read": {
            "state": "live", "status": status, "address": "t-stuck", "cwd": str(root), "labels": {"lonca.run": str(stemp)}}}))
        return run(BIN / "lane-watch").count("STUCK: stuck-read")
    assert [tick("blocked"), tick("blocked"), tick("working"), tick("blocked")] == [1, 0, 0, 1]
    assert [tick("blocked"), tick("working"), tick("working")] == [0, 0, 0]
    marker = root / ".lonca.toml"
    original = marker.read_text()
    marker.write_text(original.rstrip() + '\nsecrets = ["./unreadable-values.txt"]\n')
    unreadable = root / "unreadable-values.txt"
    log = home / ".cache/ai-runs/setup/lane-watch.log"
    warning = "declared secrets file ./unreadable-values.txt was not scanned"
    for count, data in enumerate((b"\xff", b"\xff\xfe"), 1):
        unreadable.write_bytes(data)
        tick("blocked")
        tick("blocked")
        assert log.read_text().count(warning) == count
    unreadable.unlink()
    marker.write_text(original)
    terms.write_text(json.dumps({"lead-cwd": str(root), LANE: working}))
    run(BIN / "lane-watch")   # the lane's terminal is gone: STALLED is another notice, the STUCK state is not needed any more
    dead = home / ".cache/ai-runs/test/dead/result"
    dead.parent.mkdir(parents=True)
    dead_temp = temp / "lane-dead-read"
    dead_temp.mkdir()
    run(BIN / "lane-record", "dead-read", root, "lead-1", "codex:fixture", "-", dead, "", "", root, root, dead_temp)
    dead_term = {"state": "finished", "address": "t-dead", "cwd": str(root),
                 "labels": {"lonca.run": str(dead_temp)}, "exit_code": 1}
    terms.write_text(json.dumps({"lead-cwd": str(root), "dead-read": dead_term, LANE: working}))
    assert "STALLED: dead-read" in run(BIN / "lane-watch")
    dead_state = (home / ".local/state/lonca/activity" / digest / "watch" /
                  (hashlib.sha256(os.fsencode(dead_temp)).hexdigest() + ".json"))
    assert not json.loads(dead_state.read_text()).get("closed")
    assert "rm t-dead" not in calls.read_text().splitlines()
    no_proc = """import runpy, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import lonca_registry
lonca_registry.lane_work = lambda *a, **kw: None
is_dir = Path.is_dir
Path.is_dir = lambda path: path != Path("/proc") and is_dir(path)
runpy.run_path(sys.argv[1], run_name="__main__")
"""
    run("python3", "-c", no_proc, BIN / "lane-watch")
    assert not json.loads(dead_state.read_text()).get("closed")
    assert "STALLED: dead-read" not in run(BIN / "lane-watch")
    assert json.loads(dead_state.read_text())["closed_by"] == "lane-watch"
    assert "rm t-dead" in calls.read_text().splitlines()
    terms.write_text(json.dumps({"lead-cwd": str(root), LANE: working}))
    assert "STALLED: dead-read" not in run(BIN / "lane-watch")

    # a read lane whose launcher already sent its failure DONE (and left `<result>.failed`) is not STALLED a second time; one without is
    for tag, agent, failed_by_launcher in (("failed-read", "claude-api:x", True), ("failed-omp", "omp:fixture", True), ("silent-read", "omp:fixture", False)):
        res_f = home / f".cache/ai-runs/test/{tag}/result"; res_f.parent.mkdir(parents=True)
        tmp_f = temp / f"lane-{tag}"; tmp_f.mkdir()
        run(BIN / "lane-record", tag, root, "lead-1", agent, "-", res_f, "", "", root, root, tmp_f)
        if failed_by_launcher:
            Path(str(res_f) + ".failed").write_text("1\n")
        terms.write_text(json.dumps({"lead-cwd": str(root), tag: {"state": "finished", "address": f"t-{tag}", "cwd": str(root), "labels": {"lonca.run": str(tmp_f)}, "exit_code": 1}, LANE: working}))
        assert (f"STALLED: {tag}" in run(BIN / "lane-watch")) == (not failed_by_launcher), tag
    reported_copy = wt_base / "read-reported-mac"
    run("git", "-C", root, "worktree", "add", "-q", "--detach", reported_copy)
    reported = home / ".cache/ai-runs/test/reported-mac/result"
    reported.parent.mkdir(parents=True)
    reported.write_text("report")
    os.utime(reported, (time.time() - 700, time.time() - 700))
    reported_temp = temp / "lane-reported-mac"
    reported_temp.mkdir()
    run(BIN / "lane-record", "reported-mac", reported_copy, "lead-1", "omp:fixture", "-", reported,
        "", "", root, root, reported_temp)
    terms.write_text(json.dumps({"lead-cwd": str(root), "reported-mac": dict(dead_term, cwd=str(reported_copy)),
                                 LANE: working}))
    out = run("python3", "-c", no_proc, BIN / "lane-watch")
    assert "rm reported-mac" in calls.read_text().splitlines() and reported_copy.is_dir() and reported_temp.is_dir(), out
    assert f"kept worktree {reported_copy}: process scan unavailable" in out, out
    # lane_work, by how a process was started: the agent starts its helpers (LSP, MCP servers) itself, work comes from the
    # shell it runs tool commands in. Helpers are the agent's direct non-shell children; the idle tool shell is not work.
    probe = """from collections import Counter
import contextlib, json, os, secrets, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import lonca_registry
lonca_registry.CGROUP = lonca_registry.Path("/nonexistent")   # the probe may itself run in a lane scope
from lonca_registry import lane_work
lane_id, other_id = secrets.token_hex(16), secrets.token_hex(16)
test_env = {"LONCA_LANE": "probe-" + secrets.token_hex(4), "LONCA_LANE_ID": lane_id, "PATH": "/usr/bin:/bin"}
rec = {"name": test_env["LONCA_LANE"], "lane_id": lane_id, "temp": "/probe-" + lane_id}
def marked_processes(pid, marker):
    entry = Path("/proc") / str(pid)
    try:
        variables = (entry / "environ").read_bytes().split(b"\\0")
        program = (entry / "comm").read_text().strip()
        children = (entry / "task" / str(pid) / "children").read_text().split()
    except (FileNotFoundError, ProcessLookupError):
        return
    if marker in variables:
        yield program
    for child in children:
        yield from marked_processes(child, marker)
def wait_for(pid, marker, **expected):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        programs = Counter(marked_processes(pid, marker.encode()))
        if programs and all(programs[program] >= count for program, count in expected.items()):
            return
        time.sleep(0.01)
    raise AssertionError(f"fixture processes did not start: {expected}")
def start(stack, args, env):
    p = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, start_new_session=True)
    stack.callback(p.wait)
    stack.callback(os.killpg, p.pid, 9)
    return p
with contextlib.ExitStack() as stack:
    agent = start(stack, ["sh", "-c", sys.argv[2]], test_env)
    other = start(stack, ["sleep", "600"], dict(test_env, LONCA_LANE_ID=other_id))
    bare = start(stack, ["sleep", "600"], {k: v for k, v in test_env.items() if k != "LONCA_LANE_ID"})
    wait_for(other.pid, "LONCA_LANE_ID=" + other_id, sleep=1)
    wait_for(bare.pid, "LONCA_LANE=" + test_env["LONCA_LANE"], sleep=1)
    wait_for(agent.pid, "LONCA_LANE_ID=" + lane_id, **json.loads(sys.argv[4]))
    if sys.argv[3] == "detached":
        detached = start(stack, ["sleep", "600"], test_env)
        wait_for(detached.pid, "LONCA_LANE_ID=" + lane_id, sleep=1)
    if sys.argv[3] == "legacy":
        rec.pop("lane_id")
        path = rec["temp"] + "/lane.env"
        legacy = start(stack, ["sleep", "600"], dict(test_env, LONCA_LANE_ID="", LONCA_LANE_ENV=path))
        wait_for(legacy.pid, "LONCA_LANE_ENV=" + path, sleep=1)
    lonca_registry.HELPER_GRACE_S = float(sys.argv[5]) if len(sys.argv) > 5 else 120
    print(json.dumps(lane_work(rec, agent.pid, shell_tools=sys.argv[3] != "direct")))
"""
    helper = "tail -f /dev/null & sleep 500 & "   # direct non-shell children
    tool = "sh -c 'tail -f /dev/null; true' mcp-server & "     # a tool shell's command, mentioning mcp-server
    def probed(script, mode="shell", grace="120", **expected):
        return json.loads(run("python3", "-c", probe, str(BIN), script + "wait", mode, json.dumps(expected), grace))
    assert probed(helper, tail=1, sleep=1) == [], "a helper counted as work"
    assert probed(helper + tool, tail=2, sleep=1) == ["tail"], "tool command missed or helper counted"
    # an agent that runs its tool commands as direct children (no shell) is judged by start-up time instead
    assert probed("sleep 500 & ", "direct", sleep=1) == [], "start-up child counted"
    # omp's own `omp __omp_worker_daemon_broker` child (started long after the agent) is not work; any other late direct child is
    broker = home / "omp"; broker.write_text("#!/bin/sh\nsleep 500\n"); broker.chmod(0o755)
    assert probed(f"sh {broker} __omp_worker_daemon_broker & ", "direct", "0", sleep=1) == [], "omp's broker daemon counted as work"
    assert probed("sleep 500 & ", "direct", "0", sleep=1) == ["sleep"], "a late direct child is not a helper"
    assert probed(f"sh {broker} -a -b __omp_worker_daemon_broker & ", "direct", "0", sleep=1) == [], "a flag before the broker name"
    assert probed(f"sh {broker} --other-flag & ", "direct", "0", sleep=1) == ["sh", "sleep"], "only the broker is excluded"
    assert probed(helper, "detached") == ["sleep"], "a detached job missed"
    assert probed(helper, "legacy") == ["sleep"], "the legacy lane's private env path was missed"
    # stale_shells: a tool shell of the agent older than min_age (and what runs in it) is reported; helpers and young shells are not
    stale_probe = """import json, os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
from lonca_registry import stale_shells
agent = subprocess.Popen(["sh", "-c", sys.argv[2]], env={"PATH": "/usr/bin:/bin"}, stdout=subprocess.DEVNULL, start_new_session=True)
try:
    time.sleep(1)
    got = stale_shells([agent.pid], float(sys.argv[3])).get(agent.pid, ([], []))
    print(json.dumps(got[1]))
finally:
    os.killpg(agent.pid, 9)
    agent.wait()
"""
    stale = lambda script, age: json.loads(run("python3", "-c", stale_probe, str(BIN), script + "wait", age))
    assert stale(helper + tool, "0") == ["sh", "tail"], "a forgotten tool shell and its job missed, or a helper counted"
    assert stale(helper + tool, "3600") == [] and stale(helper, "0") == [], "a young shell or a helper counted"
    # A detached process, a container, or a child terminal keeps its lane open.
    def lane_json(**fields):
        f = Path(str(demo) + ".lane.json"); d = json.loads(f.read_text()); d.update(fields); f.write_text(json.dumps(d))
    demo = home / ".cache/ai-runs/test/demo/result"
    secret = "--token=hunter2"
    running = subprocess.Popen(["python3", "-c", "import time; print('ready', flush=True); time.sleep(600)", secret],
                               env={**env, "LONCA_LANE": LANE, "LONCA_LANE_ID": demo_id}, stdout=subprocess.PIPE, text=True)
    try:
        assert select.select([running.stdout], [], [], 10)[0] and running.stdout.readline() == "ready\n"
        bare = home / "origin.git"
        run("git", "init", "-q", "--bare", bare)
        run("git", "-C", root, "remote", "set-url", "origin", str(bare))
        run("git", "-C", root, "update-ref", "refs/remotes/origin/main", "HEAD")
        terms.write_text(json.dumps({"lead-cwd": str(root)}))
        out = run(BIN / "lane-watch")   # no report, its terminal is gone: STALLED names what still runs, never its arguments
        assert f"STALLED: {LANE}" in out and "still running (" in out and "hunter2" not in out, out
        assert "hunter2" not in (home / ".cache/ai-runs/setup/lane-watch.log").read_text()
        # a session outside the lanes with a forgotten tool shell is told once, in its own input, without command lines
        agent = subprocess.Popen(["sh", "-c", "sh -c 'sleep 600; true # --token=hunter2' & wait"], start_new_session=True)
        try:
            time.sleep(1)
            before = terms.read_text()
            terms.write_text(json.dumps({"lead-cwd": str(root), "sess-1": {"address": "sess-1", "foreground": {"pid": agent.pid}},
                                         "extra": [{"address": "sess-1", "agent": "claude", "state": "live", "cwd": str(home)}]}))
            sent = lambda: [l for l in calls.read_text().splitlines() if l.startswith("send sess-1 [LONCA lane-watch") and " STALE:" in l]
            run(BIN / "lane-watch")
            assert not sent(), "a young shell was reported"
            lw_env = dict(env, LONCA_STALE_HOURS="0", LONCA_HC_TIMEOUT="45")
            # A manual watcher and the timer can overlap while the first send is still in hc.
            hold = home / "stale-send.hold"
            hold.touch()
            cmd = [str(BIN / "lane-watch")]
            with subprocess.Popen(cmd, env=lw_env, stdout=subprocess.PIPE, text=True) as first:
                try:
                    deadline = time.monotonic() + 15
                    while not sent() and first.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    assert len(sent()) == 1 and first.poll() is None
                    second = subprocess.run(cmd, env=lw_env, capture_output=True, text=True, check=True, timeout=20)
                    assert first.poll() is None and len(sent()) == 1, second
                finally:
                    hold.unlink()
                    try:
                        first_out = first.communicate(timeout=10)[0]
                    finally:
                        if first.poll() is None:
                            first.kill()
                out = first_out + second.stdout
            assert len(sent()) == 1 and "sleep" in sent()[0] and "hunter2" not in out + sent()[0], out
            subprocess.run([str(BIN / "lane-watch")], env=lw_env, capture_output=True, text=True)
            assert len(sent()) == 1, "told again for the same shells"
            # a loop starts a new child each round: the root shell is what identifies it, so no second message
            os.killpg(agent.pid, 9); agent.wait()
            agent = subprocess.Popen(["sh", "-c", "sh -c 'while :; do sleep 1; done' & wait"], start_new_session=True)
            time.sleep(1)
            terms.write_text(json.dumps({"lead-cwd": str(root), "sess-1": {"address": "sess-1", "foreground": {"pid": agent.pid}},
                                         "extra": [{"address": "sess-1", "agent": "claude", "state": "live", "cwd": str(home)}]}))
            for _ in range(3):
                subprocess.run([str(BIN / "lane-watch")], env=lw_env, capture_output=True, text=True); time.sleep(1.2)
            assert len(sent()) == 2, "a churning loop was reported again and again: " + str(len(sent()))
            # hc cannot describe the session (hang): the state lock is free meanwhile and what was told is kept
            (home / "hang").write_text("get sess-1")
            slow = subprocess.Popen([str(BIN / "lane-watch")], env=dict(lw_env, LONCA_HC_TIMEOUT="6"), stdout=subprocess.DEVNULL)
            time.sleep(2)
            lock = home / ".local/state/lonca/stale-shells.lock"
            if lock.exists():
                with open(lock, "a") as f:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)   # raises while lane-watch holds the lock across its hc calls
            slow.wait()
            (home / "hang").unlink()
            subprocess.run([str(BIN / "lane-watch")], env=lw_env, capture_output=True, text=True)
            assert len(sent()) == 2, "an unanswered hc made it forget what was told"
            # the label silences a session on purpose
            os.killpg(agent.pid, 9); agent.wait()   # other shells: a message would follow, but for the label
            agent = subprocess.Popen(["sh", "-c", "sh -c 'sleep 600; true' & wait"], start_new_session=True)
            time.sleep(1)
            terms.write_text(json.dumps({"lead-cwd": str(root), "sess-1": {"address": "sess-1", "foreground": {"pid": agent.pid}, "labels": {"lonca.keep-shells": "1"}},
                                         "extra": [{"address": "sess-1", "agent": "claude", "state": "live", "cwd": str(home)}]}))
            subprocess.run([str(BIN / "lane-watch")], env=lw_env, capture_output=True, text=True)
            assert len(sent()) == 2, "the label did not silence the session"
            # a lane may not run `hc label`: its message says to ask the lead; a lead session keeps the command
            assert "silence this: hc label sess-1 lonca.keep-shells=1" in sent()[0], sent()[0]
            terms.write_text(json.dumps({"lead-cwd": str(root), "sess-1": {"address": "sess-1", "foreground": {"pid": agent.pid}, "labels": {"lonca.run": "x"}},
                                         "extra": [{"address": "sess-1", "agent": "claude", "state": "live", "cwd": str(home)}]}))
            subprocess.run([str(BIN / "lane-watch")], env=lw_env, capture_output=True, text=True)
            assert len(sent()) == 3 and "ask your lead to silence this" in sent()[2] and "a lane may not run hc label" in sent()[2], sent()
        finally:
            os.killpg(agent.pid, 9); agent.wait()
        terms.write_text(before)
        # a live idle terminal, worktree untouched for an hour: stalled, unless work still runs
        old = time.time() - 3600
        for dirpath, _, names in os.walk(wt):
            for n in names:
                os.utime(os.path.join(dirpath, n), (old, old), follow_symlinks=False)
        dated = {**env, "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@e.invalid", "GIT_COMMITTER_NAME": "T",
                 "GIT_COMMITTER_EMAIL": "t@e.invalid", "GIT_COMMITTER_DATE": f"{int(old)} +0000"}
        subprocess.run(["git", "-C", wt, "commit", "--allow-empty", "-qm", "Old"], env=dated, check=True, capture_output=True)
        run("git", "-C", root, "update-ref", "refs/remotes/origin/main", run("git", "-C", wt, "rev-parse", "HEAD").strip())
        lane_json(started=old)
        live = {"state": "live", "cwd": str(wt), "address": "t-demo", "status": {"state": "idle"}, "labels": {"lonca.run": str(lane_temp)}}
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live}))
        out = run(BIN / "lane-watch")
        assert f"STALLED: {LANE}" not in out, out   # work runs: waiting on it is not stalled
        running.kill(); running.wait()
        out = run(BIN / "lane-watch")
        assert f"STALLED: {LANE} — idle, nothing changed" in out, out
        for dirpath, _, names in os.walk(wt):
            for n in names:
                os.utime(os.path.join(dirpath, n), (old - 120, old - 120), follow_symlinks=False)
        assert f"STALLED: {LANE}" not in run(BIN / "lane-watch")
        # A conflicting PR already noticed 10 min ago must start a new clock once the working lane becomes idle.
        pr_state = state_of(lane_temp)
        saved_pr_state = pr_state.read_bytes()
        saved_gh = gh.read_text()
        bad_pr = {"number": 7, "baseRefName": "main", "headRefOid": "abc", "state": "OPEN", "mergeable": "CONFLICTING"}
        gh.write_text("#!/bin/sh\necho '" + json.dumps([bad_pr]) + "'\n")
        pr_state.write_text(json.dumps({**json.loads(saved_pr_state), "pr_bad": {"id": "7:abc", "since": time.time() - 600}}))
        try:
            terms.write_text(json.dumps({"lead-cwd": str(root), LANE: {**live, "status": {"state": "working"}}}))
            assert "CONFLICTING" not in run(BIN / "lane-watch")
            assert "pr_bad" not in json.loads(pr_state.read_text())
            idle_start = time.time()
            terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live}))
            assert "CONFLICTING" not in run(BIN / "lane-watch")
            state = json.loads(pr_state.read_text())
            assert state["pr_bad"]["since"] >= idle_start, state
            assert "CONFLICTING" not in run(BIN / "lane-watch")
            state["pr_bad"]["since"] -= 300
            pr_state.write_text(json.dumps(state))
            assert "CONFLICTING" in run(BIN / "lane-watch")
            kept = json.loads(pr_state.read_text())   # what `lanes --json` shows of it
            assert kept["pr_ci"] == {"head": "abc", "state": None} and kept["stuck_since"] == {"pr": state["pr_bad"]["since"]}, kept
            assert "CONFLICTING" not in run(BIN / "lane-watch")
        finally:
            gh.write_text(saved_gh)
            pr_state.write_bytes(saved_pr_state)
        # reports now; an old one; containers and hc terminals of the lane keep it open
        demo.write_text("report")
        os.utime(demo, (time.time() - 700, time.time() - 700))
        (stubs / "docker").write_text("#!/bin/sh\n" + f'test -e "$HOME/containers" && case "$1" in ps) printf "1\\tc-lane\\t{demo_id}\\t\\n'
                                      f'2\\tc-other\\t{other_id}\\t\\n3\\tc-compose\\t\\tlonca-run-{demo_id}\\n" ;; esac\nexit 0\n')
        (stubs / "docker").chmod(0o755)
        (home / "containers").write_text("")
        # the backstop's false cases (lonca#1552 follow-up): an older record, a lane at work, last round's report, a closed lane
        silent = lambda why: (f"CHECK: {LANE}" not in (o := run(BIN / "lane-watch")) or exit(f"{why}: {o}"))
        lane_json(start_head=None)
        silent("record without start_head")
        lane_json(start_head=run("git", "-C", wt, "rev-parse", "HEAD~1").strip())
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: {**live, "status": {"state": "working"}}}))
        silent("agent working")
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live}))
        round_file = demo.with_name("fix.md")
        round_file.write_text("1. Fix this\n")
        wl_state = (home / ".local/state/lonca/activity" / hashlib.sha256(os.fsencode(root)).hexdigest()
                    / "watch" / (hashlib.sha256(os.fsencode(lane_temp)).hexdigest() + ".json"))
        saved = wl_state.read_bytes()
        run(BIN / "lane-done", "--round", demo, round_file)
        silent("report older than the fix round")
        wl_state.write_text(json.dumps({**json.loads(saved), "closed": True}))
        silent("lane closed")
        wl_state.write_bytes(saved)
        demo_commit = run("git", "-C", wt, "rev-parse", "HEAD").strip()
        gh_script = gh.read_text()
        gh.write_text("#!/bin/sh\necho '" + json.dumps([{"number": 44, "baseRefName": "main", "headRefOid": demo_commit, "state": "MERGED"}]) + "'\n")
        silent("merged lane whose worktree is kept")
        gh.write_text(gh_script)
        marker = root / ".lonca.toml"
        contents = marker.read_bytes()
        setup = home / "setup-folder"
        setup.mkdir()
        terms.write_text(json.dumps({"lead-cwd": str(setup), LANE: live}))
        try:
            marker.write_bytes(b"\xff")
            inspected = subprocess.run([BIN / "lane-watch"], env=env, capture_output=True, text=True)
            assert "cannot resolve the project of " + LANE in inspected.stderr and f"CHECK: {LANE}" not in inspected.stdout, inspected
        finally:
            marker.write_bytes(contents)
            terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live}))
        out = run(BIN / "lane-watch")
        assert f"closed {LANE}" not in out and wt.is_dir(), out
        assert f"CHECK: {LANE} — FAIL: branch feat/demo is not on origin" in out and "(backstop: the lane did not run lane-done)" in out, out
        assert any(l.startswith("send ") and f"CHECK: {LANE}" in l for l in calls.read_text().splitlines()), calls.read_text()   # nobody ran lane-done; its commit after the record was never pushed
        assert f"CHECK: {LANE}" not in run(BIN / "lane-watch"), "told twice"
        (home / "containers").unlink()
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live, "extra": [
            {"address": "t-kid", "name": "kid", "parent": "t-demo", "state": "live"}]}))
        out = run(BIN / "lane-watch")
        assert f"closed {LANE}" not in out and wt.is_dir(), out
        terms.write_text(json.dumps({"lead-cwd": str(root), LANE: live}))
        out = run(BIN / "lane-watch")
        assert f"closed {LANE}" in out and not wt.exists() and f"rm {LANE}" in calls.read_text().splitlines(), out
    finally:
        running.kill()
        running.wait()
        running.stdout.close()
    # `lane --close`: the lead ends a lane on purpose. lane-watch never calls it STALLED; nothing is lost.
    def close_record(tag):
        return home / f".cache/ai-runs/test/close-{tag}/result.lane.json"

    def close_id(tag):
        return json.loads(close_record(tag).read_text())["lane_id"]

    def new_lane(tag, branch=True):
        cwt = wt_base / f"close-{tag}"
        run("git", "-C", root, "worktree", "add", "-qb", f"close/{tag}", cwt)
        cres = home / f".cache/ai-runs/test/close-{tag}/result"
        cres.parent.mkdir(parents=True)
        ctemp = temp / f"lane-close-{tag}"
        ctemp.mkdir()
        run_id = run(BIN / "lane-record", f"close-{tag}", cwt, "", "fixture", "main", cres, "", f"close/{tag}", root, root, ctemp).strip()
        if tag in ("gone", "gonedirty", "twin", "merged", "dirty2", "volfail"):
            with (home / "docker.volumes").open("a") as volumes:
                volumes.write(f"v-{tag}\tlonca-run-{run_id}\n")
        return cwt, ctemp
    def closing(tag, *, ctemp, extra=(), cwd=home, **env_more):
        term = {"state": "finished", "address": f"t-{tag}", "cwd": "x", "labels": {"lonca.run": str(ctemp)}, "exit_code": 129, "reason": "killed"}
        terms.write_text(json.dumps({"lead-cwd": str(root), f"close-{tag}": term, "extra": list(extra)}))
        return subprocess.run([BIN / "lane", "--close", f"close-{tag}", "review round over"], cwd=cwd,
                              env={**env, **env_more}, text=True, capture_output=True)
    stat = lambda p: json.loads(p.read_text()) if p.exists() else {}
    for tag, dirty in (("dirty", True), ("clean", False)):
        cwt, ctemp = new_lane(tag)
        if dirty:
            (cwt / "unsaved").write_text("x")
        r = closing(tag, ctemp=ctemp)
        assert r.returncode == 0 and f"closed close-{tag}: review round over" in r.stdout, r.stdout + r.stderr
        assert (f"rm close-{tag}" in calls.read_text().splitlines()) and cwt.is_dir() == dirty, r.stdout
        assert ("kept worktree" in r.stdout) == dirty, r.stdout
        assert not ctemp.exists(), r.stdout   # its temp folder goes with it, also when the worktree is kept
        assert stat(state_of(ctemp))["closed_by"] == "lead"
        out = run(BIN / "lane-watch")   # its terminal finished (killed), no report: still never STALLED
        assert f"STALLED: close-{tag}" not in out, out
    # no /proc (macOS): lane_work() cannot tell. The close still completes (marked closed, terminal stopped) and keeps worktree and temp
    cwt, ctemp = new_lane("noproc")
    terms.write_text(json.dumps({"lead-cwd": str(root), "close-noproc": {"state": "finished", "address": "t-np", "cwd": "x", "labels": {"lonca.run": str(ctemp)}, "exit_code": 129, "reason": "killed"}, "extra": []}))
    noproc_close = ("import sys, runpy; sys.path.insert(0, %r); import lonca_registry; lonca_registry.lane_work = lambda *a, **k: None; "
                    "sys.argv = ['lane-close', 'close-noproc', 'review round over']; runpy.run_path(%r, run_name='__main__')" % (str(BIN), str(BIN / "lane-close")))
    r = subprocess.run(["python3", "-c", noproc_close], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and "closed close-noproc" in r.stdout and f"kept worktree {cwt} and lane temp: process scan unavailable" in r.stdout, r.stdout + r.stderr
    assert cwt.is_dir() and ctemp.is_dir() and stat(state_of(ctemp))["closed_by"] == "lead", (r.stdout, stat(state_of(ctemp)))
    cwt, ctemp = new_lane("ignored")
    (cwt / ".env.local").touch()
    assert not run("git", "-C", cwt, "status", "--porcelain")
    r = closing("ignored", ctemp=ctemp)
    assert r.returncode == 0 and (cwt / ".env.local").is_file() and "ignored local data" in r.stdout, r.stdout + r.stderr
    # a lane whose terminal ended by itself: temp folder, pushed worktree and compose volumes go; unsaved work, a fresh
    # start and a shell or process using its files keep them; a report-less lane waits one run
    docker_stub = stubs / "docker"
    old_docker = docker_stub.read_text()
    docker_log = home / "docker.calls"
    docker_stub.write_text('''#!/bin/sh
echo "$*" >> "$HOME/docker.calls"
case "$1 $2" in
  "volume ls") [ ! -e "$HOME/volumes.fail" ] || exit 1
    cat "$HOME/docker.volumes" ;;
esac
''')
    def edit(tag, **fields):
        f = close_record(tag)
        f.write_text(json.dumps(dict(json.loads(f.read_text()), **fields)))

    def register(f, pinned=True):   # a hand-made record: its registration takes the values it holds; pinned=False: as an older Lonca wrote it
        run("python3", "-c", "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; "
            "root, f = map(Path, sys.argv[2:4]); r.remember(root, 'lane', f); "
            "p = r.STATE / 'activity' / r.key(root) / 'lane' / (r.key(f) + '.json'); d = r.read_state(p); "
            "sys.argv[4] == 'False' and (d.pop('pinned'), r.save(p, d))", BIN, root, f, str(pinned))
    ended = {}
    for tag in ("gone", "gonedirty", "fresh", "visited", "cwd", "env", "twin", "merged"):
        ended[tag] = new_lane(tag)
        if tag not in ("fresh", "merged"):
            edit(tag, started=time.time() - 3600)
    (ended["gonedirty"][0] / "unsaved").write_text("x")
    # another run of twin's name still has its worktree; its volume stays, and the ended run's volume goes
    other = temp / "lane-other-twin"
    other.mkdir()
    ores = home / ".cache/ai-runs/test/other-twin/result"
    ores.parent.mkdir(parents=True)
    twin_live_id = run(BIN / "lane-record", "close-twin-other", ended["gonedirty"][0], "", "fixture", "main", ores, "",
                       "close/twin-other", root, root, other).strip()   # another branch: the same one would retire the ended record
    with (home / "docker.volumes").open("a") as volumes:
        volumes.write(f"v-twin-live\tlonca-run-{twin_live_id}\nv-legacy\tlonca-lane-close-merged\n")
    f = Path(str(ores) + ".lane.json")
    f.write_text(json.dumps(dict(json.loads(f.read_text()), name="close-twin", started=time.time() - 3600)))   # two records of one name, as an older `lane` left them (a new start retires the first)
    register(f)
    outsiders = []
    state = lambda: {tag: (cwt.is_dir(), ctemp.is_dir()) for tag, (cwt, ctemp) in ended.items()}
    removed_volumes = lambda: sorted(l.split()[-1] for l in docker_log.read_text().splitlines() if l.startswith("volume rm"))
    try:
        # A shell cd'd into a worktree and a server with a config in the lane's temp folder.
        outsiders.append(subprocess.Popen(["sleep", "600"], cwd=ended["cwd"][0], env={"PATH": env["PATH"]}))
        outsiders.append(subprocess.Popen(["sleep", "600"], env={"PATH": env["PATH"], "CONFIG": str(ended["env"][1])}))
        terms.write_text(json.dumps({"lead-cwd": str(root), "extra": [
            {"address": "t-v", "state": "live", "cwd": str(ended["visited"][0])}]}))
        docker_log.write_text("")
        out = run(BIN / "lane-watch")
        assert "STALLED: close-gone" in out and all(state()["gone"]), (state(), out)   # the message's path still exists
        out = run(BIN / "lane-watch")
        assert "kept worktree " + str(ended["gonedirty"][0]) in out, out   # says why it stays
        assert state() == {"gone": (False, False), "gonedirty": (True, False), "fresh": (True, True),
                           "visited": (True, True), "cwd": (True, True), "env": (False, True),
                           "twin": (False, False), "merged": (True, True)}, state()
        assert removed_volumes() == ["v-gone", "v-twin"], docker_log.read_text()
        cwt, ctemp = ended["merged"]
        run("git", "-C", root, "worktree", "remove", cwt)
        # cannot tell what runs (no /proc): nothing goes
        unknown = """import runpy, sys
sys.path.insert(0, sys.argv[1])
import lonca_registry
lonca_registry.lane_work = lambda *a, **k: None
sys.argv = [sys.argv[1] + "/lane-close", "--merged", sys.argv[2]]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        docker_log.write_text("")
        t0 = time.time()
        subprocess.run(["python3", "-c", unknown, str(BIN), str(cwt)], env={**env, "LONCA_CLOSE_WAIT": "30"}, check=True,
                       capture_output=True)
        assert ctemp.is_dir() and not removed_volumes() and time.time() - t0 < 15   # cannot tell: no point in waiting
        kept = run("python3", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; "
                   "r.in_use_paths = lambda: None; print([r.release_temp(x) for _, x in r.records(r.registered()) "
                   "if x['name'] == 'close-merged'])", str(BIN))
        assert ctemp.is_dir() and "cannot tell" in kept, kept
        holder = subprocess.Popen(["sleep", "600"], cwd=ctemp, env={"PATH": env["PATH"]})
        try:
            subprocess.run([BIN / "lane-close", "--merged", cwt], env={**env, "LONCA_CLOSE_WAIT": "1"}, check=True, capture_output=True)
            assert ctemp.is_dir()
        finally:
            holder.kill()
            holder.wait()
        docker_log.write_text("")
        out = run(BIN / "lane-close", "--merged", cwt)
        assert "legacy resources of close-merged left for manual cleanup: volume v-legacy" in out, out
        assert not ctemp.exists() and ended["fresh"][1].is_dir() and removed_volumes() == ["v-merged"]
    finally:
        for o in outsiders:
            o.kill(); o.wait()
    run(BIN / "lane-watch")   # nobody is in them any more: they go now, not inside a later, timed run
    assert not ended["cwd"][0].exists() and not ended["env"][1].exists()
    for f in [home / f".cache/ai-runs/test/close-{tag}/result.lane.json" for tag in ended] + [Path(str(ores) + ".lane.json")]:
        f.unlink()   # these lanes are done: later lane-watch runs (one is timed) need not look at them
    # `--close` that keeps the worktree keeps the lane's volumes; a failing volume list does not undo a close
    cwt, ctemp = new_lane("dirty2")
    (cwt / "unsaved").write_text("x")
    docker_log.write_text("")
    r = closing("dirty2", ctemp=ctemp)
    assert r.returncode == 0 and "volume rm" not in docker_log.read_text(), r.stdout + docker_log.read_text()
    cwt, ctemp = new_lane("volfail")
    (home / "volumes.fail").write_text("")
    r = closing("volfail", ctemp=ctemp)
    (home / "volumes.fail").unlink()
    assert r.returncode == 0 and not cwt.exists() and "could not list volumes" in r.stdout, r.stdout + r.stderr
    docker_stub.write_text(old_docker)
    # no docker means no docker binary behind the shim, not one call that exits 127
    only = home / "only-shim"
    only.mkdir()
    (only / "docker").symlink_to(BIN.parent / "shims/guard")
    broken = home / "broken-docker"
    broken.mkdir()
    (broken / "docker").write_text("#!/bin/sh\nexit 127\n")
    (broken / "docker").chmod(0o755)
    probe_docker = """import os, sys
sys.path.insert(0, sys.argv[1])
import lonca_registry as r
os.environ.pop("DOCKER_HOST", None)
os.environ["PATH"] = sys.argv[2]
r.docker_sockets = lambda: [sys.argv[3]]   # this machine may run docker
if len(sys.argv) > 4:
    os.environ["DOCKER_HOST"] = sys.argv[4]
rec = {"name": "x", "lane_id": "a" * 32}
print(r.lane_containers(rec), r.remove_lane_containers([rec]))
"""
    probed_docker = lambda path, sock, *host: run("python3", "-c", probe_docker, str(BIN), str(path), str(sock), *host).strip()
    nosock = home / "no.sock"
    assert probed_docker(only, nosock) == "[] []"
    assert "unknown" in probed_docker(broken, nosock)
    # a daemon this PATH has no client for (snap, rootless wrapper) is unknown, not absent
    empty = home / "no-docker"
    empty.mkdir()
    (home / "docker.sock").write_text("")
    for got in (probed_docker(only, home / "docker.sock"), probed_docker(empty, home / "docker.sock"),
                probed_docker(only, nosock, "tcp://127.0.0.1:1")):
        assert "unknown" in got and "could not list containers" in got, got
    # a /proc where nothing can be read is unknown, not "nothing is in use"
    (home / "emptyproc/1").mkdir(parents=True)
    assert run("python3", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; "
               "from lonca_registry import in_use_paths; print(in_use_paths(Path(sys.argv[2])))",
               str(BIN), str(home / "emptyproc")).strip() == "None"
    # a commit no remote has keeps the worktree
    cwt, ctemp = new_lane("unpushed")
    run("git", "-C", cwt, "-c", "user.name=T", "-c", "user.email=t@e.invalid", "commit", "--allow-empty", "-qm", "Mine")
    r = closing("unpushed", ctemp=ctemp)
    assert r.returncode == 0 and "kept worktree" in r.stdout and cwt.is_dir(), r.stdout + r.stderr
    # the mark is on disk before the first stop; only the lane's own terminal and children are stopped
    cwt, ctemp = new_lane("order")
    (home / "statefile").write_text(str(state_of(ctemp)))
    (home / "kill.state").unlink(missing_ok=True)
    calls.write_text("")
    r = closing("order", ctemp=ctemp, extra=[{"address": "t-kid", "name": "kid", "parent": "t-order", "state": "live"},
                                            {"address": "t-lead", "name": "lead", "parent": "other", "state": "live"}])
    stopped = [l for l in calls.read_text().splitlines() if l.startswith("kill ")]
    assert stopped == ["kill t-kid"] and not cwt.exists(), (stopped, r.stdout, r.stderr)   # lane's child; finished terminal not killed
    assert json.loads((home / "kill.state").read_text())["closed"] is True
    (home / "statefile").unlink()
    # a terminal that carries another lane's temp label is not stopped, and work that still runs keeps everything
    cwt, ctemp = new_lane("foreign")
    terms.write_text(json.dumps({"lead-cwd": str(root), "close-foreign": {"state": "live", "address": "t-f", "labels": {"lonca.run": "/elsewhere"}}}))
    calls.write_text("")
    r = subprocess.run([BIN / "lane", "--close", "close-foreign"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and "is not this lane's" in r.stdout and not any(l.startswith(("kill", "rm")) for l in calls.read_text().splitlines())
    cwt, ctemp = new_lane(f"busy{LANE_N}")
    job = subprocess.Popen(["sleep", "600"], env={**env, "LONCA_LANE_ID": close_id(f"busy{LANE_N}")})
    try:
        r = closing(f"busy{LANE_N}", ctemp=ctemp)
        assert ctemp.is_dir(), "temp folder of a lane that still runs"
        assert r.returncode == 1 and "still running" in r.stderr and cwt.is_dir(), r.stdout + r.stderr
        assert "closed" not in stat(state_of(ctemp)), "the mark stayed on a lane that still runs"
    finally:
        job.kill()
        job.wait()
    # a stop that lands late (`hc kill` is async): close waits for the lane's process to exit instead of reporting "still running"
    cwt, ctemp = new_lane(f"slow{LANE_N}")
    linger = subprocess.Popen(["sleep", "600"], env={**env, "LONCA_LANE_ID": close_id(f"slow{LANE_N}")})
    try:
        (home / "killhook.py").write_text("import subprocess; subprocess.Popen(['sh', '-c', 'sleep 6; kill %d'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)" % linger.pid)
        live = {"state": "live", "address": "t-slow", "cwd": "x", "labels": {"lonca.run": str(ctemp)}}
        (home / "kill.delay").write_text("1.5")
        terms.write_text(json.dumps({"lead-cwd": str(root), f"close-slow{LANE_N}": live, "extra": [
            {"address": "t-slowkid", "name": "slowkid", "parent": "t-slow", "state": "live"}]}))
        calls.write_text("")
        r = subprocess.run([BIN / "lane", "--close", f"close-slow{LANE_N}"], cwd=home, env={**env, "LONCA_CLOSE_WAIT": "15"}, text=True, capture_output=True)
        assert r.returncode == 0 and not cwt.exists() and f"rm close-slow{LANE_N}" in calls.read_text().splitlines(), r.stdout + r.stderr
    finally:
        linger.kill(); linger.wait()
        (home / "killhook.py").unlink(missing_ok=True); (home / "kill.delay").unlink(missing_ok=True)
    # a terminal that never stops keeps the lane and takes the mark back
    cwt, ctemp = new_lane("stuck")
    live = {"state": "live", "address": "t-stuck", "cwd": "x", "labels": {"lonca.run": str(ctemp)}}
    (home / "kill.delay").write_text("600")
    terms.write_text(json.dumps({"lead-cwd": str(root), "close-stuck": live}))
    r = subprocess.run([BIN / "lane", "--close", "close-stuck"], cwd=home, env={**env, "LONCA_CLOSE_WAIT": "1"}, text=True, capture_output=True)
    assert r.returncode == 1 and "still run" in r.stderr and cwt.is_dir() and "closed" not in stat(state_of(ctemp)), r.stdout + r.stderr
    (home / "kill.delay").unlink()
    # a plain host process the lane started (a `sleep` from its shell, no container, no terminal) is running work: the close
    # kills nothing, keeps worktree and temp, says what runs, and takes its mark back (lonca#1672)
    cwt, ctemp = new_lane("hostjob")
    job = subprocess.Popen(["sleep", "600"], cwd=cwt, env={**env, "LONCA_LANE_ID": close_id("hostjob")})
    try:
        r = closing("hostjob", ctemp=ctemp, LONCA_CLOSE_WAIT="1")
        assert r.returncode == 1 and "worktree kept" in r.stderr and "still running for close-hostjob: sleep" in r.stderr, r.stdout + r.stderr
        assert job.poll() is None and cwt.is_dir() and ctemp.is_dir() and "closed" not in stat(state_of(ctemp)), r.stdout + r.stderr
    finally:
        job.kill()
        job.wait()
    # the undo takes back only this run's mark: a close lane-watch wrote meanwhile stays
    cwt, ctemp = new_lane(f"mark{LANE_N}")
    job = subprocess.Popen(["sleep", "600"], env={**env, "LONCA_LANE_ID": close_id(f"mark{LANE_N}")})
    try:
        (home / "killhook.py").write_text("p = Path(%r); p.write_text(json.dumps({'closed': True, 'closed_by': 'lane-watch', 'closed_at': 1}))" % str(state_of(ctemp)))
        (home / "statefile").write_text("")
        r = closing(f"mark{LANE_N}", ctemp=ctemp, extra=[{"address": "t-markkid", "name": "k", "parent": f"t-mark{LANE_N}", "state": "live"}], LONCA_CLOSE_WAIT="1")
        assert r.returncode == 1 and stat(state_of(ctemp)).get("closed_by") == "lane-watch", r.stderr + str(stat(state_of(ctemp)))
    finally:
        job.kill()
        job.wait()
        (home / "killhook.py").unlink(missing_ok=True); (home / "statefile").unlink(missing_ok=True)
    # a failed docker ps is a failed stop
    cwt, ctemp = new_lane("docker")
    (stubs / "docker").write_text("#!/bin/sh\nexit 1\n")
    (stubs / "docker").chmod(0o755)
    try:
        r = closing("docker", ctemp=ctemp)
        assert r.returncode == 1 and "could not list containers" in r.stdout + r.stderr and cwt.is_dir(), r.stdout + r.stderr
    finally:
        (stubs / "docker").unlink()
    # an unlabelled terminal is called that; shims on the lead's PATH do not make it a lane, a lane that unset LONCA_LANE is one
    cwt, ctemp = new_lane("nolabel")
    terms.write_text(json.dumps({"lead-cwd": str(root), "close-nolabel": {"state": "live", "address": "t-n"}}))
    r = subprocess.run([BIN / "lane", "--close", "close-nolabel"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and "unlabelled" in r.stdout, r.stdout + r.stderr
    cwt, ctemp = new_lane("shims")
    plugin_records(cwt, root)
    r = closing("shims", ctemp=ctemp, PATH=str(BIN.parent / "shims") + os.pathsep + env["PATH"])
    assert r.returncode == 0 and not cwt.exists(), r.stdout + r.stderr
    assert plugin_paths() == [str(root)], plugin_paths()   # the lane's Claude plugin record goes with its worktree
    cwt, ctemp = new_lane("parent")
    r = subprocess.run(["sh", "-c", 'env -u LONCA_LANE "$0" --close close-parent; exit $?', str(BIN / "lane")], cwd=home,
                       env={**env, "LONCA_LANE": "some-lane"}, text=True, capture_output=True)
    assert r.returncode != 0 and "not a lane" in r.stderr and cwt.is_dir(), r.stdout + r.stderr
    # lane-watch bounds its hc calls, so a stuck send cannot hold the state lock
    cwt, ctemp = new_lane("slowsend")
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    (home / "send.sleep").write_text("20")
    t0 = time.time()
    out = subprocess.run([BIN / "lane-watch"], cwd=home, env={**env, "LONCA_HC_TIMEOUT": "1"}, text=True, capture_output=True, check=True).stdout
    assert "STALLED: close-slowsend" in out and time.time() - t0 < 15, (out, time.time() - t0)   # the send was tried and given up
    (home / "send.sleep").unlink()
    # lane_ancestor, on fake process trees: LONCA_LANE anywhere above us, an unreadable or cyclic chain, no /proc
    walk = """import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lonca_registry import lane_ancestor
fake = Path(sys.argv[2])
def tree(chain):   # chain: [(pid, parent, environ)] from the caller upward
    for pid, parent, environ in chain:
        d = fake / str(pid); d.mkdir(parents=True, exist_ok=True)
        (d / "environ").write_bytes(environ); (d / "stat").write_text("%d (x y) S %d 0 0" % (pid, parent))
tree([(50, 40, b"A=1\\0"), (40, 30, b"B=1\\0LONCA_LANE=lane-x\\0"), (30, 1, b"C=1\\0")])
tree([(60, 61, b"A=1\\0"), (61, 60, b"A=1\\0")])
tree([(70, 71, b"A=1\\0")])   # 71 has no entry: unreadable
tree([(80, 81, b"A=1\\0"), (81, 1, b"XLONCA_LANE=nope\\0")])   # a name that only ends in the variable name
tree([(90, 91, b"A=1\\0"), (91, 92, b"x"), (92, 1, b"x")])
(fake / "91" / "environ").chmod(0)   # unreadable and ours, below the top: the owner's sshd-session, passed over
tree([(97, 98, b"A=1\\0"), (98, 99, b"x"), (99, 1, b"LONCA_LANE=lane-x\\0CLAUDECODE=1\\0")])
(fake / "98" / "environ").chmod(0)   # what is above it still counts
tree([(85, 86, b"A=1\\0"), (86, 1, b"x")])
(fake / "86" / "environ").chmod(0)
(fake / "86" / "stat").write_text("86 (codex-exec-serv) S 1 0 0")   # an unreadable agent is known by its name (15 characters)
tree([(95, 96, b"A=1\\0"), (96, 1, b"x")])
(fake / "96" / "environ").chmod(0)   # unreadable and ours, the top of the chain (parent 1): not a lane
print(json.dumps([lane_ancestor(fake, p) for p in (50, 30, 60, 70, 80, 90, 95, 97)] + [lane_ancestor(Path(sys.argv[2]) / "no-proc", 5)]))
from lonca_registry import agent_session
tree([(20, 21, b"A=1\\0"), (21, 22, b"CLAUDECODE=1\\0"), (22, 1, b"A=1\\0")])   # a tool shell of an agent
tree([(25, 26, b"A=1\\0"), (26, 27, b"A=1\\0"), (27, 1, b"A=1\\0")])
(fake / "26" / "stat").write_text("26 (codex) S 27 0 0")   # the agent itself, no mark anywhere
tree([(35, 1, b"A=1\\0")])   # detached: only its session leader still leads to the agent
tree([(45, 46, b"MY_CLAUDECODE=1\\0"), (46, 1, b"A=1\\0")])   # the owner's shell
print(json.dumps([bool(agent_session(fake, *p)) for p in ((20, 20), (25, 25), (35, 20), (45, 45), (50, 45), (90, 90), (97, 97), (85, 85))] + [lane_ancestor(fake, 20)]))
from lonca_registry import own_lane   # (parent, session leader): attached, detached with only the leader in the lane, the lead, a leader that is gone
print(json.dumps([own_lane(fake, *p) for p in ((50, 45), (35, 50), (35, 45), (45, 45), (35, 999))]))
# the systemd scope: a detached process (35, no session leader left) is known by /proc/self/cgroup, by the scope's name or by a process in it
import lonca_registry
lonca_registry.CGROUP = fake / "cgroup"
def scoped(line, *pids):
    (fake / "self").mkdir(exist_ok=True)
    (fake / "self" / "cgroup").write_text(line)
    folder = lonca_registry.CGROUP / "app.slice" / line.strip().rpartition("app.slice/")[2].partition("/")[0]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cgroup.procs").write_text("".join("%d\\n" % p for p in pids))
    return [own_lane(fake, 35, 999), bool(agent_session(fake, 35, 999))]
named = "lonca-lane-0123456789abcdef0123456789abcdef-7.scope"   # its registered record names the lane, whatever a process in it says
unknown = "lonca-lane-ffffffffffffffffffffffffffffffff-7.scope"
lonca_registry.STATE = fake / "state"
lonca_registry.lane_state = lambda: lonca_registry.STATE
record = fake / "result.lane.json"
record.write_text(json.dumps({"name": "lane-y", "lane_id": named[11:43]}))
lonca_registry.remember(fake, "lane", record)
print(json.dumps([scoped("0::/app.slice/run-p1-i2.scope\\n", 35, 40), scoped("1:name=systemd:/\\n0::/app.slice/%s/sub\\n" % named, 35, 40),
                  scoped("0::/app.slice/%s\\n" % named, 35), scoped("0::/app.slice/%s\\n" % unknown, 35, 40), scoped("0::/app.slice/run-p3-i4.scope\\n", 35, 45), scoped("0::/app.slice/lonca-session-40.scope\\n", 40),
                  scoped("0::/app.slice/hc-hold-1.service\\n", 40), scoped("0::/\\n")]))
(fake / "self" / "cgroup").unlink()
# no /proc, as on macOS: `ps` names the programs above, by their whole path there
import lonca_registry
ps = fake / "ps"
ps.write_text('''#!/bin/sh
[ "$*" = "-axo pid=,ppid=,comm=" ] || exit 2
cat <<'ROWS'
    1     0 /sbin/launchd
   10     1 /Applications/My Terminal.app/Contents/MacOS/Terminal
   11    10 -zsh
   12    11 /Users/me/.local/bin/claude
   13    12 /bin/zsh
   14     1 /bin/zsh
   20    11 /opt/homebrew/bin/codex
   21    20 /bin/zsh
   30    11 /Users/me/.local/share/claude/versions/2.1.355
   31    30 /bin/zsh
   40    11 /usr/local/bin/codex-exec-server
   41    40 /bin/zsh
   50    11 /Users/me/claude/notes.sh
   51    50 /bin/zsh
   60    61 /bin/zsh
   61    60 /bin/zsh
ROWS
''')
ps.chmod(0o755)
lonca_registry.PS = str(ps)
gone = fake / "no-proc"
print(json.dumps([bool(agent_session(gone, *p)) for p in ((13, 13), (14, 13), (21, 21), (31, 31), (41, 41), (11, 11), (14, 14), (51, 51), (60, 60), (999, 999))] + [lane_ancestor(gone, 13)]))
lonca_registry.PS = str(fake / "no-ps")
print(json.dumps(bool(agent_session(gone, 13, 13))))
"""
    fake = home / "fakeproc"
    fake.mkdir()
    lanes, agents, own, scope, mac, no_ps = map(json.loads, run("python3", "-c", walk, str(BIN), str(fake)).splitlines())
    assert lanes == [True, False, False, False, False, False, False, True, False], lanes
    assert agents == [True, True, True, False, True, False, True, True, False], agents
    assert scope == [["lane-x", True], ["lane-y", True], ["lane-y", True], ["", True], [None, False], [None, False], [None, False], [None, False]], scope
    assert own == ["lane-x", "lane-x", None, None, None], own
    assert mac == [True] * 5 + [False] * 6 and no_ps is False, (mac, no_ps)
    # an hc that does not answer is unknown, never "the terminal is gone"
    cwt, ctemp = new_lane("hung")
    hres = Path(str(home / ".cache/ai-runs/test/close-hung/result"))
    hres.write_text("report"); os.utime(hres, (time.time() - 700, time.time() - 700))
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    (home / "hang").write_text("get close-hung")
    quick = {**env, "LONCA_HC_TIMEOUT": "1"}
    t0 = time.time()
    out = subprocess.run([BIN / "lane-watch"], cwd=home, env=quick, text=True, capture_output=True, check=True).stdout
    assert cwt.is_dir() and "close-hung: hc did not answer" in out and "STALLED: close-hung" not in out and time.time() - t0 < 25, out
    (home / "hang").write_text("ls --json")   # the terminal list: cannot tell what the lane started
    out = subprocess.run([BIN / "lane-watch"], cwd=home, env=quick, text=True, capture_output=True, check=True).stdout
    assert cwt.is_dir() and "closed close-hung" not in out, out
    (home / "hang").unlink()
    # ... and `lane --close` ends cleanly: own mark taken back, worktree kept, what hung is named
    cwt, ctemp = new_lane("hungclose")
    live = {"state": "live", "address": "t-hc", "cwd": "x", "labels": {"lonca.run": str(ctemp)}}
    for hung in ("get close-hungclose", "ls --json"):
        (home / "hang").write_text(hung)
        terms.write_text(json.dumps({"lead-cwd": str(root), "close-hungclose": live}))
        t0 = time.time()
        r = subprocess.run([BIN / "lane", "--close", "close-hungclose"], cwd=home, env={**quick, "LONCA_CLOSE_WAIT": "1"}, text=True, capture_output=True)
        assert r.returncode == 1 and "hc did not answer" in r.stderr and cwt.is_dir() and "closed" not in stat(state_of(ctemp)) \
            and time.time() - t0 < 25, (hung, r.stdout, r.stderr)
    (home / "hang").unlink()
    # a failed docker network listing comes after the worktree is gone: logged, ai-cleanup retries; a failed docker ps
    # keeps the lane "running"
    cwt, ctemp = new_lane("net")
    (stubs / "docker").write_text('#!/bin/sh\ncase "$1" in network) exit 1 ;; *) exit 0 ;; esac\n')
    (stubs / "docker").chmod(0o755)
    try:
        r = closing("net", ctemp=ctemp)
        assert r.returncode == 0 and "could not list networks" in r.stdout and not cwt.exists(), r.stdout + r.stderr
        (stubs / "docker").write_text("#!/bin/sh\nexit 1\n")
        assert "docker ps failed" in probed_docker(stubs, nosock)
        (stubs / "docker").write_text("#!/bin/sh\nexec /bin/sleep 30\n")
        hung_docker = subprocess.run(["python3", "-c", probe_docker, str(BIN), str(stubs), str(nosock)],
                                     env={**env, "LONCA_DOCKER_TIMEOUT": "0.2"}, capture_output=True, text=True, timeout=10)
        assert hung_docker.returncode == 0 and hung_docker.stdout.count("docker did not answer") == 2, hung_docker
    finally:
        (stubs / "docker").unlink()
    # lane-watch closing a lane never overwrites the closed_at a `lane --close` wrote while it looked
    cwt, ctemp = new_lane("keep")
    kres = Path(str(home / ".cache/ai-runs/test/close-keep/result"))
    kres.write_text("report"); os.utime(kres, (time.time() - 700, time.time() - 700))
    (home / "hook.name").write_text("close-keep")
    (home / "hook.py").write_text("p = Path(%r); p.parent.mkdir(parents=True, exist_ok=True); "
                                  "p.write_text(json.dumps({'closed': True, 'closed_by': 'lead', 'closed_at': 5}))" % str(state_of(ctemp)))
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    run(BIN / "lane-watch")
    (home / "hook.name").unlink()
    assert not cwt.exists() and stat(state_of(ctemp)).get("closed_by") == "lead" and stat(state_of(ctemp)).get("closed_at") == 5, stat(state_of(ctemp))
    # only a lead closes, and only its project's lanes
    cwt, ctemp = new_lane("guard")
    r = closing("guard", ctemp=ctemp, LONCA_LANE="some-lane")
    assert r.returncode != 0 and "not a lane" in r.stderr and "closed" not in stat(state_of(ctemp)) and cwt.is_dir(), r.stderr
    stranger = home / "stranger-project"
    stranger.mkdir()
    (stranger / ".lonca.toml").write_text('name = "stranger"')
    r = closing("guard", ctemp=ctemp, cwd=stranger)
    assert r.returncode != 0 and "another project" in r.stderr and cwt.is_dir(), r.stdout + r.stderr
    # a read lane's detached copy goes too
    rcopy = wt_base / "read-close-1234"
    run("git", "-C", root, "worktree", "add", "-q", "--detach", rcopy)
    rres = home / ".cache/ai-runs/test/read-close/result"
    rres.parent.mkdir(parents=True)
    rtemp = temp / "lane-close-read"
    rtemp.mkdir()
    run(BIN / "lane-record", "close-read", rcopy, "", "omp:fixture", "-", rres, "", "", root, root, rtemp)
    (rcopy / ".env.local").touch()
    r = closing("read", ctemp=rtemp)
    assert r.returncode == 0 and (rcopy / ".env.local").is_file() and "ignored local data" in r.stdout, r.stdout + r.stderr
    assert "closed close-read: review round over" in r.stdout, r.stdout
    (rcopy / ".env.local").unlink()
    plugin_records(rcopy, root)
    r = closing("read", ctemp=rtemp)
    assert r.returncode == 0 and not rcopy.exists(), r.stdout + r.stderr
    assert "closed close-read: review round over" in r.stdout, r.stdout
    assert "dropped 1 plugin record(s)" in r.stdout and plugin_paths() == [str(root)], (r.stdout, plugin_paths())
    # lane-watch closes a read lane whose terminal died; it waits for Claude's lock on the plugin records only after it let go of the lane's state lock
    if Path("/proc").is_dir():
        dcopy = wt_base / "read-dead-1234"
        run("git", "-C", root, "worktree", "add", "-q", "--detach", dcopy)
        dres = home / ".cache/ai-runs/test/read-dead/result"
        dres.parent.mkdir(parents=True)
        dtemp = temp / "lane-dead-read"
        dtemp.mkdir()
        run(BIN / "lane-record", "dead-read", dcopy, "", "omp:fixture", "-", dres, "", "", root, root, dtemp)
        drec = Path(str(dres) + ".lane.json")
        drec.write_text(json.dumps({**json.loads(drec.read_text()), "started": time.time() - 3600}))   # in place: the receipt names its inode
        state_file = Path(run("python3", "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); import lonca_registry as r; "
                              "print(r.lane_watch_path(json.load(open(sys.argv[2]))))", BIN, drec).strip())
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"notified_causes": ["terminal-gone"]}))
        plugin_records(dcopy, root)
        claude_lock = Path(str(claude_records) + ".lock")
        claude_lock.mkdir()
        watch = subprocess.Popen([BIN / "lane-watch"], env={**env, "LONCA_PLUGIN_LOCK_WAIT": "8"}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            end = time.time() + 60
            while dcopy.exists() and watch.poll() is None and time.time() < end:
                time.sleep(0.05)
            assert not dcopy.exists() and watch.poll() is None, watch.communicate()[0]
            with state_file.with_suffix(".lock").open("a") as held:
                end = time.time() + 5
                while True:
                    try:
                        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        assert time.time() < end, "lane-watch holds the lane's state lock while it waits for Claude's"
                        time.sleep(0.05)
            assert watch.poll() is None and plugin_paths() == [str(dcopy), str(root)]   # still waiting for Claude's
        finally:
            claude_lock.rmdir()
            watch_out = watch.communicate(timeout=120)[0]
        assert watch.returncode == 0 and plugin_paths() == [str(root)], (watch_out, plugin_paths())
    # `lane --check`: a checker's own detached worktree at the pushed head, owned by the lane, removed with it unless a process uses it
    bare = home / "check-origin.git"
    run("git", "init", "-q", "--bare", bare)
    run("git", "-C", root, "remote", "set-url", "origin", bare)
    cwt, ctemp = new_lane("chk")
    (cwt / "c.txt").write_text("c")
    run("git", "-C", cwt, "add", "c.txt")
    run("git", "-C", cwt, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "c")
    run("git", "-C", cwt, "push", "-q", "origin", "close/chk")
    checks = []
    for role in ("verifier", "security-auditor"):
        r = subprocess.run([BIN / "lane", "--check", "close-chk", role], cwd=home, env=env, text=True, capture_output=True)
        assert r.returncode == 0, r.stderr
        r_check = r
        path, agent = r.stdout.split("\n")[:2]
        checks.append(Path(path))
        assert checks[-1].is_dir() and checks[-1].parent == wt_base and checks[-1].name.startswith("read-check-") and checks[-1] != cwt, r.stdout
        assert run("git", "-C", path, "rev-parse", "HEAD").strip() == run("git", "-C", cwt, "rev-parse", "HEAD").strip()
        assert not run("git", "-C", path, "branch", "--show-current").strip(), "not detached"
        assert r.stdout.split("\n")[2].startswith(f"cd {shlex.quote(path)} && ") and f"{shlex.quote(str(BIN / 'lonca-role'))} {role} <brief-file>" in r.stdout, r.stdout
    # lonca-role refuses from a scratch folder (no project: the plugin's roles are invisible there); from a copy it passes that check
    scratch = home / "scratch-dir"; scratch.mkdir()
    (home / "brief.md").write_text("x")
    r = subprocess.run([BIN / "lonca-role", "verifier", home / "brief.md"], cwd=scratch, env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "agent not found" in r.stderr, r.stderr
    # a check record is no lane to lane-watch: it keeps the copy and says nothing about it
    out = run(BIN / "lane-watch")
    assert all(c.is_dir() for c in checks) and "check-" not in out, out
    # without /proc the busy scan asks lsof: output = in use, none = free, no lsof = cannot tell = in use
    for body, want in (("echo 123", True), ("exit 1", False), ("exit 2", True), ("echo \"lsof: WARNING: can't stat\" >&2; exit 1", True),
                       ("echo 'lsof: No such file or directory' >&2; exit 1", False),
                       ("echo 'lsof: No such file' >&2; echo 'lsof: WARNING: can'\\''t stat' >&2; exit 1", True)):   # a mixed stderr is not "nothing open"
        (stubs / "lsof").write_text("#!/bin/sh\n" + body + "\n"); (stubs / "lsof").chmod(0o755)
        got = run("python3", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; from lonca_registry import path_busy; print(path_busy(sys.argv[2], Path(sys.argv[3])))",
                  str(BIN), str(home), str(home / "no-proc")).strip()
        assert got == str(want), (body, got)
    (stubs / "lsof").unlink()
    nolsof = run("python3", "-c", "import subprocess, sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path; import lonca_registry as r; "
                 "subprocess.run = lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError('lsof')); print(r.busy_reason(sys.argv[2], Path(sys.argv[3])))",
                 str(BIN), str(home), str(home / "no-proc")).strip()
    assert "no lsof" in nolsof, nolsof   # no lsof at all: unknown, so kept
    # lonca-role from a check copy: headless permission mode by default, the agent the project resolves to, the brief
    (stubs / "claude").write_text('#!/bin/sh\necho "$@" > "$HOME/claude.args"\n'); (stubs / "claude").chmod(0o755)
    r = subprocess.run([BIN / "lonca-role", "verifier", home / "brief.md"], cwd=checks[0], env=env, text=True, capture_output=True)
    assert r.returncode == 0, r.stderr
    args = (home / "claude.args").read_text()
    assert "-p --agent " in args and "verifier" in args and "--permission-mode bypassPermissions" in args and "brief.md" in args, (r.stderr, args)
    r = subprocess.run([BIN / "lonca-role", "verifier", home / "brief.md", "--permission-mode", "plan"], cwd=checks[0], env=env, text=True, capture_output=True)
    assert "bypassPermissions" not in (home / "claude.args").read_text() and "--permission-mode plan" in (home / "claude.args").read_text()
    # a checker runs at its role file's effort: by lonca-role, and by the command `lane --check` printed
    own = root / ".claude/agents/security-auditor.md"   # roles resolve in the project's main checkout, not in the copy under review
    own.parent.mkdir(parents=True)
    printed = r_check.stdout.split("\n")[2].replace("<brief-file>", shlex.quote(str(home / "brief.md")))
    for line, extra, want in (("effort: high\n", "", "--effort high"), ("effort: high\n", " --effort low", "--effort low"), ("effort: high\n", " --effort=low", "--effort=low"),
                              ("effort: max\n", " --effort low", "--effort low"), ("", "", None)):
        own.write_text(f"---\nname: security-auditor\n{line}---\n")
        r = subprocess.run(["sh", "-c", printed + extra], cwd=home, env=env, text=True, capture_output=True)
        args = (home / "claude.args").read_text()
        assert r.returncode == 0 and args.count("--effort") == (want is not None) and (want or "") in args, (line, extra, r.stderr, args)
    own.write_text("---\nname: security-auditor\neffort: high\n---\n")
    for extra in (["--append-system-prompt", "Explain --effort and --permission-mode"], ["--effortful", "--permission-model"],
                  ["--append-system-prompt", "--effort", "--system-prompt", "--permission-mode"], ["--", "--effort", "--permission-mode"]):
        r = subprocess.run([BIN / "lonca-role", "security-auditor", home / "brief.md", *extra], cwd=checks[0], env=env, text=True, capture_output=True)
        args = (home / "claude.args").read_text()
        assert r.returncode == 0 and "--effort high --permission-mode bypassPermissions" in args, (r.stderr, args)
    r = subprocess.run(["sh", "-c", printed + " --permission-mode=plan"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and "bypassPermissions" not in (home / "claude.args").read_text(), r.stderr
    own.write_text("---\nname: security-auditor\neffort: max\n---\n")
    (home / "claude.args").unlink()
    r = subprocess.run(["sh", "-c", printed], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 2 and f"{own}: effort 'max'" in r.stderr and not (home / "claude.args").exists(), (r.returncode, r.stderr)
    shutil.rmtree(own.parent)
    (stubs / "claude").unlink()
    # the agent name follows Claude's precedence: the personal settings decide when they name the plugin, else the tracked file
    rr = home / "role-repo"; (rr / ".claude").mkdir(parents=True)
    run("git", "-C", rr, "init", "-q"); (rr / ".lonca.toml").write_text('name = "rr"\n')
    for local, tracked, want in ((None, True, "lonca:verifier"), (False, True, "verifier"), ({}, True, "lonca:verifier"), (True, None, "lonca:verifier"), (None, None, "verifier")):
        for n, v in (("settings.local.json", local), ("settings.json", tracked)):
            f = rr / ".claude" / n
            f.unlink(missing_ok=True)
            if v is not None:
                f.write_text(json.dumps({"enabledPlugins": {"lonca@lonca": v} if v != {} else {}}))
        assert run(BIN / "lonca-project", "--claude-agent", "verifier", rr).strip() == want, (local, tracked, want)
    # lane-close --free without /proc asks lsof once: in use -> exit 1 and the reason, free -> exit 0
    wrap = ("import runpy, subprocess, sys, pathlib; sys.path.insert(0, sys.argv[1]); real = pathlib.Path.is_dir\n"
            "pathlib.Path.is_dir = lambda self: False if str(self) == '/proc' else real(self)\n"
            "out = sys.argv[2]\n"
            "subprocess.run = lambda *a, **k: subprocess.CompletedProcess(a, 0 if out else 1, out, '')\n"
            "sys.argv = ['lane-close', '--free']; runpy.run_path(sys.argv[0] if False else %r, run_name='__main__')" % str(BIN / "lane-close"))
    for out, code in (("123\n", 1), ("", 0)):
        r = subprocess.run(["python3", "-c", wrap, str(BIN), out], input=str(home), env=env, text=True, capture_output=True)
        assert r.returncode == code and (code == 0 or "a process uses it" in r.stderr), (out, r.returncode, r.stderr)
    r = subprocess.run([BIN / "lane", "--check", "nope", "verifier"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode != 0 and "no registered lane" in r.stderr, r.stderr
    r = subprocess.run([BIN / "lane", "--check", "close-chk", "lead"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode != 0 and "usage" in r.stderr, r.stderr
    r = subprocess.run([BIN / "lane", "--check", "close-chk", "verifier"], cwd=home, env={**env, "LONCA_LANE": "x"}, text=True, capture_output=True)
    assert r.returncode != 0 and "not a lane" in r.stderr, r.stderr
    user = subprocess.Popen(["sleep", "60"], cwd=checks[0])   # a checker still working in the first copy
    try:
        r = closing("chk", ctemp=ctemp)
        assert r.returncode == 0 and not cwt.exists() and checks[0].is_dir() and not checks[1].exists(), r.stdout + r.stderr
        assert f"kept check copy {checks[0]}" in r.stdout and f"removed check copy {checks[1]}" in r.stdout, r.stdout
    finally:
        user.kill(); user.wait()
    (checks[0] / ".env.local").touch()
    out = run(BIN / "ai-cleanup")
    assert (checks[0] / ".env.local").is_file() and f"kept check copy {checks[0]}: ignored local data" in out, out
    (checks[0] / ".env.local").unlink()
    out = run(BIN / "ai-cleanup")   # the lane is gone: the idle copy goes with it
    assert not checks[0].exists() and f"removed check copy {checks[0]}" in out, out
    run("git", "-C", root, "remote", "set-url", "origin", "https://example.invalid/own/repo.git")
    # the race: the lead closes between lane-watch's read of the state and its send
    cwt, ctemp = new_lane("race")
    run("git", "-C", root, "worktree", "add", "-q", "--detach", wt_base / "unused")
    (home / "hook.py").write_text("p = Path(%r); p.parent.mkdir(parents=True, exist_ok=True); "
                                  "p.write_text(json.dumps({'closed': True, 'closed_by': 'lead', 'close_reason': 'r'}))" % str(state_of(ctemp)))
    # the lane is named race-lane for the stub's hook
    f = Path(str(home / ".cache/ai-runs/test/close-race/result") + ".lane.json"); d = json.loads(f.read_text()); d["name"] = "race-lane"; f.write_text(json.dumps(d))
    register(f)
    calls.write_text("")
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    out = run(BIN / "lane-watch")
    assert "STALLED: race-lane" not in out and "STALLED: race-lane" not in calls.read_text(), out
    assert not (home / "hook.py").exists() and stat(state_of(ctemp)).get("closed_by") == "lead", "the mark was lost or the hook never ran"
    # `lane --pause` / `lane --resume`: the agent stops and everything else stays; nothing calls the lane stalled, gone or merged
    sid = "11111111-1111-4111-8111-111111111111"
    def paused_lane(tag, agent="claude:implementer", session=sid, result=True, age=3600):
        cwt, ctemp = new_lane(tag)
        brief = home / f"{tag}.brief.md"; brief.write_text("do the lane")
        edit(tag, agent=agent, session=session, brief=str(brief), started=time.time() - age)
        res = home / f".cache/ai-runs/test/close-{tag}/result"
        if result:
            res.write_text("report"); os.utime(res, (time.time() - age, time.time() - age))
        return cwt, ctemp, res
    def at(tag, cwt, ctemp, status="done", **more):
        return {"state": "live", "address": f"t-{tag}", "name": f"close-{tag}", "cwd": str(cwt), "status": status,
                "labels": {"lonca.run": str(ctemp)}, **more}
    def put(**t):
        (home / "killed.json").unlink(missing_ok=True)   # a name or address killed by an earlier step lives again
        terms.write_text(json.dumps({"lead-cwd": str(root), **{k: v for k, v in t.items() if k != "extra"}, "extra": t.get("extra", [])}))
    def arrive(tag, cwt, ctemp):
        """The paused lane has no terminal until `lane --resume` starts one: `hc run` brings the new one."""
        term = at(tag, cwt, ctemp)
        put()
        # A reboot recovery kills the shell after this hook is installed. The replacement lives under the same name.
        (home / "run.py").write_text("(home / 'killed.json').unlink(missing_ok=True); (home / 'terms.json').write_text(json.dumps(%r))"
                                     % {"lead-cwd": str(root), f"close-{tag}": term, "extra": [term]})
    def pausing(tag, *a):
        return subprocess.run([BIN / "lane", "--pause", f"close-{tag}", *a], cwd=home, env=env, text=True, capture_output=True)
    cwt, ctemp, res = paused_lane("pause")
    # busy: a terminal the lane started would be killed with it
    put(**{"close-pause": at("pause", cwt, ctemp)}, extra=[{"address": "t-pkid", "name": "pkid", "parent": "t-pause", "state": "live"}])
    r = pausing("pause")
    assert r.returncode == 1 and "still runs terminal pkid" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    # a broken marker where the caller stands is refused, never read as "no project" (lonca-project exit 2 vs 3)
    broken = home / "broken-marker"; broken.mkdir(); (broken / ".lonca.toml").write_text("name = [unclosed")
    put(**{"close-pause": at("pause", cwt, ctemp)})
    r = subprocess.run([BIN / "lane", "--pause", "close-pause"], cwd=broken, env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "cannot tell the project of" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    put(**{"close-pause": at("pause", cwt, ctemp)})
    calls.write_text("")
    r = pausing("pause")
    assert r.returncode == 0 and f"paused close-pause" in r.stdout and sid in r.stdout, r.stdout + r.stderr
    st = stat(state_of(ctemp))
    assert st["paused"] and st["session"] == sid and "kill close-pause" in calls.read_text().splitlines(), st
    assert cwt.is_dir() and ctemp.is_dir() and Path(str(res) + ".lane.json").exists()
    r = pausing("pause")
    assert r.returncode == 1 and "already paused" in r.stderr, r.stderr
    put()   # its terminal is gone: not STALLED, not removed
    out = run(BIN / "lane-watch")
    assert "STALLED: close-pause" not in out and "removed" not in out and cwt.is_dir() and ctemp.is_dir(), out
    assert "paused" in next(l for l in run(BIN / "lanes", "--all").splitlines() if "close-pause" in l)
    # no report yet and the terminal gone: still not STALLED
    cwt2, ctemp2, _ = paused_lane("nores", result=False)
    put(**{"close-nores": at("nores", cwt2, ctemp2)})
    assert pausing("nores").returncode == 0
    put()
    out = run(BIN / "lane-watch")
    assert "STALLED: close-nores" not in out and cwt2.is_dir(), out
    # ai-cleanup: a paused lane whose PR was closed (not merged) or has none keeps its worktree; a merged PR frees it
    oid = run("git", "-C", cwt, "rev-parse", "HEAD").strip()
    gh_old = gh.read_text()
    (home / ".config/lonca").mkdir(parents=True, exist_ok=True)
    (home / ".config/lonca/config.toml").write_text("worktree_age_hours = 0\n")
    for state, goes in (("CLOSED", False), ("MERGED", True)):
        gh.write_text("#!/bin/sh\necho '" + json.dumps([{"headRefName": "close/pause", "baseRefName": "main", "headRefOid": oid, "number": 7, "state": state, "isCrossRepository": False}]) + "'\n")
        dry = run(BIN / "ai-cleanup", "--dry-run")
        assert (f"would remove worktree {cwt}" in dry) == goes, (state, dry)
    gh.write_text("#!/bin/sh\necho '[]'\n")
    run("git", "init", "-q", "--bare", home / "pause.git")
    run("git", "-C", root, "remote", "add", "pausetest", home / "pause.git")
    run("git", "-C", cwt, "push", "-q", "pausetest", "close/pause")   # pushed, no PR: any other idle worktree would be removed, a paused lane's stays
    dry = run(BIN / "ai-cleanup", "--dry-run")
    assert f"would remove worktree {cwt}" not in dry and "close-pause: paused lane: kept until its PR is merged" in dry, dry
    gh.write_text(gh_old)
    (home / ".config/lonca/config.toml").unlink()
    # `lane --close` closes a paused lane normally, and says that a READY was held back from the lead
    state_of(ctemp).write_text(json.dumps({**stat(state_of(ctemp)), "ready_held": "7:abcdef1234567", "ready_head": "7:0"}))
    r = subprocess.run([BIN / "lane", "--close", "close-pause", "done"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and f"closed close-pause" in r.stdout and "PR #7 had its checks complete at head abcdef123 " in r.stdout and not cwt.exists() and not ctemp.exists(), r.stdout + r.stderr
    # session ids: Claude's is in the record, Codex's and omp's are found by their working folder
    codex_id, omp_id = "01a2694a-0000-7000-8000-000000000001", "01a2694a-0000-7000-8000-000000000002"
    cx = home / ".codex/sessions/2026/12/12"; cx.mkdir(parents=True)
    om = home / ".omp/agent/sessions/x"; om.mkdir(parents=True)
    for tag, agent, want in (("cx", "codex:gpt", codex_id), ("om", "omp:p/m", omp_id), ("ot", "copilot:x", None)):
        cwt, ctemp, _ = paused_lane(tag, agent=agent, session="")
        (cx / f"rollout-{tag}.jsonl").write_text(json.dumps({"type": "session_meta", "payload": {"id": codex_id, "cwd": str(cwt)}}) + "\n")
        (om / f"2026_{tag}.jsonl").write_text(json.dumps({"type": "title"}) + "\n" + json.dumps({"type": "session", "id": omp_id, "cwd": str(cwt)}) + "\n")
        put(**{f"close-{tag}": at(tag, cwt, ctemp)})
        assert pausing(tag).returncode == 0, tag
        assert stat(state_of(ctemp)).get("session") == want, (tag, stat(state_of(ctemp)))
    # lane-watch pauses a lane idle past pause_idle_min after its report, by itself, and only then
    (home / ".config/lonca").mkdir(parents=True, exist_ok=True)
    (home / ".config/lonca/config.toml").write_text("pause_idle_min = 0.01\n")
    quiet = lambda w: [os.utime(p, (time.time() - 3600,) * 2) for p in [w, *w.rglob("*")] if not p.is_symlink() and ".git/" not in str(p)]
    cwt, ctemp, res = paused_lane("auto")
    run("git", "-C", cwt, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "work")   # a lane with nothing is closed, not paused
    quiet(cwt); time.sleep(1)
    calls.write_text("")
    put(**{"close-auto": at("auto", cwt, ctemp, status="working")})
    assert "paused close-auto" not in run(BIN / "lane-watch") and "paused" not in stat(state_of(ctemp))   # working: left alone
    put(**{"close-auto": at("auto", cwt, ctemp)}, extra=[{"address": "t-akid", "name": "akid", "parent": "t-auto", "state": "live"}])
    assert "paused close-auto" not in run(BIN / "lane-watch") and "paused" not in stat(state_of(ctemp))   # runs a terminal of its own
    put(**{"close-auto": at("auto", cwt, ctemp)})
    # the idle clock starts at the resume (or the fix request), not at the old report time (the future stands for "just now": pause_idle_min is 0.6 s here)
    for field in ("resumed_at", "round_at"):
        f = state_of(ctemp); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(json.dumps({**stat(f), field: time.time() + 3600}))
        assert "would pause close-auto" not in run(BIN / "lane-watch", "--dry-run"), field
        f.write_text(json.dumps({k: v for k, v in stat(f).items() if k != field}))
    assert "would pause close-auto" in run(BIN / "lane-watch", "--dry-run") and "paused" not in stat(state_of(ctemp))
    out = run(BIN / "lane-watch")
    assert "paused close-auto" in out and stat(state_of(ctemp))["paused"] and "kill close-auto" in calls.read_text().splitlines(), out
    assert any(l.startswith("send lead-1 -- ") and l.endswith("paused close-auto: lane --resume close-auto <fix-file>") for l in calls.read_text().splitlines()), calls.read_text()   # the lead hears of it once
    put()
    assert cwt.is_dir() and "removed" not in run(BIN / "lane-watch") and cwt.is_dir()
    cwt, ctemp, _ = paused_lane("nosid", agent="codex:gpt", session="")   # no session to find: not paused on its own
    run("git", "-C", cwt, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "work")
    quiet(cwt); time.sleep(1)
    put(**{"close-nosid": at("nosid", cwt, ctemp)})
    out = run(BIN / "lane-watch")
    assert "could not pause close-nosid" in out and "paused" not in stat(state_of(ctemp)), out
    (home / ".config/lonca/config.toml").unlink()
    # (the fixture project is not `lonca init`ed: `lane` asks `lonca status --lane`, so resume runs with that one guard answering yes)
    (home / "lonca").unlink()
    (home / "lonca/bin").mkdir(parents=True)
    for f in BIN.iterdir():
        (home / "lonca/bin" / f.name).symlink_to(f)
    (home / "lonca/bin/lonca").unlink()
    (home / "lonca/bin/lonca").write_text('#!/bin/sh\n[ "$4" = codex ] && [ -e "$HOME/no-codex" ] && { echo "lane: ask your lead to run lonca init --agents codex" >&2; exit 1; }\nexit 0\n'); (home / "lonca/bin/lonca").chmod(0o755)
    (home / "lonca/shims").symlink_to(BIN.parent / "shims")
    # `lane --resume`: a new terminal in the same worktree with the same name, the same session, the fix request as its first prompt
    def resuming(tag, *a):
        return subprocess.run([BIN / "lane", "--resume", f"close-{tag}", *a], cwd=home, env=env, text=True, capture_output=True)
    fix = home / "fix.md"; fix.write_text("1. fix it\n")
    # A headless API lane: every end of its run pauses it (`lane-pause ended`, lane-api's call) with the session Claude saved, so a message or `lane --resume` goes on
    (root / ".lonca.toml").write_text('api_key_env = "K"\n' + (toml_was := (root / ".lonca.toml").read_text()))
    key_dir = home / ".config/lonca/secrets"; key_dir.mkdir(parents=True, mode=0o700)
    key_name = run(BIN / "lonca-project", "--api", root).split("\t")[0]
    Path(key_name).write_text("K=fake\n"); Path(key_name).chmod(0o600)
    fake_claude = home / "fake-claude"; fake_claude.mkdir()
    (fake_claude / "claude").write_text("#!/bin/sh\necho '2.1.355 (Claude Code)'\n"); (fake_claude / "claude").chmod(0o755)
    api_env = {**env, "PATH": f"{fake_claude}{os.pathsep}{env['PATH']}", "LONCA_TELL_WAIT": "0"}
    api_sid = "22222222-2222-4222-8222-222222222222"
    side = home / "side-account"   # another account than the active one: only the lane's own run has it in its environment, everything after it reads the lane's state
    api_log = side / f"projects/api/{api_sid}.jsonl"
    def api_run(*a, **more):
        return subprocess.run([str(x) for x in a], cwd=root, env={**api_env, **more}, text=True, capture_output=True)
    def ended(session=api_sid, since=None, cost=0, total="-"):
        r = api_run(BIN / "lane-pause", "ended", "close-api", session, time.time() - 5 if since is None else since, cost, total)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()
    cwt_api, ctemp_api, res_api = paused_lane("api", agent="claude-api:implementer", result=False)
    api_state = lambda: stat(state_of(ctemp_api))
    live_api = {"close-api": at("api", cwt_api, ctemp_api, status=None)}
    put(**live_api); calls.write_text("")
    r = pausing("api")
    assert r.returncode == 1 and "runs headless" in r.stderr and "paused" not in api_state(), r.stderr
    old = {**os.environ, "GIT_COMMITTER_DATE": "2020-01-01T00:00:00Z"}   # an hour of silence is a long run, not a stall
    subprocess.run(["git", "-C", cwt_api, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "old"], env=old, check=True)
    for f in cwt_api.rglob("*"):
        os.utime(f, (1, 1), follow_symlinks=False)
    assert "close-api" not in run(BIN / "lane-watch") and "paused" not in api_state()
    r = api_run(BIN / "lane-pause", "began", "close-api", 7, 5, CLAUDE_CONFIG_DIR=str(side))
    assert r.returncode == 0 and api_state()["claude_home"] == str(side) and api_state()["api_usd"] == {"7": 5.0}, (r, api_state())
    # a message while it runs is queued, not typed into a run that reads nothing; its end lets the queue resume it
    r = api_run(BIN / "tell", "close-api", "the answer")
    assert r.returncode == 0 and "queued" in r.stdout and "send close-api" not in calls.read_text(), (r, calls.read_text())
    assert ended() == "silent" and api_state()["paused"] and api_state()["session"] is None, api_state()   # Claude saved no session: none to resume
    api_log.parent.mkdir(parents=True, exist_ok=True); api_log.write_text("{}\n")
    assert ended() == "silent" and api_state()["session"] == api_sid
    # the cost: each run's own, its cap until that is known, and for good when it is never said (killed, no result); the session's last total
    # is kept apart, so one that falls (run 10) takes nothing back from what was spent
    spent = lambda: [float(n) for n in api_run(BIN / "lane-pause", "spent", "close-api", api_sid).stdout.split()]
    assert spent() == [5, 0]   # run 7 was never settled
    ended(since=7, cost=1.5, total=1.5); assert spent() == [1.5, 1.5]
    for since, cost, total in ((8, 0.5, 2), (9, "-", "-"), (10, 1, 1)):
        assert api_run(BIN / "lane-pause", "began", "close-api", since, 5, CLAUDE_CONFIG_DIR=str(side)).returncode == 0
        ended(since=since, cost=cost, total=total)
    assert spent() == [8, 1], api_state()["api_usd"]
    # at the lane's cap no run starts: the message is not delivered, its sender hears why once, and the lane stays paused
    cap = lambda usd: (root / ".lonca.toml").write_text(f'api_key_env = "K"\napi_max_usd_lane = {usd}\n' + toml_was)
    cap(8); put(); calls.write_text("")
    r = api_run(BIN / "tell", "close-api", "go on")
    assert r.returncode == 1 and r.stderr.count("api_max_usd_lane") == 1 and "run --bg" not in calls.read_text() and api_state()["paused"], r
    assert "resuming_at" not in api_state() and api_state()["session"] == api_sid, api_state()
    cap(20)   # raised: the queued answer below goes through
    arrive("api", cwt_api, ctemp_api); calls.write_text("")
    r = api_run(BIN / "tell", "--flush")
    run_line = calls.read_text()[calls.read_text().index("run --bg"):]
    assert "lane-api' run" in run_line and "-- --agent" in run_line and f"--resume '{api_sid}'" in run_line and "the answer" in run_line and "--session-id" not in run_line, (r, run_line)
    assert f"CLAUDE_CONFIG_DIR={side} " in run_line, run_line   # the account its session is in, not the active one
    assert json.loads((side / ".claude.json").read_text())["projects"][str(root)]["hasTrustDialogAccepted"]
    assert "paused" not in api_state() and api_state()["resumed_at"], api_state()
    # a resumed run that is over before `lane` looks: its own mark and session stay, and no second session is started
    ended(); put()
    (home / "run.py").write_text("import subprocess; subprocess.run([%r, 'ended', 'close-api', %r, '0', '-', '-'], check=True)" % (str(BIN / "lane-pause"), api_sid))
    calls.write_text("")
    r = api_run(BIN / "lane", "--resume", "close-api", fix)
    assert r.returncode == 0 and calls.read_text().count("run --bg") == 1 and "NEW session" not in r.stderr, (r, calls.read_text())
    assert api_state()["paused"] and api_state()["session"] == api_sid and "resuming_at" not in api_state(), api_state()
    # what the lead knows of the run: a report written in it, a question sent in it; an older report is none
    res_api.write_text("report")
    assert ended() == "told" and ended(since=time.time() + 60) == "silent"
    # without a key file nothing of a resume starts, and the lane stays paused
    Path(key_name).rename(key_name + ".away"); calls.write_text("")
    r = api_run(BIN / "lane", "--resume", "close-api", fix)
    assert r.returncode and "no key file" in r.stderr and "run --bg" not in calls.read_text() and api_state()["paused"], r
    # `lane --close`: the kill ends the run, whose own `ended` then changes nothing and says so
    put(**live_api)
    r = api_run(BIN / "lane", "--close", "close-api", "not needed")
    assert r.returncode == 0 and "closed close-api" in r.stdout and ended() == "closed", r
    assert api_state()["closed_by"] == "lead"
    (root / ".lonca.toml").write_text(toml_was)
    calls.write_text("")
    ctemp_auto = temp / "lane-close-auto"
    cwt, ctemp = wt_base / "close-auto", ctemp_auto
    arrive("auto", cwt, ctemp)
    rec_file = home / ".cache/ai-runs/test/close-auto/result.lane.json"   # a tampered record's tools never reach the launch line
    good = rec_file.read_text(); tampered = json.loads(good); tampered.pop("plan", None); tampered["tools"] = "read;touch evil"
    rec_file.write_text(json.dumps(tampered))
    r = resuming("auto", str(fix))
    assert r.returncode == 1 and "not one of the known sets" in r.stderr, (r.returncode, r.stderr)
    rec_file.write_text(good)
    r = resuming("auto", str(fix))
    assert r.returncode == 0 and next(l for l in r.stdout.splitlines() if l.startswith("lane: resumed")).count(sid) == 1, (r.returncode, r.stderr[-600:], r.stdout[-300:])   # the id once
    run_line = calls.read_text()[calls.read_text().index("run --bg"):]   # the multi-line script is one logged call
    assert "--name close-auto" in run_line and f"--cwd {cwt}" in run_line and f"--resume '{sid}'" in run_line and "--session-id" not in run_line, run_line
    assert f"LONCA_LANE_ID={close_id('auto')}" in run_line
    assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW=400000" in run_line, run_line   # lonca#1960: a resumed Claude lane compacts at the project's window too
    # the fix request is the CLI's first prompt, right after its resume id; nothing is typed into the box (lonca#1557)
    assert run_line.index(f"--resume '{sid}'") < run_line.index(f"'Your lead resumed you for a fix round. Read {fix} and fix"), run_line
    assert "send close-auto" not in calls.read_text(), calls.read_text()
    rs = stat(state_of(ctemp))   # the round is marked by the resume itself, and the idle clock starts there
    assert rs["round_items"] == ["1. fix it"] and rs["round_at"] > time.time() - 60 and rs["resumed_at"] > time.time() - 60, rs
    assert "lane-done: " not in r.stderr
    # a lane on a fix round is `working`, not `report`, until a report newer than the round lands
    row = lambda: next(l for l in run(BIN / "lanes", "--all").splitlines() if "close-auto" in l)
    assert " working " in row(), row()
    f = state_of(ctemp); good = stat(f)
    f.write_text(json.dumps({**good, "closed": True}))
    assert " working " not in row(), row()   # a closed lane is never shown as working
    f.write_text(json.dumps(good))
    os.utime(Path(str(home / ".cache/ai-runs/test/close-auto/result")), None)
    assert " working " not in row(), row()
    assert "paused" not in stat(state_of(ctemp)) and ctemp.is_dir() and stat(state_of(ctemp))["session"] == sid
    r = resuming("auto")
    assert r.returncode == 1 and "is not paused" in r.stderr, r.stderr
    # `tell --fix <lane> <fix-file>`: the live lane's round is marked once the request is sent, never before, never for a failed send
    def tellfix(*a):
        return subprocess.run([BIN / "tell", "--fix", *a], cwd=home, env={**env, "LONCA_TELL_WAIT": "0"}, text=True, capture_output=True)
    def clear_round():
        f = state_of(ctemp); f.write_text(json.dumps({k: v for k, v in stat(f).items() if not k.startswith("round_")}))
    clear_round(); calls.write_text("")
    r = tellfix("no-such-lane", str(fix))
    assert r.returncode != 0 and "no registered lane" in r.stderr and "send" not in calls.read_text(), r.stderr
    (home / "send.fail").write_text("")
    r = tellfix("close-auto", str(fix))
    assert r.returncode != 0 and "not delivered" in r.stderr and "round_at" not in stat(state_of(ctemp)), (r.stderr, stat(state_of(ctemp)))
    (home / "send.fail").unlink(); calls.write_text("")
    r = tellfix("close-auto", str(fix))
    sent = [l for l in calls.read_text().splitlines() if l.startswith("send close-auto -- ") and "Your lead sent you a fix request. Read " + str(fix) in l]
    assert r.returncode == 0 and len(sent) == 1 and stat(state_of(ctemp))["round_items"] == ["1. fix it"], (r.stderr, calls.read_text())
    clear_round()
    prose = home / "prose.md"; prose.write_text("just prose, no list\n")
    r = tellfix("close-auto", str(prose))
    assert r.returncode == 0 and "no numbered items" in r.stderr and "round_at" not in stat(state_of(ctemp)), r.stderr
    prose.write_text("1.\nJust prose under it.\n")
    r = tellfix("close-auto", str(prose))
    assert r.returncode == 0 and "no numbered items" in r.stderr and "round_at" not in stat(state_of(ctemp)), r.stderr
    t = stat(terms)
    t["close-auto"].update(created_ms=123, foreground={"pid": 42})
    terms.write_text(json.dumps(t))
    (home / "send.blocked").touch()
    r = tellfix("close-auto", str(fix))
    assert r.returncode == 0 and "queued" in r.stdout and "round_at" not in stat(state_of(ctemp)), r
    run(BIN / "tell", "--flush")
    assert "round_at" not in stat(state_of(ctemp))
    (home / "send.blocked").unlink()
    run(BIN / "tell", "--flush")
    assert stat(state_of(ctemp))["round_items"] == ["1. fix it"]
    # An older run gains a launch ID in its watch state. Its registered launch record stays intact.
    ctemp_ot = temp / "lane-close-ot"
    cwt = wt_base / "close-ot"
    old_record = json.loads(close_record("ot").read_text())
    old_record.pop("lane_id")
    close_record("ot").write_text(json.dumps(old_record))
    register(close_record("ot"), pinned=False)
    calls.write_text("")
    arrive("ot", cwt, ctemp_ot)
    r = resuming("ot", str(fix))
    assert r.returncode == 0 and "NEW session" in r.stdout + r.stderr, r.stdout + r.stderr
    run_line = calls.read_text()[calls.read_text().index("run --bg"):]   # the multi-line script is one logged call
    assert f"message: Your lead resumed you for a fix round. Read {fix}" in run_line and "send close-ot" not in calls.read_text(), run_line
    assert "was paused and is resumed as a NEW session" in run_line and "--resume" not in run_line, run_line
    resumed_state = stat(state_of(ctemp_ot))
    upgraded_id = resumed_state["resumed_lane_id"]
    assert re.fullmatch(r"[0-9a-f]{32}", upgraded_id) and f"LONCA_LANE_ID={upgraded_id}" in run_line
    # the record keeps every field the older run had; the resume adds the launch plan (written before the start, then confirmed)
    after = json.loads(close_record("ot").read_text())
    assert "paused" not in resumed_state and {k: after[k] for k in old_record} == old_record
    assert after["agent"] == old_record["agent"] and after["slow"] == "" and after["tools"] == "", after
    assert after["plan"]["state"] == "confirmed" and after["agent"] == old_record["agent"], after
    assert run("python3", "-c", "import json, sys; sys.path.insert(0, sys.argv[1]); "
               "from lonca_registry import lane_id; print(lane_id(json.load(open(sys.argv[2]))))",
               BIN, close_record("ot")).strip() == upgraded_id
    # fix round 1 (pausing must never lose work)
    # 1. the agent starts working between the look and the stop: nothing is stopped; a working lane is not paused at all
    cwt, ctemp, _ = paused_lane("race1")
    working = {"lead-cwd": str(root), "close-race1": at("race1", cwt, ctemp, status="working")}
    put(**{"close-race1": at("race1", cwt, ctemp, status="working")})
    r = pausing("race1")
    assert r.returncode == 1 and "not idle" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stderr
    put(**{"close-race1": at("race1", cwt, ctemp)})
    (home / "hook.name").write_text("close-race1")
    (home / "hook.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % working)   # the first `hc get` is answered "done"; the next one says working
    calls.write_text("")
    r = pausing("race1")
    assert r.returncode == 1 and "changed while pausing" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    assert "kill close-race1" not in calls.read_text().splitlines()
    # 2. codex/omp: only sessions that began after the lane started and sit in its worktree; two candidates: not paused on its own
    cwt, ctemp, _ = paused_lane("two", agent="codex:gpt", session="")
    iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ago))
    for n, (ago, where) in enumerate(((20000, cwt), (1800, cwt), (1700, cwt), (1600, root))):   # before the lane; two of its own; another folder
        f = cx / f"rollout-two{n}.jsonl"
        f.write_text(json.dumps({"type": "session_meta", "payload": {"id": f"two-{n}", "cwd": str(where), "timestamp": iso(ago)}}) + "\n")
        os.utime(f, (time.time() - ago / 100, time.time() - ago / 100))
    put(**{"close-two": at("two", cwt, ctemp)})
    r = subprocess.run([BIN / "lane-pause", "pause", "--auto", "close-two"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "2 sessions" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stderr
    r = pausing("two")
    assert r.returncode == 0 and "newest of 2" in r.stdout and stat(state_of(ctemp))["session"] == "two-2", r.stdout + r.stderr
    # a refused pause leaves no chosen session behind: a later automatic pause still sees both candidates
    cwt, ctemp, _ = paused_lane("two2", agent="codex:gpt", session="")
    for n in (1, 2):
        f = cx / f"rollout-two2-{n}.jsonl"
        f.write_text(json.dumps({"type": "session_meta", "payload": {"id": f"two2-{n}", "cwd": str(cwt), "timestamp": iso(1700 - n)}}) + "\n")
    flip = {"lead-cwd": str(root), "close-two2": at("two2", cwt, ctemp, status="working")}
    put(**{"close-two2": at("two2", cwt, ctemp)})
    (home / "hook.name").write_text("close-two2")
    (home / "hook.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % flip)
    assert pausing("two2").returncode == 1 and "session" not in stat(state_of(ctemp)), stat(state_of(ctemp))
    put(**{"close-two2": at("two2", cwt, ctemp)})
    r = subprocess.run([BIN / "lane-pause", "pause", "--auto", "close-two2"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "2 sessions" in r.stderr, r.stderr
    # 3. ai-cleanup keeps a paused lane's temp folder (its env file) even when nothing else holds it
    cwt, ctemp, _ = paused_lane("keeptmp")
    put(**{"close-keeptmp": at("keeptmp", cwt, ctemp)})
    assert pausing("keeptmp").returncode == 0
    run("git", "-C", root, "worktree", "remove", "--force", cwt)
    put()
    run(BIN / "ai-cleanup", "--tmp-age-hours", "0")
    assert ctemp.is_dir(), "a paused lane's temp folder was swept"
    # 9. merged: lane-close --merged takes the paused mark off, lane-watch has nothing to do for it
    run("python3", BIN / "lane-close", "--merged", str(cwt))
    assert "paused" not in stat(state_of(ctemp))
    run(BIN / "lane-watch")
    # 5. a second lane on a paused lane's branch is refused
    cwt, ctemp, _ = paused_lane("held")
    put(**{"close-held": at("held", cwt, ctemp)})
    assert pausing("held").returncode == 0
    brief = home / "held2.brief.md"; brief.write_text("x")
    r = subprocess.run([BIN / "lane", root, "close/held", "claude:implementer", brief, home / "held2.result.md"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 1 and "paused lane close-held holds branch close/held: lane --resume close-held" in r.stderr, r.stdout + r.stderr
    # 7. a resumed agent that ends at once: the lane stays paused, and says so
    ended = at("held", cwt, ctemp); ended["state"] = "finished"
    put(**{"close-held": ended}, extra=[ended])
    r = resuming("held", str(fix))
    assert r.returncode == 1 and "ended before it was ready" in r.stderr, r.stdout + r.stderr
    st = stat(state_of(ctemp))
    assert st["paused"] and "resuming_at" not in st, st
    # ... and one that runs clears the mark; its session is the stored one
    arrive("held", cwt, ctemp)
    nasty = home / "fix it's $(touch pwned1) `touch pwned2`.md"; nasty.write_text("1. x\n")   # a path that must stay data
    calls.write_text("")
    r = resuming("held", str(nasty))
    assert r.returncode == 0 and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    # run the lane's shell command as it was logged: the last argument must be the message, character for character
    cmd = next(l for l in calls.read_text().splitlines() if " sh exec claude " in l or l.startswith("sh exec claude "))
    cmd = cmd[cmd.index("exec claude "):].replace("exec claude ", "printargs ", 1)
    out = subprocess.run(["sh", "-c", 'printargs() { for a; do printf "%s\\n" "$a"; done; }; ' + cmd], cwd=home, text=True, capture_output=True).stdout.splitlines()
    assert f"Your lead resumed you for a fix round. Read {nasty} and fix what it lists" in out[-1], out[-1]   # (the stale-session path: the prompt carries the message)
    assert not (home / "pwned1").exists() and not (home / "pwned2").exists()
    # 6. a browser lane resumes with its browser
    cwt, ctemp, _ = paused_lane("br")
    edit("br", browser=True)
    (home / "lonca-local/mcp").mkdir(parents=True, exist_ok=True); (home / "lonca-local/mcp/chrome-devtools.json").write_text("{}")
    put(**{"close-br": at("br", cwt, ctemp)})
    assert pausing("br").returncode == 0
    calls.write_text("")
    arrive("br", cwt, ctemp)
    assert resuming("br").returncode == 0 and "chrome-devtools.json" in calls.read_text()
    # round 2. a stale session (the CLI exits at once on --resume): a new session, not paused for ever
    cwt, ctemp, _ = paused_lane("stale")
    put(**{"close-stale": at("stale", cwt, ctemp)})
    assert pausing("stale").returncode == 0
    put()
    assert f"r_worktree={cwt}" in run(BIN / "lane-pause", "info", "close-stale")   # the recorded path
    live_now = at("stale", cwt, ctemp)
    dead = dict(live_now, state="finished")
    nxt = {"lead-cwd": str(root), "close-stale": live_now, "extra": [live_now]}
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r)); (home / 'run.py').write_text(%r)" % (
        {"lead-cwd": str(root), "close-stale": dead, "extra": [dead]},
        "(home / 'terms.json').write_text(json.dumps(%r))" % nxt))
    calls.write_text("")
    r = resuming("stale", str(home / "prose.md"))   # a prose fix file resumes without a round (and survives the new-session retry)
    log_ = calls.read_text()
    assert r.returncode == 0 and "NEW session" in r.stderr and "no numbered items" in r.stderr and "round_at" not in stat(state_of(ctemp)), r.stdout + r.stderr
    assert log_.index(f"--resume '{sid}'") < log_.index("rm close-stale") < log_.index("--session-id"), log_
    assert "paused" not in stat(state_of(ctemp)), stat(state_of(ctemp))
    # round 3. hc does not answer after the start: unknown is not "ended": nothing forgotten, still paused with its session
    cwt, ctemp, _ = paused_lane("hiccup")
    put(**{"close-hiccup": at("hiccup", cwt, ctemp)})
    assert pausing("hiccup").returncode == 0
    put()
    up = at("hiccup", cwt, ctemp)
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r)); (home / 'hang').write_text('get close-hiccup')" % {"lead-cwd": str(root), "close-hiccup": up, "extra": [up]})
    calls.write_text("")
    r = subprocess.run([BIN / "lane", "--resume", "close-hiccup"], cwd=home, env={**env, "LONCA_HC_TIMEOUT": "2"}, text=True, capture_output=True)
    (home / "hang").unlink()
    st = stat(state_of(ctemp))
    assert r.returncode == 1 and "did not say whether" in r.stderr and st["paused"] and st["session"] == sid, (r.stderr, st)
    assert "rm close-hiccup" not in calls.read_text().splitlines()
    # round 2. a resumed agent that runs but never reports ready: stays paused (its first prompt was the fix request)
    cwt, ctemp, _ = paused_lane("nr")
    put(**{"close-nr": at("nr", cwt, ctemp)})
    assert pausing("nr").returncode == 0
    silent = dict(at("nr", cwt, ctemp), status=None, agent="claude")
    put()
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % {"lead-cwd": str(root), "close-nr": silent, "extra": [silent]})
    calls.write_text("")
    r = subprocess.run([BIN / "lane", "--resume", "close-nr", str(fix)], cwd=home, env={**env, "LONCA_READY_WAIT": "3"}, text=True, capture_output=True)
    assert r.returncode == 1 and "has not reported ready" in r.stderr and stat(state_of(ctemp))["paused"], r.stdout + r.stderr
    assert "send close-nr" not in calls.read_text()
    # `lane --resume --agent`: another agent takes the lane over in the same worktree and branch (lonca#1555)
    fake_secret = "AKIA" + "IOSFODNN7EXAMPLE"   # built at run time: a fake AWS key id in the old agent's transcript
    def handing(tag, agent, *a):
        return subprocess.run([BIN / "lane", "--resume", f"close-{tag}", "--agent", agent, *a], cwd=home, env=env, text=True, capture_output=True)
    def handoff_run(tag, cwt, ctemp):
        arrive(tag, cwt, ctemp); calls.write_text("")
    def run_line_of():
        return calls.read_text()[calls.read_text().index("run --bg"):]
    # claude -> codex: a paused lane; the transcript holds a secret and the quota error
    cwt, ctemp, res = paused_lane("hoc")
    tlog = home / f".claude/projects/p/{sid}.jsonl"; tlog.parent.mkdir(parents=True, exist_ok=True)
    tlog.write_text("\n".join(json.dumps(e) for e in [
        {"type": "user", "message": {"role": "user", "content": "please build the thing"}},
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": f"I set aws_access_key_id={fake_secret} for the test"}]}},
        {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "half way through the parser"}]}},
        {"type": "assistant", "isApiErrorMessage": True, "apiError": "usage_limit_reached",
         "message": {"role": "assistant", "content": [{"type": "text", "text": "You've hit your 5-hour limit"}]}}]) + "\n")
    run("git", "-C", cwt, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "first slice of work")
    (cwt / "half-done.txt").write_text("x")
    put(**{"close-hoc": at("hoc", cwt, ctemp)})
    assert pausing("hoc").returncode == 0
    handoff_run("hoc", cwt, ctemp)
    r = handing("hoc", "codex:gpt-5", str(fix))
    assert r.returncode == 0 and "resumed close-hoc" in r.stdout and "NEW session" in r.stdout, r.stdout + r.stderr
    rl = run_line_of()
    assert f"--cwd {cwt}" in rl and "codex --no-daemon" in rl and "--resume" not in rl and "--session-id" not in rl and "handoff.md" in rl, rl
    h = (ctemp / "handoff.md").read_text()
    assert "first slice of work" in h and "half-done.txt" in h and "half way through the parser" in h and "5-hour limit" in h and "please build the thing" in h, h
    assert fake_secret not in h and "withheld" in h and str(fix) in h and "Original brief" in h, h
    assert (ctemp / "handoff.md").stat().st_mode & 0o777 == 0o600
    rec = json.loads(close_record("hoc").read_text()); st = stat(state_of(ctemp))
    assert rec["agent"] == "codex:gpt-5" and rec["session"] == "" and rec["handoffs"][0]["from"] == "claude:implementer" and rec["handoffs"][0]["to"] == "codex:gpt-5", (rec, r.stderr)
    assert "paused" not in st and st.get("session") is None and st["round_items"] == ["1. fix it"], st
    assert "could not clear" not in r.stderr and any("close-hoc" in l for l in run(BIN / "lanes", "--all").splitlines())   # the record is rewritten in place: the registry still knows the lane
    assert "paused" not in st and rec["handoffs"][0]["state"] == "done", rec
    # a handed-over lane has no stale claude session: the next watch reads the codex log, not the old transcript
    # codex -> omp, the lane's terminal is gone and it was never paused (a stuck or dead agent)
    cwt, ctemp, res = paused_lane("hoo", agent="codex:gpt", session="")
    rollout = home / ".codex/sessions/2026/12/12/rollout-x.jsonl"; rollout.parent.mkdir(parents=True, exist_ok=True)
    rollout.write_text("\n".join(json.dumps(e) for e in [
        {"type": "session_meta", "payload": {"id": "c-1", "cwd": str(cwt), "timestamp": "2026-12-12T00:00:00Z"}},
        {"type": "event_msg", "payload": {"type": "agent_message", "message": "codex says: wiring the parser"}},
        {"type": "event_msg", "payload": {"type": "task_complete", "error": {"message": "You've hit your usage limit"}}}]) + "\n")
    put()
    handoff_run("hoo", cwt, ctemp)
    (cwt / "provider").mkdir(); (cwt / "provider/ma").write_text("x")   # a path the unquoted spec would expand to
    r = handing("hoo", "omp:provider/m[ab]")
    assert r.returncode == 0 and f"--cwd {cwt}" in run_line_of() and "omp --model 'provider/m[ab]'" in run_line_of(), r.stdout + r.stderr
    h = (ctemp / "handoff.md").read_text()
    assert "codex says: wiring the parser" in h and "No fix request" in h, h
    assert json.loads(close_record("hoo").read_text())["agent"] == "omp:provider/m[ab]" and "paused" not in stat(state_of(ctemp))
    assert json.loads(close_record("hoo").read_text())["handoffs"][-1]["state"] == "done"
    # omp -> claude, the agent is live and idle (a limit message and a prompt): it is stopped first
    cwt, ctemp, res = paused_lane("hol", agent="omp:provider/model", session="")
    oplog = home / ".omp/agent/sessions/x/o.jsonl"; oplog.parent.mkdir(parents=True, exist_ok=True)
    oplog.write_text("\n".join(json.dumps(e) for e in [
        {"type": "session", "id": "o-1", "cwd": str(cwt), "timestamp": "2026-12-12T00:00:00Z"},
        {"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "omp says: parser tests next"}]}},
        {"type": "message", "message": {"role": "assistant", "stopReason": "error", "errorStatus": 402, "errorMessage": "402 monthly quota exceeded"}}]) + "\n")
    put(**{"close-hol": at("hol", cwt, ctemp)})
    calls.write_text("")
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % {"lead-cwd": str(root), "close-hol": at("hol", cwt, ctemp), "extra": [at("hol", cwt, ctemp)]})
    (home / "killhook.py").write_text("(home / 'terms.json').write_text(json.dumps({'lead-cwd': %r})); (home / 'killed.json').unlink()" % str(root))   # the kill lands at once; the new terminal is not "killed"
    r = handing("hol", "claude:implementer")
    (home / "killhook.py").unlink()
    assert r.returncode == 0 and "kill close-hol" in calls.read_text().splitlines(), r.stdout + r.stderr
    rl = run_line_of()
    assert f"--cwd {cwt}" in rl and "claude --agent" in rl and "--session-id" in rl and "--resume" not in rl, rl
    h = (ctemp / "handoff.md").read_text()
    assert "omp says: parser tests next" in h and "402 monthly quota exceeded" in h, h
    new_sid = json.loads(close_record("hol").read_text())["session"]
    assert re.fullmatch(r"[0-9a-f-]{36}", new_sid) and stat(state_of(ctemp))["session"] == new_sid
    # a lane's omp helpers are lane state: a same-agent resume starts them again, not omp's own DeepSeek/GLM default
    cwt, ctemp, res = paused_lane("oh", agent="omp:opencode-go/deepseek-v4.1-flash", session="")
    edit("oh", slow="opencode-go/deepseek-v4.1-flash", smol="opencode-go/deepseek-v4.1-flash")
    put(**{"close-oh": at("oh", cwt, ctemp)})
    assert pausing("oh").returncode == 0
    calls.write_text("")
    arrive("oh", cwt, ctemp)
    r = resuming("oh")
    assert r.returncode == 0, (r.stdout, r.stderr)
    rl = run_line_of()
    assert "omp --model 'opencode-go/deepseek-v4.1-flash'" in rl and "--slow 'opencode-go/deepseek-v4.1-flash'" in rl and "--smol 'opencode-go/deepseek-v4.1-flash'" in rl, rl
    # a restricted project fills an old record's unnamed helpers with the lane's own model when the resume plans the start
    cwt, ctemp, res = paused_lane("on", agent="omp:opencode-go/deepseek-v4.1-flash", session="")
    put(**{"close-on": at("on", cwt, ctemp)})
    assert pausing("on").returncode == 0
    marker = root / ".lonca.toml"; saved = marker.read_text()
    marker.write_text('allowed_providers = ["opencode-go"]\n' + saved)
    try:
        calls.write_text(""); arrive("on", cwt, ctemp)
        r = resuming("on")
        assert r.returncode == 0, (r.stdout, r.stderr)
        rl = run_line_of()
        assert "--slow 'opencode-go/deepseek-v4.1-flash'" in rl and "--smol 'opencode-go/deepseek-v4.1-flash'" in rl, rl
        rec_on = json.loads(close_record("on").read_text())
        assert rec_on["plan"]["state"] == "confirmed" and rec_on["slow"] == "opencode-go/deepseek-v4.1-flash", rec_on
    finally:
        marker.write_text(saved)
    # a handoff to another omp provider rewrites the record's helpers, so the next plain resume starts the NEW ones
    cwt, ctemp, res = paused_lane("oh2", agent="omp:github-copilot/test", session="")
    edit("oh2", slow="github-copilot/claude-opus-5.5", smol="github-copilot/claude-sonnet-5.5")
    put(**{"close-oh2": at("oh2", cwt, ctemp)})
    arrive("oh2", cwt, ctemp)
    r = handing("oh2", "omp:opencode-go/deepseek-v4.1-flash", "--slow", "opencode-go/deepseek-v4.1-flash",
                "--smol", "opencode-go/deepseek-v4.1-flash")
    assert r.returncode == 0, (r.stdout, r.stderr)
    rec = json.loads(close_record("oh2").read_text())
    assert rec["agent"] == "omp:opencode-go/deepseek-v4.1-flash" and rec["slow"] == "opencode-go/deepseek-v4.1-flash" \
        and rec["smol"] == "opencode-go/deepseek-v4.1-flash", rec
    rl = run_line_of()
    assert "--slow 'opencode-go/deepseek-v4.1-flash'" in rl and "--smol 'opencode-go/deepseek-v4.1-flash'" in rl, rl
    put(**{"close-oh2": at("oh2", cwt, ctemp)})
    assert pausing("oh2").returncode == 0
    arrive("oh2", cwt, ctemp)
    r = resuming("oh2")
    assert r.returncode == 0, (r.stdout, r.stderr)
    rl = run_line_of()
    assert "omp --model 'opencode-go/deepseek-v4.1-flash'" in rl and "--slow 'opencode-go/deepseek-v4.1-flash'" in rl \
        and "github-copilot" not in rl, rl
    # a plain resume re-checks the recorded agent too, and names the handoff command instead of starting outside the list
    cwt, ctemp, res = paused_lane("orc", agent="claude:implementer", session=sid)
    put(**{"close-orc": at("orc", cwt, ctemp)})
    assert pausing("orc").returncode == 0
    marker = root / ".lonca.toml"; saved = marker.read_text()
    marker.write_text('allowed_providers = ["github-copilot"]\n' + saved)
    try:
        calls.write_text("")
        r = resuming("orc")
        assert r.returncode == 2 and "provider anthropic is not allowed" in r.stderr \
            and "Hand it over with: lane --resume close-orc --agent" in r.stderr and "run --bg" not in calls.read_text(), (r.returncode, r.stderr)
    finally:
        marker.write_text(saved)
    # a resume starts the recorded model and effort again; a handoff takes the new spec's
    cwt, ctemp, res = paused_lane("eff", agent="claude:implementer:opus:high", session=sid)
    put(**{"close-eff": at("eff", cwt, ctemp)})
    assert pausing("eff").returncode == 0
    calls.write_text("")
    arrive("eff", cwt, ctemp)
    r = resuming("eff")
    assert r.returncode == 0, r.stderr
    rl = run_line_of()
    assert "--model 'opus' --effort 'high'" in rl and f"--resume '{sid}'" in rl, rl
    assert pausing("eff").returncode == 0
    calls.write_text("")
    arrive("eff", cwt, ctemp)
    r = handing("eff", "claude:implementer::low")
    assert r.returncode == 0, r.stderr
    rl = run_line_of()
    assert "--effort 'low'" in rl and "--model" not in rl, rl
    assert json.loads(close_record("eff").read_text())["agent"] == "claude:implementer::low"
    # A handoff resolves the role again. Even a role without effort is a recorded decision.
    role = root / ".claude/agents/implementer.md"
    role.parent.mkdir(parents=True, exist_ok=True)
    for level in ("xhigh", ""):
        assert pausing("eff").returncode == 0
        role.write_text(f"---\neffort: {level}\n---\n")
        handoff_run("eff", cwt, ctemp)
        r = handing("eff", "claude:implementer:opus")
        assert r.returncode == 0 and stat(close_record("eff"))["plan"]["effort"] == level, r.stderr
        assert pausing("eff").returncode == 0
        role.write_text("---\neffort: max\n---\n")
        handoff_run("eff", cwt, ctemp)
        r = resuming("eff")
        assert r.returncode == 0, r.stderr
        rl = run_line_of()
        assert "--model 'opus'" in rl and ("--effort 'xhigh'" in rl if level else "--effort" not in rl), rl
    role.unlink()
    # After a reboot hc restores only bash. A real child blocks both operations, even without lane markers.
    with subprocess.Popen(["bash"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env) as shell:
        shell.stdin.write("sleep 60 & child=$!; echo ready\n")
        shell.stdin.flush()
        assert shell.stdout.readline().strip() == "ready"
        for tag, agent, session, expected in (
                ("boot", "claude:implementer:opus", sid, ["--model 'opus' --effort 'high'", f"--resume '{sid}'"]),
                ("bootcx", "codex:gpt:high", codex_id, ["codex resume", "-m 'gpt'", "model_reasoning_effort='high'", f"'{codex_id}'"]),
                ("bootom", "omp:p/m", omp_id, [f"--resume='{omp_id}'"])):
            cwt, ctemp, _ = paused_lane(tag, agent=agent, session=session)
            handoff_run(tag, cwt, ctemp)
            term = at(tag, cwt, ctemp, status=None, agent="bash", pid=shell.pid, foreground={"pid": shell.pid})
            put(**{f"close-{tag}": term})
            if tag == "boot":
                edit(tag, plan={"agent": agent, "effort": "high", "state": "confirmed"})
                assert "is not paused" in resuming(tag).stderr
                assert "without a status" in pausing(tag).stderr
                shell.stdin.write('kill "$child"; wait "$child"; echo ready\n')
                shell.stdin.flush()
                assert shell.stdout.readline().strip() == "ready"
                put(**{"close-boot": dict(term, status="working")})
                assert "is not paused" in resuming(tag).stderr
                assert "kill close-boot" not in calls.read_text()
                put(**{"close-boot": term})
            r = resuming(tag)
            assert r.returncode == 0 and "NEW session" not in r.stderr, r.stdout + r.stderr
            rl = run_line_of()
            assert all(part in rl for part in [f"--name close-{tag}", f"--cwd {cwt}", *expected]), rl
            assert "handoff.md" not in rl and "paused" not in stat(state_of(ctemp))
            assert f"kill close-{tag}" in calls.read_text().splitlines()
    # a handoff to the same provider inherits the plan's helpers when none are named (the record itself has none)
    cwt, ctemp, res = paused_lane("sp", agent="omp:opencode-go/deepseek-v4.1-flash", session="")
    edit("sp", plan={"agent": "omp:opencode-go/deepseek-v4.1-flash", "slow": "opencode-go/deepseek-v4.1-flash",
                     "smol": "opencode-go/deepseek-v4.1-flash", "tools": "", "state": "confirmed"})
    put(**{"close-sp": at("sp", cwt, ctemp)})
    arrive("sp", cwt, ctemp)
    calls.write_text("")
    r = handing("sp", "omp:opencode-go/other-model")
    assert r.returncode == 0, (r.stdout, r.stderr)
    rl = run_line_of()
    assert "omp --model 'opencode-go/other-model'" in rl and "--slow 'opencode-go/deepseek-v4.1-flash'" in rl \
        and "--smol 'opencode-go/deepseek-v4.1-flash'" in rl, rl
    # a pending plan decides even with empty helpers: its "default" is never refilled from the old record's Copilot helpers
    cwt, ctemp, res = paused_lane("med", agent="omp:github-copilot/test", session="")
    edit("med", slow="github-copilot/claude-opus-5.5", smol="github-copilot/claude-sonnet-5.5",
         plan={"agent": "omp:opencode-go/other-model", "slow": "", "smol": "", "tools": "", "state": "pending"})
    put(**{"close-med": at("med", cwt, ctemp)})
    assert pausing("med").returncode == 0
    arrive("med", cwt, ctemp)
    calls.write_text("")
    r = resuming("med")
    assert r.returncode == 0, (r.stdout, r.stderr)
    rl = run_line_of()
    assert "omp --model 'opencode-go/other-model'" in rl and "--slow" not in rl and "--smol" not in rl, rl
    # a handoff across providers decides anew: in a restricted project both helpers become the new lane's model
    cwt, ctemp, res = paused_lane("xp", agent="omp:github-copilot/test", session="")
    edit("xp", slow="github-copilot/claude-opus-5.5", smol="github-copilot/claude-sonnet-5.5")
    put(**{"close-xp": at("xp", cwt, ctemp)})
    arrive("xp", cwt, ctemp)
    marker = root / ".lonca.toml"; saved = marker.read_text()
    marker.write_text('allowed_providers = ["github-copilot", "opencode-go"]\n' + saved)
    try:
        r = handing("xp", "omp:opencode-go/other-model")
        assert r.returncode == 0, (r.stdout, r.stderr)
        rl = run_line_of()
        assert "--slow 'opencode-go/other-model'" in rl and "--smol 'opencode-go/other-model'" in rl and "github-copilot" not in rl, rl
    finally:
        marker.write_text(saved)
    # a stale-session retry reads the stored plan: the helpers named on this resume survive the re-exec
    cwt, ctemp, _ = paused_lane("stale2", agent="omp:opencode-go/deepseek-v4.1-flash", session="")
    oplog = home / ".omp/agent/sessions/y/s2.jsonl"; oplog.parent.mkdir(parents=True, exist_ok=True)
    oplog.write_text(json.dumps({"type": "session", "id": "o-2", "cwd": str(cwt),
                                 "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
    put(**{"close-stale2": at("stale2", cwt, ctemp)})
    assert pausing("stale2").returncode == 0
    live_now = at("stale2", cwt, ctemp); dead = dict(live_now, state="finished")
    # both the first start and the retry end at once: the point is what the retry launches, not that it becomes ready
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % {"lead-cwd": str(root), "close-stale2": dead, "extra": [dead]})
    calls.write_text("")
    r = resuming("stale2", "--slow", "opencode-go/deepseek-v4.1-flash", "--smol", "opencode-go/deepseek-v4.1-flash")
    assert "session o-2 could not be resumed" in r.stderr and "no session id" in r.stderr, (r.returncode, r.stderr)
    retried = calls.read_text().rsplit("run --bg", 1)[1] if "run --bg" in calls.read_text() else ""
    assert "--slow 'opencode-go/deepseek-v4.1-flash'" in retried and "--smol 'opencode-go/deepseek-v4.1-flash'" in retried, retried
    rec_stale = json.loads(close_record("stale2").read_text())
    assert rec_stale["plan"]["state"] == "pending" and rec_stale["plan"]["slow"] == "opencode-go/deepseek-v4.1-flash", rec_stale
    # a lane whose agent is still working is refused, nothing changes
    cwt, ctemp, res = paused_lane("how")
    put(**{"close-how": at("how", cwt, ctemp, status="working")})
    r = handing("how", "codex:gpt-5")
    assert r.returncode == 1 and "not idle" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    assert json.loads(close_record("how").read_text())["agent"] == "claude:implementer"
    # an agent in hc state "error" whose session log ends in a provider limit can be handed over (lonca#1723); any other "error" cannot
    sid2 = "22222222-2222-4222-8222-222222222222"
    (home / f".claude/projects/p/{sid2}.jsonl").write_text(json.dumps({"type": "user", "message": {"role": "user", "content": "hi"}}) + "\n")
    for tag, session, ok in (("hel", sid, True), ("hen", sid2, False)):
        cwt, ctemp, res = paused_lane(tag, session=session)
        put(**{f"close-{tag}": at(tag, cwt, ctemp, status="error")})
        if ok:
            term = at(tag, cwt, ctemp)
            (home / "run.py").write_text("(home / 'killed.json').unlink(missing_ok=True); (home / 'terms.json').write_text(json.dumps(%r))" % {"lead-cwd": str(root), f"close-{tag}": term, "extra": [term]})   # the new terminal lives after the kill
        calls.write_text("")
        r = handing(tag, "codex:gpt-5")
        assert (r.returncode == 0) == ok and (ok or "not pausing" in r.stderr), (tag, r.stdout, r.stderr)
        assert ok == (json.loads(close_record(tag).read_text())["agent"] == "codex:gpt-5"), tag
    # a refused handoff stops nothing: every static refusal comes before the live idle agent is paused
    def refused(tag, agent, why, **fields):
        cwt, ctemp, res = paused_lane(tag)
        edit(tag, **fields)
        register(close_record(tag))
        put(**{f"close-{tag}": at(tag, cwt, ctemp)})
        calls.write_text("")
        r = handing(tag, agent)
        st = stat(state_of(ctemp))
        assert r.returncode != 0 and why in r.stderr, (tag, r.stdout, r.stderr)
        assert not any(l.startswith("kill") for l in calls.read_text().splitlines()) and "paused" not in st, (tag, calls.read_text(), st)
        assert json.loads(close_record(tag).read_text())["agent"] == "claude:implementer" and not (ctemp / "handoff.md").exists()
    refused("hob", "codex:gpt-5", "browser lane", browser=True)
    refused("hom", "codex:gpt-5", "brief of close-hom is gone", brief=str(home / "no-such-brief.md"))
    refused("hot", "codex:gpt-5", "temp folder of close-hot is gone", temp=str(home / "no-such-temp"))
    refused("hor", "claude:no-such-role", "unknown Claude role")
    refused("hog", "claude:implementer:bad/*", "bad agent spec")
    refused("hox", "claude:implementer:opus:max", "effort 'max'")
    refused("hoe", "omp:", "bad agent spec")
    refused("hoq", "omp:a*", "bad agent spec")
    (home / "no-codex").touch()   # the project is not set up for codex: refused before the live idle agent is touched
    refused("hop", "codex:gpt-5", "ask your lead to run lonca init --agents codex")
    assert "handoffs" not in json.loads(close_record("hop").read_text())
    (home / "no-codex").unlink()
    # an agent that never reports ready: the attempt is `failed`, the lane keeps its agent, the next attempt records `from` correctly
    cwt, ctemp, res = paused_lane("hof")
    put(**{"close-hof": at("hof", cwt, ctemp)})
    assert pausing("hof").returncode == 0
    silent = dict(at("hof", cwt, ctemp), status=None, agent="claude")
    put()
    (home / "run.py").write_text("(home / 'terms.json').write_text(json.dumps(%r))" % {"lead-cwd": str(root), "close-hof": silent, "extra": [silent]})
    r = subprocess.run([BIN / "lane", "--resume", "close-hof", "--agent", "codex:gpt-5"], cwd=home, env={**env, "LONCA_READY_WAIT": "3"}, text=True, capture_output=True)
    rec = json.loads(close_record("hof").read_text())
    assert r.returncode == 1 and rec["agent"] == "claude:implementer" and [h["state"] for h in rec["handoffs"]] == ["failed"], (r.stderr, rec)
    put(); handoff_run("hof", cwt, ctemp)
    (ctemp / "handoff.md").chmod(0o644)
    r = handing("hof", "omp:provider/model")
    rec = json.loads(close_record("hof").read_text())
    assert r.returncode == 0 and rec["agent"] == "omp:provider/model", r.stderr
    assert [(h["from"], h["to"], h["state"]) for h in rec["handoffs"]] == [("claude:implementer", "codex:gpt-5", "failed"), ("claude:implementer", "omp:provider/model", "done")], rec
    assert (ctemp / "handoff.md").stat().st_mode & 0o777 == 0o600   # the first attempt's file was loosened below; rewritten tight
    # the record is rewritten atomically and stays registered; a crash mid-write leaves the old record
    probe = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import lonca_registry as r
def mine():
    return [x for _, x in r.records(r.registered()) if x["name"] == "close-hof"]
rec = mine()[0]
f = Path(rec["result"] + ".lane.json"); before = f.read_bytes()
real = os.replace
def crash(a, b, *k):
    if str(b) == str(f):
        raise OSError("crash")
    return real(a, b, *k)
os.replace = crash
try:
    r.rewrite_record(rec, lambda o: {**o, "x": 1}); sys.exit("no crash")
except OSError:
    pass
os.replace = real
assert f.read_bytes() == before and mine(), "the old record and its registration survive a crash"
assert not [p for p in f.parent.iterdir() if p.name.startswith(f.name + ".")], "no temp file left"
r.rewrite_record(rec, lambda o: {**o, "x": 1})
assert json.loads(f.read_bytes())["x"] == 1 and mine(), "rewritten and still registered"
real_save = r.save
def flaky(path, data, **k):   # a crash after the rename, before the receipt names only the new file
    if "alt" not in data and "identity" in data and "path" in data:
        raise OSError("crash")
    return real_save(path, data, **k)
r.save = flaky
r.rewrite_record(rec, lambda o: {**o, "y": 2})
r.save = real_save
assert json.loads(f.read_bytes())["y"] == 2 and mine(), "between the rename and the second receipt write the lane is still registered"
r.save = flaky   # a second crash right after the first: the receipt still names the file that is there
(f.parent / (f.name + ".leftover")).write_text("x")
r.rewrite_record(rec, lambda o: {**o, "z": 3})
r.save = real_save
assert json.loads(f.read_bytes())["z"] == 3 and mine(), "a chained crash keeps the lane registered"
assert not (f.parent / (f.name + ".leftover")).exists(), "leftover temp files are removed by the next rewrite"
print("record ok")
"""
    r = subprocess.run(["python3", "-c", probe, str(BIN)], env=env, text=True, capture_output=True)
    assert r.returncode == 0 and "record ok" in r.stdout, r.stdout + r.stderr
    # a spec reaches the launch command as one quoted word (plain starts too): no raw ${agent#...} splice is left in bin/lane
    assert not re.findall(r'cmd="[^"]*\$\{agent#', (BIN / "lane").read_text()), "unquoted agent spec in the launch command"
    (home / "g").mkdir(exist_ok=True); (home / "g/ma").write_text("x")   # the unquoted spec would expand to this path
    sq_line = re.search(r"^sq\(\) .*$", (BIN / "lane").read_text(), re.M).group(0)
    sq = subprocess.run(["sh", "-c", sq_line + "\n" + 'eval "printf %s $(sq "g/m[ab] it")"'], cwd=home, text=True, capture_output=True)
    assert sq.stdout == "g/m[ab] it", (sq.stdout, sq.stderr)
    # roles come from the plugin's agents and the project's own `.claude/agents/<role>.md`: a spec that started before still starts
    spec = lambda *a: subprocess.run(["python3", "-I", str(BIN / "lonca_agent.py"), *a], text=True, capture_output=True)
    assert spec("claude:implementer:sonnet", str(root)).returncode == 0 and spec("claude:myrole", str(root)).returncode != 0
    (root / ".claude/agents").mkdir(parents=True, exist_ok=True); (root / ".claude/agents/myrole.md").write_text("---\nname: myrole\n---\n")
    assert spec("claude:myrole:opus", str(root)).returncode == 0 and spec("claude:myrole").returncode != 0
    # the role resolves to the agent the lane starts: `lonca:<role>` for a plugin role while the plugin is on, a bare name for a project-local one
    settings = root / ".claude/settings.local.json"; settings.parent.mkdir(exist_ok=True)
    named = lambda role: subprocess.run([BIN / "lonca-project", "--claude-agent", role, str(root)], text=True, capture_output=True).stdout.strip()
    for plugin, expect in ((True, ("lonca:implementer", "myrole")), (False, ("implementer", "myrole"))):
        settings.write_text(json.dumps({"enabledPlugins": {"lonca@lonca": plugin}}))
        assert (named("implementer"), named("myrole")) == expect, (plugin, named("implementer"), named("myrole"))
    (root / ".claude/agents/implementer.md").write_text("---\nname: implementer\n---\n")   # a project agent that shares a plugin role's name wins
    for plugin in (True, False):
        settings.write_text(json.dumps({"enabledPlugins": {"lonca@lonca": plugin}}))
        assert named("implementer") == "implementer", (plugin, named("implementer"))
    (root / ".claude/agents/implementer.md").unlink()
    settings.unlink()
    # the lead is not a lane role, whatever the project has
    (root / ".claude/agents/lead.md").write_text("---\nname: lead\n---\n")
    assert spec("claude:lead", str(root)).returncode != 0 and spec("claude:lead:opus").returncode != 0
    (root / ".claude/agents/lead.md").unlink()
    # no /proc (macOS): "cannot tell" is not "nothing runs": a gone terminal's lane is not handed over
    cwt, ctemp, res = paused_lane("hon")
    put()
    noproc = ("import sys, runpy; sys.path.insert(0, %r); import lonca_registry; lonca_registry.lane_work = lambda *a, **k: None; "
              "sys.argv = ['lane-pause', 'prepare', 'close-hon']; runpy.run_path(%r, run_name='__main__')" % (str(BIN), str(BIN / "lane-pause")))
    r = subprocess.run(["python3", "-c", noproc], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode != 0 and "cannot tell whether" in r.stderr and "paused" not in stat(state_of(ctemp)), r.stdout + r.stderr
    r = subprocess.run([BIN / "lane-pause", "prepare", "close-hon"], cwd=home, env=env, text=True, capture_output=True)
    assert r.returncode == 0 and stat(state_of(ctemp))["paused"], r.stdout + r.stderr   # with /proc and nothing running it goes on
    # an unknown agent is refused before anything is touched
    r = handing("how", "nope:x")
    assert r.returncode != 0 and "unknown agent" in r.stderr, r.stderr
    # a provider the project does not allow is refused by the same parser `lane` uses, and names the list
    marker = root / ".lonca.toml"
    saved = marker.read_text()
    marker.write_text('allowed_providers = ["github-copilot"]\n' + saved)
    try:
        refused("prov", "omp:openrouter/x", "provider openrouter is not allowed in this project (allowed_providers: github-copilot)")
        r = handing("prov", "claude:implementer")
        assert r.returncode != 0 and "provider anthropic is not allowed" in r.stderr, r.stderr
    finally:
        marker.write_text(saved)
    # round 2. ai-cleanup removing a merged paused lane's worktree takes the paused state with it
    cwt, ctemp, _ = paused_lane("mrg")
    put(**{"close-mrg": at("mrg", cwt, ctemp)})
    assert pausing("mrg").returncode == 0
    put()
    (home / ".config/lonca").mkdir(parents=True, exist_ok=True)
    (home / ".config/lonca/config.toml").write_text("worktree_age_hours = 0\n")
    oid = run("git", "-C", cwt, "rev-parse", "HEAD").strip()
    gh_old = gh.read_text()
    gh.write_text("#!/bin/sh\necho '" + json.dumps([{"headRefName": "close/mrg", "baseRefName": "main", "headRefOid": oid, "number": 9, "state": "MERGED", "isCrossRepository": False}]) + "'\n")
    run(BIN / "ai-cleanup")
    gh.write_text(gh_old); (home / ".config/lonca/config.toml").unlink()
    assert not cwt.exists() and "paused" not in stat(state_of(ctemp)), (cwt.exists(), stat(state_of(ctemp)))
    # 8. a pause that stopped halfway (mark set, agent alive): lane-watch finishes it when idle, takes the mark back when working,
    # and leaves a lane being resumed alone
    for tag, status, extra_state in (("crash1", "done", {}), ("crash2", "working", {}), ("crash3", "done", {"resuming_at": time.time()}), ("crash4", "error", {})):   # crash4: provider limit, lane-watch leaves it for the lead (pr92)
        cwt, ctemp, _ = paused_lane(tag, result=False)
        f = state_of(ctemp); f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"paused": True, "paused_at": time.time() - 900, "session": sid, **extra_state}))
        put(**{f"close-{tag}": at(tag, cwt, ctemp, status=status)})
        calls.write_text("")
        out = run(BIN / "lane-watch")
        killed = f"kill close-{tag}" in calls.read_text().splitlines()
        assert killed == (tag == "crash1"), (tag, out, calls.read_text())
        assert bool(stat(f).get("paused")) == (tag != "crash2"), (tag, stat(f))
        assert (f"{'close-' + tag}: paused mark but its agent runs" in out) == (tag not in ("crash3", "crash4")), (tag, out)
    shutil.rmtree(home / "lonca")
    (home / "lonca").symlink_to(BIN.parent)
    # Receipts of files that are not lane records are skipped, not fatal, for every record reader.
    bad = home / ".cache/ai-runs/test/bad"
    bad.mkdir(parents=True)
    lane = {"name": "invalid-fixture", "repo": str(root), "worktree": str(root), "project": str(root),
            "temp": str(temp), "base": "main", "branch": "main", "card": "test#2", "lead": ""}
    for n, raw in enumerate(("{", "[]", json.dumps({"repo": str(root), "base": "-"}))):
        (bad / f"{n}.lane.json").write_text(raw)
    for field, value in (("branch", ["main"]), ("card", {}), ("started", "yesterday"), ("repo", "bad\u0000path")):
        result = str(bad / field)
        Path(result + ".lane.json").write_text(json.dumps({**lane, field: value, "result": result}))
    result = str(bad / "nan")
    Path(result + ".lane.json").write_text(json.dumps({**lane, "started": float("nan"), "result": result}))
    for field in ("base", "temp"):
        result = str(bad / ("missing-" + field))
        incomplete = {**lane, "result": result, "name": "incomplete-fixture"}
        del incomplete[field]
        Path(result + ".lane.json").write_text(json.dumps(incomplete))
    run("python3", "-c", "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from lonca_registry import remember, STATE, key; root, folder = map(Path, sys.argv[2:]); "
        "[remember(root, 'lane', p) for p in folder.glob('*.lane.json')]; "
        "(STATE / 'activity' / key(root) / 'lane' / 'bad.json').write_text('[]')",
        BIN, root, bad)
    good_temp = temp / "lane-valid-record"
    good_temp.mkdir()
    run(BIN / "lane-record", "valid-fixture", root, "", "fixture", "main",
        bad / "valid", "test#2", "main", root, root, good_temp)
    # A lane of another registered project naming a card of this board never sets that card's url (isolation).
    root_b = home / "project-b"
    root_b.mkdir()
    run("git", "-C", root_b, "init", "-q")
    run("git", "-C", root_b, "remote", "add", "origin", "https://example.invalid/proj/b.git")
    (root_b / ".lonca.toml").write_text('name = "projb"')
    common_b = root_b / ".git"
    st_b = common_b.stat()
    (registry / (hashlib.sha256(os.fsencode(root_b)).hexdigest() + ".json")).write_text(json.dumps({"root": str(root_b), "repos": {str(root_b): {
        "ready": True, "common": str(common_b), "identity": [st_b.st_dev, st_b.st_ino]}}}))
    temp_b = temp / "lane-b-record"
    temp_b.mkdir()
    run(BIN / "lane-record", "b-fixture", root_b, "", "fixture", "main", bad / "b", "test#5", "main", root_b, root_b, temp_b)
    # Older records may lack both the lead and the run folder identity needed for cleanup.
    good_record = bad / "valid.lane.json"
    good_data = json.loads(good_record.read_bytes())
    del good_data["run_id"]
    del good_data["lead"]
    good_data["card"] = "test#2 test#3"   # a lane with several cards: the PR url goes on each
    good_record.write_text(json.dumps(good_data))
    board["projects"][0]["tasks"] += [{"key": "test#2", "status": "doing"}, {"key": "test#3", "status": "doing"}, {"key": "test#5", "status": "doing"}]
    (stubs / "kanzo").write_text("#!/bin/sh\necho '" + json.dumps(board) + "'\n")
    gh.write_text("""#!/bin/sh
case "$*" in
  "auth status") echo "Logged in to example.invalid account fixture" ;;
  *" user") echo '{"login":"fixture"}' ;;
  "pr list --head main "*) echo "https://example.invalid/own/repo/pull/2" ;;
  *"/issues/1") echo '{"state":"closed"}' ;;
  *"/issues/2") echo '{"state":"open","pull_request":{}}' ;;
  *) echo '[]' ;;
esac
""")
    run(BIN / "lane-watch", "--dry-run")
    run(BIN / "ai-cleanup", "--dry-run")
    listed = run(BIN / "lanes", "--all")
    assert "valid-fixture" in listed and "invalid-fixture" not in listed, listed
    synced = run(BIN / "kanzo-sync", "--dry-run")
    assert "test#2: url -> https://example.invalid/own/repo/pull/2 (lane valid-fixture)" in synced, synced
    assert "test#2: doing -> review: PR open" in synced, synced
    assert "test#3: url -> https://example.invalid/own/repo/pull/2 (lane valid-fixture)" in synced, synced
    assert "test#5: not linked to a PR of lane b-fixture" in synced and "test#5: url ->" not in synced, synced
    scanned = subprocess.run(["python3", "-c",
                              "import sys; sys.path.insert(0, sys.argv[1]); from lonca_registry import records, registered; "
                              "projects = registered(); list(records(projects)); list(records(projects))", BIN],
                             cwd=home, env=env, capture_output=True, text=True, check=True)
    for field in ("base", "temp"):
        expected = f"skipped lane record {bad / ('missing-' + field + '.lane.json')}: missing {field}"
        assert scanned.stderr.splitlines().count(expected) == 1, scanned.stderr
    for name, why in (("1", "not a JSON object"), ("branch", "branch is not a string"), ("card", "card is not a string"),
                      ("started", "started is not a finite number"), ("nan", "started is not a finite number"),
                      ("repo", "repo holds a NUL byte"), ("0", "unreadable (JSONDecodeError")):
        line = [l for l in scanned.stderr.splitlines() if l.startswith(f"skipped lane record {bad / (name + '.lane.json')}: ")]
        assert len(line) == 1 and why in line[0], (name, scanned.stderr)
    (stubs / "kanzo").write_text("#!/bin/sh\nexec /bin/sleep 30\n")
    hung_kanzo = subprocess.run([BIN / "kanzo-sync", "--dry-run"], env={**env, "LONCA_KANZO_SYNC_TIMEOUT": "0.2"},
                                 capture_output=True, text=True, timeout=10)
    assert hung_kanzo.returncode == 0 and "kanzo export did not answer" in hung_kanzo.stdout, hung_kanzo
    gone_result = home / ".cache/ai-runs/test/gone/result"
    gone_result.parent.mkdir()
    Path(str(gone_result) + ".lane.json").write_text(json.dumps({
        "name": "gone-fixture", "lead": "lead-1", "result": str(gone_result), "worktree": str(home / "gone-worktree")}))
    kept_result = home / ".cache/ai-runs/test/gone-kept/result"
    kept_result.parent.mkdir()
    Path(str(kept_result) + ".lane.json").write_text(json.dumps({   # gone, but its checkout is still there
        "name": "gone-kept-fixture", "lead": "lead-1", "result": str(kept_result), "worktree": str(home)}))
    terms.write_text(json.dumps({"lead-cwd": str(root)}))
    assert "gone-kept-fixture" not in run("env", "HC_TERMINAL_ID=lead-1", BIN / "lanes", "--mine")
    assert "gone-kept-fixture" in run("env", "HC_TERMINAL_ID=lead-1", BIN / "lanes", "--mine", "--all")
    assert "gone-fixture" not in run("env", "HC_TERMINAL_ID=lead-1", BIN / "lanes", "--mine")
    assert "gone-fixture" in run("env", "HC_TERMINAL_ID=lead-1", BIN / "lanes", "--mine", "--all")


if __name__ == "__main__":
    lead_shell()
    if hasattr(os, "O_PATH"):   # btrfs_warning needs O_PATH (Linux); macOS has none and skips btrfs checks
        with tempfile.TemporaryDirectory(prefix="disk pressure ") as folder:
            disk_pressure(Path(folder).resolve())
        print("btrfs disk pressure passed")
    # The tmpdir-marker fixture needs an isolated HOME outside the lane's TMPDIR.
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        check(Path(folder).resolve())
    print("project job boundaries passed")
