#!/usr/bin/env python3
"""Is this a real merge? Only the command decides, never text inside a body, comment, message or here-doc.

merge-check.py <gh args...>      exit 1 when the gh call merges a PR (gh pr merge, the merge REST endpoint, the merge
                                 GraphQL mutations), also through a gh alias
merge-check.py --command         the same for a whole shell command on stdin (the Claude PreToolUse hook)
shortcut: a stdin payload of `gh api --input -` is read only by --command (the here-doc or echo in the same
command); the shim cannot see it. Upgrade if a harness runs gh without that hook.
"""
import os, re, shlex, subprocess, sys

HERE = os.path.dirname(os.path.realpath(__file__))
ENDPOINT = re.compile(r"/?repos/[^/]+/[^/]+/pulls/[^/]+/merge/?(\?.*)?")
MUTATION = re.compile(r"\b(mergePullRequest|enablePullRequestAutoMerge)\b")
STRING = re.compile(r'"""(?:.|\n)*?"""|"(?:[^"\\\n]|\\.)*"')   # GraphQL string literals: a body may say anything
WRAPPERS = {"env", "command", "exec", "sudo", "nohup", "time", "xargs", "nice", "builtin"}
SHELLS = {"sh", "bash", "zsh", "dash", "ksh"}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(?:.*?\n)?[ \t]*\2[ \t]*(?=\n|$)", re.S)


def gh_aliases():
    path = os.pathsep.join(d for d in os.environ.get("PATH", "").split(os.pathsep) if os.path.realpath(d) != HERE)
    try:
        out = subprocess.run(["gh", "alias", "list"], env=dict(os.environ, PATH=path), capture_output=True,
                             text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    return {k: v.strip() for k, _, v in (l.partition(":") for l in out.splitlines()) if v}


def graphql_merges(text):
    return bool(MUTATION.search(STRING.sub('""', text)))


def merges(args, depth=0):
    """args: gh's argv. A pr/api call is judged by its subcommand and endpoint, not by its other words."""
    if depth > 8 or not args:
        return False
    aliases = gh_aliases() if args[0] not in ("pr", "api") else {}
    if args[0] in aliases:
        exp = aliases[args[0]]
        if exp.startswith("!"):
            return command_merges(exp[1:], depth + 1)   # a shell alias: its text is a shell command
        try:
            return merges(shlex.split(exp) + args[1:], depth + 1)
        except ValueError:
            return True   # an unparsable expansion cannot be judged
    if args[0] == "pr":
        rest, i = args[1:], 0
        while i < len(rest) and rest[i].startswith("-"):   # -R/--repo before the subcommand
            i += 2 if rest[i] in ("-R", "--repo") else 1
        return rest[i:i + 1] == ["merge"]
    if args[0] != "api":
        return False
    i = 1
    while i < len(args):
        a = args[i]
        m = re.fullmatch(r"(?:-[fF])?query=(.*)", a, re.S)
        if ENDPOINT.fullmatch(a):
            return True
        if m and graphql_merges(read_file(m.group(1)[1:]) if m.group(1).startswith("@") else m.group(1)):
            return True
        if a == "--input" or a.startswith("--input="):
            f = args[i + 1] if a == "--input" and i + 1 < len(args) else a.partition("=")[2]
            if f != "-" and MUTATION.search(read_file(f)):   # JSON holds the query in a string: scan it whole
                return True
        i += 1
    return False


def read_file(path):
    try:
        return open(os.path.expanduser(path)).read()
    except OSError:
        return ""


def command_merges(cmd, depth=0):
    """A shell command: does any command in it, however wrapped, merge? Quoted text, comments and here-docs are data."""
    if depth > 8:
        return False
    raw = cmd
    cmd = HEREDOC.sub("", cmd)
    for sub in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", cmd):   # substitutions run even inside double quotes
        if any(command_merges(s, depth + 1) for s in sub if s):
            return True
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    try:
        tokens = list(lex)
    except ValueError:
        tokens = cmd.split()
    words = []
    for t in tokens + [";"]:
        if t and not t.strip(";&|()\n"):
            if words and judge(words, raw, depth):
                return True
            words = []
        else:
            words.append(t)
    return False


def judge(words, raw, depth):
    while words and (re.fullmatch(r"\w+=.*", words[0]) or os.path.basename(words[0]) in WRAPPERS):
        w = os.path.basename(words[0])
        words = words[1:]
        while w in ("env", "sudo", "nice", "xargs") and words and (words[0].startswith("-") or "=" in words[0]):
            words = words[1:]
    if not words:
        return False
    name = os.path.basename(words[0])
    if name == "eval":
        return command_merges(" ".join(words[1:]), depth + 1)
    if name in SHELLS:   # sh -c "gh pr merge 3"
        for i, w in enumerate(words[1:], 1):
            if re.fullmatch(r"-[a-z]*c", w) and i + 1 < len(words):
                return command_merges(words[i + 1], depth + 1)
        return False
    if name != "gh":
        return False
    if merges(words[1:], depth + 1):
        return True
    # the here-doc or echo that feeds `gh api --input -` is the request body: scan the whole command for a mutation
    return "api" in words and "--input" in words and bool(MUTATION.search(raw))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--command"]:
        sys.exit(1 if command_merges(sys.stdin.read()) else 0)
    sys.exit(1 if merges(sys.argv[1:]) else 0)
