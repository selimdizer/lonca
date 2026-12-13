"""The one parser for a lane agent spec (`claude:<role>[:<model>]`, `codex:<model>[:<effort>]`, `omp:<provider/model>`, ...), used by `lane`
and `lane-pause` (the handoff). `python3 lonca_agent.py <spec>` exits 2 with the reason when the spec is not valid."""
import re
import sys
from pathlib import Path

KINDS = ("claude", "codex", "omp", "opencode", "copilot", "agy", "pi", "grok")
SAFE = re.compile(r"[A-Za-z0-9._:/@+=\[\]-]+")   # no space, quote, `$`, backtick or glob character `*?`: the spec goes into a launch command


def roles():
    """The lane roles: the agent files of the plugin (the lead is not a lane)."""
    return sorted(p.stem for p in (Path(__file__).resolve().parent.parent / "agents").glob("*.md") if p.stem != "lead")


def parse(spec):
    """(kind, parts) for a valid spec; ValueError with the reason otherwise."""
    kind, _, rest = str(spec).partition(":")
    if kind not in KINDS:
        raise ValueError(f"unknown agent '{spec}' (kinds: {' '.join(KINDS)})")
    if not rest or not SAFE.fullmatch(rest):
        raise ValueError(f"bad agent spec '{spec}': after '{kind}:' use letters, digits and . _ : / @ + = [ ] - only")
    parts = rest.split(":")
    if "" in parts:
        raise ValueError(f"bad agent spec '{spec}': empty part")
    if kind == "claude":
        if len(parts) > 2 or parts[0] not in roles():
            raise ValueError(f"unknown Claude role in '{spec}' (roles: {' '.join(roles())}; claude:<role>[:<model>])")
    elif kind == "codex" and len(parts) > 2:
        raise ValueError(f"bad agent spec '{spec}': codex:<model>[:<effort>]")
    return kind, parts


if __name__ == "__main__":
    try:
        parse(sys.argv[1] if len(sys.argv) == 2 else "")
    except ValueError as e:
        sys.exit(f"lane: {e}")
