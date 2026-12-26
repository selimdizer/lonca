"""The one parser for a lane agent spec (`claude:<role>[:<model>[:<effort>]]`, `codex:<model>[:<effort>]`, `omp:<provider/model>`, ...), used by `lane`
and `lane-pause` (the handoff). `python3 lonca_agent.py <spec> [<project folder>]` exits 2 with the reason when the spec is not valid.

It also reads the project marker's routing: `allowed_providers` (client work: no lane spec may spend quota on another provider)
and `[routing] <role> = ["<spec>", ...]`, the specs a lead tries in order for that role, so one provider's limit moves the lane on.
`python3 lonca_agent.py --provider <spec> [<project folder>]` prints the provider a spec spends quota on and checks it against
the project; `--helper <provider/model> [<project folder>]` does the same for a lane's helper models (`lane --slow/--smol`);
`--allowed <project folder>` prints the project's allowed providers (nothing when it restricts nothing)."""
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

KINDS = ("claude", "claude-api", "codex", "omp", "opencode", "copilot", "agy", "pi", "grok")
SAFE = re.compile(r"[A-Za-z0-9._:/@+=\[\]-]+")   # no space, quote, `$`, backtick or glob character `*?`: the spec goes into a launch command
# The provider a harness logs into and spends its quota on. omp, opencode and pi name the provider in the spec itself.
KIND_PROVIDER = {"claude": "anthropic", "claude-api": "anthropic", "codex": "openai", "copilot": "github-copilot", "agy": "google", "grok": "x-ai"}
CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh")   # `claude --effort` also knows max: routing.md rules it out
PROVIDER = re.compile(r"[A-Za-z0-9._-]+")


def plugin_roles():
    return sorted(p.stem for p in (Path(__file__).resolve().parent.parent / "agents").glob("*.md"))


def claude_name(role, plugin_on, repo=None):
    """The name `claude --agent` gets (`lonca-project --claude-agent` prints it): the project's own `.claude/agents/<role>.md` wins (the
    bare name, as Claude runs it), else `lonca:<role>` for a plugin role while the plugin is on, else the bare role. One rule, so the
    parser and the launch agree."""
    if repo and (Path(repo) / ".claude/agents" / f"{role}.md").is_file():
        return role
    return f"lonca:{role}" if plugin_on and role in plugin_roles() else role


def check_effort(effort, where):
    if effort not in CLAUDE_EFFORTS:
        raise ValueError(f"{where}: effort '{effort}' is not one of {' '.join(CLAUDE_EFFORTS)}")


def role_effort(name, repo):
    """The `effort:` in the frontmatter of the agent file `name` (from claude_name) stands for, or None. A `claude --agent`
    session does not apply that key and runs at Claude's default effort, so every launcher passes it as `--effort`."""
    folder = Path(__file__).resolve().parent.parent / "agents" if name.startswith("lonca:") else Path(repo) / ".claude/agents"
    path = folder / f"{name.split(':')[-1]}.md"
    try:
        lines = path.read_text(errors="replace").splitlines()
    except FileNotFoundError:   # the plugin is off and the project has no such agent
        return None
    except OSError as e:
        raise ValueError(f"cannot read {path}: {e.strerror or e}")
    if not lines or lines[0].rstrip() != "---":
        return None
    value = None
    for line in lines[1:]:
        if line.rstrip() == "---":
            break
        m = re.match(r"""(?:effort|'effort'|"effort")\s*:\s*(.*?)\s*(?:#.*)?$""", line)
        if m:
            if value is not None:
                raise ValueError(f"{path}: duplicate effort key")
            value = m.group(1)
    if not value:
        return None
    effort = value.strip("\"'")
    check_effort(effort, path)
    return effort


def roles(repo=None):
    """The roles a lane can start: the plugin's agents and the project's own `.claude/agents/<role>.md`; the lead is not a lane role."""
    return sorted((set(plugin_roles()) | ({p.stem for p in (Path(repo) / ".claude/agents").glob("*.md")} if repo else set())) - {"lead"})


def provider(spec):
    """The provider `spec` spends quota on (for the project's `allowed_providers`): the harness's own provider for claude, codex,
    copilot, agy and grok, the provider part of `<provider>/<model>` for omp, opencode and pi. None when the spec names none."""
    kind, _, rest = str(spec).partition(":")
    if kind in KIND_PROVIDER:
        return KIND_PROVIDER[kind]
    head = rest.split(":", 1)[0]
    return head.split("/", 1)[0] if kind in ("omp", "opencode", "pi") and "/" in head else None


def marker(start):
    """The project marker above a folder, found by `lonca-project --marker` (one lookup rule: a lane worktree counts as its main
    repo). None outside a project; ValueError when a marker is there but cannot be read."""
    script = Path(__file__).resolve().with_name("lonca-project")
    try:
        p = subprocess.run([sys.executable, str(script), "--marker", os.path.realpath(start)],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError(f"cannot look up the project of {start}: {e}")
    if p.returncode == 0 and p.stdout.strip():
        return Path(p.stdout.strip())
    if p.returncode == 3:   # no marker in any parent: outside Lonca
        return None
    raise ValueError((p.stderr or p.stdout).strip() or f"lonca-project --marker exited {p.returncode}")


def table(path):
    """The marker's TOML. A marker is a whole project file, so Python < 3.11 skips every key and table Lonca does not read
    here and reads only `allowed_providers = [...]` and one-line `[routing] <role> = [...]` entries. Fail closed: a line that
    mentions either key in any form this reader cannot parse stops the read instead of being skipped as absent."""
    try:
        import tomllib
    except ImportError:
        def simple(what):
            raise ValueError(f"{path}: {what}: use Python 3.11+ or the simple form allowed_providers = [\"...\"] / "
                             f"[routing] role = [\"...\"]")
        data, section = {}, None
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError as e:
            raise ValueError(f"cannot read {path}: {e}")
        for line in lines:
            s = line.split("#", 1)[0].strip()
            if not s:
                continue
            if s.startswith("["):
                if "allowed_providers" in s or "\\" in s:   # a table of that name, or an escaped (hidden) spelling of a header
                    simple(f"this Python (< 3.11) reads no table header {s} that may be allowed_providers")
                if s == "[routing]":
                    section = "routing"
                elif "routing" in s:
                    simple(f"this Python (< 3.11) reads no header but the exact [routing], not {s}")
                else:
                    section = "other"   # any table: a key in it is not a top-level setting
                continue
            m = re.fullmatch(r"([A-Za-z_][\w-]*)\s*=\s*(.*)", s)
            key = m[1] if m else s.split("=", 1)[0].strip()
            if "routing" in key:
                simple(f"this Python (< 3.11) reads no {key!r} routing form")
            if section is None and re.search(r"[\"'\\]", key):   # a quoted or escaped top-level key may spell allowed_providers
                simple(f"this Python (< 3.11) reads no quoted or escaped top-level key {key!r}")
            if "allowed_providers" in key:
                if key != "allowed_providers" or section is not None or m is None:
                    simple(f"this Python (< 3.11) reads only a top-level allowed_providers = [\"...\"] line, not {key!r}")
                try:
                    value = ast.literal_eval(m[2])
                except (SyntaxError, ValueError):
                    value = None
                if not isinstance(value, list):
                    simple("allowed_providers must be one one-line [\"provider\", ...] list on this Python (< 3.11)")
                data[key] = value
            elif section == "routing":
                value = None
                if m and m[2].startswith("["):
                    try:
                        value = ast.literal_eval(m[2])
                    except (SyntaxError, ValueError):
                        value = None
                if not isinstance(value, list):
                    simple(f"[routing] {key} must be one one-line [\"spec\", ...] entry on this Python (< 3.11)")
                data.setdefault("routing", {})[key] = value
        return data
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"cannot read {path}: {e}")


def allowed(repo):
    """The project's `allowed_providers` (client work: no spec may spend quota anywhere else), or None when it sets none.
    A list Lonca cannot read is an error, never "every provider allowed"."""
    path = marker(repo) if repo else None
    if path is None:
        return None
    value = table(path).get("allowed_providers")
    if value is None:
        return None
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and PROVIDER.fullmatch(v) for v in value):
        raise ValueError(f"{path}: allowed_providers must be a nonempty list of provider names (letters, digits, . _ -)")
    return value


def routing(repo):
    """The project's (allowed_providers, {role: [spec, ...]}) routing: each role lists the lane specs a lead tries in order. Every
    spec must start a lane; one whose provider the project does not allow stays listed (`lonca doctor` says so) and `lane`
    refuses it. (None, {}) outside a project."""
    path = marker(repo)
    if path is None:
        return None, {}
    permitted = allowed(repo)
    routes = table(path).get("routing", {})
    if not isinstance(routes, dict):
        raise ValueError(f"{path}: [routing] must be a table of role = [spec, ...]")
    known = roles(repo)
    for role, specs in routes.items():
        if role not in known:
            raise ValueError(f"{path}: [routing] {role} is not a lane role (roles: {' '.join(known)})")
        if not isinstance(specs, list) or not specs or not all(isinstance(s, str) for s in specs):
            raise ValueError(f"{path}: [routing] {role} must be a nonempty list of lane specs")
        for spec in specs:
            try:
                parse(spec, repo, check_allowed=False)   # kind, role and form: a fallback must start a lane too
            except ValueError as e:
                raise ValueError(f"{path}: [routing] {role}: {e}")
    return permitted, routes


def parse(spec, repo=None, check_allowed=True):
    """(kind, parts) for a valid spec; ValueError with the reason otherwise. `repo`: the project folder whose own agents count
    too, and whose `allowed_providers` the spec must pass (`check_allowed=False`: read the spec's form only, as `routing` does)."""
    kind, _, rest = str(spec).partition(":")
    if kind not in KINDS:
        raise ValueError(f"unknown agent '{spec}' (kinds: {' '.join(KINDS)})")
    if not rest or not SAFE.fullmatch(rest):
        raise ValueError(f"bad agent spec '{spec}': after '{kind}:' use letters, digits and . _ : / @ + = [ ] - only")
    parts = rest.split(":")
    claude = kind in ("claude", "claude-api")   # claude-api: the same roles, run headless on the project's API key
    # `claude:<role>::<effort>`: the empty model keeps the role's own
    if "" in (parts[:1] + parts[2:] if claude and len(parts) == 3 else parts):
        raise ValueError(f"bad agent spec '{spec}': empty part")
    if claude:
        if len(parts) > 3 or parts[0] not in roles(repo):
            raise ValueError(f"unknown Claude role in '{spec}' (roles: {' '.join(roles(repo))}; {kind}:<role>[:<model>[:<effort>]])")
        if len(parts) == 3:
            check_effort(parts[2], f"bad agent spec '{spec}'")
    elif kind == "codex" and len(parts) > 2:
        raise ValueError(f"bad agent spec '{spec}': codex:<model>[:<effort>]")
    permitted = allowed(repo) if repo and check_allowed else None
    if permitted is not None and provider(spec) not in permitted:
        raise ValueError(f"bad agent spec '{spec}': provider {provider(spec) or 'unknown'} is not allowed in this project "
                         f"(allowed_providers: {' '.join(permitted)})")
    return kind, parts


def helper(spec, repo=None):
    """A lane helper model (`lane --slow`, `--smol`): always `provider/model`, never a bare model, so its provider can be checked
    against the project's `allowed_providers` (a client project's helpers stay where the code may go). Prints the provider."""
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._:/@+=\[\]-]+", str(spec)):
        raise ValueError(f"bad helper model '{spec}': use <provider>/<model>")
    name = str(spec).split("/", 1)[0]
    permitted = allowed(repo) if repo else None
    if permitted is not None and name not in permitted:
        raise ValueError(f"bad helper model '{spec}': provider {name} is not allowed in this project (allowed_providers: {' '.join(permitted)})")
    return name


if __name__ == "__main__":
    args = sys.argv[1:]
    mode = args[0] if args and args[0] in ("--provider", "--helper", "--allowed") else None
    try:
        if mode == "--allowed":   # the project's allowed_providers, one per line; nothing when it restricts nothing
            if len(args) != 2:
                sys.exit("usage: lonca_agent.py --allowed <project folder>")
            for name in allowed(args[1]) or []:
                print(name)
        elif mode:
            if len(args) not in (2, 3):
                sys.exit(f"usage: lonca_agent.py {mode} <value> [<project folder>]")
            spec, repo = args[1], args[2] if len(args) == 3 else None
            if mode == "--provider":
                parse(spec, repo)
            print(helper(spec, repo) if mode == "--helper" else provider(spec))
        elif len(args) == 2:
            parse(args[0], args[1])
        elif len(args) == 1:
            parse(args[0])
        else:
            parse("")
    except ValueError as e:
        sys.exit(str(e) if mode else f"lane: {e}")
