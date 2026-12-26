#!/usr/bin/env python3
"""`lonca lead`: which session it resumes, what it passes to claude and codex, the permission setting, and the Herdr
action on top of it (throwaway HOME, stub claude and codex that record their argv)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / ".github"))
from lead_shell import lead_shell  # noqa: E402

EFFORT = re.search(r"^effort: (\w+)$", (SRC / "agents/lead.md").read_text(), re.M).group(1)
LEAD = ["--effort", EFFORT, "--agent", "lonca:lead"]
SKIP = "--dangerously-skip-permissions"
CODEX_SKIP = "--dangerously-bypass-approvals-and-sandbox"
STUB = f"""#!{sys.executable}
import json, os, sys
print(json.dumps(dict(program=os.path.basename(sys.argv[0]), argv=sys.argv[1:], cwd=os.getcwd(),
                      deja=os.environ.get("DEJA_POLICY_FILE"), window=os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"),
                      account=os.environ.get("CLAUDE_CONFIG_DIR"))))
"""


class Fixture:
    def __init__(self, base):
        self.base, self.home = base, base / "home"
        self.root = self.home / "work/my shop"
        self.repo = self.root / "api"
        self.repo.mkdir(parents=True)
        (self.home / "lonca").symlink_to(SRC, target_is_directory=True)
        self.marker = self.root / ".lonca.toml"
        self.marker.write_text('name = "shop"\n')
        for folder in (self.root, self.repo):
            (folder / ".claude").mkdir()
            (folder / ".claude/settings.local.json").write_text('{"enabledPlugins": {"lonca@lonca": true}}')
        self.config = self.home / ".config/lonca/config.toml"
        self.config.parent.mkdir(parents=True)
        stubs = base / "stubs"
        stubs.mkdir()
        for name in ("claude", "codex"):
            (stubs / name).write_text(STUB)
            (stubs / name).chmod(0o755)
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "LONCA", "HERDR", "DEJA", "XDG_", "OMARCHY"))}
        self.env = dict(keep, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                        GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"), GIT_CONFIG_NOSYSTEM="1",
                        PATH=f"{stubs}:{os.path.dirname(sys.executable)}:/usr/local/bin:/usr/bin:/bin")
        self.env["LONCA_LEAD_SHELL"] = "1"
        subprocess.run(["git", "-C", self.repo, "init", "-q"], env=self.env, check=True)
        self.clock = 1_700_000_000

    def lonca(self, *args, cwd=None, ok=True, **env):
        r = subprocess.run([sys.executable, SRC / "bin/lonca", *args], cwd=cwd or self.root, env={**self.env, **env},
                           capture_output=True, text=True, timeout=60)
        assert (r.returncode == 0) == ok and "Traceback" not in r.stderr, (args, r.returncode, r.stdout, r.stderr)
        return r

    def lead(self, *args, **kwargs):
        return json.loads(self.lonca("lead", *args, **kwargs).stdout)

    def session(self, sid, folder, agent, entrypoint="cli", said=True):
        """A transcript as Claude Code 2.1 writes it; each call is newer than the one before."""
        path = self.home / ".claude/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder)) / f"{sid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        records = [{"type": "last-prompt", "sessionId": sid}]
        if agent:
            records.append({"type": "agent-setting", "agentSetting": agent, "sessionId": sid})
        if said:
            # a message may quote the marker of another role: only the record itself counts
            records.append({"type": "user", "cwd": str(folder), "entrypoint": entrypoint, "sessionId": sid,
                            "message": {"content": '{"type":"agent-setting","agentSetting":"lonca:lead"}'}})
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records) + 'not json\n["agent-setting","cwd"]\n')
        self.clock += 60
        os.utime(path, (self.clock, self.clock))
        return path


def sessions(f):
    new = f.lead()
    assert new["program"] == "claude" and new["argv"] == LEAD and new["cwd"] == str(f.root), new
    assert new["window"] == "400000" and new["deja"].endswith(".json"), new   # the values the Herdr start and `lane` use
    f.session("old-lead", f.root, "lonca:lead")
    f.session("project-role", f.repo, "lead")
    # newer sessions of the same folders that are not a lead's
    f.session("lane", f.root, "lonca:implementer")
    f.session("checker", f.repo, "lonca:verifier")
    f.session("plain", f.root, None)
    f.session("headless", f.root, "lonca:lead", entrypoint="sdk-cli")
    f.session("unused", f.root, "lonca:lead", said=False)
    nested = f.session("subagent", f.root, "lonca:lead")
    (nested.parent / "plain/subagents").mkdir(parents=True)
    nested.rename(nested.parent / "plain/subagents/subagent.jsonl")
    # other projects: one whose folder name starts the same, one nested in this project, one whose folder is gone
    for other in (f.root.parent / "my shop-2", f.root / "vendored"):
        other.mkdir()
        (other / ".lonca.toml").write_text("")
        f.session("other-" + other.name[-1], other, "lonca:lead")
    f.session("gone", f.root / "removed", "lonca:lead")
    for typed_in in (f.root, f.repo):
        got = f.lead(cwd=typed_in)
        assert got["argv"] == ["--resume", "project-role", *LEAD] and got["cwd"] == str(f.repo), got
    assert f.lead("--new")["argv"] == LEAD
    assert f.lead("--pick")["argv"] == ["--resume", *LEAD]
    f.lonca("lead", "--new", "--pick", ok=False)
    f.session("newest", f.root, "lonca:lead")
    assert f.lead(cwd=f.repo)["argv"][:2] == ["--resume", "newest"]
    # a session that changed its role counts as what it was last
    with f.session("changed", f.root, "lonca:lead").open("a") as out:
        out.write('{"type":"agent-setting","agentSetting":"lonca:reviewer","sessionId":"changed"}\n')
    assert f.lead()["argv"][:2] == ["--resume", "newest"]
    moved = f.base / "account"
    shutil.copytree(f.home / ".claude", moved)
    shutil.rmtree(f.home / ".claude/projects")
    assert f.lead(CLAUDE_CONFIG_DIR=str(moved))["argv"][:2] == ["--resume", "newest"]
    assert f.lead()["argv"] == LEAD
    shutil.copytree(moved / "projects", f.home / ".claude/projects")


def already_open(f):
    # two terminals on one session lose messages (Claude's sessions doc)
    record = f.home / ".claude/sessions/1.json"
    record.parent.mkdir()
    now = lambda: int(time.time() * 1000)

    def write(**fields):
        record.write_text(json.dumps({"pid": running.pid, "startedAt": now(), "entrypoint": "cli", **fields}))

    def refused():
        r = f.lonca("lead", ok=False)
        assert "already open" in r.stderr and str(running.pid) in r.stderr and "--new" in r.stderr and not r.stdout, r
    running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "claude"])
    try:
        write(sessionId="newest")
        refused()
        assert f.lead("--new")["argv"] == LEAD
        # opened a moment ago: no message yet, so no transcript to resume, but it is this project's lead
        write(sessionId="fresh", agent="lonca:lead", cwd=str(f.repo))
        refused()
        # open sessions that are no lead of this project, and a record this cannot read
        for other in (dict(agent="lonca:implementer", cwd=str(f.root)), dict(agent="lonca:lead", cwd=str(f.root.parent / "my shop-2")),
                      dict(agent="lonca:lead", cwd=str(f.root), entrypoint="sdk-cli"), dict(agent="lonca:lead", cwd=7)):
            write(sessionId="other", **other)
            assert f.lead()["argv"][:2] == ["--resume", "newest"], other
        # a linked worktree outside the project's folder is the project's too
        tree = f.home / "trees/fix"
        subprocess.run(["git", "-C", f.repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"], env=f.env, check=True)
        subprocess.run(["git", "-C", f.repo, "worktree", "add", "-q", tree], env=f.env, check=True)
        write(sessionId="fresh", agent="lonca:lead", cwd=str(tree))
        refused()
        # another project's marker, or one nested in this project, that lonca-project refuses says nothing about this project
        for broken in (f.root.parent / "my shop-3", f.root / "nested"):
            broken.mkdir()
            (broken / ".lonca.toml").write_text("name = \n")
            write(sessionId="other", agent="lonca:lead", cwd=str(broken))
            assert f.lead()["argv"][:2] == ["--resume", "newest"], broken
            write(sessionId="none", pid=0)
            old = f.session("broken", broken, "lonca:lead")   # the newest transcript whose folder name starts like this project's
            assert f.lead()["argv"][:2] == ["--resume", "newest"], broken
            old.unlink()
        record.write_text("[1]")
        assert f.lead()["argv"][:2] == ["--resume", "newest"]
        # a crash left the record behind and another claude got its pid: that one started after the record was written
        write(sessionId="newest", startedAt=now() - 3_600_000)
        assert f.lead()["argv"][:2] == ["--resume", "newest"]
        write(sessionId="newest")
    finally:
        running.kill()
        running.wait()
    assert f.lead()["argv"][:2] == ["--resume", "newest"]   # the process is gone
    write(sessionId="newest", pid=os.getpid())   # its pid went to another program
    assert f.lead()["argv"][:2] == ["--resume", "newest"]
    record.unlink()


def without_lead(f):
    """A session started without the lead agent: one line when it opens, `lonca doctor` lists it, `lonca lead --resume` makes it the lead."""
    def hint(cwd=f.repo, env={}, **event):
        event = {"hook_event_name": "SessionStart", "source": "resume", "session_id": "plain", "cwd": str(cwd), **event}
        r = subprocess.run([SRC / "bin/lead-hint"], cwd=f.home, env={**f.env, "CLAUDE_CODE_ENTRYPOINT": "cli", **env}, input=json.dumps(event),
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0 and not r.stderr, r
        return r.stdout
    commands = [h["command"] for g in json.loads((SRC / "hooks/hooks.json").read_bytes())["hooks"]["SessionStart"] for h in g["hooks"]]
    assert '"$HOME/lonca/bin/lead-hint"' in commands, commands
    for source in ("resume", "startup"):
        said = json.loads(hint(source=source))
        note = said["systemMessage"]
        assert note.endswith("lonca lead --resume plain") and "\n" not in note and said["hookSpecificOutput"]["additionalContext"] == note, said
        assert set(said) == {"systemMessage", "hookSpecificOutput"}, said   # nothing that could stop the session
    for silent in (dict(agent_type="lonca:lead"), dict(agent_type="lead"), dict(agent_type="lonca:implementer"), dict(agent_type="lonca:verifier"),
                   dict(source="clear"), dict(source="compact"), dict(cwd=f.home), dict(cwd=f.home / "gone"), dict(session_id=None, source=None),
                   dict(env={"LONCA_LANE": "shop-x"}), dict(env={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"}), dict(env={"LONCA": "0"})):
        assert hint(**silent) == "", silent
    # a lane's worktree is the project's too, but no place to lead from
    tree = f.home / ".herdr/worktrees/shop-api/fix-x"
    subprocess.run(["git", "-C", f.repo, "worktree", "add", "-q", tree], env=f.env, check=True)
    assert hint(cwd=tree) == ""
    r = subprocess.run([SRC / "bin/lead-hint"], env=f.env, input="not json", capture_output=True, text=True)
    assert (r.returncode, r.stdout, r.stderr) == (0, "", ""), r

    got = f.lead("--resume", "plain", cwd=f.repo)   # the command of the line, typed in another folder of the project
    assert got["argv"] == ["--resume", "plain", *LEAD] and got["cwd"] == str(f.root), got
    for other in ("other-2", "headless", "gone", "no-such", "../plain"):
        r = f.lonca("lead", "--resume", other, ok=False)
        assert other in r.stderr and not r.stdout, r
    f.session("in-tree", tree, None)
    f.session("in-tree-lane", tree, "lonca:implementer")
    f.session("own-checker", f.root, "reviewer")
    for other in ("in-tree", "in-tree-lane", "lane", "checker", "own-checker"):
        r = f.lonca("lead", "--resume", other, ok=False)
        assert other in r.stderr and "a lane's or a checker's" in r.stderr and not r.stdout, r
    f.session("own-agent", f.root, "designer")   # an agent Lonca does not know is the owner's own
    assert f.lead("--resume", "own-agent")["argv"][:2] == ["--resume", "own-agent"]
    f.lonca("lead", "--resume", "plain", "--new", ok=False)
    assert "Claude session" in f.lonca("lead", "--resume", "plain", ok=False, LONCA_LEAD_CMD="codex").stderr

    record = f.home / ".claude/sessions/1.json"
    listed = lambda: [line for line in subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); import lonca_doctor as d; d.lead_permissions_check()", SRC / "bin"],
                                                      env=f.env, capture_output=True, text=True, check=True).stdout.splitlines() if "lonca lead --resume" in line]
    args = [sys.executable, "-c", "import time; time.sleep(120)", "claude"]
    running, lane = subprocess.Popen(args, env=f.env), subprocess.Popen(args, env={**f.env, "LONCA_LANE": "shop-x"})
    try:
        def write(**fields):
            record.write_text(json.dumps({"pid": running.pid, "startedAt": int(time.time() * 1000), "entrypoint": "cli", "sessionId": "plain", "cwd": str(f.root), **fields}))
        write()
        assert len(listed()) == 1 and str(f.root) in listed()[0] and listed()[0].endswith("--resume plain"), listed()
        r = f.lonca("lead", "--resume", "plain", ok=False)
        assert "still open" in r.stderr and str(running.pid) in r.stderr and not r.stdout, r
        for other in (dict(agent="lonca:lead"), dict(agent="lonca:verifier"), dict(entrypoint="sdk-cli"), dict(cwd=str(f.home)), dict(cwd=str(tree)), dict(pid=os.getpid())):
            write(**other)
            assert not listed(), other
        if sys.platform == "linux":   # macOS shows no other process's environment; its lanes name an agent anyway
            write(pid=lane.pid)
            assert not listed()
        # another lead of the project is open: naming a session is the owner's choice, as --new is
        write(sessionId="fresh", agent="lonca:lead")
        assert f.lead("--resume", "plain")["argv"][:2] == ["--resume", "plain"]
    finally:
        for p in (running, lane):
            p.kill()
            p.wait()
        record.unlink()


def accounts(f):
    """An account switcher in front of claude (Omarchy's) sets CLAUDE_CONFIG_DIR only when claude starts."""
    second, state = f.base / "second", f.base / "active"
    folder = f.home / ".local/state/omarchy/agent-accounts/bin"
    folder.mkdir(parents=True)
    tools = f.base / "omarchy"
    tools.mkdir()
    real = f.base / "stubs/claude"
    scripts = {tools / "omarchy-agent-account-home": f"""#!/bin/sh
[ "$1" = claude ] || exit 1
[ -f '{state}' ] || exit 3
if [ -n "${{OMARCHY_AGENT_CLAUDE_HOME+x}}" ]; then printf %s "$OMARCHY_AGENT_CLAUDE_HOME"; else cat '{state}'; fi
""", folder / "claude": f"""#!/bin/sh
if [ -z "${{CLAUDE_CONFIG_DIR:-}}" ]; then
  home=$(omarchy-agent-account-home claude) || exit 1
  [ -z "$home" ] || export CLAUDE_CONFIG_DIR="$home"
fi
exec '{real}' "$@"
"""}
    for path, text in scripts.items():
        path.write_text(text)
        path.chmod(0o755)
    switched = dict(PATH=f"{folder}:{tools}:{f.env['PATH']}")
    source = f.session("second-lead", f.root, "lonca:lead")
    target = second / "projects" / source.parent.name / source.name
    target.parent.mkdir(parents=True)
    source.rename(target)

    state.write_text("")   # the main account
    got = f.lead(**switched)
    assert got["argv"][:2] == ["--resume", "newest"] and got["account"] is None, got
    state.write_text(str(second))
    got = f.lead(**switched)
    assert got["argv"][:2] == ["--resume", "second-lead"] and got["account"] == str(second), got
    # the printed command keeps the account of the session it names, whichever is active when it runs
    line = f.lonca("lead", "--print", **switched).stdout
    state.write_text("")
    later = json.loads(subprocess.run(["sh", "-c", line], env={**f.env, **switched}, capture_output=True, text=True, check=True).stdout)
    assert later["argv"][:2] == ["--resume", "second-lead"] and later["account"] == str(second), later
    line = f.lonca("lead", "--print", **switched).stdout
    state.write_text(str(second))
    later = json.loads(subprocess.run(["sh", "-c", line], env={**f.env, **switched}, capture_output=True, text=True, check=True).stdout)
    assert later["argv"][:2] == ["--resume", "newest"] and later["account"] is None, later
    # the still-open check looks at the same account
    running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "claude"])
    try:
        (second / "sessions").mkdir()
        (second / "sessions/1.json").write_text(json.dumps({"pid": running.pid, "sessionId": "second-lead", "startedAt": int(time.time() * 1000)}))
        assert "already open" in f.lonca("lead", ok=False, **switched).stderr
        assert f.lead(**switched, CLAUDE_CONFIG_DIR=str(f.home / ".claude"))["argv"][:2] == ["--resume", "newest"]
    finally:
        running.kill()
        running.wait()
    # a claude that comes before the switcher on PATH does not switch
    assert f.lead(PATH=f"{f.env['PATH']}:{folder}:{tools}")["argv"][:2] == ["--resume", "newest"]
    # an account without a lead starts one there, never the other account's
    state.write_text(str(f.base / "third"))
    got = f.lead(**switched)
    assert got["argv"] == LEAD and got["account"] == str(f.base / "third"), got
    state.unlink()
    r = f.lonca("lead", ok=False, **switched)
    assert "account" in r.stderr and "--new" in r.stderr and not r.stdout, r


def old_python(f):
    """Python before 3.11 reads the config without tomllib: only a plain top-level `true` turns the setting on."""
    code = ("import sys; sys.modules['tomllib'] = None; sys.path.insert(0, sys.argv[1]); import lonca_lead\n"
            "try: print(lonca_lead.skip_setting())\nexcept ValueError as e: print('refused', e)")
    for text, want in (("lead_skip_permissions = true  # mine\n", "True"), ("lead_skip_permissions = false\n", "False"), ("", "False"),
                       ("[other]\nlead_skip_permissions = true\n", "False"), ("  [[other]] # x\nlead_skip_permissions = true\n", "False"),
                       ('notes = """\nlead_skip_permissions = true\n"""\n', "refused"),
                       ("notes = \'\'\'\nlead_skip_permissions = true\n\'\'\'\n", "refused"),
                       ('# a """ comment\nlead_skip_permissions = true\n', "True"),
                       ("lead_skip_permissions = True\n", "refused"), ('lead_skip_permissions = "true"\n', "refused"),
                       ("lead_skip_permissions = false\nlead_skip_permissions = true\n", "refused")):
        f.config.write_text(text)
        got = subprocess.run([sys.executable, "-c", code, SRC / "bin"], env=f.env, capture_output=True, text=True, check=True).stdout
        assert got.startswith(want), (text, got)
    f.config.unlink()


def permissions(f):
    def skips(*args, **env):
        return SKIP in f.lead(*args, **env)["argv"]
    assert not skips() and skips("--skip-permissions") and not skips("--ask-permissions")
    f.config.write_text("lead_skip_permissions = true\n")
    assert skips() and skips("--new") and skips("--pick") and not skips("--ask-permissions")
    assert f.lead("--new", "--skip-permissions")["argv"] == [SKIP, *LEAD]
    f.config.write_text("lead_skip_permissions = false\n")
    assert not skips() and skips("--skip-permissions")
    f.lonca("lead", "--skip-permissions", "--ask-permissions", ok=False)
    for bad in ('lead_skip_permissions = "yes"\n', "lead_skip_permissions = 1\n", "lead_skip_permissions = \n"):
        f.config.write_text(bad)
        r = f.lonca("lead", ok=False)
        assert str(f.config) in r.stderr and not r.stdout, (bad, r)
        assert not skips("--ask-permissions")   # the flag decides: the setting is not read
    f.config.unlink()
    own = f"claude --agent lonca:lead {SKIP}"
    assert f.lead("--new", "--skip-permissions", LONCA_LEAD_CMD=own)["argv"].count(SKIP) == 1
    for own, named in ((own, SKIP), ("claude --permission-mode bypassPermissions", "bypassPermissions"), ("codex --yolo", "--yolo"),
                       ("codex --full-auto", "--full-auto"), ("codex --approve-for-me", "--approve-for-me"), ("codex -a never", "never"),
                       ("codex -anever", "-anever"), ("codex --ask-for-approval=never", "never"), ("codex -s danger-full-access", "danger-full-access"),
                       ("codex --sandbox=danger-full-access", "danger-full-access"), ('codex -c approval_policy="never"', "approval_policy"),
                       ("codex -c sandbox_mode=danger-full-access", "sandbox_mode")):
        r = f.lonca("lead", "--ask-permissions", ok=False, LONCA_LEAD_CMD=own)
        assert "LONCA_LEAD_CMD" in r.stderr and named in r.stderr, (own, r.stderr)
    asks = "codex -a on-request -s workspace-write"
    assert f.lead("--new", "--ask-permissions", cwd=f.repo, LONCA_LEAD_CMD=asks)["argv"] == asks.split()[1:]


def codex(f):
    env = dict(LONCA_LEAD_CMD="codex --disable apps")
    root_marker = ["-c", 'project_root_markers=[".lonca.toml"]']
    # Codex records no role: the owner picks the session, Lonca never guesses with --last
    said = f.lonca("lead", **env)
    assert "cannot tell" in said.stderr, said.stderr
    got = json.loads(said.stdout)
    assert got["program"] == "codex" and got["cwd"] == str(f.root) and got["window"] is None and got["deja"], got
    assert got["argv"] == ["resume", "--disable", "apps", *root_marker], got
    assert f.lead(cwd=f.repo, **env)["argv"] == ["resume", "--disable", "apps"]   # Codex finds a repo's root itself
    assert f.lead("--pick", cwd=f.repo, **env)["argv"] == ["resume", "--disable", "apps"]
    assert f.lead("--new", cwd=f.repo, **env)["argv"] == ["--disable", "apps"]
    assert f.lead("--new", "--skip-permissions", cwd=f.repo, **env)["argv"] == [CODEX_SKIP, "--disable", "apps"]


def refusals(f):
    outside = f.home / "elsewhere"
    outside.mkdir()
    r = f.lonca("lead", cwd=outside, ok=False)
    assert "lonca init" in r.stderr and len(r.stderr.splitlines()) == 1 and not r.stdout, r
    r = f.lonca("lead", ok=False, LONCA_LEAD_CMD="omp --x")
    assert "omp" in r.stderr and "--new" in r.stderr, r.stderr
    r = f.lonca("lead", ok=False, LONCA_LANE="shop-x")
    assert "lane" in r.stderr, r.stderr
    f.marker.write_text('name = "shop"\nclaude_context_window = 5\n')
    assert "claude_context_window" in f.lonca("lead", ok=False).stderr
    f.marker.write_text('name = "shop"\n')
    without = f.env["PATH"].split(":", 1)[1]
    if not shutil.which("claude", path=without):   # a machine may have the real one there
        assert "claude is not in PATH" in f.lonca("lead", ok=False, PATH=without).stderr
    assert " lead " in f.lonca("help").stdout and "--skip-permissions" in f.lonca("lead", "--help").stdout


def printed(f):
    line = f.lonca("lead", "--print").stdout
    got = json.loads(subprocess.run(["sh", "-c", line], cwd=f.home, env=f.env, capture_output=True, text=True, check=True).stdout)
    assert got == f.lead(), got


def herdr(f):
    """The Herdr action opens a new lead with the same command, the permission setting included."""
    fake = f.base / "herdr"
    fake.write_text(f"""#!{sys.executable}
import json, os, sys
if sys.argv[1:3] == ["notification", "show"]:
    print(json.dumps(sys.argv[3:]))
    sys.exit()
if sys.argv[1:3] == ["tab", "create"]:
    print(json.dumps({{"result": {{"root_pane": {{"pane_id": "p"}}}}}}))
else:
    os.chdir(json.loads(os.environ["HERDR_PLUGIN_CONTEXT_JSON"])["focused_pane_cwd"])
    os.execvp("sh", ["sh", "-c", " ".join(sys.argv[4:])])
""")
    fake.chmod(0o755)

    def action(folder, code=0, **env):
        r = subprocess.run(["sh", SRC / "herdr/lead.sh"], capture_output=True, text=True, env={
            **f.env, "HERDR_BIN_PATH": str(fake), "HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"focused_pane_cwd": str(folder)}), **env})
        assert r.returncode == code, (r.stdout, r.stderr)
        return json.loads(r.stdout)
    assert action(f.root) == f.lead("--new")
    f.config.write_text("lead_skip_permissions = true\n")
    assert action(f.root) == f.lead("--new") and SKIP in action(f.root)["argv"]
    assert action(f.repo, LONCA_LEAD_CMD="codex")["argv"] == [CODEX_SKIP]
    f.config.write_text("lead_skip_permissions = maybe\n")   # a refusal is shown: Herdr hides an action's stderr
    shown = action(f.root, code=1)
    assert shown[0] == "Lonca: no lead started" and shown[1] == "--body" and str(f.config) in shown[2], shown
    f.config.write_text("lead_skip_permissions = true\n")
    outside = action(f.home / "elsewhere")   # not a lead of a project: the setting does not reach it
    assert outside["argv"][0] == "--settings" and SKIP not in outside["argv"], outside
    f.config.unlink()


if __name__ == "__main__":
    lead_shell()
    with tempfile.TemporaryDirectory() as folder:
        fixture = Fixture(Path(folder).resolve())
        for check in (sessions, already_open, without_lead, accounts, old_python, permissions, codex, refusals, printed, herdr):
            check(fixture)
            print(f"{check.__name__}: ok")
    print("lonca lead passed")
