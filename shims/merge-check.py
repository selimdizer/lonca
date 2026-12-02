#!/usr/bin/env python3
"""merge-check.py <gh args...>: exit 1 when this gh call merges a PR, or cannot be shown not to. For the gh shim.

The shim sees the argv the shell already parsed, so this is the one exact layer: no model of gh's options (a wrong
guess shifts the parse), only tokens. Denied: a `pr` token followed anywhere by `merge`; with `api`, any argument
carrying a /merge or /merges path (any spelling: full URL, query, fragment, %2F); a graphql payload naming a merge
mutation; a payload that is stdin, a device or a FIFO; a gh alias that expands to any of these (aliases are always
expanded). Any error is a denial. The Claude permission rules in config/claude-permissions.json are the crude text
layer for a path-qualified gh; they match raw text and have no exceptions.

Out of scope: curl with the token, a script written to a file, obfuscated words, gh extensions, pushing to main
through the refs API (the push guard's job), a payload file swapped between this read and gh's.
shortcut: a rare false positive (`gh pr view merge`, a branch named merge); never a bypass.
"""
import os, re, shlex, stat, subprocess, sys
from urllib.parse import unquote

HERE = os.path.dirname(os.path.realpath(__file__))
MERGE_PATH = re.compile(r"/merges?(?:[/?#]|$)")
MUTATION = re.compile(r"mergePullRequest|mergeBranch|enablePullRequestAutoMerge|enqueuePullRequest", re.I)


def unyaml(v):
    """`gh alias list` prints an expansion YAML-quoted when it needs it ('!gh pr merge "$1"')."""
    v = v.strip()
    if len(v) > 1 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    if len(v) > 1 and v[0] == v[-1] == '"':
        return re.sub(r"\\(.)", r"\1", v[1:-1])
    return v


def aliases():
    """gh's alias table, from gh itself (any YAML layout). An error propagates: deny."""
    d = os.environ.get("GH_CONFIG_DIR") or os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "gh")
    try:
        if "aliases" not in open(os.path.join(d, "config.yml")).read():
            return {}
    except FileNotFoundError:
        return {}
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if os.path.realpath(p) != HERE)
    out = subprocess.run(["gh", "alias", "list"], env=dict(os.environ, PATH=path), capture_output=True, text=True,
                         timeout=10, check=True).stdout
    return {k: unyaml(v) for k, _, v in (l.partition(":") for l in out.splitlines()) if v.strip()}


def payload(args):
    """Text a graphql call sends: every argument, plus the files `key=@file` and `--input file` name."""
    parts = list(args)
    for i, a in enumerate(args):
        src = a.partition("=@")[2] if "=@" in a else None
        if a == "--input" and i + 1 < len(args):
            src = args[i + 1]
        elif a.startswith("--input="):
            src = a[8:]
        if src is not None:
            src = os.path.expanduser(src)
            if src == "-":   # the guard's capped copy of stdin (its own env value, never the caller's)
                src = os.environ.get("GH_STDIN_FILE") or src
            if src == "-" or not stat.S_ISREG(os.stat(src).st_mode):   # stdin, a device, a FIFO: cannot be judged
                raise ValueError("graphql payload cannot be read before gh reads it")
            parts.append(open(src, errors="replace").read())
    return re.sub(r"\\u00([0-9a-fA-F]{2})", lambda m: chr(int(m[1], 16)), "\n".join(parts))   # a JSON-escaped name


def judge(args):
    if "pr" in args and "merge" in args[args.index("pr") + 1:]:
        return True
    if "api" not in args:
        return False
    # an endpoint is never `key=value`: a -f/-F field (a body saying ".../merge") is data, not a path
    if any(MERGE_PATH.search("/" + unquote(a)) for a in args if not re.match(r"[\w.\[\]-]+=", a)):
        return True
    return any("graphql" in a for a in args) and bool(MUTATION.search(payload(args)))


def merges(args):
    if judge(args):
        return True
    table = aliases()
    for i, a in enumerate(args):
        if a not in table:
            continue
        exp, rest = table[a], args[i + 1:]
        words = shlex.split(exp[1:] if exp.startswith("!") else exp)
        if not words or judge(words + rest) or (not exp.startswith("!") and words[0] in table):   # alias of alias: deny
            return True
        if exp.startswith("!") and (MUTATION.search(exp) or re.search(r"\bpr\b.*\bmerge\b|/merges?(?![\w-])", exp)):
            return True   # a shell alias is a script: judge its text too
    return False


if __name__ == "__main__":
    try:
        deny = merges(sys.argv[1:])
    except BaseException:   # fail closed: a parser error, timeout or unreadable payload is a denial
        deny = True
    sys.exit(1 if deny else 0)
