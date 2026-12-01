#!/usr/bin/env python3
"""Merge guard, two layers with different jobs. Any error, timeout or unreadable payload denies (exit 1).

merge-check.py <gh args...>   STRICT, for the gh shim. The shim sees the argv the shell already parsed, so this judges
                              the call itself: `pr merge`, an `api` path ending in /merge or /merges (any spelling),
                              a graphql payload naming a merge mutation, also through a gh alias. Exit 1 = deny.
merge-check.py --command      CRUDE, for the PreToolUse hook, on a shell command from stdin. It catches what bypasses
                              the shim (a path-qualified gh, sh -c, pipes, here-docs, wrappers) by text: any command
                              that names gh and a merge is denied, unless it is a pure message (`hc send ...`) or one
                              plain gh call whose parsed argv is no merge (a body/comment that only says "merge").

Out of scope in both: curl with the token, a script written to a file, an obfuscated gh path or word.
"""
import json, os, re, shlex, stat, subprocess, sys
from urllib.parse import unquote

HERE = os.path.dirname(os.path.realpath(__file__))
MAX_COMMAND = 100_000   # bytes of shell text the hook reads; more is denied, so cost stays linear and small
MERGE_PATH = re.compile(r"/merges?(?:[/?#]|$)")
MUTATION = re.compile(r"mergePullRequest|mergeBranch|enablePullRequestAutoMerge|enqueuePullRequest", re.I)
def aliases():
    """gh's alias table. The config file is read first so a call without aliases starts no process."""
    d = os.environ.get("GH_CONFIG_DIR") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "gh")
    try:
        text = open(os.path.join(d, "config.yml")).read()
    except FileNotFoundError:
        return {}
    if "aliases" not in text:   # any layout (flow style, comments, blank lines): gh alias list parses it
        return {}
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if os.path.realpath(p) != HERE)
    out = subprocess.run(["gh", "alias", "list"], env=dict(os.environ, PATH=path), capture_output=True, text=True,
                         timeout=10, check=True).stdout   # an error propagates: deny
    return {k: v.strip() for k, _, v in (l.partition(":") for l in out.splitlines()) if v}


def payload(args):
    """Text a graphql call sends: every argument, plus the files `key=@file` and `--input file` name."""
    parts, i = list(args), 0
    while i < len(args):
        a = args[i]
        src = a.partition("=@")[2] if "=@" in a else None
        if a == "--input" and i + 1 < len(args):
            src = args[i + 1]
        elif a.startswith("--input="):
            src = a[8:]
        if src is not None:
            if src == "-" or src.startswith(("/dev/", "/proc/")):
                raise ValueError("graphql payload on stdin cannot be read")
            src = os.path.expanduser(src)
            if not stat.S_ISREG(os.stat(src).st_mode):   # a FIFO could show the shim one text and gh another
                raise ValueError("graphql payload is not a regular file")
            parts.append(open(src, errors="replace").read())
        i += 1
    return re.sub(r"\\u00([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), "\n".join(parts))   # a JSON-escaped name


def merges(args):
    """True when this gh argv merges a PR (or cannot be shown not to). No model of gh's options: an option can take
    a value or not, and guessing wrong shifts the parse, so a `pr` token followed anywhere by a `merge` token denies.
    shortcut: a rare false positive (`gh pr view merge`, a branch named merge); never a bypass."""
    if "pr" in args and "merge" in args[args.index("pr") + 1:]:
        return True
    if not any(a in ("pr", "api") for a in args):
        table = aliases()
        for i, a in enumerate(args):
            if a in table:
                exp, rest = table[a], args[i + 1:]
                if exp.startswith("!"):   # a shell alias is a shell command
                    return command_merges(exp[1:] + " " + " ".join(shlex.quote(r) for r in rest))
                first = shlex.split(exp)
                if not first or first[0] in table or merges(first + rest):   # an alias of an alias is not followed: deny
                    return True
    if "api" not in args:
        return False
    # an endpoint is never `key=value`: a -f/-F field (a body saying ".../merge") is data, not a path
    if any(MERGE_PATH.search("/" + unquote(a)) for a in args if not re.match(r"[\w.\[\]-]+=", a)):
        return True
    if any(re.search(r"graphql", a) for a in args):
        return bool(MUTATION.search(payload(args)))
    return False


# ---- the crude text layer -------------------------------------------------------------------------------------

def heredoc_lines(cmd):
    """(command line, its here-doc body lines) pairs. A delimiter is the word right after a `<<` token, so `<<` in
    quotes, in a comment or written `\\<<` opens nothing (stricter: those lines are judged as commands)."""
    out, pending, body = [], [], []
    for line in cmd.split("\n"):
        if pending:
            if line.strip() in pending[0]:
                pending.pop(0)
            else:
                body.append(line)
            continue
        body = []
        out.append((line, body))
        try:
            lex = shlex.shlex(line, posix=True, punctuation_chars=True)
            lex.whitespace_split, lex.commenters = True, "#"
            toks = list(lex)
        except ValueError:
            continue
        pending = [{t, t.lstrip("-")} for prev, t in zip(toks, toks[1:]) if prev == "<<"]
    return out


def words(line):
    """The line's shell words, or None when it is more than one plain command (operators) or unparsable."""
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split, lex.commenters = True, ""
    out = []
    for t in lex:
        if re.fullmatch(r"[<>&]+", t) and re.search(r"[<>]", t):
            continue   # a redirection: its target is a harmless extra word
        if re.fullmatch(r"[;|()&]+", t):
            return None
        out.append(t)
    return out


AGENTS = {"claude-code", "claude", "codex", "omp", "opencode", "copilot", "pi", "grok", "antigravity"}


def reads_agent(terminal):
    """`hc send` types its text and presses Enter: only a terminal that runs a coding agent treats it as a message."""
    if not terminal:
        return False
    out = subprocess.run(["hc", "get", terminal, "--json"], capture_output=True, text=True, timeout=5, check=True).stdout
    d = json.loads(out)
    return (d.get("agent") or (d.get("status") or {}).get("app")) in AGENTS


def exempt(line):
    """A candidate line that is data for another agent or GitHub, never run as a merge."""
    if re.search(r"[$`]|<\(|>\(", line):
        return False
    try:
        w = words(line)
    except ValueError:
        return False
    if not w:
        return False
    if w[0] == "hc" and w[1:2] == ["send"]:
        return reads_agent(next((t for t in w[2:] if not t.startswith("-")), ""))
    return os.path.basename(w[0]) == "gh" and not merges(w[1:])


def candidate(text, has_gh):
    """Does this text name a merge? Needs a gh somewhere in the command: `git merge` and grep stay free."""
    if not has_gh:
        return False
    text = unquote(text)
    if MUTATION.search(text) or re.search(r"/merges?(?![\w-])", text):
        return True
    if "graphql" in text and re.search(r"--input|=@", text):   # a payload from a file or stdin: judge the call
        return True
    state = 0   # gh, then pr, then merge, in this order anywhere in the line
    for t in re.findall(r"[\w./{}@=-]+", text):
        t = os.path.basename(t)
        if state == 0 and t == "gh":
            state = 1
        elif state == 1 and t == "pr":
            state = 2
        elif state == 2 and t == "merge":
            return True
    return False


def command_merges(cmd):
    if len(cmd) > MAX_COMMAND:
        return True
    cmd = cmd.replace("\\\n", " ")
    has_gh = any(os.path.basename(t) == "gh" for t in re.findall(r"[\w./-]+", cmd))
    for line, body in heredoc_lines(cmd):
        if candidate(line, has_gh) or any(candidate(b, has_gh) for b in body):
            if not exempt(line):
                return True
    return False


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--command"]:
            deny = command_merges(sys.stdin.buffer.read().decode("utf-8", "replace"))
        else:
            deny = merges(sys.argv[1:])
    except BaseException:   # fail closed: a parser error, timeout or unreadable payload is a denial
        deny = True
    sys.exit(1 if deny else 0)
