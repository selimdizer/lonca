"""The one parser for a lane agent spec (`claude:<role>[:<model>]`, `codex:<model>[:<effort>]`, `omp:<provider/model>`, ...), used by `lane`
and `lane-pause` (the handoff). `python3 lonca_agent.py <spec> [<project folder>]` exits 2 with the reason when the spec is not valid."""
import re
import sys
from pathlib import Path

KINDS = ("claude", "codex", "omp", "opencode", "copilot", "agy", "pi", "grok")
SAFE = re.compile(r"[A-Za-z0-9._:/@+=\[\]-]+")   # no space, quote, `$`, backtick or glob character `*?`: the spec goes into a launch command


def plugin_roles():
    return sorted(p.stem for p in (Path(__file__).resolve().parent.parent / "agents").glob("*.md"))


def claude_name(role, plugin_on, repo=None):
    """The name `claude --agent` gets (`lonca-project --claude-agent` prints it): the project's own `.claude/agents/<role>.md` wins (the
    bare name, as Claude runs it), else `lonca:<role>` for a plugin role while the plugin is on, else the bare role. One rule, so the
    parser and the launch agree."""
    if repo and (Path(repo) / ".claude/agents" / f"{role}.md").is_file():
        return role
    return f"lonca:{role}" if plugin_on and role in plugin_roles() else role


def roles(repo=None):
    """The roles a lane can start: the plugin's agents and the project's own `.claude/agents/<role>.md`; the lead is not a lane role."""
    return sorted((set(plugin_roles()) | ({p.stem for p in (Path(repo) / ".claude/agents").glob("*.md")} if repo else set())) - {"lead"})


def parse(spec, repo=None):
    """(kind, parts) for a valid spec; ValueError with the reason otherwise. `repo`: the project folder whose own agents count too."""
    kind, _, rest = str(spec).partition(":")
    if kind not in KINDS:
        raise ValueError(f"unknown agent '{spec}' (kinds: {' '.join(KINDS)})")
    if not rest or not SAFE.fullmatch(rest):
        raise ValueError(f"bad agent spec '{spec}': after '{kind}:' use letters, digits and . _ : / @ + = [ ] - only")
    parts = rest.split(":")
    if "" in parts:
        raise ValueError(f"bad agent spec '{spec}': empty part")
    if kind == "claude":
        if len(parts) > 2 or parts[0] not in roles(repo):
            raise ValueError(f"unknown Claude role in '{spec}' (roles: {' '.join(roles(repo))}; claude:<role>[:<model>])")
    elif kind == "codex" and len(parts) > 2:
        raise ValueError(f"bad agent spec '{spec}': codex:<model>[:<effort>]")
    return kind, parts


if __name__ == "__main__":
    try:
        parse(sys.argv[1] if len(sys.argv) in (2, 3) else "", sys.argv[2] if len(sys.argv) == 3 else None)
    except ValueError as e:
        sys.exit(f"lane: {e}")
