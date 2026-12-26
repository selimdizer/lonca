#!/usr/bin/env python3
"""Machine load: one test slot at a time, merge-pr waiting out UNKNOWN mergeability, closed lanes' containers."""
import json, os, secrets, select, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

from lead_shell import lead_shell

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "bin"))


def fixture_env(home):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    env.pop("LONCA_LANE", None)
    env.pop("LONCA_PROJECT", None)
    env.pop("LONCA_TEST_RESOURCE", None)
    env.pop("LONCA_TEST_SLOT", None)   # inside a held slot, test-slot would skip the slots under test
    env.pop("GH_HOST", None)           # a GHE shell would make events() fail and skip the event path
    return env


def read_line(stream):
    assert select.select([stream], [], [], 15)[0], "process never reported"
    return stream.readline()


LIMITS_OFF = "test_slot_max_load_per_core = 0\ntest_slot_min_available_mib = 0\n"
FAKE_MACHINE = """
import os, runpy, subprocess, sys
from pathlib import Path
from unittest.mock import patch

script, system, *args = sys.argv[1:]
fixture = Path.home()
read = Path.read_text
sources = {"/proc/loadavg": "loadavg", "/proc/meminfo": "meminfo"}
outputs = {"sysctl": "sysctl", "vm_stat": "vm_stat"}

def read_text(path, *args, **kwargs):
    return read(fixture / sources[str(path)] if str(path) in sources else path, *args, **kwargs)

def check_output(cmd, **kwargs):
    return (fixture / outputs[Path(cmd[0]).name]).read_text()

sys.argv = [script, *args]
sys.path.insert(0, str(Path(script).parent))
with patch.object(sys, "platform", system), patch.object(os, "cpu_count", return_value=4), \\
     patch.object(Path, "read_text", read_text), patch.object(subprocess, "check_output", check_output):
    runpy.run_path(script, run_name="__main__")
"""


def test_slot_pressure(home):
    env = fixture_env(home)
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True)
    ran = home / "ran"
    for system in ("linux", "darwin"):
        load = home / ("loadavg" if system == "linux" else "sysctl")
        memory = home / ("meminfo" if system == "linux" else "vm_stat")
        low_load, high_load = ("6.00 0.2 0.1", "8.00 0.2 0.1") if system == "linux" else (
            "{ 6.00 0.2 0.1 }\n", "{ 8.00 0.2 0.1 }\n")
        if system == "linux":
            low_mem = "MemFree: 131072 kB\nMemAvailable: 524288 kB\n"
            enough_mem = low_mem.replace("524288", "1048576")
        else:
            low_mem = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                       "Pages free: 24576.\nPages inactive: 524288.\nPages speculative: 8192.\n")
            enough_mem = low_mem.replace("24576.", "57344.")
        slot = [sys.executable, "-c", FAKE_MACHINE, SRC / "bin/test-slot", system]
        config.write_text("")
        for load_text, mem_text, detail in ((high_load, enough_mem, "load 2.00/core"),
                                              (low_load, low_mem, "available memory 512 MiB")):
            load.write_text(load_text)
            memory.write_text(mem_text)
            blocked = subprocess.run([*slot, "--max-wait", "0", "--", "touch", ran], env=env,
                                     capture_output=True, text=True, timeout=10)
            assert blocked.returncode == 75 and not ran.exists(), (system, blocked)
            assert blocked.stdout.startswith("NOT RUN: test-slot FAILED") and detail in blocked.stderr, blocked
        config.write_text("test_slot_max_load_per_core = 0\ntest_slot_min_available_mib = 256\n")
        load.write_text(high_load)
        memory.write_text(low_mem)
        subprocess.run([*slot, "--max-wait", "0", "--", "touch", ran], env=env, check=True, timeout=10)
        ran.unlink()
        # Equality admits. Both independent limits can also be turned off.
        for settings, load_text, mem_text in (("", low_load, enough_mem), (LIMITS_OFF, high_load, low_mem)):
            config.write_text(settings)
            load.write_text(load_text)
            memory.write_text(mem_text)
            subprocess.run([*slot, "--max-wait", "0", "--", "touch", ran], env=env, check=True, timeout=10)
            assert ran.exists()
            ran.unlink()
        config.write_text("test_slot_max_load_per_core = 1.5\n")
        with subprocess.Popen([*slot, "--max-wait", "30", "--", "touch", ran], env=env,
                              stderr=subprocess.PIPE, text=True) as waiting:
            try:
                stderr = read_line(waiting.stderr)
                assert "waiting for a long test slot" in stderr and not ran.exists(), stderr
                load.write_text(low_load)
                memory.write_text(enough_mem)
                assert waiting.wait(15) == 0 and ran.exists()
            finally:
                if waiting.poll() is None:
                    waiting.terminate()
        ran.unlink()


def test_slot(home):
    env = fixture_env(home)
    (home / ".config/lonca").mkdir(parents=True)
    (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 1\n")
    log = home / "order"
    slot = [str(SRC / "bin/test-slot"), "--"]
    a = subprocess.Popen(slot + ["sh", "-c", f"echo a-start >> {log}; echo ready; cat >/dev/null; echo a-end >> {log}"],
                         env=dict(env, LONCA_LANE="lane-a"), stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert read_line(a.stdout) == "ready\n"
        b = subprocess.Popen(slot + ["sh", "-c", f"echo b-start >> {log}; exit 7"],
                             env=env, stderr=subprocess.PIPE, text=True)
        waited = read_line(b.stderr)
    finally:
        a.stdin.close()
    assert a.wait(30) == 0 and b.wait(30) == 7, "exit codes are passed through"
    waited += b.stderr.read()
    assert log.read_text().split() == ["a-start", "a-end", "b-start"], log.read_text()
    assert waited.count("waiting for a long test slot (queue position 1") == 1 and "lane-a: sh -c" in waited, waited
    assert not a.stderr.read()
    # the queue position is only shown: any waiter takes a free slot, so a stopped waiter ahead blocks nobody;
    # a stray directory or FIFO in the queue folder is not a waiter
    queue = home / ".local/state/lonca/test-slots/queue"
    (queue / f"{0:020d}-1").write_text("")   # unlocked: its waiter is gone
    log.write_text("")
    a = subprocess.Popen(slot + ["sh", "-c", f"echo a >> {log}; echo ready; cat >/dev/null"],
                         env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert read_line(a.stdout) == "ready\n"
        b = subprocess.Popen(slot + ["sh", "-c", f"echo b >> {log}"], env=env, stderr=subprocess.PIPE, text=True)
        assert "(queue position 1" in read_line(b.stderr)
        (queue / "0-dir").mkdir()
        os.mkfifo(queue / "0-fifo")
        c = subprocess.Popen(slot + ["sh", "-c", f"echo c >> {log}"], env=env, stderr=subprocess.PIPE, text=True)
        assert "(queue position 2" in read_line(c.stderr)
        b.send_signal(signal.SIGSTOP)
    finally:
        a.stdin.close()
    try:
        assert a.wait(30) == c.wait(30) == 0, "c takes the free slot although b is ahead"
        assert log.read_text().split() == ["a", "c"], log.read_text()
    finally:
        b.send_signal(signal.SIGCONT)
    assert b.wait(30) == 0 and log.read_text().split() == ["a", "c", "b"], log.read_text()
    assert sorted(e.name for e in queue.iterdir()) == ["0-dir", "0-fifo"], list(queue.iterdir())
    # -n 2: both run at once
    both = [subprocess.Popen([str(SRC / "bin/test-slot"), "-n", "2", "--", "sleep", "1"], env=env, stderr=subprocess.PIPE)
            for _ in range(2)]
    results = [(p.wait(30), p.stderr.read()) for p in both]
    assert all(rc == 0 and not err for rc, err in results), results
    assert subprocess.run([SRC / "bin/test-slot", "-n", "0", "--", "true"], env=env, capture_output=True).returncode
    # --max-wait: no slot in time -> exit 75 without running the command; the config sets the default
    hold = subprocess.Popen(slot + ["sleep", "30"], env=dict(env, LONCA_LANE="lane-h\x1b[2J"))
    try:
        held = home / ".local/state/lonca/test-slots/slot-0"
        for _ in range(100):
            if held.exists() and "lane-h" in held.read_text():
                break
            time.sleep(0.05)
        for extra, wait, cfg in ((["--max-wait", "2"], 2, ""), ([], 1, "test_slot_max_wait = 1\n")):
            (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 1\n" + cfg)
            ran = home / "ran"
            t0 = time.monotonic()
            r = subprocess.run([SRC / "bin/test-slot", *extra, "--", "touch", ran], env=env, capture_output=True, text=True,
                               timeout=20)
            assert r.returncode == 75 and time.monotonic() - t0 < wait + 5 and not ran.exists(), (r.returncode, r.stderr)
            # stdout too: `... | grep` drops the exit code and stderr, and the greps people use match this line
            assert r.stdout.startswith("NOT RUN: test-slot FAILED") and "0 tests passed" in r.stdout and "touch" in r.stdout, r.stdout
            assert f"no long test slot after {wait} s (queue position 1" in r.stderr, r.stderr
            assert "lane-h?[2J: sleep 30" in r.stderr and "\x1b" not in r.stderr, r.stderr
    finally:
        hold.terminate(); hold.wait(10)   # test-slot passes SIGTERM on to its sleep
    (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 1\ntest_slot_max_wait = \"soon\"\n")
    r = subprocess.run([SRC / "bin/test-slot", "--", "true"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode and "test_slot_max_wait in the config" in r.stderr, r.stderr
    (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 1\n")
    r = subprocess.run([SRC / "bin/test-slot", "--max-wait", "x", "--", "true"], env=dict(env, LONCA_TEST_SLOT="1"),
                       capture_output=True, text=True, timeout=10)
    assert r.returncode and "--max-wait must be" in r.stderr, "a nested call checks --max-wait too"
    # a test-slot inside a held slot runs at once (N=1 would wait for itself forever)
    nested = subprocess.run([SRC / "bin/test-slot", "--", SRC / "bin/test-slot", "--", "sh", "-c", "exit 5"],
                            env=env, capture_output=True, text=True, timeout=10)
    assert nested.returncode == 5 and not nested.stderr, nested.stderr
    config = home / ".config/lonca/config.toml"
    config.write_text("test_slots = [\n")
    r = subprocess.run([SRC / "bin/test-slot", "--max-wait", "0", "--", "true"], env=env,
                       capture_output=True, text=True, timeout=10)
    assert r.returncode and len(r.stderr.splitlines()) == 1 and "invalid TOML" in r.stderr, r.stderr
    config.write_text(LIMITS_OFF + "test_slots = 1\n")
    # a slot file that is a symlink is refused, its target untouched
    slots = home / ".local/state/lonca/test-slots"
    (slots / "slot-0").unlink()
    victim = home / "victim"
    victim.write_text("keep")
    (slots / "slot-0").symlink_to(victim)
    r = subprocess.run([SRC / "bin/test-slot", "--", "true"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode and "symlinks are refused" in r.stderr and victim.read_text() == "keep", r.stderr
    # every instruction names the path that exists in a lane (~/lonca/bin is not on a lane's PATH)
    for doc in ("agents/implementer.md", "agents/verifier.md", "skills/orchestrate/SKILL.md", "skills/verify/SKILL.md"):
        assert "summary line" in (SRC / doc).read_text(), doc   # a pass needs the suite's own evidence
    for doc in ("agents/implementer.md", "agents/verifier.md", "skills/orchestrate/SKILL.md"):
        text = (SRC / doc).read_text()
        assert "test-slot" in text and text.count("test-slot") == text.count("~/lonca/bin/test-slot"), doc
    assert os.access(SRC / "bin/test-slot", os.X_OK)


def named_slots(home):
    env = fixture_env(home)
    config = home / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(LIMITS_OFF + "test_slots = 1\n")
    slot = [SRC / "bin/test-slot", "--max-wait", "0"]
    named = [*slot, "--resource", "shared"]
    nested = subprocess.run([*named, "--", *slot, "--resource", "other", "--", *named, "--",
                             "sh", "-c", "exit 7"], env=env, capture_output=True, text=True, timeout=10)
    assert nested.returncode == 7 and not nested.stderr, nested
    ready = home / "ready"
    hold = subprocess.Popen([*named, "--", sys.executable, "-c",
                             "import pathlib, sys; pathlib.Path(sys.argv[1]).touch(); sys.stdin.read()", ready],
                            env=dict(env, LONCA_LANE="first-lane", LONCA_PROJECT="first-project"),
                            stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        for _ in range(100):
            if ready.exists() or hold.poll() is not None:
                break
            time.sleep(0.05)
        assert ready.exists(), hold.communicate(timeout=1)
        r = subprocess.run([*named, "--", "touch", home / "second"], env=dict(env, LONCA_PROJECT="second-project"),
                           capture_output=True, text=True, timeout=10)
        assert r.returncode == 75 and not (home / "second").exists(), r
        assert r.stdout.startswith("NOT RUN: test-slot FAILED"), r
        for part in ("shared", "first-project", "first-lane", "since", "load", "memory", "sys.stdin.read()"):
            assert part in r.stderr, r.stderr
        subprocess.run([*slot, "--resource", "other", "--", "true"], env=env, check=True, timeout=10)
        nested = subprocess.run([*slot, "--", *named, "--", "true"], env=env, capture_output=True, timeout=10)
        assert nested.returncode == 75, nested
        subprocess.run([*slot, "--", "true"], env=env, check=True, timeout=10)
        lock = home / ".local/state/lonca/test-slots/resources" / b"shared".hex() / "slot-0"
        hold.kill()
        assert hold.wait(10) == -signal.SIGKILL and "first-lane" in lock.read_text()
        # The command still runs, so it still holds the lock; the wrapper's death must not free the resource.
        r = subprocess.run([*named, "--", "true"], env=env, capture_output=True, text=True, timeout=10)
        assert r.returncode == 75 and "first-lane" in r.stderr, r
    finally:
        hold.stdin.close()
        if hold.poll() is None:
            hold.terminate()
        hold.wait(10)
    assert read_line(hold.stderr) == ""   # the child closed the inherited pipe after stdin EOF
    # Once the command has ended the next holder replaces the stale record.
    for _ in range(100):
        if subprocess.run([*named, "--", "true"], env=env, timeout=10).returncode == 0:
            break
        time.sleep(0.05)
    else:
        raise AssertionError("the lock was not released after the command ended")
    # A background child keeps the lock after the command returns, and its holder text stays true.
    r = subprocess.run([*named, "--", "sh", "-c", "sleep 3 >/dev/null 2>&1 &"], env=dict(env, LONCA_LANE="bg-lane"),
                       capture_output=True, text=True, timeout=10)
    assert r.returncode == 0, r
    r = subprocess.run([*named, "--", "true"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 75 and "bg-lane" in r.stderr and "held by: none" not in r.stderr, r
    for _ in range(100):   # the background child ends, the lock is free again
        if subprocess.run([*named, "--", "true"], env=env, timeout=10).returncode == 0:
            break
        time.sleep(0.1)
    else:
        raise AssertionError("the lock was not released after the background child ended")
    subprocess.run([*named, "--", "true"], env=env, check=True, timeout=10)
    bad = subprocess.run([*slot, "--resource", "../shared", "--", "true"], env=env, capture_output=True, timeout=10)
    assert bad.returncode and b"resource name" in bad.stderr, bad


def merge_pr_unknown(home):
    """merge-pr reads the PR again while GitHub says UNKNOWN, then judges it (stub gh, stub sleep)."""
    env = fixture_env(home)
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    stubs = home / "bin"
    stubs.mkdir()
    (stubs / "sleep").write_text("#!/bin/sh\nexit 0\n")
    (stubs / "gh").write_text(r'''#!/bin/sh
case "$*" in
  "pr view 7 --json baseRefName,changedFiles") echo '{"baseRefName":"main","changedFiles":1}' ;;
  "api --paginate repos/{owner}/{repo}/pulls/7/files --jq .[]") echo '{"filename":"README.md","additions":1,"deletions":0,"status":"modified"}' ;;
  "repo view --json nameWithOwner -q .nameWithOwner") echo owner/repo ;;
  "api graphql --paginate "*)
    echo '{"oid":"abc1234def","statusCheckRollup":{"contexts":{"nodes":[{"__typename":"CheckRun","name":"ci","conclusion":"FAILURE","status":"COMPLETED"}]}}}' ;;
  "pr view 7 --json state,"*)
    n=$(( $(cat "$HOME/reads" 2>/dev/null || echo 0) + 1 )); echo $n > "$HOME/reads"
    m=UNKNOWN; [ $n -gt "$UNKNOWN_READS" ] && m=MERGEABLE
    printf '{"state":"OPEN","isDraft":false,"mergeable":"%s","title":"t","body":"b","statusCheckRollup":[{"name":"ci","conclusion":"FAILURE"}],"headRefOid":"abc1234def","baseRefName":"main","headRefName":"x"}' $m ;;
  *) echo "unexpected gh $*" >&2; exit 1 ;;
esac
''')
    for f in stubs.iterdir():
        f.chmod(0o755)
    repo = home / "repo"
    git = lambda *a: subprocess.run(["git", *a], env=env, check=True, capture_output=True)
    git("init", "-q", "-b", "main", repo)
    git("-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base")
    git("clone", "-q", "--bare", repo, home / "origin.git")   # merge-tier reads the settings from a fetched origin/main
    git("-C", repo, "remote", "add", "origin", home / "origin.git")
    (repo / ".lonca.toml").write_text('name = "fixture"\n')
    env["PATH"] = f"{stubs}:{env['PATH']}"
    for unknown, reads, why in ((2, 3, "checks not green"), (99, 6, "not mergeable: UNKNOWN")):
        (home / "reads").unlink(missing_ok=True)
        r = subprocess.run([SRC / "bin/merge-pr", "--dry-run", repo, "7", home / "run", "x"],
                           env=dict(env, UNKNOWN_READS=str(unknown)), capture_output=True, text=True)
        assert r.returncode == 1 and why in r.stderr, r.stderr
        assert (home / "reads").read_text().strip() == str(reads)


def merge_checks_events(home):
    """merge-checks --wait: wakes on a check-suite event, floors reads against a listener that returns at once,
    falls back with a message, reads once more before exit 75, and polls without `gh event listen`."""
    env = fixture_env(home)
    stubs = home / "bin"
    stubs.mkdir()
    (stubs / "gh").write_text(r'''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
args = sys.argv[1:]
def log(line):
    with open(home / "calls", "a") as f:
        f.write(line + "\n")
if args[:2] == ["event", "listen"]:
    if "--help" in args:
        if (home / "oldgh").exists():
            sys.exit(1)
        print("USAGE gh event listen")
        sys.exit(0)
    log("listen")
    mode = (home / "mode").read_text().strip() if (home / "mode").exists() else "sleep"
    if mode == "broken":
        sys.exit(3)
    if mode == "instant":
        sys.exit(0)
    if mode == "event":
        time.sleep(0.6)
        sys.exit(0)
    raw = args[args.index("--timeout") + 1] if "--timeout" in args else "1s"
    time.sleep(float(raw.rstrip("s")))
    sys.exit(8)
assert args[:2] == ["api", "graphql"], args
log("read")
lines = (home / "seq").read_text().splitlines()
head, *rest = lines
(home / "seq").write_text("\n".join(rest) + ("\n" if rest else ""))
print(head)
''')
    for f in stubs.iterdir():
        f.chmod(0o755)
    env["PATH"] = f"{stubs}:{env['PATH']}"
    env["LONCA_WAIT_INTERVAL"] = "0.05"
    head = "a" * 40
    busy = dict(name="ci", __typename="CheckRun", status="IN_PROGRESS", conclusion=None)
    ok = dict(name="ci", __typename="CheckRun", status="COMPLETED", conclusion="SUCCESS")
    line = lambda c: json.dumps(dict(oid=head, statusCheckRollup=dict(contexts=dict(nodes=[c])))) + "\n"

    def reset(mode=None, *checks):
        (home / "calls").unlink(missing_ok=True)
        if mode:
            (home / "mode").write_text(mode)
        else:
            (home / "mode").unlink(missing_ok=True)
        (home / "seq").write_text("".join(line(c) for c in checks))

    def run(wait="10"):
        return subprocess.run([sys.executable, SRC / "bin/merge-checks", str(stubs / "gh"), "owner/repo", "7",
                               head, "main", "[]", "true", wait], env=env, capture_output=True, text=True)

    def calls():
        return (home / "calls").read_text().split()

    # a real event (the listener blocks) wakes the wait; the next read finishes it
    reset("event", busy, ok)
    r = run("5")
    assert r.returncode == 0 and calls().count("read") == 2 and "listen" in calls(), (r.stdout, r.stderr, calls())

    # a listener that returns at once: at most one read per LONCA_WAIT_INTERVAL, then a message and polling
    reset("instant", *[busy] * 100)
    r = run("1")
    assert r.returncode == 75 and calls().count("read") <= 30, (r.stdout, r.stderr, calls())
    assert "returns without waiting" in r.stderr, r.stderr

    # one last read after the final listen window: a check finishing there is not a timeout
    reset("sleep", busy, ok)
    r = run("1")
    assert r.returncode == 0 and calls().count("read") == 2, (r.stdout, r.stderr, calls())

    # an exit code other than 0/8 is reported, then the wait polls
    reset("broken", busy, ok)
    r = run("5")
    assert r.returncode == 0 and "exited 3" in r.stderr and "polling" in r.stderr, (r.stdout, r.stderr, calls())

    # an older gh without `event listen` falls back to polling between reads
    (home / "oldgh").write_text("")
    reset(None, busy, ok)
    r = run()
    assert r.returncode == 0 and calls().count("read") >= 2 and "listen" not in calls(), (r.stdout, r.stderr, calls())


def lane_env_fallback(home):
    """Python < 3.11 has no tomllib: [lane.env] is read as simple lines, and any other form is refused, not skipped."""
    code = ("import runpy, sys; from pathlib import Path; sys.modules['tomllib'] = None; sys.argv = sys.argv[1:]; "
            "sys.path.insert(0, str(Path(sys.argv[0]).parent)); runpy.run_path(sys.argv[0], run_name='__main__')")

    def read(text):
        (home / ".lonca.toml").write_text(text)
        return subprocess.run([sys.executable, "-c", code, SRC / "bin/lonca-project", "--lane-env", home],
                              env=fixture_env(home), capture_output=True, text=True)

    r = read('name = "a"\n[lane.env]\nA = "x y" # c\nB = \'$H\'\n[other]\nC = "n"\n')
    assert r.returncode == 0 and r.stdout == "export A='x y'\nexport B='$H'\n", (r.stdout, r.stderr)
    for bad in ('[lane]\nenv = {A = "x"}\n', 'lane.env.A = "x"\n', '[lane.env]\nA = "a\\\\b"\n', '[lane.env]\nA = x\n'):
        r = read(bad)
        assert r.returncode and "[lane.env] in " in r.stderr and "Traceback" not in r.stderr and not r.stdout, (bad, r.stderr)
    (home / ".lonca.toml").write_text('name = "a"\n[resources.demo-test]\ncommands = ["gh workflow run x.yml"] # dispatch\n')
    r = subprocess.run([sys.executable, "-c", code, SRC / "bin/lonca-project", "--resource-shims",
                        home / "shims", home], env=fixture_env(home), capture_output=True, text=True)
    assert r.returncode == 0 and (home / "shims/gh").is_file(), (r.stdout, r.stderr)


def resource_setup(home):
    env = fixture_env(home)
    marker = home / ".lonca.toml"
    shims = home / "resource-shims"
    installed = home / ".local/bin"
    installed.mkdir(parents=True)
    for name in ("lonca-project", "test-slot", "lonca-resource-guard"):
        (installed / name).symlink_to(SRC / "bin" / name)
    # In isolated mode Python omits the script directory, even via an installation symlink.
    setup = [sys.executable, "-I", installed / "lonca-project", "--resource-shims", shims, home]
    for spec, detail in (
        ('resources = "bad"\n', "[resources.NAME]"),
        ("[resources.one]\ncommands = []\n", "nonempty commands array"),
        ('[resources.one]\ncommands = ["gh workflow run deploy.yml"]\n'
         '[resources.two]\ncommands = ["/usr/bin/gh workflow run deploy.yml"]\n', "same command prefix"),
    ):
        marker.write_text(spec)
        r = subprocess.run(setup, env=env, capture_output=True, text=True, timeout=10)
        assert r.returncode == 2 and detail in r.stderr and not shims.exists(), r.stderr
    marker.write_text('[resources.one]\ncommands = ["deploy-cli run"]\n')
    subprocess.run(setup, env=env, check=True, timeout=10)
    cli = installed / "deploy-cli"
    cli.write_text("#!/bin/sh\nexit 0\n")
    cli.chmod(0o700)
    env["PATH"] = os.pathsep.join((str(shims), str(installed), env["PATH"]))
    guard = [sys.executable, "-I", installed / "lonca-resource-guard", shims / "deploy-cli", "run"]
    r = subprocess.run(guard, env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 126 and "needs resource one" in r.stderr, r.stderr
    subprocess.run([sys.executable, "-I", installed / "test-slot", "--resource", "one", "--", *guard],
                   env=env, check=True, timeout=10)
    # A missing command (also on re-entry) is a message, not a traceback.
    slot = [sys.executable, "-I", installed / "test-slot", "--resource", "one", "--"]
    for argv in ([*slot, "no-such-command-x"], [*slot, installed / "test-slot", "--resource", "one", "--", "no-such-command-x"]):
        r = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
        assert r.returncode and "cannot run" in r.stderr and "Traceback" not in r.stderr, r.stderr
    # A failing `gh alias list` does not make every gh call need every resource.
    (installed / "gh").write_text('#!/bin/sh\nif [ "$1" = alias ]; then exit 1; fi\nexit 0\n')
    (installed / "gh").chmod(0o700)
    marker.write_text('[resources.one]\ncommands = ["gh workflow run x.yml", "gh workflow run"]\n')
    shutil.rmtree(shims)
    subprocess.run(setup, env=env, check=True, timeout=10)
    gh = [sys.executable, "-I", installed / "lonca-resource-guard", shims / "gh"]
    r = subprocess.run([*gh, "pr", "list"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 0 and "aliases unknown" in r.stderr, r.stderr
    r = subprocess.run([*gh, "workflow", "run", "x.yml"], env=env, capture_output=True, text=True, timeout=10)
    assert r.returncode == 126 and "needs resource one" in r.stderr, r.stderr


def docker(*a, **kw):
    return subprocess.run(["docker", *a], capture_output=True, text=True, **kw)


def lane_containers(home):
    """Closing one run keeps a same-named run's containers, Compose volumes and networks."""
    if not shutil.which("docker"):
        assert not os.environ.get("CI"), "docker is needed in CI"
        print("docker absent: container cleanup not checked")
        return
    info = docker("info")
    if info.returncode:
        assert not os.environ.get("CI"), info.stderr
        print("docker daemon unavailable: container cleanup not checked")
        return
    tag = "ml-" + secrets.token_hex(4)
    closed = {"name": tag, "lane_id": secrets.token_hex(16)}
    other = {"name": tag, "lane_id": secrets.token_hex(16)}
    shim = str(SRC / "shims/docker")
    env = fixture_env(home)
    run = lambda lane, *a: subprocess.run([shim, *a], env=dict(env, LONCA_LANE=lane["name"], LONCA_LANE_ID=lane["lane_id"]),
                                          capture_output=True, text=True, cwd=home)
    names = [tag + "-a", tag + "-b", tag + "-legacy"]
    project = "lonca-run-" + closed["lane_id"]
    other_project = "lonca-run-" + other["lane_id"]
    volume = project + "_data"
    owners = home / "owners"   # someone's own stack whose project name equals the lane's name: never touched
    owners.mkdir()
    try:
        assert not run(closed, "run", "-d", "--name", names[0], "busybox", "sleep", "300").returncode
        assert not run(other, "run", "-d", "--name", names[1], "busybox", "sleep", "300").returncode
        assert not docker("run", "-d", "--name", names[2], "--label", f"lonca.lane={tag}", "busybox", "sleep", "300").returncode
        (home / "compose.yaml").write_text("services:\n  s:\n    image: busybox\n    command: sleep 300\n"
                                           "    volumes: [data:/data]\nvolumes:\n  data: {}\n")
        for lane in (closed, other):
            up = run(lane, "compose", "up", "-d")
            assert not up.returncode, up.stderr
        (owners / "compose.yaml").write_text("services:\n  s:\n    image: busybox\n    command: sleep 300\n")
        assert not docker("compose", "-p", tag, "up", "-d", cwd=owners).returncode
        sys.path.insert(0, str(SRC / "bin"))
        from lonca_registry import lane_containers, legacy_lane_resources, remove_lane_containers, stop_lane_containers
        assert set(lane_containers(closed)) == {f"container {names[0]}", f"container {project}-s-1"}
        legacy = {"name": tag}
        assert not lane_containers(legacy) and not stop_lane_containers(legacy) and not remove_lane_containers([legacy])
        assert set(stop_lane_containers(closed)) == {f"stopped container {n} of lane {tag}" for n in (names[0], project + "-s-1")}
        assert docker("inspect", "-f", "{{.State.Running}}", names[2]).stdout.strip() == "true"
        assert not lane_containers(closed)
        assert set(lane_containers(other)) == {f"container {names[1]}", f"container {other_project}-s-1"}
        assert remove_lane_containers([closed], dry=True) and docker("inspect", names[0]).returncode == 0
        log = remove_lane_containers([closed])
        assert len(log) == 4 and all("closed lane " + tag in line for line in log), log
        assert docker("inspect", "-f", "{{.State.Running}}", names[2]).stdout.strip() == "true"
        assert legacy_lane_resources({tag}) == [f"legacy resources of {tag} left for manual cleanup: container {names[2]}"]
        assert any("removed volume " + volume in line for line in log), log
        left = docker("ps", "-a", "--format", "{{.Names}}").stdout.split()
        assert names[0] not in left and project + "-s-1" not in left, left
        assert {names[1], names[2], other_project + "-s-1", tag + "-s-1"}.issubset(left), left
        assert docker("volume", "inspect", volume).returncode, "the lane's compose volume removed"
        assert docker("network", "inspect", project + "_default").returncode, "the lane's compose network removed"
        assert docker("network", "inspect", tag + "_default", other_project + "_default").returncode == 0
        assert docker("volume", "inspect", other_project + "_data").returncode == 0
    finally:
        docker("rm", "-f", *names, project + "-s-1", other_project + "-s-1", tag + "-s-1")
        docker("volume", "rm", volume, other_project + "_data")
        docker("network", "rm", project + "_default", other_project + "_default", tag + "_default")


def named_compose_projects(home):
    """A lane keeps the Compose project name it chose; the shim records the name as the run's and closing the run removes it."""
    if not shutil.which("docker") or docker("info").returncode:
        assert not os.environ.get("CI"), "docker is needed in CI"
        print("docker unavailable: named compose projects not checked")
        return
    tag = "nc" + secrets.token_hex(3)
    a, b = {"name": "ml-" + tag, "lane_id": secrets.token_hex(16)}, {"name": "ml-" + tag, "lane_id": secrets.token_hex(16)}
    shim, env = str(SRC / "shims/docker"), fixture_env(home)
    stack = "services:\n  s:\n    image: busybox\n    command: sleep 300\n    stop_grace_period: 1s\n    volumes: [data:/data]\nvolumes:\n  data: {}\n"
    (home / "app").mkdir()
    (home / "app/compose.yaml").write_text(stack)
    (home / "filed").mkdir()
    (home / "filed/compose.yaml").write_text(f"name: {tag}file\n" + stack)
    run = lambda lane, cwd, *args, **e: subprocess.run([shim, *args], env=dict(env, LONCA_LANE=lane["name"], LONCA_LANE_ID=lane["lane_id"], **e),
                                                       capture_output=True, text=True, cwd=home / cwd)
    # (lane, directory, project that must result, compose arguments, environment)
    stacks = [(a, "app", tag + "p", ("-p", tag + "p"), {}), (a, "app", tag + "q", ("-p=" + tag + "q",), {}),
              (a, "app", tag + "r", ("--project-name", tag + "r"), {}), (a, "app", tag + "m", ("--project-name=" + tag + "m",), {}),
              (a, "app", tag + "env", (), {"COMPOSE_PROJECT_NAME": tag + "env"}), (a, "filed", tag + "file", (), {}),
              (a, "app", "lonca-run-" + a["lane_id"], (), {}),
              (a, "app", tag + "shared", ("-p", tag + "shared"), {}), (b, "app", tag + "shared", ("-p", tag + "shared"), {})]
    projects = sorted({st[2] for st in stacks})
    try:
        records = home / ".local/state/lonca/compose-projects"
        sys.path.insert(0, str(SRC / "bin"))
        import lonca_registry as reg
        reg.COMPOSE_RECORDS = records
        reg.COMPOSE_TARGETS = home / ".local/state/lonca/compose-targets"
        for lane, cwd, project, args, e in stacks:
            up = run(lane, cwd, "compose", *args, "up", "-d", **e)
            assert not up.returncode, up.stderr
            assert docker("inspect", f"{project}-s-1").returncode == 0, f"{project}-s-1: the name the lane chose stays"
            assert docker("network", "inspect", f"{project}_default").returncode == 0
        assert {f.name for f in records.iterdir()} == {f"{p}@{a['lane_id']}" for p in projects if not p.startswith("lonca-run-")} | {f"{tag}shared@{b['lane_id']}"}
        assert any(tag + "p-s-1" in x for x in reg.lane_containers(a)) and not reg.lane_containers(b), "a run that only reused a stack owns none of it"
        assert docker("network", "create", "--label", "com.docker.compose.project=lonca-run-" + b["lane_id"], tag + "_net").returncode == 0
        assert not any(tag + "_net" in line for line in reg.stale_networks({b["lane_id"]}, 0)), "a live lane's network"
        assert any(tag + "_net" in line for line in reg.stale_networks(set(), 0))
        assert docker("network", "inspect", tag + "_net").returncode == 0, "reported only"
        assert any(tag + "_net" in line for line in reg.stale_networks(set(), 100, now=lambda: time.time() + 101 * 3600))
        assert not any(tag + "_net" in line for line in reg.stale_networks(set(), 100)), "an hours-old network is not stale yet"
        # a user's own stack: the lane looks at it and adds a service, and closing the lane removes only what its own calls created
        user = tag + "user"
        projects.append(user)
        (home / "user").mkdir()
        (home / "user/compose.yaml").write_text(stack)
        assert not docker("compose", "-p", user, "up", "-d", cwd=home / "user").returncode
        (home / "extra").mkdir()
        (home / "extra/compose.yaml").write_text("services:\n  extra:\n    image: busybox\n    command: sleep 300\n    stop_grace_period: 1s\n")
        assert not run(a, "app", "compose", "-p", user, "ps").returncode
        assert not (records / f"{user}@{a['lane_id']}").exists(), "ps records nothing"
        up = run(a, "extra", "compose", "-p", user, "up", "-d")
        assert not up.returncode and (records / f"{user}@{a['lane_id']}").exists(), up.stderr
        # the user adds a container to the project after the lane's up: it is not the lane's
        assert not docker("run", "-d", "--name", f"{user}-late", "--label", "com.docker.compose.project=" + user, "busybox", "sleep", "300").returncode
        # a lane up that fails still records what it created
        (home / "bad").mkdir()
        (home / "bad/compose.yaml").write_text("services:\n  ok:\n    image: busybox\n    command: sleep 300\n    stop_grace_period: 1s\n"
                                              "  bad:\n    image: busybox\n    command: 'false'\n    depends_on:\n      ok: {condition: service_completed_successfully}\n")
        failed = tag + "fail"
        projects.append(failed)
        assert run(a, "bad", "compose", "-p", failed, "up", "-d", "--wait").returncode != 0
        assert docker("inspect", f"{failed}-ok-1").returncode == 0 and any(f"{failed}" in f.name for f in records.iterdir())
        log = reg.remove_lane_containers([a])
        assert not any("could not" in line for line in log), log
        assert not any(f"{user}-s-1" in line or f"{user}-late" in line for line in log), log
        for project in projects:
            if project == user:
                assert docker("inspect", f"{user}-extra-1").returncode != 0, "the lane's own container goes"
                assert all(docker(*c).returncode == 0 for c in (("inspect", f"{user}-s-1"), ("inspect", f"{user}-late"), ("volume", "inspect", f"{user}_data"),
                                                                  ("network", "inspect", f"{user}_default"))), "the user's stack stays"
                continue
            gone = True
            assert (docker("inspect", f"{project}-s-1" if project not in (failed,) else f"{failed}-ok-1").returncode != 0) == gone, project
            if project != failed:
                assert (docker("volume", "inspect", f"{project}_data").returncode != 0) == gone, project
            assert (docker("network", "inspect", f"{project}_default").returncode != 0) == gone, project
        assert not [f for f in records.iterdir() if f.name.endswith("@" + a["lane_id"])], "records of the closed run are gone"
        # a volume recreated under the same name by someone else is not the lane's: the record has name and CreatedAt
        e = {"name": a["name"], "lane_id": secrets.token_hex(16)}
        reused = tag + "reuse"
        projects.append(reused)
        assert not run(e, "app", "compose", "-p", reused, "up", "-d").returncode
        assert f"v {reused}_data " in (records / f"{reused}@{e['lane_id']}").read_text(), "the volume is recorded with its CreatedAt"
        assert not docker("compose", "-p", reused, "down", "-v", cwd=home / "app").returncode
        time.sleep(2)
        assert not docker("volume", "create", "--label", "com.docker.compose.project=" + reused, f"{reused}_data").returncode
        log = reg.remove_lane_containers([e])
        assert not any("could not" in line for line in log) and docker("volume", "inspect", f"{reused}_data").returncode == 0, log
        # a volume of a raced user `up` that no container of the lane's call uses is not recorded as the lane's
        f = {"name": a["name"], "lane_id": secrets.token_hex(16)}
        raced = tag + "raced"
        projects.append(raced)
        assert not docker("volume", "create", "--label", "com.docker.compose.project=" + raced, f"{raced}_rv").returncode
        created = docker("volume", "inspect", "-f", "{{.CreatedAt}}", f"{raced}_rv").stdout.strip()
        (records / f"{raced}@{f['lane_id']}").write_text(f"x\n{home}\n0\n{time.time_ns()}\n--context\tdefault\nv {raced}_rv {created}\n")
        log = reg.remove_lane_containers([f])
        assert docker("volume", "inspect", f"{raced}_rv").returncode == 0 and not log, log
        docker("volume", "rm", f"{raced}_rv")
        # a record that still lists a volume nothing can remove expires after 14 days, with one log line
        g = {"name": a["name"], "lane_id": secrets.token_hex(16)}
        stuck = tag + "stuck"
        projects.append(stuck)
        assert not docker("volume", "create", "--label", "com.docker.compose.project=" + stuck, f"{stuck}_v").returncode
        assert not docker("run", "-d", "--name", f"{stuck}-user", "-v", f"{stuck}_v:/d", "busybox", "sleep", "300").returncode
        created = docker("volume", "inspect", "-f", "{{.CreatedAt}}", f"{stuck}_v").stdout.strip()
        record = records / f"{stuck}@{g['lane_id']}"
        for age, expired in ((1, False), (15, True)):
            record.write_text(f"x\n{home}\n0\n{time.time_ns() - age * 86400 * 10**9}\n--context\tdefault\nc 0\nw 0 {home}\nm 0 v {stuck}_v\nv {stuck}_v {created}\n")
            log = reg.remove_lane_containers([g])
            assert any("could not remove volume" in line for line in log) and any("dropped the record" in line for line in log) == expired and record.exists() != expired, log
        docker("rm", "-f", f"{stuck}-user")
        docker("volume", "rm", f"{stuck}_v")
        # fail closed: a container of a recorded project without a project folder label is never the lane's
        h = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home)}
        nolabel = tag + "nolabel"
        projects.append(nolabel)
        cid = docker("run", "-d", "--name", f"{nolabel}-c", "--label", "com.docker.compose.project=" + nolabel, "busybox", "sleep", "300").stdout.strip()
        assert cid
        (records / f"{nolabel}@{h['lane_id']}").write_text(f"x\n{home}\n0\n{time.time_ns()}\n--context\tdefault\nc {cid}\n")
        log = reg.remove_lane_containers([h])
        assert docker("inspect", f"{nolabel}-c").returncode == 0 and any("no project folder label" in line for line in log), log
        docker("rm", "-f", f"{nolabel}-c")
        # the record-time filter against a real race: a user's `up` lands in the lane's snapshot window with a container of
        # another folder, its volume and its network; none of it is removed when the lane closes
        wrap = home / "wrapbin"
        wrap.mkdir()
        race = tag + "race"
        projects.append(race)
        real = shutil.which("docker")
        (wrap / "docker").write_text(f"""#!/bin/sh
case " $* " in *" up "*)
  {real} volume create --label com.docker.compose.project={race} {race}_rv >/dev/null
  {real} network create --label com.docker.compose.project={race} {race}_rn >/dev/null
  {real} run -d --name {race}-raced --label com.docker.compose.project={race} --label com.docker.compose.project.working_dir=/elsewhere -v {race}_rv:/d --network {race}_rn busybox sleep 300 >/dev/null ;;
esac
exec {real} "$@"
""")
        (wrap / "docker").chmod(0o755)
        i = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home)}
        up = run(i, "app", "compose", "-p", race, "up", "-d", PATH=f"{wrap}:{env['PATH']}")
        assert not up.returncode, up.stderr
        text = (records / f"{race}@{i['lane_id']}").read_text()
        assert f"w " in text and "/elsewhere" in text, text
        log = reg.remove_lane_containers([i])
        assert docker("inspect", f"{race}-s-1").returncode != 0, "the lane's container goes"
        assert all(docker(*c).returncode == 0 for c in (("inspect", f"{race}-raced"), ("volume", "inspect", f"{race}_rv"),
                                                          ("network", "inspect", f"{race}_rn"))), log
        docker("rm", "-f", f"{race}-raced")
        docker("volume", "rm", f"{race}_rv")
        docker("network", "rm", f"{race}_rn")
        # a second docker context on the same socket: calls through it are recorded with it and cleaned through it
        cfg = home / "dockercfg"
        host = docker("context", "inspect", "-f", "{{.Endpoints.docker.Host}}").stdout.strip()
        assert not docker("--config", str(cfg), "context", "create", tag + "ctx", "--docker", f"host={host}").returncode
        ctxp = tag + "ctxp"
        projects.append(ctxp)
        j = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home)}
        up = run(j, "app", "--context", tag + "ctx", "compose", "-p", ctxp, "up", "-d", DOCKER_CONFIG=str(cfg))
        assert not up.returncode, up.stderr
        assert (records / f"{ctxp}@{j['lane_id']}").read_text().splitlines()[4] == f"--config\t{cfg}\t--context\t{tag}ctx"
        log = reg.remove_lane_containers([j])   # through the recorded --config and --context, not this process's environment
        assert docker("inspect", f"{ctxp}-s-1").returncode != 0 and not any("could not" in line for line in log), log
        # a stack without a name of the lane's, on that second daemon, is found through the noted daemon
        m = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home)}
        up = run(m, "app", "--context", tag + "ctx", "compose", "up", "-d", DOCKER_CONFIG=str(cfg))
        assert not up.returncode and list((home / ".local/state/lonca/compose-targets").glob(m["lane_id"] + ".*")), up.stderr
        assert docker("inspect", f"lonca-run-{m['lane_id']}-s-1").returncode == 0
        log = reg.remove_lane_containers([m])
        assert docker("inspect", f"lonca-run-{m['lane_id']}-s-1").returncode != 0 and not any("could not" in line for line in log), log
        assert not list((home / ".local/state/lonca/compose-targets").glob(m["lane_id"] + ".*"))
        # an unreachable recorded daemon: reported, the record stays
        k = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home)}
        (records / f"gone@{k['lane_id']}").write_text(f"x\n{home}\n0\n{time.time_ns()}\n--context\t{tag}missing\nc 0\n")
        log = reg.remove_lane_containers([k])
        assert any("could not list containers on docker --context" in line for line in log) and (records / f"gone@{k['lane_id']}").exists(), log
        (records / f"gone@{k['lane_id']}").unlink()
        # a project folder outside the lane's folders: its container stays
        c = {"name": a["name"], "lane_id": secrets.token_hex(16), "worktree": str(home / "app")}
        outside = Path(tempfile.mkdtemp(prefix="lonca-outside-"))
        out_project = tag + "out"
        projects.append(out_project)
        (outside / "compose.yaml").write_text(stack)
        up = subprocess.run([shim, "compose", "-p", out_project, "up", "-d"], capture_output=True, text=True, cwd=outside,
                            env=dict(env, LONCA_LANE=c["name"], LONCA_LANE_ID=c["lane_id"]))
        assert not up.returncode, up.stderr
        log = reg.remove_lane_containers([c])
        assert any(f"{out_project}-s-1" in line and "outside" in line for line in log), log
        assert docker("inspect", f"{out_project}-s-1").returncode == 0
        shutil.rmtree(outside)
        for f in records.glob("*@" + c["lane_id"]):
            f.unlink()
        log = reg.remove_lane_containers([b])
        assert [line for line in log] == [f"removed network {tag}_net of closed lane {b['name']}"] and not list(records.iterdir()), log
    finally:
        docker("rm", "-f", f"{tag}user-late")
        for project in projects:
            ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}").stdout.split()
            ids and docker("rm", "-f", *ids)
            docker("volume", "rm", f"{project}_data")
            docker("network", "rm", f"{project}_default")
        docker("network", "rm", tag + "_net")


def slot_classes(home):
    """--class short beside the long slots, and the per-project share of the long slots."""
    env = fixture_env(home)
    (home / ".config/lonca").mkdir(parents=True)
    config = home / ".config/lonca/config.toml"
    config.write_text(LIMITS_OFF + "test_slots = 2\n")
    exe = str(SRC / "bin/test-slot")

    def hold(project, *flags):
        p = subprocess.Popen([exe, *flags, "--", "sh", "-c", "echo ready; cat >/dev/null"], env=dict(env, LONCA_PROJECT=project),
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert read_line(p.stdout) == "ready\n"
        return p

    def attempt(project, *flags, wait="0", cmd=("true",), fresh="600"):
        # fresh: how long a waiter's entry counts after its last refresh (default 15 s, too slow to wait out in a test)
        return subprocess.run([exe, "--max-wait", wait, *flags, "--", *cmd], env=dict(env, LONCA_PROJECT=project, LONCA_WAIT_FRESH=fresh),
                              capture_output=True, text=True, timeout=60)

    def release(*procs):
        for p in procs:
            p.stdin.close()
            if p.poll() is None:
                p.wait(30)

    # a short suite runs while every long slot is taken, and short suites share one slot
    holders = [hold("a"), hold("a")]
    try:
        assert attempt("b").returncode == 75
        assert attempt("b", "--class", "short").returncode == 0
        short = hold("b", "--class", "short")
        holders.append(short)
        r = attempt("b", "--class", "short")
        assert r.returncode == 75 and "short test slot" in r.stderr and " b / no lane: sh -c" in r.stderr, r
        assert "-n sets the long slots" in attempt("b", "--class", "short", "-n", "2").stderr
        assert attempt("b", "--class", "huge").returncode
        assert attempt("b", "--class", "short", "--resource", "x").returncode == 0, "the class does not apply to a resource"
        short.kill()   # a killed wrapper leaves its command holding the short slot
        assert attempt("b", "--class", "short").returncode == 75
    finally:
        release(*holders)
    # the short slot is busy, a long slot is free and no long suite waits: a short suite takes the long slot
    holders = [hold("b", "--class", "short"), hold("a")]
    try:
        assert attempt("b", "--class", "short").returncode == 0
    finally:
        release(*holders)
    # fair share: a at its share (1 of 2 slots), c holds the other, b waits: a may not take the slot c frees
    a, c, sh = hold("a"), hold("c"), hold("c", "--class", "short")
    waiter = subprocess.Popen([exe, "--", "true"], env=dict(env, LONCA_PROJECT="b"), stderr=subprocess.PIPE, text=True)
    try:
        assert "(queue position 1; while another project waits, one project holds at most 1 of 2 long slots)" in read_line(waiter.stderr)
        waiter.send_signal(signal.SIGSTOP)   # b stays a live waiter for a while, so a free slot is not taken by it
        a.kill()                             # the wrapper dies, its command keeps the slot and the project
        release(c)
        r = attempt("a", wait="3")
        assert r.returncode == 75 and "(queue position 2 (this project is at its share" in r.stderr, r
        r = attempt("c"); assert r.returncode == 0, ("another project is not held back", r)
        assert attempt("c", "--class", "short").returncode == 75, "a long suite waits: the short suite keeps to its slot"
        # a stopped waiter stops counting once it has not refreshed its entry for a while
        time.sleep(2)
        r = attempt("a", wait="40", fresh="1")
        assert r.returncode == 0, r
        assert attempt("c", "--class", "short", fresh="1").returncode == 0, "no fresh long waiter: the short suite takes a long slot"
    finally:
        waiter.send_signal(signal.SIGCONT)
        release(a, sh)
    assert waiter.wait(30) == 0, "b runs once it is alive again"
    # a held slot whose holder is not registered yet counts as the prober's own project
    ghost = subprocess.Popen([sys.executable, "-c", "import fcntl,os,sys;f=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT);"
                              "fcntl.flock(f,fcntl.LOCK_EX);print('ready',flush=True);sys.stdin.read()",
                              str(home / ".local/state/lonca/test-slots/slot-0")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    c = hold("c")
    waiter = subprocess.Popen([exe, "--", "true"], env=dict(env, LONCA_PROJECT="b"), stderr=subprocess.PIPE, text=True)
    try:
        assert read_line(ghost.stdout) == "ready\n"
        read_line(waiter.stderr)
        waiter.send_signal(signal.SIGSTOP)
        release(c)
        assert attempt("a", wait="2").returncode == 75, "the unregistered holder may be a's: a is at its share"
    finally:
        waiter.send_signal(signal.SIGCONT)
        release(ghost)
    assert waiter.wait(30) == 0
    # three projects: a holds two of three slots, b one; c waits; a's second waiter goes after c
    config.write_text(LIMITS_OFF + "test_slots = 3\n")
    log = home / "order"
    a1, a2, b = hold("a"), hold("a"), hold("b")
    c = subprocess.Popen([exe, "--", "sh", "-c", f"echo c >> {log}"], env=dict(env, LONCA_PROJECT="c"), stderr=subprocess.PIPE, text=True)
    a3 = None
    try:
        read_line(c.stderr)
        a3 = subprocess.Popen([exe, "--", "sh", "-c", f"echo a3 >> {log}"], env=dict(env, LONCA_PROJECT="a"), stderr=subprocess.PIPE, text=True)
        said, deadline = "", time.time() + 20
        while "(this project is at its share" not in said and time.time() < deadline:
            said += read_line(a3.stderr)
        assert "(this project is at its share" in said, said
        release(b)
        assert c.wait(30) == 0 and a3.wait(30) == 0
    finally:
        release(a1, a2)
    assert log.read_text().split() == ["c", "a3"], log.read_text()


def queue_entries(home):
    """Waiters joining while others scan: a live waiter's entry is always complete and never removed."""
    env = fixture_env(home)
    (home / ".config/lonca").mkdir(parents=True)
    (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 1\n")
    sys.path.insert(0, str(SRC / "bin"))
    from lonca_test_resource import waiting_projects
    exe = str(SRC / "bin/test-slot")
    h = subprocess.Popen([exe, "--", "sh", "-c", "echo ready; cat >/dev/null"], env=env, stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
    assert read_line(h.stdout) == "ready\n"
    queue = home / ".local/state/lonca/test-slots/queue"
    waiters = [subprocess.Popen([exe, "--", "true"], env=dict(env, LONCA_PROJECT=f"p{i}"), stderr=subprocess.DEVNULL)
               for i in range(12)]
    try:
        seen, deadline = 0, time.time() + 20
        while seen < 12 and time.time() < deadline:
            projects = waiting_projects(queue)
            assert all(p.startswith("p") for p in projects), projects   # never an empty entry
            assert len(projects) >= seen, "a live waiter's entry vanished"
            seen = len(projects)
        assert seen == 12, seen
        stubs = home / "bin"
        stubs.mkdir()
        (stubs / "gh").write_text("#!/bin/sh\nexit 1\n")
        (stubs / "gh").chmod(0o755)
        r = subprocess.run([SRC / "bin/lonca", "status"], cwd=home,
                           env=dict(env, LONCA_WAIT_FRESH="abc", PATH=f"{stubs}{os.pathsep}{env['PATH']}"),
                           capture_output=True, text=True)
        assert r.returncode == 0 and r.stderr.count("LONCA_WAIT_FRESH") == 1 and "15s" in r.stderr, r
        r = subprocess.run([exe, "--class", "short", "--", "true"], cwd=home, env=dict(env, LONCA_WAIT_FRESH="nan"),
                           capture_output=True, text=True)
        assert r.returncode == 0 and r.stderr.count("LONCA_WAIT_FRESH") == 1 and "15s" in r.stderr, r
    finally:
        h.stdin.close()
        assert h.wait(30) == 0
        assert all(w.wait(60) == 0 for w in waiters)


def probe_safety(home):
    """The class never changes a resource lock; an unreadable lock is never read as free; tmp leftovers are swept."""
    env = fixture_env(home)
    (home / ".config/lonca").mkdir(parents=True)
    (home / ".config/lonca/config.toml").write_text(LIMITS_OFF + "test_slots = 2\n")
    exe = str(SRC / "bin/test-slot")
    h = subprocess.Popen([exe, "--class", "short", "--resource", "db", "--", "sh", "-c", "echo ready; cat >/dev/null"], env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert read_line(h.stdout) == "ready\n"
        for flags in ((), ("--class", "short"), ("--class", "long")):
            r = subprocess.run([exe, "--max-wait", "0", *flags, "--resource", "db", "--", "true"], env=env, capture_output=True, text=True)
            assert r.returncode == 75, (flags, r)
    finally:
        h.stdin.close()
        assert h.wait(30) == 0
    # a registration that cannot be opened is not free: it is not removed and its slot stays counted
    import errno
    import lonca_test_resource as L
    folder = home / ".local/state/lonca/test-slots"
    long_holder = subprocess.Popen([exe, "--", "sh", "-c", "echo ready; cat >/dev/null"], env=dict(env, LONCA_PROJECT="a"),
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert read_line(long_holder.stdout) == "ready\n"
        real_open = os.open

        def failing(path, *a, **k):
            if "holders" in str(path):
                raise OSError(errno.EMFILE, "too many open files")
            return real_open(path, *a, **k)
        os.open = failing
        try:
            assert L.probe(next((folder / "holders").iterdir())) is L.UNKNOWN
            L.sweep_holders(folder)
            known, unknown = L.held_slots(folder)
        finally:
            os.open = real_open
        assert known == [] and unknown == {"long": 1, "short": 0}, (known, unknown)
        assert len(list((folder / "holders").iterdir())) == 1, "the registration survived the failed probe"
        # `lonca status` tag for a short suite on a long slot
        (folder / "tmp").mkdir(exist_ok=True)
        old = folder / "tmp" / "old"
        old.write_text("")
        os.utime(old, (1, 1))
        short = subprocess.Popen([exe, "--class", "short", "--", "sh", "-c", "echo ready; cat >/dev/null"], env=dict(env, LONCA_PROJECT="a"),
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            assert read_line(short.stdout) == "ready\n"
            short2 = subprocess.Popen([exe, "--class", "short", "--", "sh", "-c", "echo ready; cat >/dev/null"], env=dict(env, LONCA_PROJECT="a"),
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                assert read_line(short2.stdout) == "ready\n"
                known, unknown = L.held_slots(folder)
                assert sorted(k[0] for k in known) == ["long", "short", "short-on-long"], known
                assert unknown == {"long": 0, "short": 0}, unknown   # the short-on-long holder fills one long slot, once
            finally:
                short2.stdin.close(); short2.wait(30)
        finally:
            short.stdin.close(); short.wait(30)
        assert not old.exists(), "tmp leftovers older than a day are swept"
    finally:
        long_holder.stdin.close()
        long_holder.wait(30)


if __name__ == "__main__":
    lead_shell()   # in a lane's scope the shims would take that lane's id, not the fixtures'
    tests = (test_slot_pressure, named_slots, test_slot, slot_classes, queue_entries, probe_safety, merge_pr_unknown, merge_checks_events, lane_env_fallback, resource_setup)
    if sys.argv[1:] == ["--smoke"]:
        print("SKIP lane_containers (requires the Ubuntu Docker/Compose fixture)")
    else:
        tests += (lane_containers, named_compose_projects)
    with tempfile.TemporaryDirectory() as base:
        for t in tests:
            home = Path(base).resolve() / t.__name__
            home.mkdir()
            t(home)
            print("ok", t.__name__)
