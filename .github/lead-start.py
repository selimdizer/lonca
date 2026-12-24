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
                      deja=os.environ.get("DEJA_POLICY_FILE"), window=os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))))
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
        keep = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "LONCA", "HERDR", "DEJA", "XDG_"))}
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
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records) + "not json\n")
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
    running = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)", "claude"])
    try:
        record.write_text(json.dumps({"pid": running.pid, "sessionId": "newest"}))
        r = f.lonca("lead", ok=False)
        assert "already open" in r.stderr and str(running.pid) in r.stderr and "--new" in r.stderr and not r.stdout, r
        assert f.lead("--new")["argv"] == LEAD
    finally:
        running.kill()
        running.wait()
    assert f.lead()["argv"][:2] == ["--resume", "newest"]   # a record a crash left behind
    record.write_text(json.dumps({"pid": os.getpid(), "sessionId": "newest"}))   # its pid went to another program
    assert f.lead()["argv"][:2] == ["--resume", "newest"]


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
    for own, named in ((own, SKIP), ("claude --permission-mode bypassPermissions", "bypassPermissions"), ("codex --yolo", "--yolo")):
        r = f.lonca("lead", "--ask-permissions", ok=False, LONCA_LEAD_CMD=own)
        assert "LONCA_LEAD_CMD" in r.stderr and named in r.stderr, (own, r.stderr)


def codex(f):
    env = dict(LONCA_LEAD_CMD="codex --disable apps")
    root_marker = ["-c", 'project_root_markers=[".lonca.toml"]']
    got = f.lead(**env)
    assert got["program"] == "codex" and got["cwd"] == str(f.root) and got["window"] is None and got["deja"], got
    assert got["argv"] == ["resume", "--last", "--disable", "apps", *root_marker], got
    assert f.lead(cwd=f.repo, **env)["argv"] == ["resume", "--last", "--disable", "apps"]   # Codex finds a repo's root itself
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
if sys.argv[1:3] == ["tab", "create"]:
    print(json.dumps({{"result": {{"root_pane": {{"pane_id": "p"}}}}}}))
else:
    os.chdir(json.loads(os.environ["HERDR_PLUGIN_CONTEXT_JSON"])["focused_pane_cwd"])
    os.execvp("sh", ["sh", "-c", " ".join(sys.argv[4:])])
""")
    fake.chmod(0o755)

    def action(folder, **env):
        r = subprocess.run(["sh", SRC / "herdr/lead.sh"], capture_output=True, text=True, env={
            **f.env, "HERDR_BIN_PATH": str(fake), "HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"focused_pane_cwd": str(folder)}), **env})
        assert r.returncode == 0, (r.stdout, r.stderr)
        return json.loads(r.stdout)
    assert action(f.root) == f.lead("--new")
    f.config.write_text("lead_skip_permissions = true\n")
    assert action(f.root) == f.lead("--new") and SKIP in action(f.root)["argv"]
    assert action(f.repo, LONCA_LEAD_CMD="codex")["argv"] == [CODEX_SKIP]
    outside = action(f.home / "elsewhere")   # not a lead of a project: the setting does not reach it
    assert outside["argv"][0] == "--settings" and SKIP not in outside["argv"], outside
    f.config.unlink()


if __name__ == "__main__":
    lead_shell()
    with tempfile.TemporaryDirectory() as folder:
        fixture = Fixture(Path(folder).resolve())
        for check in (sessions, already_open, permissions, codex, refusals, printed, herdr):
            check(fixture)
            print(f"{check.__name__}: ok")
    print("lonca lead passed")
