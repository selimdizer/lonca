#!/usr/bin/env python3
"""merge-pr end to end with a stub gh and hc on throwaway git repos: a lane is refused, failed CI or missing evidence
refuses, a PR that passes merges without any approval code (approval is a written rule, not checked), a crashed lock
holder does not block, the base's settings are fetched (fail closed), only a worktree at the merged head is removed,
and the tier reads every page of the PR's files and rates a short list high. required_checks and pre_merge_check come
from the base's .lonca.toml."""
import hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

from lane_scope import DETACH, detached, scopes_work
from lead_shell import lead_shell  # noqa: E402

SRC = Path(__file__).resolve().parents[1]
SAID = "Left out on purpose: none\n\n"   # every checker's report has the section
GH = r'''#!/bin/sh
[ "${EXPECT_GH_HOST:-${GH_HOST:-}}" = "${GH_HOST:-}" ] || exit 1
pr=$3; [ "$1" = api ] && pr=$(echo "$*" | sed 's|.*/pulls/\([0-9]*\)/files.*|\1|')
base=$(cat "$HOME/base_$pr" 2>/dev/null || echo main)
case "$*" in
  "repo view --json nameWithOwner -q .nameWithOwner") echo owner/repo ;;
  "repo view --json mergeCommitAllowed,"*) echo merge ;;
  "pr view $pr --json baseRefName,changedFiles")
    n=$(cat "$HOME/changed_$pr" 2>/dev/null || wc -l < "$HOME/files_$pr")
    echo "{\"baseRefName\":\"$base\",\"changedFiles\":$n}" ;;
  "pr view $pr --json state,"*)
    python3 -I - "$HOME" "$pr" "$base" <<'PY'
import json, sys
from pathlib import Path
home, pr, base = sys.argv[1:]
home = Path(home)
info = dict(state="OPEN", isDraft=False, mergeable="MERGEABLE", title="t", body="b", url=f"https://github.com/owner/repo/pull/{pr}",
            statusCheckRollup=[dict(name="ci", conclusion="SUCCESS")],
            headRefOid=(home / f"head_{pr}").read_text(), baseRefName=base, headRefName=f"lane-{pr}")
overrides = home / f"pr_{pr}.json"
if overrides.exists():
    info.update(json.loads(overrides.read_text()))
print(json.dumps(info))
PY
    ;;
  api*"repos/{owner}/{repo}/pulls/$pr/files"*)   # GitHub sends 100 files per page; later pages only with --paginate
    case " $* " in *" --paginate "*) cat "$HOME/files_$pr" ;; *) head -100 "$HOME/files_$pr" ;; esac ;;
  "api graphql --paginate "*"-F pr="*)
    a=$*; a=${a#*-F pr=}; a=${a%% *}
    cat "$HOME/reviews_$a" 2>/dev/null || echo '{"reviewDecision":null,"reviewThreads":{"nodes":[]}}' ;;
  "api graphql --paginate "*)
    python3 -I - "$@" <<'PY'
import json, os, sys
from pathlib import Path

home = Path(os.environ["HOME"])
ref = next(x[4:] for x in sys.argv[1:] if x.startswith("ref="))
if ref.startswith("refs/heads/"):
    base = json.loads((home / "base-checks.json").read_text())
    oid, checks = base["oid"], base["rollup"]
elif ref.startswith("refs/pull/"):
    pr = ref.split("/")[2]
    head = home / f"head_{pr}"
    move = home / f"move_head_{pr}"
    if move.exists():
        head.write_text("fa" * 20)
        move.unlink()
    oid = head.read_text()
    seq = home / f"seq_{pr}"
    if seq.exists():
        first, _, rest = seq.read_text().partition("\n")
        checks = json.loads(first)["statusCheckRollup"]
        if rest:
            seq.write_text(rest)
        else:
            seq.unlink()
    else:
        overrides = home / f"pr_{pr}.json"
        checks = json.loads(overrides.read_text()).get("statusCheckRollup") if overrides.exists() else None
    if checks is None:
        checks = [dict(name="ci", conclusion="SUCCESS")]
else:
    sys.exit(f"expected a named ref, got {ref}")
for c in checks:
    c.setdefault("__typename", "CheckRun")
    c.setdefault("status", "COMPLETED" if c.get("conclusion") else None)
    workflow = c.pop("workflowName", None)
    app = c.pop("app", "github-actions" if workflow else None)
    c["checkSuite"] = dict(app={"id": app} if app else None, workflowRun={"workflow": {"name": workflow}} if workflow else None)
# Use two pages to exercise pagination in the reader.
for page in (checks[:1], checks[1:]):
    print(json.dumps({"oid": oid, "statusCheckRollup": {"contexts": {"nodes": page}}}))
PY
    ;;
  "pr view "*" --json headRefOid -q .headRefOid") cat "$HOME/head_${3#lane-}" ;;
  "pr merge $pr --merge --match-head-commit "*)
    [ ! -e "$HOME/fail_merge_$pr" ] || { echo "branch protection refused the merge" >&2; exit 1; }
    echo "$pr" >> "$HOME/merged" ;;
  *) echo "unexpected gh $*" >&2; exit 1 ;;
esac
'''
DOC = '{"filename":"README.md","additions":1,"deletions":0,"status":"modified"}\n'


def main(home):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
               GIT_CONFIG_GLOBAL=str(home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    for k in ("LONCA_LANE", "GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"):   # a lane runs this: its hooks path is not the fixture's
        env.pop(k, None)
    (home / "lonca").symlink_to(SRC, target_is_directory=True)
    stubs = home / "stubs"
    stubs.mkdir()
    (stubs / "gh").write_text(GH)
    (stubs / "hc").write_text('#!/bin/sh\ncase $1 in ls) cat "$HOME/terminals.json" 2>/dev/null || echo \'{"terminals":[]}\' ;;\n'
                              '  kill) echo "$2" >> "$HOME/killed" ;; esac\n')
    (stubs / "sleep").write_text("#!/bin/sh\nexit 0\n")
    for f in stubs.iterdir():
        f.chmod(0o755)
    env["PATH"] = f"{stubs}:{env['PATH']}"
    git = lambda *a, cwd=None: subprocess.run(["git", *a], env=env, cwd=cwd, check=True, capture_output=True,
                                              text=True).stdout.strip()
    repo, run = home / "repo", home / "run"
    log = home / ".local/state/lonca/merge.log"
    git("init", "-q", "-b", "main", repo)
    (repo / ".lonca.toml").write_text('name = "fixture"\n')
    git("add", ".lonca.toml", cwd=repo)
    git("commit", "-q", "-m", "base", cwd=repo)
    git("clone", "-q", "--bare", repo, home / "origin.git")
    git("remote", "add", "origin", home / "origin.git", cwd=repo)
    run.mkdir()

    def pr(n, worktree=True, extra=()):
        """PR n: branch lane-n with one commit (in a lane worktree when asked), evidence for its head, a docs diff."""
        wt = home / f".herdr/worktrees/lane-{n}"
        if worktree:
            git("worktree", "add", "-q", "-b", f"lane-{n}", wt, cwd=repo)
            (wt / f"f{n}.md").write_text("x\n")
            for name, body in dict(extra).items():
                (wt / name).write_text(body)
            git("add", ".", cwd=wt)
            git("commit", "-q", "-m", f"pr {n}", cwd=wt)
            head = git("rev-parse", "HEAD", cwd=wt)
        else:
            head = f"{n:040x}"
        (home / f"head_{n}").write_text(head)
        (home / f"files_{n}").write_text(DOC)
        for kind, text in (("verify", "VERDICT: PASS\nHEAD: {h}\nPERF: OK\nHEAD: {h}\n"),
                           ("review", "VERDICT: SHIP\nHEAD: {h}\n"), ("security", "SECURITY: CLEAN\nHEAD: {h}\n")):
            (run / f"x{n}.{kind}.md").write_text(SAID + text.format(h=head))
        return head, wt

    def merge(n, *opts, lane_env=None, at=None):
        return subprocess.run([SRC / "bin/merge-pr", *opts, at or repo, str(n), run, f"x{n}"], env=lane_env or env,
                              cwd=home, capture_output=True, text=True, timeout=60)

    merged = lambda: (home / "merged").read_text().split() if (home / "merged").exists() else []

    # A7: a lane never merges
    pr(1, worktree=False)
    r = merge(1, lane_env=dict(env, LONCA_LANE="fixture-x"))
    assert r.returncode == 1 and "refused in a lane" in r.stderr, r.stderr

    # nor when its command dropped the variable, attached or detached, from the main checkout; changing the hold is the lead's too
    r = subprocess.run(["sh", "-c", 'env -u LONCA_LANE "$@"; exit $?', "sh", SRC / "bin/merge-pr", repo, "1", run, "x1"], env=dict(env, LONCA_LANE="fixture-x"),
                       cwd=home, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and (not Path("/proc").is_dir() or "refused in a lane" in r.stderr), r.stderr
    if scopes_work():
        pr(19, worktree=False)
        ask = ("env", *(f"{k}={env[k]}" for k in ("PATH", "XDG_CONFIG_HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")), SRC / "bin/merge-pr")
        for way in DETACH:
            for args in ((repo, "19", run, "x19"), ("--hold", "stop", repo)):
                said = detached(home, "lonca-lane-0123456789abcdef0123456789abcdef-1", "fixture-x", way, *ask, *args)
                assert said.startswith("1:") and "refused in a lane" in said, (way, said)
        assert not merged() and not list(home.glob(".local/state/lonca/merge-holds/*/HOLD"))
        # the lead in the scope Lonca gave it, and the owner in one of their own, merge
        for n, unit in ((19, "lonca-session-1"), (20, None)):
            pr(n, worktree=False)
            said = detached(home, unit, None, DETACH[0], *ask, repo, str(n), run, f"x{n}")
            assert said.startswith("0:") and merged()[-1] == str(n), (unit, said)
        (home / "merged").unlink()

    # A7b: when the registry cannot say where lane worktrees are, the refusal says so (not "refused in a lane")
    broken = home / "broken-home"
    (broken / "lonca/bin").mkdir(parents=True)
    shutil.copy(SRC / "bin/merge-pr", broken / "lonca/bin/merge-pr")
    (broken / "lonca/bin/lonca_registry.py").write_text("import sys; sys.exit(1)\n")
    r = subprocess.run([broken / "lonca/bin/merge-pr", "--dry-run", repo, "1", run, "x1"], env=dict(env, HOME=str(broken)),
                       cwd=home, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "cannot tell where Lonca's lane worktrees are" in r.stderr and "in a lane" not in r.stderr, r.stderr

    # A3: every page of the PR's files counts (a high-risk file after the first 100)
    (home / "files_1").write_text(DOC * 120 + '{"filename":".github/workflows/ci.yml","additions":1,"deletions":0,"status":"modified"}\n')
    r = merge(1, "--dry-run")
    assert r.returncode == 0 and "tier high (.github/workflows/ci.yml" in r.stdout, r.stdout + r.stderr
    (home / "files_1").write_text(DOC)
    # the files API stops at 3000: fewer files than the PR has is high, never a guess
    (home / "changed_1").write_text("3001")
    r = merge(1, "--dry-run")
    assert r.returncode == 0 and "tier high" in r.stdout and "1 of the PR's 3001" in r.stdout, r.stdout + r.stderr
    (home / "changed_1").unlink()

    # A6: mobile/Firebase config and whole-word risky words in a path are high; a lookalike word is not
    import importlib.machinery, importlib.util   # in process: each merge-pr dry run costs seconds on macOS
    loader = importlib.machinery.SourceFileLoader("merge_tier", str(SRC / "bin/merge-tier"))
    mt = importlib.util.module_from_spec(importlib.util.spec_from_loader("merge_tier", loader)); loader.exec_module(mt)
    tier_of = mt.tier_of
    for name, high in (("firestore.rules", 1), ("android/app/build.gradle.kts", 1), ("ios/Runner/Info.plist", 1),
                       ("fastlane/Fastfile", 1), ("lib/admin/page.dart", 1), ("src/user_roles.ts", 1),
                       ("src/AdminDashboard.tsx", 1), ("src/UserRoles.ts", 1), ("src/adminPanel.ts", 1), ("pkg/user_roles.go", 1),
                       ("src/HTTPAdmin.go", 1), ("src/claim.ts", 1), ("src/sysadmin.go", 1), ("src/siteadmin.go", 1), ("src/superuser.go", 1), ("src/WebAdmins.ts", 1), ("src/abuser.ts", 0), ("src/refuser.ts", 0), ("src/banlist.go", 1), ("src/urban.ts", 0), ("src/bank.ts", 0), ("src/roleplay.ts", 0), ("src/Administrator.ts", 0)):
        got = tier_of([dict(path=name, additions=1, deletions=0)], {})[0]
        assert (got == "high") == bool(high), (name, got)

    # A3: a CHANGES_REQUESTED decision or an unresolved review thread refuses, and lists the thread
    (home / "reviews_1").write_text(json.dumps(dict(reviewDecision="CHANGES_REQUESTED", reviewThreads=dict(nodes=[
        dict(isResolved=False, path="a.py", line=3, comments=dict(nodes=[dict(url="https://x/c1")])),
        dict(isResolved=True, path="b.py", line=4, comments=dict(nodes=[]))]))))
    r = merge(1, "--dry-run")
    assert r.returncode == 1 and "requested changes" in r.stderr and "a.py:3 https://x/c1" in r.stderr and "b.py" not in r.stderr, (r.returncode, r.stdout, r.stderr)
    (home / "reviews_1").unlink()

    # B2: the base's settings come from a fetched origin/<base>; when that fails, refuse (no looser fallback)
    (home / "base_1").write_text("gone")
    r = merge(1, "--dry-run")
    assert r.returncode == 1 and "cannot fetch origin/gone" in r.stderr, r.stderr
    (home / "base_1").unlink()
    (repo / ".lonca.toml").write_text('name = "fixture"\nauto_merge = "all"\n')   # the local copy is not the base's
    r = merge(1, "--dry-run")
    assert r.returncode == 0 and "covered by auto_merge: no" in r.stdout, r.stdout + r.stderr
    # ... also when the repo argument is a lane worktree with its own working-tree .lonca.toml
    lwt = home / ".herdr/worktrees/settings"
    git("worktree", "add", "-q", "-b", "settings", lwt, cwd=repo)
    (lwt / ".lonca.toml").write_text('name = "fixture"\nauto_merge = "all"\n')
    r = merge(1, "--dry-run", at=lwt)
    assert r.returncode == 0 and "covered by auto_merge: no" in r.stdout, r.stdout + r.stderr
    r = merge(1, at=lwt)
    assert r.returncode == 1 and f"run it from the main checkout: {repo}" in r.stderr, r.stderr
    (repo / ".lonca.toml").write_text('name = "fixture"\n')
    # a repo without origin is refused with a clear reason
    git("remote", "rename", "origin", "upstream", cwd=repo)
    r = merge(1, "--dry-run")
    assert r.returncode == 1 and "has no origin remote" in r.stderr, r.stderr
    git("remote", "rename", "upstream", "origin", cwd=repo)

    # Enterprise URL and SSH remotes select the host for all gh calls, including merge-tier's REST call.
    for url in ("https://github.example.test/owner/repo.git", "git@github.example.test:/owner/repo.git",
                "ssh://git@github.example.test:2222/owner/repo.git"):
        git("remote", "set-url", "origin", url, cwd=repo)
        git("config", f"url.{home / 'origin.git'}.insteadOf", url, cwd=repo)
        r = merge(1, "--dry-run", lane_env=dict(env, EXPECT_GH_HOST="github.example.test", GH_HOST="github.com"))
        assert r.returncode == 0, r.stdout + r.stderr
    git("remote", "set-url", "origin", home / "origin.git", cwd=repo)

    def hold(*opts, at=repo):
        return subprocess.run([SRC / "bin/merge-pr", *opts], env=env, cwd=at, capture_output=True, text=True)

    r = hold("--hold", "timing the test deployment")
    assert r.returncode == 0, r.stdout + r.stderr
    for opts in ((), ("--dry-run",), ("--wait", "1")):
        r = merge(1, *opts)
        assert r.returncode == 1 and "timing the test deployment" in r.stderr and not merged(), r.stdout + r.stderr
    other_repo = home / "other-repo"
    git("clone", "-q", home / "origin.git", other_repo)
    r = merge(1, "--dry-run", at=other_repo)
    assert r.returncode == 0, r.stdout + r.stderr
    r = hold("--unhold")
    assert r.returncode == 0 and merge(1, "--dry-run").returncode == 0, r.stdout + r.stderr
    assert f"--hold {repo}: timing the test deployment" in log.read_text() and f"--unhold {repo}" in log.read_text()

    # a PR that passes the checks merges with no approval code; the dry run says whether auto_merge covers its tier
    cfg = home / ".config/lonca/config.toml"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text('auto_merge = "low"\n')
    r = merge(1, "--dry-run")
    assert r.returncode == 0 and "tier low" in r.stdout and "covered by auto_merge: yes" in r.stdout, r.stdout + r.stderr
    cfg.unlink()
    for n in (2, 6, 7):
        pr(n, worktree=False)
    # a dry run is allowed in a lane; a real merge is not
    plain_path = ":".join(d for d in env["PATH"].split(":") if not d.endswith("lonca/shims"))
    r = merge(2, "--dry-run", lane_env=dict(env, LONCA_LANE="fixture-x", PATH=plain_path))
    assert r.returncode == 0, r.stderr
    r = merge(2)
    assert r.returncode == 0 and merged() == ["2"] and "merged owner/repo#2 into main" in r.stdout, r.stdout + r.stderr
    assert "merged [auto:no]" in log.read_text()
    # missing evidence refuses
    (run / "x7.review.md").unlink()
    r = merge(7)
    assert r.returncode == 1 and "missing x7.review.md" in r.stderr and "7" not in merged(), r.stderr

    # B3: a crashed lock holder does not block: the lock goes with its process
    lock_file = home / ".local/state/lonca/merge-locks" / (hashlib.sha256(b"https://github.com/owner/repo").hexdigest() + ".flock")
    holder = subprocess.Popen([sys.executable, "-c", f"""import fcntl, time
f = open({str(lock_file)!r}, "a"); fcntl.flock(f, fcntl.LOCK_EX); print("held", flush=True); time.sleep(30)"""],
                              stdout=subprocess.PIPE, text=True)
    assert holder.stdout.readline().strip() == "held"
    waiting = subprocess.Popen([SRC / "bin/merge-pr", repo, "1", run, "x1"], env=env,
                               cwd=home, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    time.sleep(2)
    assert waiting.poll() is None and merged() == ["2"], "merged while another merge held the lock"
    holder.kill(); holder.wait()
    out, err = waiting.communicate(timeout=30)
    assert waiting.returncode == 0 and merged() == ["2", "1"], out + err

    # B1: only a lane worktree at the merged head is removed (with its branch); one with an unpushed commit stays
    head3, wt3 = pr(3)
    head4, wt4 = pr(4)
    (wt4 / "local.md").write_text("not pushed\n")
    git("add", ".", cwd=wt4)
    git("commit", "-q", "-m", "local only", cwd=wt4)
    git("push", "-q", "origin", f"{head3}:refs/heads/lane-3", f"{head4}:refs/heads/lane-4", cwd=repo)
    (home / "terminals.json").write_text(json.dumps({"terminals": [
        {"address": "t3", "cwd": str(wt3)}, {"address": "t3sub", "cwd": f"{wt3}/sub"},
        {"address": "t30", "cwd": f"{wt3}0"}, {"address": "t4", "cwd": str(wt4)}]}))
    # lane 3 is a recorded lane of a registered project: its temp folder goes with the merge
    ltemp = home / "temps/lane-3"
    ltemp.mkdir(parents=True)
    subprocess.run([sys.executable, "-c", """import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from lonca_registry import REGISTRY, key, save, identity
repo = Path(sys.argv[2])
save(REGISTRY / (key(repo) + ".json"), {"root": str(repo), "repos": {str(repo): {"ready": True, "identity": identity(repo / ".git")}}})
""", SRC / "bin", repo], env=env, check=True)
    subprocess.run([sys.executable, SRC / "bin/lane-record", "lane-3", wt3, "", "fixture", "main", run / "lane-3.result",
                    "", "lane-3", repo, repo, ltemp], env=env, check=True)
    records = home / ".claude/plugins/installed_plugins.json"
    records.parent.mkdir(parents=True)
    records.write_text(json.dumps({"version": 2, "plugins": {"p@m": [{"scope": "local", "projectPath": str(w)} for w in (wt3, wt4)]}}))
    r3, r = merge(3), merge(4)
    for result in (r3, r):
        assert result.returncode == 0, result.stderr
    assert not wt3.exists() and not git("branch", "--list", "lane-3", cwd=repo), "merged lane left behind"
    assert wt4.exists() and git("branch", "--list", "lane-4", cwd=repo), "unpushed commits removed"
    assert "local commits outside the merged head" in r.stdout and "remote branch" not in r.stdout, r.stdout
    if Path("/proc").is_dir():
        assert not ltemp.exists(), "merged lane's temp folder left behind"
    elif ltemp.exists():
        assert any(line.startswith(("kept temp and containers of lane lane-3: ", f"kept temp {ltemp}: "))
                   and line.partition(": ")[2].strip() for line in r3.stdout.splitlines()), r3.stdout
    # the merged worktree's Claude plugin record goes with it, the kept one's stays
    rows = json.loads(records.read_text())["plugins"]["p@m"]
    assert [row["projectPath"] for row in rows] == [str(wt4)], rows
    # terminals closed only for the removed worktree and below it: not lane-30's, not the kept lane-4's
    assert (home / "killed").read_text().split() == ["t3", "t3sub"], (home / "killed").read_text()
    # lonca#358: an amended, force-pushed head has no evidence of its own; what was checked on the old one never carries over
    old, amended = pr(31)
    assert merge(31, "--dry-run").returncode == 0
    (amended / "f31.md").write_text("changed after the checks\n")
    git("commit", "-q", "-a", "--amend", "-m", "pr 31", cwd=amended)
    new = git("rev-parse", "HEAD", cwd=amended)
    git("push", "-q", "origin", "lane-31:refs/pull/31/head", cwd=repo)
    (home / "head_31").write_text(new)
    for opts in ((), ("--dry-run",)):
        r = merge(31, *opts)
        assert r.returncode == 1 and f"judged {old[:12]}, the PR head is {new[:12]}" in r.stderr and "31" not in merged(), r.stdout + r.stderr
    for kind in ("verify", "review", "security"):
        f = run / f"x31.{kind}.md"
        f.write_text(f.read_text() + f.read_text().replace(old, new))
    r = merge(31)
    assert r.returncode == 0 and merged()[-1] == "31", r.stdout + r.stderr
    _, moved = pr(22)
    git("push", "-q", "origin", "main:refs/heads/lane-22", cwd=repo)
    r = merge(22)
    assert r.returncode == 0 and moved.exists() and "remote branch lane-22" in r.stdout, r.stdout + r.stderr
    _, wt20 = pr(20)
    with (repo / ".git/info/exclude").open("a") as exclude:
        exclude.write(".env\n")
    (wt20 / ".env").touch()
    assert not git("status", "--porcelain", cwd=wt20)
    r = merge(20)
    assert r.returncode == 0 and merged()[-1] == "20", r.stdout + r.stderr
    assert (wt20 / ".env").is_file() and "ignored local data" in r.stdout, r.stdout

    # a worktree a process still uses (a checker reading it) is kept and reported; ai-cleanup takes it later
    head5, wt5 = pr(5)
    user = subprocess.Popen(["sleep", "60"], cwd=wt5)
    try:
        r = subprocess.run([SRC / "bin/merge-pr", repo, "5", run, "x5"], env={**env, "LONCA_CLOSE_WAIT": "1"}, cwd=home,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert r.returncode == 0 and wt5.exists() and "a process uses it" in r.stdout, r.stdout + r.stderr
    finally:
        user.kill(); user.wait()

    def update(n, **info):
        (home / f"pr_{n}.json").write_text(json.dumps(info))

    red = dict(name="ci", workflowName="checks", conclusion="FAILURE")
    pending = dict(name="lint", status="IN_PROGRESS")

    # failed or still running CI refuses, with nothing to approve it around
    pr(8, worktree=False)
    update(8, statusCheckRollup=[red, pending])
    for opts in ((), ("--dry-run",)):
        r = merge(8, *opts)
        assert r.returncode == 1 and "checks not green" in r.stderr and "8" not in merged(), r.stdout + r.stderr
    update(8)
    r = merge(8)
    assert r.returncode == 0 and merged()[-1] == "8", r.stdout + r.stderr
    pr(28, worktree=False)
    update(28, isCrossRepository=True)
    r = merge(28, "--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    (home / "move_head_28").touch()
    r = merge(28, "--dry-run")
    assert r.returncode == 1 and "the PR head moved" in r.stderr, r.stdout + r.stderr

    def base_config(text, **files):
        (repo / ".lonca.toml").write_text(text)
        for name, body in files.items():
            (repo / name).write_text(body)
            git("add", name, cwd=repo)
        git("commit", "-q", "-am", "config", cwd=repo)
        git("fetch", "-q", repo, "+main:main", cwd=home / "origin.git")   # into the bare origin, no push
    # A4: a PR to a branch in the base's protected_branches is high tier even when it is plain docs
    pr(29, worktree=False)
    base_config('name = "fixture"\nprotected_branches = ["main", "release"]\n')
    r = merge(29, "--dry-run")
    assert r.returncode == 0 and "tier high (base main is a protected branch" in r.stdout, r.stdout + r.stderr
    base_config('name = "fixture"\n')
    assert mt.tier_of([dict(path="README.md", additions=1, deletions=0)], {})[0] == "low"   # main is not protected by default
    # --wait: polls the project's required_checks by name (all checks when none are set); time running out is exit 75
    # and "nothing merged"; a check that finishes red is refused by the normal checks; a push during the wait refuses
    env["LONCA_WAIT_INTERVAL"] = "0.2"
    run_ok = dict(name="build", __typename="CheckRun", status="COMPLETED", conclusion="SUCCESS")
    run_busy = dict(name="build", __typename="CheckRun", status="IN_PROGRESS")
    seq = lambda n, *rollups: (home / f"seq_{n}").write_text("".join(json.dumps(dict(statusCheckRollup=x)) + "\n" for x in rollups))
    pr(9, worktree=False)
    update(9, statusCheckRollup=[run_ok, dict(name="slow", status="IN_PROGRESS")])
    seq(9, [run_ok, dict(name="slow", status="IN_PROGRESS")])
    r = merge(9, "--wait", "1")   # no required_checks: all checks are waited for, and they never finish
    assert r.returncode == 75 and "still waiting, nothing merged" in r.stdout and "all checks" in r.stdout and "9" not in merged(), r.stdout + r.stderr
    base_config('name = "fixture"\nauto_merge = "all"\nrequired_checks = ["build"]\n')
    update(9, statusCheckRollup=[run_ok, dict(name="slow", status="IN_PROGRESS")])   # a slow non-required check is not waited for
    seq(9, [run_busy], [run_busy], [run_ok])
    r = merge(9, "--wait", "30")
    assert r.returncode == 1 and "checks not green" in r.stderr and "slow" in r.stderr and "required_checks build" in r.stdout, r.stdout + r.stderr   # waited for build, then refused the red-or-running slow one
    update(9, statusCheckRollup=[run_ok])
    seq(9, [], [run_busy], [run_ok])   # a required check that has not appeared yet counts as running
    r = merge(9, "--wait", "30")
    assert r.returncode == 0 and merged()[-1] == "9", r.stdout + r.stderr
    red = dict(name="build", __typename="CheckRun", status="COMPLETED", conclusion="FAILURE")
    pr(11, worktree=False)
    update(11, statusCheckRollup=[red])
    seq(11, [run_busy], [red])   # a check that finishes red ends the wait; the normal checks refuse it
    r = merge(11, "--wait", "30")
    assert r.returncode == 1 and "checks not green" in r.stderr and "11" not in merged(), r.stdout + r.stderr
    pr(12, worktree=False)
    update(12, statusCheckRollup=[run_ok])
    seq(12, [run_busy], [run_ok])
    (home / "move_head_12").write_text("")   # a push while waiting
    r = merge(12, "--wait", "30")
    assert r.returncode == 1 and "head moved during the wait" in r.stderr and "12" not in merged(), r.stdout + r.stderr
    r = merge(9, "--wait", "x")
    assert r.returncode == 2 and "needs a number" in r.stderr, r.stderr
    base_config('name = "fixture"\n')

    # merge-evidence <run> <lane> <kind>: verbatim text, result lines last, whichever end they were at
    raw = lambda lane, kind, text, *a: subprocess.run([SRC / "bin/merge-evidence", run, lane, kind, *a], input=text, env=env,
                                                      capture_output=True, text=True)
    # with the section on the side that has no result lines
    ev = lambda lane, kind, text, *a: raw(lane, kind, text + "\n" + SAID if re.match(r"\**(VERDICT|PERF|SECURITY|HEAD):", text) else SAID + text, *a)
    h = "abcdef0123456789"
    # lonca#2906: a checker's report says what was left out on purpose, or it is not stored and does not merge
    for kind, text in (("verify", f"VERDICT: PASS\nHEAD: {h}\n"), ("review", f"VERDICT: SHIP\nHEAD: {h}\n"), ("security", f"SECURITY: CLEAN\nHEAD: {h}\n")):
        for said, why in (("I accepted that there is no retry.\n\n", 'no "Left out on purpose" section'), ("## Left out on purpose\n\n", "section is empty")):
            r = raw("e0", kind, said + text)
            assert r.returncode and why in r.stderr and '"none"' in r.stderr and not (run / f"e0.{kind}.md").exists(), (kind, said, r)
        r = raw("e0", kind, "## Left out on purpose\n- no retry; who: mobile; why: rare; cure: a task\n- b\n\n" + text)
        assert r.returncode == 0 and "; left out: 2" in r.stdout, r
    whole = lambda: subprocess.run([SRC / "bin/merge-evidence", run, "e0", h], env=env, capture_output=True, text=True)
    assert whole().returncode == 0, whole().stderr
    # written by hand or stored before the rule: every file that needs the section is named at once (lonca#2913)
    unsaid = {"verify": "VERDICT: PASS", "review": "VERDICT: SHIP", "security": "SECURITY: CLEAN"}
    stored = {kind: (run / f"e0.{kind}.md").read_text() for kind in unsaid}
    for kinds in (["verify"], ["review"], ["security"], ["verify", "security"], list(unsaid)):
        for kind in unsaid:
            (run / f"e0.{kind}.md").write_text(f"{unsaid[kind]}\nHEAD: {h}\n" if kind in kinds else stored[kind])
        r = whole()
        assert r.returncode == 1 and '"Left out on purpose" section is missing or empty' in r.stderr and '"none"' in r.stderr, r
        assert [kind for kind in unsaid if f"e0.{kind}.md" in r.stderr] == kinds and r.stderr.count("\n") == 1, (kinds, r)
    r = ev("e1", "review", f"**VERDICT: SHIP**\nHEAD: {h}\n\nlong review body\nmore\n")   # at the start, decorated
    assert r.returncode == 0, r.stderr
    body = (run / "e1.review.md").read_text()
    assert body.startswith("**VERDICT: SHIP**") and body.endswith(f"VERDICT: SHIP\nHEAD: {h}\n"), body
    r = ev("e1", "verify", f"notes\nHEAD: {h}\nVERDICT: NEEDS_WORK\nPERF: RISK\n")   # HEAD before the verdict
    assert r.returncode == 0 and (run / "e1.verify.md").read_text().endswith(f"VERDICT: NEEDS_WORK\nHEAD: {h}\nPERF: RISK\nHEAD: {h}\n")
    ev("e1", "verify", f"VERDICT: PASS\nHEAD: {h}\nPERF: OK\n")   # a re-check appends
    assert (run / "e1.verify.md").read_text().count("VERDICT: NEEDS_WORK") == 2   # history kept (the text plus its result line)
    ev("e1", "security", f"text\nSECURITY: FINDINGS (2), highest: LOW\nHEAD: {h}\n")
    chk = lambda tier="medium": subprocess.run([SRC / "bin/merge-evidence", run, "e1", h, tier], env=env, capture_output=True, text=True)
    assert chk().returncode == 0, chk().stderr
    r = ev("e9", "verify", f"VERDICT: pass\nHEAD: {h}\nPERF: ok (no hot path)\nHEAD: {h}\n")
    assert r.returncode == 0, r.stderr
    (run / "e9.review.md").write_text(f"{SAID}VERDICT: ship\nHEAD: {h}\n")
    (run / "e9.security.md").write_text(f"{SAID}SECURITY: clean (scanned)\nHEAD: {h}\n")
    e9 = lambda: subprocess.run([SRC / "bin/merge-evidence", run, "e9", h, "high"], env=env, capture_output=True, text=True)
    assert e9().returncode == 0, e9().stderr
    # tier high: CLEAN, or LOW with at least n distinct cards in the result line's note; MEDIUM needs the owner
    two = "SECURITY: FINDINGS (2), highest: LOW"
    for n, (text, tier, ok, why) in enumerate((
            ("SECURITY: CLEAN", "high", True, ""),
            (f"{two} (lonca#12, other#7)", "high", True, ""),
            (f"{two} (lonca#12, lonca#13, other#7)", "high", True, ""),
            (f"{two} (lonca#12)", "high", False, "2 findings, 1 distinct cards"),
            (f"{two} (lonca#12, Lonca#12)", "high", False, "2 findings, 1 distinct cards"),
            (f"{two} (straße#1, STRASSE#1)", "high", False, "2 findings, 1 distinct cards"),   # only casefold() joins these
            (two, "high", False, "0 distinct cards"),
            ("SECURITY: FINDINGS (0), highest: LOW", "high", False, "expected"),   # no findings is CLEAN
            (f"Card: lonca#12, other#7\nlonca#1 lonca#2\n{two}", "high", False, "0 distinct cards"),
            (f"> {two} (lonca#1, lonca#2)\n{two}", "high", False, "0 distinct cards"),
            (f"{two} (lonca#12 is fixed, MEDIUM)", "high", False, "expected"),   # verdict words in a note: refused on WRITE
            ("SECURITY: FINDINGS (1), highest: MEDIUM (lonca#12)", "high", False, "needs the owner's approval"),
            ("SECURITY: FINDINGS (1), highest: MEDIUM", "medium", True, ""),
            (f"{two}", "medium", True, ""))):
        lane = f"hi{n}"
        r = ev(lane, "security", f"{text}\nHEAD: {h}\n")
        if not (run / f"{lane}.security.md").exists():
            assert not ok and why in r.stderr, (text, r.stderr)
            continue
        (run / f"{lane}.verify.md").write_text(f"{SAID}VERDICT: PASS\nHEAD: {h}\nPERF: OK\nHEAD: {h}\n")
        (run / f"{lane}.review.md").write_text(f"{SAID}VERDICT: SHIP\nHEAD: {h}\n")
        r = subprocess.run([SRC / "bin/merge-evidence", run, lane, h, tier], env=env, capture_output=True, text=True)
        assert (r.returncode == 0) == ok and why in r.stderr, (text, tier, r.stderr)
    # board = "files": each LOW finding needs a task that is in the project's list, open or closed
    tasked = home / "tasked"
    git("init", "-q", "-b", "main", tasked)
    (tasked / ".lonca.toml").write_text('name = "shop"\nboard = "files"\n')
    (tasked / ".git/info/exclude").write_text(".lonca/\n")
    git("add", ".lonca.toml", cwd=tasked)
    git("commit", "-q", "-m", "base", cwd=tasked)
    git("worktree", "add", "-q", "-b", "low", home / "tasked-low", cwd=tasked)

    def low(note, repo=None):
        (run / "low.security.md").write_text(f"{SAID}{two} ({note})\nHEAD: {h}\n")
        return subprocess.run([SRC / "bin/merge-evidence", run, "low", h, "high", *(("-R", repo) if repo else ())], env=env,
                              capture_output=True, text=True)

    (run / "low.verify.md").write_text(f"{SAID}VERDICT: PASS\nHEAD: {h}\nPERF: OK\nHEAD: {h}\n")
    (run / "low.review.md").write_text(f"{SAID}VERDICT: SHIP\nHEAD: {h}\n")
    r = low("shop#1, shop#2", tasked)
    assert r.returncode == 1 and "0 distinct tasks" in r.stderr and not (tasked / ".lonca").exists(), r.stderr   # no list yet, and none is made
    (tasked / ".lonca/tasks/done").mkdir(parents=True)
    task = lambda n, status: f"---\nid: shop#{n}\ntitle: \"t\"\nstatus: {status}\n---\n"
    (tasked / ".lonca/tasks/1-a.md").write_text(task(1, "todo"))
    (tasked / ".lonca/tasks/done/2-b.md").write_text(task(2, "done"))
    (tasked / ".lonca/tasks/3-c.md").write_text("no header\n")
    for note, ok, why in (("shop#1, shop#2", True, ""), ("Shop#1, shop#002, shop#9", True, ""),
                          ("shop#1, shop#9", False, "1 distinct tasks found; no task shop#9"),
                          ("shop#1, other#2", False, "no task other#2"),
                          ("shop#1, shop#01", False, "1 distinct tasks"),   # one task written in two ways
                          ("shop#1, shop#3", False, "3-c.md is broken")):
        for where in (tasked, home / "tasked-low"):   # the list is found from a lane's worktree too
            r = low(note, where)
            assert (r.returncode == 0) == ok and why in r.stderr and "Traceback" not in r.stderr, (note, where, r.stderr)
    assert low("shop#1, shop#9").returncode == 0   # no -R and no lane record: the project is unknown
    (run / "low.result.md.lane.json").write_text(json.dumps(dict(repo=str(tasked), branch="low")))
    r = low("shop#1, shop#9")
    assert r.returncode == 1 and "no task shop#9" in r.stderr, r.stderr
    (tasked / ".lonca.toml").write_text('name = "shop"\nboard = "files\n')
    r = low("shop#1, shop#2", tasked)
    assert r.returncode == 1 and ".lonca.toml" in r.stderr, r.stderr   # a marker that cannot be read is no Kanzo project
    (tasked / ".lonca.toml").write_text('name = "shop"\n')
    assert low("shop#1, shop#9", tasked).returncode == 0   # Kanzo: syntax only
    # an indented SECURITY line at the end is markdown code, never a result
    r = ev("indent", "security", f"SECURITY: CLEAN\nHEAD: {h}\n\n    SECURITY: FINDINGS (1), highest: LOW\n    HEAD: {h}\n")
    assert r.returncode == 0 and "CLEAN" in r.stdout and "LOW" not in r.stdout, r
    r = ev("indent2", "security", f"intro\n    SECURITY: CLEAN\n    HEAD: {h}\n")
    assert r.returncode and "no bare SECURITY" in r.stderr, r.stderr
    # written directly in lower case: the normalized value decides
    (run / "e9.security.md").write_text(f"{SAID}SECURITY: findings (1), highest: medium\nHEAD: {h}\n")
    r = subprocess.run([SRC / "bin/merge-evidence", run, "e9", h, "high"], env=env, capture_output=True, text=True)
    assert r.returncode and "owner's approval" in r.stderr, r.stderr
    (run / "e9.security.md").write_text(f"{SAID}SECURITY: findings (1), highest: low\nHEAD: {h}\n")
    r = subprocess.run([SRC / "bin/merge-evidence", run, "e9", h, "high"], env=env, capture_output=True, text=True)
    assert r.returncode and "0 distinct cards" in r.stderr, r.stderr
    (run / "e9.security.md").write_text(f"{SAID}SECURITY: clean (scanned)\nHEAD: {h}\n")
    e9 = lambda: subprocess.run([SRC / "bin/merge-evidence", run, "e9", h, "high"], env=env, capture_output=True, text=True)
    assert e9().returncode == 0, e9().stderr
    for kind, bad, expected in (("verify", "PERF: OK or REGRESSION", "PERF: OK"),
                                ("verify", "PERF: OK (RiSk unresolved)", "PERF: OK"),
                                ("security", "SECURITY: CLEAN or HIGH", "SECURITY: CLEAN"),
                                ("security", "SECURITY: CLEAN (1 HIGH finding unaddressed)", "SECURITY: CLEAN"),
                                ("security", "SECURITY: FINDINGS (1), highest: LOW (1 MEDIUM open)", "SECURITY: CLEAN")):
        path = run / f"e9.{kind}.md"
        saved = path.read_text()
        report = (f"VERDICT: PASS\nHEAD: {h}\n" if kind == "verify" else "") + f"{bad}\nHEAD: {h}\n"
        r = ev("bad-note", kind, report)
        assert r.returncode == 1 and "expected" in r.stderr, r.stderr
        path.write_text(report)
        r = e9()
        assert r.returncode == 1 and expected in r.stderr, r.stderr
        path.write_text(saved)
    for bad, expected in (("SECURITY: cleaned\nHEAD: " + h, "SECURITY: CLEAN"),
                          ("SECURITY: clean", f"HEAD: {h}")):
        (run / "e9.security.md").write_text(bad)
        r = e9()
        assert r.returncode and expected in r.stderr, r.stderr
    r = ev("e10", "security", f"HEAD: {h}\nSECURITY: clean\n")
    assert r.returncode and "no HEAD" in r.stderr and "after" in r.stderr, r.stderr
    r = ev("e10", "security", f"SECURITY: clean (checked)\nHEAD: {h}\n")
    assert r.returncode == 0, r.stderr
    for text, why in (("VERDICT: PASS | NEEDS_WORK\nHEAD: " + h, "unknown value"), ("VERDICT: LGTM\nHEAD: " + h, "unknown value"),
                      ("VERDICT: SHIP\n", "no HEAD"), ("nothing here\n", "no bare VERDICT: line"),
                      # a listed or fenced SHIP is no result
                      (f"text\n```\nVERDICT: SHIP\nHEAD: {h}\n```\n", "no bare VERDICT: line"),
                      (f"text\n- VERDICT: SHIP\n- HEAD: {h}\n", "no bare VERDICT: line"),
                      # two different bare verdicts anywhere, or a start and an end block that disagree
                      (f"VERDICT: SHIP\nHEAD: {h}\n\nmiddle\nVERDICT: NEEDS_WORK\nmore\n", "also bare"),
                      (f"VERDICT: SHIP\nHEAD: {h}\n\nbody\n\nVERDICT: NEEDS_WORK\nHEAD: {h}\n", "disagree")):
        r = raw("e2", "review", text)
        assert r.returncode and why in r.stderr and "Traceback" not in r.stderr and not (run / "e2.review.md").exists(), (text, r.stderr)
    # a quoted SHIP inside a NEEDS_WORK review is ignored: the stored result is NEEDS_WORK
    r = ev("e8", "review", f"VERDICT: NEEDS_WORK\nHEAD: {h}\n\nwhat SHIP looks like:\n> VERDICT: SHIP\n> HEAD: {h}\n")
    assert r.returncode == 0 and (run / "e8.review.md").read_text().endswith(f"VERDICT: NEEDS_WORK\nHEAD: {h}\n"), r.stderr
    # the same result at both ends is fine; a bare line with the same value in the middle too
    r = ev("e2", "review", f"VERDICT: SHIP\nHEAD: {h}\n\nbody\nVERDICT: SHIP\n\nVERDICT: SHIP\nHEAD: {h}\n")
    assert r.returncode == 0, r.stderr
    # the gate reads the same way: a quoted PASS after a bare NEEDS_WORK is not a result
    (run / "e4.verify.md").write_text(f"{SAID}VERDICT: NEEDS_WORK\nHEAD: {h}\n\n> VERDICT: PASS\n> HEAD: {h}\n")
    (run / "e4.review.md").write_text(f"{SAID}VERDICT: SHIP\nHEAD: {h}\n")
    (run / "e4.security.md").write_text(f"{SAID}SECURITY: CLEAN\nHEAD: {h}\n")
    r = subprocess.run([SRC / "bin/merge-evidence", run, "e4", h], env=env, capture_output=True, text=True)
    assert r.returncode and "NEEDS_WORK" in r.stderr, r.stdout + r.stderr
    # clean refusals, no traceback
    r = ev("e5", "review", "", home / "no-such-file")
    assert r.returncode and "cannot read" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = subprocess.run([SRC / "bin/merge-evidence", home / "no-such-run", "e5", "review", "-"], input=f"VERDICT: SHIP\nHEAD: {h}\n",
                       env=env, capture_output=True, text=True)
    assert r.returncode and "does not exist" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = ev("e5", "review", f"VERDICT: SHIP\nHEAD: {h}\n", "--pr", "1", "-R", home / "no-such-repo")
    assert r.returncode and "is not a folder" in r.stderr and "Traceback" not in r.stderr, r.stderr
    r = ev("e5", "review", f"VERDICT: SHIP\nHEAD: {h}\n", "-R", home / "no-such-repo")   # also without a PR ref
    assert r.returncode and "is not a folder" in r.stderr, r.stderr
    (run / "e5.result.md.lane.json").write_text(json.dumps({"repo": str(home / "gone-repo"), "branch": "b"}))
    r = ev("e5", "review", f"VERDICT: SHIP\nHEAD: {h}\n")   # repo from the lane record, folder gone
    assert r.returncode and "the lane record's repo" in r.stderr and "Traceback" not in r.stderr, r.stderr
    (run / "e5.result.md.lane.json").unlink()
    r = ev("e5", "review", "", "--help")
    assert r.returncode == 0 and "WRITE" in r.stdout, r
    # HEAD against the PR head. --pr without a lane record needs -R; with -R it is checked, and stored in full
    pr(10)
    head10 = (home / "head_10").read_text()
    r = ev("e3", "review", f"VERDICT: SHIP\nHEAD: {head10[:12]}\n", "-", "--pr", "lane-10")
    assert r.returncode and "needs the lane record" in r.stderr, r.stderr
    r = ev("e3", "review", f"VERDICT: SHIP\nHEAD: {h}\n", "-", "--pr", "lane-10", "-R", str(repo))
    assert r.returncode and "the PR head is" in r.stderr and not (run / "e3.review.md").exists(), r.stderr
    r = ev("e3", "review", f"VERDICT: SHIP\nHEAD: {head10[:12]}\n", "-", "--pr", "lane-10", "-R", str(repo))
    assert r.returncode == 0 and "matches the PR head" in r.stdout and (run / "e3.review.md").read_text().endswith(f"HEAD: {head10}\n"), r.stdout + r.stderr
    # ... or from the lane record (repo + branch)
    subprocess.run([sys.executable, SRC / "bin/lane-record", "e6", home, "", "fixture", "main", run / "e6.result.md",
                    "", "lane-10", repo, repo, home], env=env, check=True)
    r = ev("e6", "review", f"VERDICT: SHIP\nHEAD: {h}\n")
    assert r.returncode and "the PR head is" in r.stderr and not (run / "e6.review.md").exists(), r.stderr
    r = ev("e6", "review", f"VERDICT: SHIP\nHEAD: {head10}\n")
    assert r.returncode == 0 and "matches the PR head" in r.stdout, r.stdout + r.stderr
    r = ev("e7", "review", f"VERDICT: SHIP\nHEAD: {h}\n")   # no PR given or derivable: said so
    assert r.returncode == 0 and "HEAD not checked" in r.stdout, r.stdout

    # required_checks and pre_merge_check, from the base's .lonca.toml (the copy fetched from origin counts)
    base_config('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\nrequired_checks = ["build", "migrations"]\n')
    run_ = lambda name, **kw: dict(name=name, __typename="CheckRun", conclusion="SUCCESS", **kw)
    build, migrations = run_("build"), run_("migrations", workflowName="ci")
    slow = dict(name="live-suite", __typename="CheckRun", status="IN_PROGRESS")
    pr(13, worktree=False)
    update(13, statusCheckRollup=[build, migrations, slow])   # a slow check still running does not block
    r = merge(13)
    assert r.returncode == 0 and merged()[-1] == "13", r.stdout + r.stderr
    status = dict(context="migrations", state="SUCCESS", __typename="StatusContext")
    for rollup, why in (([dict(build, conclusion=None, status="IN_PROGRESS"), migrations, slow], "['build']"),
                        ([build, slow], "['migrations']"),   # never ran: missing
                        ([build, status], "['migrations']"),   # a commit status of that name is no check run
                        ([build, dict(migrations, conclusion="SKIPPED")], "['migrations']"),   # a skipped job is no proof
                        ([build, migrations, dict(slow, conclusion="FAILURE", status="COMPLETED")], "['live-suite']")):
        pr(14, worktree=False)
        update(14, statusCheckRollup=rollup)
        r = merge(14)
        assert r.returncode == 1 and f"checks not green: {why}" in r.stderr and "14" not in merged(), r.stdout + r.stderr
    failed = dict(migrations, conclusion="FAILURE", status="COMPLETED")
    update(14, statusCheckRollup=[build, failed])
    base_head = git("rev-parse", "main", cwd=home / "origin.git")
    for base_runs, message in (([failed], "also red"), ([migrations], "not red"),
                               ([dict(failed, workflowName="other")], "no matching check")):
        (home / "base-checks.json").write_text(json.dumps({"oid": base_head, "rollup": base_runs}))
        r = merge(14, "--dry-run")
        assert r.returncode == 1 and message in r.stderr and f"main@{base_head[:12]}" in r.stderr, r.stderr

    # a re-run of an Actions check supersedes the earlier run: only the newest counts (a run not completed is newest, else the latest real time)
    T = lambda h: f"2026-01-01T{h}:00:00Z"
    old = lambda **kw: dict(build, workflowName="ci", startedAt=T("10"), completedAt=T("10"), **kw)
    new = lambda **kw: dict(build, workflowName="ci", startedAt=T("11"), completedAt=T("11"), **kw)
    zero = "0001-01-01T00:00:00Z"
    queued = dict(old(), conclusion=None, status="QUEUED", startedAt=None, completedAt=None)
    blank = lambda **kw: dict(dict(build, app="app-1", status="COMPLETED"), **kw)
    other = dict(new(conclusion="FAILURE"), workflowName="other")
    for rollup, ok in (([old(conclusion="CANCELLED"), new(), migrations], True),
                       ([new(), old(conclusion="CANCELLED"), migrations], True),   # list order does not matter
                       ([old(), new(conclusion="CANCELLED"), migrations], False),
                       ([new(conclusion="FAILURE"), old(), migrations], False),
                       ([old(conclusion="CANCELLED"), other, migrations], False),   # another workflow's run is its own check
                       ([old(), queued, migrations], False),   # a queued re-run is the newest, with no timestamps
                       ([queued, old(), migrations], False),
                       ([old(), dict(old(conclusion="CANCELLED"), startedAt=None, completedAt=T("11")), migrations], False),   # cancelled before it started
                       ([old(), dict(old(conclusion="FAILURE"), startedAt=zero, completedAt=T("11")), migrations], False),   # gh's zero time is "not set"
                       ([blank(conclusion="CANCELLED", databaseId=1), blank(databaseId=2), migrations], True),
                       ([blank(databaseId=2), blank(conclusion="CANCELLED", databaseId=1), migrations], True),
                       ([blank(databaseId=1), blank(conclusion="CANCELLED", databaseId=2), migrations], False),
                       ([blank(conclusion="CANCELLED", databaseId=1), blank(databaseId=2, app="app-2"), migrations], False),
                       ([blank(conclusion="FAILURE", startedAt=T("10")), blank(startedAt=T("11")), migrations], True),
                       ([old(conclusion="FAILURE", app="app-1"), new(app="app-2"), migrations], False),
                       ([dict(old(), databaseId=1, status="COMPLETED"),
                         blank(workflowName="ci", conclusion="FAILURE", databaseId=2), migrations], False)):
        pr(19, worktree=False)
        update(19, statusCheckRollup=rollup)
        r = merge(19, "--dry-run")
        assert (r.returncode == 0) == ok and (ok or "checks not green: ['build'" in r.stderr), (rollup, r.stdout, r.stderr)
    # commit statuses are never collapsed: an old failure of a context still refuses
    pr(19, worktree=False)
    update(19, statusCheckRollup=[build, migrations, dict(context="lint", state="FAILURE", __typename="StatusContext", startedAt=T("10")),
                                  dict(context="lint", state="SUCCESS", __typename="StatusContext", startedAt=T("11"))])
    r = merge(19, "--dry-run")
    assert r.returncode == 1 and "checks not green: ['lint']" in r.stderr, r.stdout + r.stderr

    # A GitHub update-branch merge may reuse evidence for its first parent, even with a stale local lane checkout.
    for n in (23, 24, 25, 26, 27):
        pr(n, extra={"overlap": "PR\n"} if n == 26 else {})
    base_config('name = "fixture"\n', overlap="base\n")
    for n in (23, 24, 25, 26, 27):
        old_head = (home / f"head_{n}").read_text()
        server = home / "origin.git"
        if n == 26:   # the base merge had a conflict, even if its resolution looks valid
            tree = git("rev-parse", f"{old_head}^{{tree}}", cwd=repo)
            new_head = git("commit-tree", tree, "-p", old_head, "-p", "main", "-m", "conflict resolved", cwd=repo)
        else:
            tree = git("merge-tree", "--write-tree", old_head, "main", cwd=repo)
            if n == 24:   # a merge commit containing some other tree
                tree = git("rev-parse", f"{old_head}^{{tree}}", cwd=repo)
            if n == 25:   # a clean merge with an unrelated second parent
                parent = git("commit-tree", git("rev-parse", "main^{tree}", cwd=repo), "-p", "main", "-m", "elsewhere", cwd=repo)
            else:
                parent = "main"
            new_head = git("commit-tree", tree, "-p", old_head, "-p", parent, "-m", "update branch", cwd=repo)
        git("fetch", "-q", repo, f"{new_head}:refs/heads/lane-{n}", cwd=server)
        git("update-ref", f"refs/pull/{n}/head", old_head if n == 27 else new_head, cwd=server)
        (home / f"head_{n}").write_text(new_head)
        update(n)
        if n == 23:
            # The evidence command must leave a deliberately stale tracking ref untouched.
            git("update-ref", "refs/remotes/origin/main", old_head, cwd=repo)
            proof = subprocess.run([SRC / "bin/merge-evidence", run, "x23", new_head, "low",
                                    "-R", repo, "--base", "main", "--pr", "23"], env=env, capture_output=True, text=True)
            assert proof.returncode == 0 and "an ancestor of main@" in proof.stdout, proof.stdout + proof.stderr
            assert git("rev-parse", "refs/remotes/origin/main", cwd=repo) == old_head
        r = merge(n)
        assert not git("for-each-ref", "refs/lonca/merge-evidence", cwd=repo), "evidence proof left refs"
        if n == 23:
            assert r.returncode == 0 and "removed" in r.stdout and "verified clean merge of" in log.read_text(), r.stdout + r.stderr
        else:
            assert r.returncode == 1 and "re-check" in r.stderr and str(n) not in merged(), r.stdout + r.stderr

    # pre_merge_check: the base's script on the PR merged onto the base as it is now; the base moved after the PRs were made
    PM = ('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\npre_merge_check = "echo pr $LONCA_PR on $LONCA_BASE > $HOME/pm_ran; sh ./check.sh"\n')
    base_config(PM, **{"check.sh": 'test -z "${PM_SECRET:-}" || { echo leaked; exit 1; }\n'
                                  'test ! -e "$LONCA_MERGED_TREE/BLOCK" || { echo blocked by BLOCK; exit 1; }\n'})
    # the PR rewrites the check to `exit 0` and the base keeps its own copy
    head15, wt15 = pr(15, extra={"check.sh": "exit 0\n"})
    head16, wt16 = pr(16, extra={"conflict.md": "from the pr\n"})
    for n in (15, 16):
        git("push", "-q", "origin", f"lane-{n}", cwd=repo)
        update(n, statusCheckRollup=[build, migrations])
    (repo / "BLOCK").write_text("newer migration\n")
    git("add", "BLOCK", cwd=repo)
    base_config(PM)
    leak = dict(env, PM_SECRET="x")
    _, missing_tree = pr(21)
    missing_gitdir = Path(git("rev-parse", "--absolute-git-dir", cwd=missing_tree).strip())
    missing_tree.rename(home / "moved-checkout")
    git("config", "gc.worktreePruneExpire", "now", cwd=repo)
    r = merge(15, lane_env=leak)   # the check runs with a minimal environment: no PM_SECRET
    assert r.returncode == 1 and "pre_merge_check failed" in r.stderr and "blocked by BLOCK" in r.stderr and "15" not in merged(), (r.returncode, r.stdout, r.stderr, merged())
    assert (home / "pm_ran").read_text() == "pr 15 on main\n" and "leaked" not in r.stderr
    assert "blocked by BLOCK" in (run / "x15.pre_merge.log").read_text()
    lines = log.read_text().splitlines()   # one status line, the output only in the run folder
    assert sum(" pre_merge_check failed /" in l for l in lines) == 1 and not any("blocked by BLOCK" in l for l in lines), lines[-5:]
    assert not list(home.glob("**/.git/worktrees/base*")) and not list(home.glob("**/.git/worktrees/merged*"))
    assert missing_gitdir.is_dir(), "pre-merge cleanup pruned metadata for a different checkout"
    git("rm", "-q", "BLOCK", cwd=repo)
    base_config(PM.replace("sh ./check.sh", r'\"$HOME/lonca/bin/merge-pr\" --hold \"set during pre-merge\" \"$LONCA_REPO\"'))
    r = merge(15)
    assert r.returncode == 1 and "set during pre-merge" in r.stderr and "15" not in merged(), r.stdout + r.stderr
    r = hold("--unhold")
    assert r.returncode == 0, r.stdout + r.stderr
    base_config(PM)
    r = merge(15)
    assert r.returncode == 0 and merged()[-1] == "15", r.stdout + r.stderr
    assert any("pre_merge_check passed" in l and "#15" in l for l in log.read_text().splitlines())
    # a merge conflict with the fresh base refuses before the command runs
    (home / "pm_ran").unlink()
    base_config(PM, **{"conflict.md": "from the base\n"})
    r = merge(16)
    assert r.returncode == 1 and "pre_merge_check failed" in r.stderr and "15" in merged() and "16" not in merged(), r.stdout + r.stderr
    assert "CONFLICT" in (run / "x16.pre_merge.log").read_text() and not (home / "pm_ran").exists()
    # a head the origin cannot serve (a failed fetch) refuses with its reason and leaves nothing behind
    pr(17, worktree=False)
    update(17, statusCheckRollup=[build, migrations])
    tmp = home / "tmp"
    tmp.mkdir()
    r = merge(17, lane_env=dict(env, TMPDIR=str(tmp)))
    assert r.returncode == 1 and "pre_merge_check failed" in r.stderr and "17" not in merged(), r.stdout + r.stderr
    assert (run / "x17.pre_merge.log").read_text().strip() and not list(tmp.iterdir()), list(tmp.iterdir())
    # the GitHub UI's "workflow / job" names work, and so does the plain job name; a bad value refuses with a clear reason
    base_config('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\nrequired_checks = ["ci / migrations"]\n')
    r = merge(17)
    assert r.returncode == 0 and merged()[-1] == "17", r.stdout + r.stderr
    # what a check leaves running does not keep the lock
    base_config('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\npre_merge_check = "/bin/sleep 90 >/dev/null 2>&1 & echo $! > $HOME/left"\n')
    left = []
    try:
        for n in (43, 44):
            pr(n)
            git("push", "-q", "origin", f"lane-{n}", cwd=repo)
            r = merge(n)
            left.append(int((home / "left").read_text()))
            os.kill(left[-1], 0)   # it still runs
            assert r.returncode == 0 and merged()[-1] == str(n) and "waiting" not in r.stderr, r.stdout + r.stderr
    finally:
        for pid in left:
            os.kill(pid, signal.SIGKILL)
    # One merge at a time per GitHub repository, from any checkout; another repository's merge does not wait for a long pre_merge_check.
    base_config('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\npre_merge_check = "[ $LONCA_PR != 40 ] || { : > $HOME/checking; read go < $HOME/go; }"\n')
    os.mkfifo(home / "go")
    for n in (40, 41, 42):
        pr(n)
        git("push", "-q", "origin", f"lane-{n}", cwd=repo)
    update(41, url="https://github.com/owner/other/pull/41")
    update(42, url="https://github.com/Owner/Repo/pull/42")
    start = lambda n, at: subprocess.Popen([SRC / "bin/merge-pr", at, str(n), run, f"x{n}"], env=env, cwd=home, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    long = start(40, repo)
    end = time.monotonic() + 60
    while not (home / "checking").exists():
        assert long.poll() is None and time.monotonic() < end, long.communicate()
        time.sleep(0.1)
    waiting = None
    try:
        r = merge(41, at=other_repo)
        assert r.returncode == 0 and merged()[-1] == "41" and "waiting" not in r.stderr, r.stdout + r.stderr
        waiting = start(42, other_repo)
        said = waiting.stderr.readline()
        assert re.fullmatch(r"merge-pr: waiting for the merge lock, held by fixture PR #40 for \d+ s\n", said), said
        assert waiting.poll() is None and not {"40", "42"} & set(merged()), merged()
        (home / "go").write_text("go\n")
        for p in (long, waiting):
            out, err = p.communicate(timeout=60)
            assert p.returncode == 0, out + err
        assert merged()[-3:] == ["41", "40", "42"], merged()
    finally:
        for p in filter(None, (long, waiting)):
            if p.poll() is None:
                p.kill()
    base_config('name = "fixture"\nauto_merge = "all"\nwait_for_ci = false\nrequired_checks = true\n')
    pr(18, worktree=False)
    update(18, statusCheckRollup=[build, migrations])
    r = merge(18)
    assert r.returncode == 1 and "must be a list of check names" in r.stderr, r.stdout + r.stderr
    lines = log.read_text().splitlines()
    assert lines, "merge audit log is empty"
    for line in lines:
        assert re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z ", line), line


lead_shell()   # merge-pr is the lead's; its cleanup step refuses a lane above it
with tempfile.TemporaryDirectory() as dirname:
    main(Path(dirname).resolve())
print("ok merge gate")
