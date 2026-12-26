#!/usr/bin/env python3
"""What each role loads before it does any work, in characters, against a budget (throwaway HOME, no transcripts).

`start` is in the context when the role starts: the rules, its agent file, the skill and agent descriptions, the hook
output, the lane prompt. `always` adds what its instructions make it read on every job. Tokens are about characters / 4.
Over budget: move detail to a file that is read on demand, or raise BUDGET here in the same PR and say why.
The memory index is the owner's own text and is not counted.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
STANDARDS = ("standards/engineering.md", "standards/signal.md")
READS = {   # what the role's own text tells it to read on every job
    "lead": ("skills/orchestrate/SKILL.md", *STANDARDS),
    "implementer": (*STANDARDS, "skills/pr/SKILL.md"),
    "reviewer": STANDARDS,
    "verifier": (*STANDARDS, "skills/verify/SKILL.md", "skills/perf-check/SKILL.md"),
    "security-auditor": ("skills/security-check/SKILL.md", "skills/fp-check/SKILL.md"),
    "codex lane": (),
    "omp lane": (),
}
BUDGET = {   # role: (start, always), the size on 2026-12-26 plus about 10%
    "orchestrate references": (0, 24900),   # read on demand, some on most lead turns: may not grow unnoticed
    "lead": (17400, 47300),
    "implementer": (21300, 34700),
    "reviewer": (20900, 28600),
    "verifier": (20600, 36000),
    "security-auditor": (20600, 32800),
    "codex lane": (13000, 13000),
    "omp lane": (13000, 13000),
}


# this Python first: a version manager's shim may refuse a HOME it does not know
PATH = os.pathsep.join((os.path.dirname(os.path.realpath(sys.executable)), os.environ["PATH"]))


def front(path):
    """(description, body) of a Markdown file with frontmatter."""
    _, head, body = path.read_text(encoding="utf-8").split("---\n", 2)
    return re.search(r"^description: (.+)$", head, re.M).group(1), body


def hook_output(home, project):
    """What the plugin's SessionStart and UserPromptSubmit hooks print in a fresh project."""
    env = {"HOME": str(home), "PATH": PATH, "CLAUDE_ENV_FILE": str(home / "env"),
           "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".local/state")}
    event = json.dumps({"cwd": str(project), "session_id": "size", "source": "startup", "agent_type": "lonca:lead"})
    text = ""
    for groups in json.loads((SRC / "hooks/hooks.json").read_text())["hooks"].values():
        for hook in (h for group in groups for h in group["hooks"]):
            if "session-scope" not in hook["command"]:   # prints nothing, and would move this process to another scope
                text += subprocess.run(hook["command"], shell=True, cwd=project, env=env, input=event,
                                       capture_output=True, text=True).stdout
    return text


def lane_prompt(home, project):
    """The prompt `bin/lane` builds for a writer lane with a task and a lead: its own lines, run by sh."""
    source = (SRC / "bin/lane").read_text(encoding="utf-8")
    built = source[source.index('prompt="Read ~/lonca/AGENTS.md'):source.index("# One shell word for a value")]
    lead = re.search(r'^ *prompt="\$prompt Talk to your lead.*$', source, re.M).group(0)
    brief = home / "run/size.brief.md"
    brief.parent.mkdir()
    brief.write_text("Task: shop#1\n")
    setup = f"set -eu; resume=0 ro=0 headless=0 lease= branch=feat/size HC_TERMINAL_ID=t1 brief='{brief}' " \
            f"result='{home}/run/size.result.md' repo='{project}' proot='{project}'\n"
    run = subprocess.run(["sh", "-c", f'{setup}{built}\n{lead}\nprintf %s "$prompt"'], capture_output=True, text=True,
                         env={"HOME": str(home), "PATH": PATH})
    assert run.returncode == 0 and "lane-done" in run.stdout and "shop#1" in run.stdout, run
    return run.stdout


def measure():
    size = lambda name: len((SRC / name).read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        home, project = Path(tmp), Path(tmp) / "shop"
        project.mkdir()
        (project / ".lonca.toml").write_text('board = "files"\n')
        (home / "lonca").symlink_to(SRC)
        hooks, prompt = len(hook_output(home, project)), len(lane_prompt(home, project))
    listing = sum(len(front(path)[0]) for path in [*SRC.glob("skills/*/SKILL.md"), *SRC.glob("agents/*.md")])
    references = sum(len(path.read_text(encoding="utf-8")) for path in SRC.glob("skills/orchestrate/references/*.md"))
    rows = {"orchestrate references": ({"on demand": references}, 0, references)}
    for role, reads in READS.items():
        parts = {"AGENTS.md": size("AGENTS.md")}
        if not role.endswith(" lane"):   # only Claude loads the plugin
            parts.update({"agent file": len(front(SRC / f"agents/{role}.md")[1]), "descriptions": listing, "hooks": hooks})
        if role != "lead":
            parts["lane prompt"] = prompt
        start = sum(parts.values())
        rows[role] = (parts, start, start + sum(map(size, reads)))
    return rows


def main():
    failed = []
    for role, (parts, start, always) in measure().items():
        budget = BUDGET[role]
        print(f"{role}: start {start} (~{start // 4} tokens, budget {budget[0]}), always {always} "
              f"(~{always // 4} tokens, budget {budget[1]}): " + ", ".join(f"{k} {v}" for k, v in parts.items()))
        failed += [f"{role}: {what} is {got} characters, budget {most}"
                   for what, got, most in (("start", start, budget[0]), ("always", always, budget[1])) if got > most]
    if failed:
        sys.exit("context-size: over budget\n  " + "\n  ".join(failed) +
                 "\nMove detail to a file read on demand, or raise BUDGET in .github/context-size.py and say why in the PR.")
    print("context-size: ok")


if __name__ == "__main__":
    main()
