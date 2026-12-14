#!/usr/bin/env python3
"""`lane --approve`: what it says Yes to, what it refuses, and what it types (stub hc; screens as Claude Code 2.1.346 draws them)."""
import json, os, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN = ROOT / "bin"
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(BIN))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lane running the suite is itself refused by the command under test
import lonca_approve as a  # noqa: E402

tmp = tempfile.TemporaryDirectory()
base = Path(tmp.name).resolve()
os.environ.update(HOME=str(base / "home"), XDG_CONFIG_HOME=str(base / "home/.config"), GIT_CONFIG_GLOBAL=str(base / "home/.gitconfig"))
(base / "home").mkdir()


def git(where, *args):
    return subprocess.run(["git", "-C", where, "-c", "user.email=t@e", "-c", "user.name=t", *args], check=True, capture_output=True, text=True).stdout


project = base / "project"
repo = project / "repo"
wt = base / "wt"
outside = base / "outside"
repo.mkdir(parents=True)
outside.mkdir()
(outside / "data").write_text("x")
git(repo, "init", "-q", "-b", "main")
(repo / "src").mkdir()
(repo / "src/a.py").write_text("x = 1\n")
(repo / "src/b.py").write_text("y = 1\n")
git(repo, "add", "src")
git(repo, "commit", "-qm", "start")
git(repo, "worktree", "add", "-q", "-b", "feat-x", wt)
(wt / ".env").write_text("A=1\n")
(wt / "out-link").symlink_to(outside)
(wt / "file-link").symlink_to(outside / "data")
(wt / "sub").mkdir()
(wt / "sub/.env").write_text("A=1\n")
(wt / "nested").mkdir()
git(wt / "nested", "init", "-q", "-b", "feat-x")

lane = a.Lane(wt, "feat-x", "main", ["release"])


def allowed(command, cwd=wt, using=lane):
    try:
        return a.classify("Bash", {"command": command}, str(cwd), using)
    except a.Refused as e:
        raise AssertionError(f"refused: {command!r}: {e}")


def refused(command, cwd=wt, using=lane, tool="Bash", data=None):
    try:
        rules = a.classify(tool, data or {"command": command}, str(cwd), using)
    except a.Refused:
        return
    raise AssertionError(f"allowed: {command or data!r}: {rules}")


# reads and edits inside the worktree
for c in ["cat src/a.py", "head -n 5 src/a.py", "tail -20 src/a.py | wc -l", "ls -la src", "grep -n 'x = ' src/a.py",
          "sed -n '1,5p' src/a.py", "find src -name '*.py' -type f", "diff -u src/a.py src/b.py", "mkdir -p build/x && touch build/x/y",
          "rm -rf src/b.py", "cp src/a.py src/c.py", "mv src/a.py src/d.py", "echo hi > notes.txt", "cat src/a.py 2>/dev/null >> notes.txt",
          "cd src && cat a.py", "cat > new.py <<'EOF'\nrm -rf / $(x) `y`\nEOF", "ls  # rm -rf /", "cat \\\n  src/a.py"]:
    allowed(c)
# tests, build, lint
for c in ["make test", "make check", "make lint", "npm test", "npm run lint", "pnpm run build", "go test ./...", "go vet ./...",
          "go test -run 'TestA|TestB' -count=1 ./src", "pytest -q src/a.py::test_x -k 'a and b'", "cargo test --lib", "cargo build",
          "cd src && pytest 2>&1 | tail -20"]:
    allowed(c)
assert allowed("make test") == ["project-command `make test`"]
# git on the lane's own branch
for c in ["git status", "git diff --stat origin/main...HEAD", "git log --oneline -5", "git show HEAD:src/a.py", "git add src/a.py",
          "git commit -m 'fix: a thing'", "git commit -m \"$(cat <<'EOF'\nfix: it's $HOME and `x` (done)\nEOF\n)\"",
          "git push -u origin feat-x", "git push origin HEAD", "git fetch origin", "git merge --no-edit origin/main",
          "git branch --show-current", f"git -C {wt} status", "git add src/a.py && git commit -q -m x && git push origin feat-x"]:
    allowed(c)

# never: outside the worktree, links out of it, secrets, guards, the whole tree
for c in ["cat /etc/passwd", "cat ../outside/data", f"rm -rf {outside}", "rm -rf /", "rm -rf .", "rm -rf ..", "cat out-link/data",
          "cat file-link", "rm out-link/data", "echo x > out-link/new", "echo x > file-link", "echo x > /etc/hosts", "cp src/a.py out-link/a",
          "cp file-link stolen", "mv out-link x", "cd out-link && cat data", "cd .. && ls", "cat ~/.ssh/id_rsa", "cat .env", "cat sub/.env",
          "grep A .env", "rm -rf sub", "git add sub", "echo x > .env.local", "cp .env x", "echo x > .lonca.toml", "echo x > .claude/settings.json",
          "rm -rf .git", "cat .git", "echo x > .git", "ls -R .", "grep -r x .", "diff -r src sub", "find . -delete", "find . -exec rm {} ;",
          "find -L .", "sed -i s/a/b/ src/a.py", "sed -n '1e id' src/a.py", "sort -o /etc/x src/a.py", "uniq src/a.py .lonca.toml"]:
    refused(c)
# never: other programs, network, privileges, other machines, messaging
for c in ["sudo ls", "ssh prod ls", "scp a prod:b", "curl -X POST http://x", "curl http://x", "wget x", "gh pr merge 1", "gh api x",
          "hc send --force t1 hi", "hc keys t1 1", "python3 -c 'print(1)'", "sh -c ls", "bash x.sh", "./make test", "/bin/cat src/a.py",
          "eval ls", "env ls", "xargs rm", "kill 1", "docker ps", "npm install x", "npm run deploy", "make deploy", "make test FOO=1",
          "go test -exec /bin/sh ./...", "go build -o /usr/bin/x", "pytest -p evil", "pytest ../outside", "FOO=1 make test", "PATH=. ls"]:
    refused(c)
# compound commands and everything the shell would rewrite: every part counts
for c in ["ls; sudo ls", "ls && curl x", "ls || rm -rf /", "cat src/a.py | sh", "cat src/a.py | tee /etc/x", "make test; rm -rf /",
          "make test\nrm -rf /", "ls & rm x", "(cd src && ls)", "echo $(curl x)", "echo \"$(rm -rf /)\"", "echo `id`", "echo $HOME",
          "cat \"$F\"", "rm -rf $DIR", "rm *", "cat src/*", "cat {a,b}", "cat <(curl x)", "bash <<'EOF'\nls\nEOF", "cat <<EOF\n$(id)\nEOF",
          "cat <<<x", "ls >| x", "ls &> x", "ls |& cat", "echo 'open", "cd src | ls", "cd nowhere; rm -r src", "ls‮", "ls\rrm x", ""]:
    refused(c)
# git: nothing that leaves the lane's own branch or changes remotes
for c in ["git push origin main", "git push origin feat-x:main", "git push origin +feat-x", "git push --force origin feat-x", "git push -f origin feat-x",
          "git push", "git push --mirror origin", "git push origin --delete feat-x", "git push https://x/y feat-x", "git push origin feat-x --no-verify",
          "git checkout main", "git reset --hard", "git clean -fdx", "git rebase main", "git remote set-url origin x", "git config user.email x",
          "git -c alias.x='!id' x", "git stash", "git branch -D main", "git branch new", "git commit -n -m x", "git commit --amend -m x",
          "git commit -m x --no-verify", "git add -A", "git add .", "git add .env", "git add ':/'", "git diff --no-index /etc/passwd src/a.py",
          "git log --output=/etc/x", "git show HEAD:.env", "git fetch evil", "git merge feat-y", "git --git-dir=/x status",
          "git commit -m \"$(curl x)\"", "git add \"$(cat x)\"", "cd nested && git add x"]:
    refused(c)
# the lane must be on its own branch, and that branch must not be a protected one
refused("git add src/a.py", using=a.Lane(wt, "feat-other"))
refused("git push origin feat-x", using=a.Lane(wt, "feat-x", protected=["feat-x"]))
# the project's own list replaces the default one
own = a.Lane(wt, "feat-x", commands=["./run-tests --fast", "just check"])
allowed("./run-tests --fast", using=own)
allowed("just check", using=own)
refused("make test", using=own)
refused("just check deploy", using=own)
# a configured command is exact, even when it has a default runner's name
refused("pytest -q", using=a.Lane(wt, "feat-x", commands=["pytest"]))
for c in ["cat token.json", "cat api-tokens.txt", "cat .aws/credentials"]:
    refused(c)
allowed("cat src/tokenizer.py")
# a declared secrets file, whatever its name
(wt / "config.local").write_text("x")
refused("cat config.local", using=a.Lane(wt, "feat-x", secret_files=[wt / "config.local"]))
# file tools
for tool, path in [("Read", "src/a.py"), ("Edit", "src/a.py"), ("Write", "src/new.py")]:
    a.classify(tool, {"file_path": str(wt / path)}, str(wt), lane)
for tool, path in [("Read", "/etc/hostname"), ("Read", ".env"), ("Edit", "file-link"), ("Write", "out-link/x"), ("Write", ".claude/settings.json")]:
    refused("", tool=tool, data={"file_path": str(wt / path) if not path.startswith("/") else path})
refused("", tool="WebFetch", data={"url": "http://x"})
refused("", data={"command": "ls", "dangerouslyDisableSandbox": True})

# --- the command, against a stub hc ---
HC = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
d = Path(os.environ["STUB"])
a = sys.argv[1:]
state = json.loads((d / "term.json").read_text())
if a[0] == "get":
    print(json.dumps(state))
elif a[0] == "read":
    print((d / "screen").read_text())
elif a[0] == "keys":
    (d / "keys").open("a").write(" ".join(a[1:]) + "\n")
    if not (d / "stuck").exists():
        state["status"] = {"state": "working"}
        (d / "term.json").write_text(json.dumps(state))
else:
    sys.exit(f"unexpected {a}")
'''
RULE = "╌" * 60
CHOICES = """ Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for this command
   3. No

 tab to amend · ctrl+x r to report unwanted prompt · esc to cancel
"""


def bash_screen(command, note="", shown=None):
    lines = (shown or command).split("\n")
    body = "\n".join((" │ " if len(lines) > 1 else " ") + l for l in lines)
    return f"● Doing it\n  ⎿  $ {lines[0]}\n\n{'─' * 60}\n Bash command\n Do the thing\n\n{RULE}\n{body}\n{RULE}\n\n{note}{CHOICES}"


def file_screen(head, path, question):
    return (f"● x\n{'─' * 60}\n {head}\n {path}\n{RULE}\n 1 -x = 1\n 1 +x = 2\n{RULE}\n {question}\n ❯ 1. Yes\n"
            "   2. Yes, and switch to accept edits\n   3. No\n tab to amend · ctrl+x r to report unwanted prompt · esc to cancel\n")


stub = base / "stub"
stub.mkdir()
(stub / "hc").write_text(HC)
(stub / "hc").chmod(0o755)
home = base / "home"
run_dir, temp = base / "runs", base / "lanetmp"
run_dir.mkdir()
temp.mkdir()
(project / ".lonca.toml").write_text('name = "demo"\n')
rec = {"name": "demo-feat-x", "worktree": str(wt), "result": str(run_dir / "x.result.md"), "repo": str(repo), "project": str(project),
       "temp": str(temp), "base": "main", "branch": "feat-x", "agent": "claude:implementer"}
log = Path(rec["result"] + ".approvals.log")


def register(**changes):
    Path(rec["result"] + ".lane.json").write_text(json.dumps({**rec, **changes}))


register()
subprocess.run([sys.executable, "-c", """
import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import lonca_registry as r
project, repo, record = map(Path, sys.argv[2:])
r.save(r.REGISTRY / (r.key(project) + ".json"), {"root": str(project), "repos": {str(repo): {"identity": r.identity(repo / ".git"), "ready": True}}})
r.remember(project, "lane", record)
""", str(BIN), str(project), str(repo), rec["result"] + ".lane.json"], check=True)


def ask(tool, data, screen, msg=None, cwd=wt, status=None, record=True):
    """Put the lane at a prompt: the hook's record, hc's status and the screen."""
    for f in ("keys", "stuck"):
        (stub / f).unlink(missing_ok=True)
    (temp / "permissions.jsonl").unlink(missing_ok=True)
    log.unlink(missing_ok=True)
    if record:
        payload = {"tool_name": tool, "tool_input": {**data, "content": "not kept"}, "cwd": str(cwd)}
        subprocess.run([BIN / "permission-record", temp / "permissions.jsonl"], input=json.dumps(payload), text=True, check=True)
    verb = {"Edit": "Update"}.get(tool, tool)
    named = data.get("command", data.get("file_path", "")).replace("\n", " ")
    status = status or {"app": "claude-code", "kind": "permission", "state": "blocked", "msg": msg or f"approve {verb}: {named}"}
    (stub / "term.json").write_text(json.dumps({"state": "live", "status": status, "status_ms": 5, "labels": {"lonca.run": str(temp)}}))
    (stub / "screen").write_text(screen)


def approve(*extra, env=(), cwd=project):
    e = dict(os.environ, STUB=str(stub), PATH=f"{stub}:{os.environ['PATH']}", HC_TERMINAL_ID="t1", LONCA_APPROVE_WAIT="1", **dict(env))
    e.pop("LONCA_LANE", None) if "LONCA_LANE" not in dict(env) else None
    return subprocess.run([BIN / "lane", "--approve", rec["name"], *extra], capture_output=True, text=True, env=e, cwd=cwd)


def keys():
    return (stub / "keys").read_text().split("\n")[:-1] if (stub / "keys").exists() else []


def entries():
    return [json.loads(l) for l in log.read_text().splitlines()]


def says_no(why, r=None):
    r = r or approve()
    assert r.returncode == 1 and why in r.stderr and "Ask the owner" in r.stderr and not keys(), (why, r.returncode, r.stdout, r.stderr, keys())


two = "cd src && \\\n  cat a.py\nmake test"
for command, extra in [("make test", ()), (two, ("--once",)), ("cat src/a.py " + "src/b.py " * 40, ())]:
    shown = "\n".join(l[i:i + 90] for l in command.split("\n") for i in range(0, len(l), 90))   # the terminal wraps long lines
    ask("Bash", {"command": command}, bash_screen(command, shown=shown))
    r = approve(*extra)
    assert r.returncode == 0 and keys() == ["demo-feat-x 1"], (command, r.stdout, r.stderr, keys())
    assert entries()[0]["verdict"] == "approved" and entries()[0]["command"] == command and entries()[0]["by"] == "t1", entries()
assert "content" not in (temp / "permissions.jsonl").read_text()
assert (temp / "permissions.jsonl").stat().st_mode & 0o777 == 0o600
r = subprocess.run([BIN / "leads", "--notices"], capture_output=True, text=True, cwd=project)
assert "demo-feat-x: approved (read" in r.stdout, r

for tool, head, path, question in [("Edit", "Edit file", "src/a.py", "Do you want to make this edit to a.py?"),
                                   ("Write", "Create file", "src/new.py", "Do you want to create new.py?")]:
    ask(tool, {"file_path": str(wt / path)}, file_screen(head, path, question))
    r = approve()
    assert r.returncode == 0 and keys() == ["demo-feat-x 1"], (tool, r.stderr)
ask("Read", {"file_path": str(wt / "src/a.py")}, f"{'─' * 60}\n Read file\n{RULE}\n Read({wt / 'src/a.py'})\n{RULE}\n{CHOICES}")
assert approve().returncode == 0 and keys()

# refusals, each logged with its reason and with nothing typed
ask("Bash", {"command": "sudo rm -rf /"}, bash_screen("sudo rm -rf /"))
says_no("`sudo` is not on the list")
assert entries()[0]["verdict"] == "refused" and entries()[0]["command"] == "sudo rm -rf /", entries()
ask("Read", {"file_path": "/etc/hostname"}, f"{'─' * 60}\n Read file\n{RULE}\n Read(/etc/hostname)\n{RULE}\n{CHOICES}")
says_no("outside the lane worktree")
secret = "echo " + "ghp_" + "a1B2" * 9
ask("Bash", {"command": secret}, bash_screen(secret), msg=f"approve Bash: {secret}")
assert approve().returncode == 0 and "ghp_" not in log.read_text() and "withheld" in log.read_text()
# the screen is another call than the record, more than it, or has another line structure
ask("Bash", {"command": "make test"}, bash_screen("make test && curl x"))
says_no("another command")
ask("Bash", {"command": "echo a\nb"}, bash_screen("echo a b"))
says_no("another command")
ask("Bash", {"command": "make test"}, bash_screen("make test", shown="make test\nrm -rf x"))
says_no("more than the recorded command")
ask("Edit", {"file_path": str(wt / "src/a.py")}, file_screen("Edit file", ".env", "Do you want to make this edit to .env?"))
says_no("another file")
# hc names a call that was not recorded; the hook did not run
ask("Bash", {"command": "make test"}, bash_screen("make test"), msg="approve Bash: rm -rf /")
says_no("no record of this call")
ask("Bash", {"command": "make test"}, bash_screen("make test"), record=False)
says_no("no record of this call")
ask("Bash", {"command": "make test"}, bash_screen("make test", note=" Hook PreToolUse:Bash requires confirmation for this command\n"))
says_no("a hook asks")
ask("Bash", {"command": "make test"}, "❯ idle\n")
says_no("no permission dialog")
ask("Bash", {"command": "make test"}, bash_screen("make test").replace("❯ 1. Yes", "  1. Yes").replace("   3. No", " ❯ 3. No"))
says_no("choices are not the known ones")
ask("Bash", {"command": "make test"}, " Trust this folder?\n enter to confirm · esc to cancel\n", msg="trust this folder")
says_no("not a tool permission")
ask("Bash", {"command": "make test"}, bash_screen("make test"), status={"state": "working"})
says_no("not waiting at a permission prompt")
# a call a hook already blocked in this session
transcript = home / ".claude/projects/p/sess.jsonl"
transcript.parent.mkdir(parents=True)
transcript.write_text("\n".join(json.dumps(e) for e in [
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "Bash", "input": {"command": "make test"}}]}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "u1", "is_error": True, "content": "PreToolUse:Bash hook error: no"}]}}]))
register(session="sess")
ask("Bash", {"command": "make test"}, bash_screen("make test"))
says_no("a hook already blocked")
register()
# a lane never runs it
ask("Bash", {"command": "make test"}, bash_screen("make test"))
r = approve(env={"LONCA_LANE": "demo-feat-x"}.items())
assert r.returncode == 1 and "never a lane" in r.stderr and not keys(), r
# Codex and omp lanes are told why
for agent, why in [("codex:gpt", "Would you like to run"), ("omp:x/y", "has not been captured")]:
    register(agent=agent)
    ask("Bash", {"command": "make test"}, bash_screen("make test"))
    says_no(why)
register()
# the off switch, and the project's own settings
(project / ".lonca.toml").write_text('name = "demo"\nlane_approve = false\n')
ask("Bash", {"command": "make test"}, bash_screen("make test"))
says_no("lane_approve = false")
(project / ".lonca.toml").write_text('name = "demo"\nlane_approve = "no"\n')
says_no("must be true or false")
(project / ".lonca.toml").write_text('name = "demo"\napprove_commands = ["just test"]\n')
ask("Bash", {"command": "just test"}, bash_screen("just test"))
assert approve().returncode == 0 and keys()
ask("Bash", {"command": "make test"}, bash_screen("make test"))
says_no("not on the list")
# the dialog stays up: said, logged, not called approved
(project / ".lonca.toml").write_text('name = "demo"\n')
ask("Bash", {"command": "make test"}, bash_screen("make test"))
(stub / "stuck").touch()
r = approve()
assert r.returncode == 1 and "still up" in r.stderr and [e["verdict"] for e in entries()] == ["approved", "unconfirmed"], (r.stderr, entries())
print("lane-approve: all cases pass")
