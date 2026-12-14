"""What `lane --approve` may say Yes to (lonca#1757). An allowlist: whatever is not understood is refused.

`classify(tool, input, cwd, lane)` returns the rules that allow one pending tool call, or raises Refused with the reason.
The shell is read by `parse`, a small subset of sh: words, quotes, `;` `&&` `||` `|`, plain redirects and quoted heredocs.
Everything that makes text into something else at run time ($VAR, $(...), backticks, globs, ~, braces, subshells, `&`)
is refused; the one `$(...)` allowed is a heredoc or file read that becomes a commit message."""
import os, re, subprocess, unicodedata
from lonca_registry import GENERATED_CONFIG, PROJECT_MARKERS, WORKTREE_OWNER

DEFAULT_COMMANDS = ["make test", "make check", "make lint", "npm test", "npm run test", "npm run lint", "npm run build",
                    "pnpm test", "pnpm run test", "pnpm run lint", "pnpm run build", "go test", "go vet", "go build",
                    "pytest", "cargo test", "cargo build"]
# Extra words after a default runner that takes them: (flags alone, flags with a value). Paths inside the worktree are
# always fine there. Flags that run another program or write elsewhere (-exec, -toolexec, -o, -p, --rootdir) are absent.
RUNNER_ARGS = {
    "go test": ({"-v", "-race", "-short", "-cover", "-failfast"}, {"-run", "-count", "-timeout"}),
    "go vet": (set(), set()), "go build": ({"-v"}, set()),
    "pytest": ({"-q", "-v", "-vv", "-x", "-s", "--lf"}, {"-k", "-m", "--maxfail"}),
    "cargo test": ({"-q", "--lib", "--all-features", "--workspace", "--release"}, {"-p", "--test"}),
    "cargo build": ({"-q", "--lib", "--all-features", "--workspace", "--release"}, {"-p"}),
}
# Never edited, added or removed by an approval: the project's guards and agent configuration, and Git's own folder.
GUARD_PARTS = {".git", ".claude", ".codex", ".opencode", ".pi", ".grok", ".agents", ".mcp.json", WORKTREE_OWNER, *PROJECT_MARKERS}
SECRET_NAME = re.compile(r"(?i)^(\.env(\..*)?|.+\.env|\.netrc|\.npmrc|\.pypirc|\.git-credentials|\.pgpass|id_(rsa|ed25519|ecdsa|dsa)"
                         r"|.+\.(pem|key|p12|pfx|jks|keystore|tfstate)|auth\.json|.*(credential|secret|passwd|password|token)s?(\.(?!(py|go|rs|ts|js|md|sh)$)\w+)?)$")
WALK_MAX = 20000


class Refused(Exception):
    pass


def refuse(why):
    raise Refused(why)


class Word(str):
    """A shell word after quoting; `subs` holds the commands of its `$(...)` parts."""
    subs: list

    def __new__(cls, text, subs=()):
        w = super().__new__(cls, text)
        w.subs = list(subs)
        return w


class Command:
    def __init__(self):
        self.words, self.redirects, self.heredocs = [], [], []
        self.before = self.after = None   # the separators around it


def parse(text, i=0, closer=None):
    """([Command], end). With `closer` it reads the inside of `$(` up to the matching `)`."""
    for c in text:
        if c not in "\n\t" and unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs"):
            refuse("control or invisible characters in the command")
    commands, cmd = [], Command()
    buf, subs, started, quoted = [], [], False, False
    pending, target = [], None   # heredocs waiting for their body; the redirect waiting for its file

    def end_word():
        nonlocal buf, subs, started, quoted, target
        if not started:
            return
        word = Word("".join(buf), subs)
        if target == "<<":
            if not quoted or word.subs:
                refuse("a heredoc with an unquoted delimiter is expanded by the shell")
            pending.append((cmd, str(word)))
        elif target:
            cmd.redirects.append((target, word))
        else:
            cmd.words.append(word)
        buf, subs, started, quoted, target = [], [], False, False, None

    def end_command(sep):
        nonlocal cmd
        end_word()
        if target:
            refuse("a redirect without a file")
        if not cmd.words and not cmd.redirects:
            if sep in ("&&", "||", "|") or cmd.heredocs:
                refuse(f"nothing before `{sep}`")
            return
        cmd.after = sep
        commands.append(cmd)
        cmd = Command()
        cmd.before = sep

    n = len(text)
    while i < n:
        c = text[i]
        if c == closer:
            end_command(None)
            if pending:
                refuse("a heredoc without its body")
            return commands, i + 1
        if c in " \t":
            end_word()
        elif c == "\n":
            end_command(";")
            i += 1
            for owner, delimiter in pending:
                body = []
                while True:
                    if i >= n:
                        refuse("a heredoc without its end line")
                    j = text.find("\n", i)
                    j = n if j < 0 else j
                    line, i = text[i:j], j + 1
                    if line == delimiter:
                        break
                    body.append(line)
                owner.heredocs.append("\n".join(body))
            pending.clear()
            continue
        elif c == "#" and not started:
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif c == "\\":
            if i + 1 >= n:
                refuse("a trailing backslash")
            if text[i + 1] != "\n":
                buf.append(text[i + 1])
                started = quoted = True
            i += 1
        elif c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                refuse("an unclosed quote")
            buf.append(text[i + 1:j])
            started = quoted = True
            i = j
        elif c == '"':
            started = quoted = True
            i += 1
            while i < n and text[i] != '"':
                if text[i] == "\\" and i + 1 < n and text[i + 1] in '"\\$`\n':
                    buf.append(text[i + 1].strip("\n"))
                    i += 2
                elif text.startswith("$(", i):
                    inner, i = parse(text, i + 2, ")")
                    subs.append(inner)
                elif text[i] == "`" or text[i] == "$" and i + 1 < n and re.match(r"[\w{(\[@*#?!$-]", text[i + 1]):
                    refuse("a variable or command substitution")
                else:
                    buf.append(text[i])
                    i += 1
            if i >= n:
                refuse("an unclosed quote")
        elif c in ";|&":
            two = text[i:i + 2]
            if two in ("&&", "||"):
                end_command(two)
                i += 1
            elif two in (";;", "|&") or c == "&":
                refuse("a background job or an unusual separator")
            else:
                end_command(c)
        elif c in "<>":
            fd = "".join(buf) if started and not quoted and "".join(buf).isdigit() else None
            if fd is not None:
                buf, started = [], False
            end_word()
            if target:
                refuse("two redirects in a row")
            if text.startswith("<<<", i) or text.startswith("<<-", i) or text.startswith(">|", i) or text.startswith("<>", i) \
                    or text.startswith("<(", i) or text.startswith(">(", i):
                refuse("an unsupported redirect")
            if (m := re.compile(r">&[12](?![\w-])").match(text, i)):
                i += len(m.group(0))
                continue
            if text.startswith(">&", i) or text.startswith("<&", i):
                refuse("an unsupported redirect")
            op = text[i:i + 2] if text[i:i + 2] in (">>", "<<") else c
            target = op
            i += len(op) - 1
        elif c in "$`(){}*?[":
            refuse(f"`{c}` outside quotes: the shell would expand or group it")
        elif c == "~" and not started:
            refuse("`~` expands to a folder outside the command")
        else:
            buf.append(c)
            started = True
        i += 1
    if closer:
        refuse("an unclosed `$(`")
    end_command(None)
    if pending:
        refuse("a heredoc without its body")
    return commands, i


class Lane:
    """What an approval is judged against: the worktree, the lane's own branch and the project's settings."""
    def __init__(self, worktree, branch, base="main", protected=(), commands=None, secret_files=()):
        self.wt = os.path.realpath(worktree)
        self.branch, self.base = branch, base
        self.protected = {"main", "master", base, *protected}
        self.commands = DEFAULT_COMMANDS if commands is None else commands
        self.secret_files = {os.path.realpath(f) for f in secret_files}

    def inside(self, real):
        return real == self.wt or real.startswith(self.wt + os.sep)

    def path(self, text, cwd, write=False):
        """The real path of `text`; refused when it leaves the worktree, names a secret, or (write) is a guard file."""
        if not text:
            refuse("an empty path")
        real = os.path.realpath(os.path.join(cwd, text))
        if not self.inside(real):
            refuse(f"`{text}` is outside the lane worktree")
        rel = [p for p in os.path.relpath(real, self.wt).split(os.sep) if p != "."]
        for part in [*re.split(r"[/:]", text), *rel]:
            if SECRET_NAME.match(part):
                refuse(f"`{text}` looks like a secrets file")
        if real in self.secret_files:
            refuse(f"`{text}` is a declared secrets file")
        if ".git" in rel or write and (GUARD_PARTS.intersection(rel) or "/".join(rel) in GENERATED_CONFIG):
            refuse(f"`{text}` is Git's or a guard's own file")
        if write and real == self.wt:
            refuse("the whole worktree")
        return real

    def tree(self, text, cwd):
        """A write target with everything under it (rm -r, git add <folder>): no secret or guard file anywhere in it."""
        real = self.path(text, cwd, write=True)
        seen = 0
        for root, dirs, files in os.walk(real):
            for name in dirs + files:
                seen += 1
                if seen > WALK_MAX:
                    refuse(f"`{text}` is too big to check")
                if SECRET_NAME.match(name) or name in GUARD_PARTS or os.path.join(root, name) in self.secret_files:
                    refuse(f"`{text}` holds a secrets or guard file ({name})")
        return real


def split(args, alone="", valued="", long=(), long_valued=()):
    """(flags, operands). `alone`/`valued`: short flag letters; every other flag is refused. `--` ends the flags."""
    flags, rest, i = {}, [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            rest += args[i:]
            break
        if a == "-" or not a.startswith("-"):
            rest.append(a)
        elif a.startswith("--"):
            name, eq, value = a.partition("=")
            if a in long:
                flags[a] = True
            elif name in long_valued and eq:
                flags[name] = value
            else:
                refuse(f"flag `{a}` is not on the list")
        else:
            for k, ch in enumerate(a[1:], 1):
                if ch in alone:
                    flags["-" + ch] = True
                elif ch in valued:
                    value = a[k + 1:]
                    if not value:
                        if i >= len(args):
                            refuse(f"flag `-{ch}` needs a value")
                        value, i = args[i], i + 1
                    flags["-" + ch] = value
                    break
                else:
                    refuse(f"flag `{a}` is not on the list")
    return flags, rest


def read_files(lane, cwd, paths):
    for p in paths:
        if p != "-":
            lane.path(p, cwd)


def file_command(lane, cwd, name, args):
    """Read and edit commands: every path inside the worktree."""
    if name in ("pwd", "true"):
        return
    if name == "echo":
        return
    if name == "printf":
        if args and args[0].startswith("-"):
            refuse("printf flags")
        return
    if name == "tr":
        split(args, "dscC")
    elif name in ("cat", "wc", "stat", "ls", "head", "tail"):
        spec = {"cat": ("nbs", ""), "wc": ("lwcm", ""), "stat": ("", "c"), "ls": ("alh1trSdAF", ""),
                "head": ("q0123456789", "nc"), "tail": ("q0123456789", "nc")}[name]
        read_files(lane, cwd, split(args, *spec)[1] or (["."] if name == "ls" else []))
    elif name in ("sort", "uniq", "cut"):
        spec = {"sort": ("nrufhVb", "kt"), "uniq": ("cdui", ""), "cut": ("s", "dfc")}[name]
        rest = split(args, *spec)[1]
        if name == "uniq" and len(rest) > 1:
            refuse("uniq's second file is written")
        read_files(lane, cwd, rest)
    elif name == "grep":
        flags, rest = split(args, "nilLcvwxEFPoHhqs", "ABCem", long=("--color=never",))
        read_files(lane, cwd, rest if "-e" in flags else rest[1:])
    elif name == "sed":
        flags, rest = split(args, "nE")
        if "-n" not in flags or not rest or not re.fullmatch(r"\d+(,(\d+|\$))?p", rest[0]):
            refuse("only `sed -n <lines>p <file>` reads")
        read_files(lane, cwd, rest[1:])
    elif name in ("diff", "cmp"):
        rest = split(args, "uqsbwN" if name == "diff" else "sl", "U" if name == "diff" else "")[1]
        for p in rest:
            if os.path.isdir(lane.path(p, cwd)):
                refuse("diff of folders follows links")
    elif name == "find":
        i = 0
        while i < len(args) and not args[i].startswith("-"):
            lane.path(args[i], cwd)
            i += 1
        while i < len(args):
            if args[i] in ("-name", "-iname", "-path", "-type", "-maxdepth", "-mindepth") and i + 1 < len(args):
                i += 2
            elif args[i] in ("-print", "-not", "-o", "-a", "-empty"):
                i += 1
            else:
                refuse(f"find `{args[i]}`")
    elif name in ("mkdir", "touch"):
        rest = split(args, "p" if name == "mkdir" else "")[1]
        for p in rest:
            lane.path(p, cwd, write=True)
    elif name == "rm":
        flags, rest = split(args, "rRfd")
        if not rest:
            refuse("rm without a file")
        for p in rest:
            if os.path.islink(os.path.join(cwd, p)):
                lane.path(os.path.dirname(p) or ".", cwd)
            lane.tree(p, cwd)
    elif name in ("cp", "mv"):
        rest = split(args, "")[1]
        if len(rest) < 2:
            refuse(f"{name} needs a source and a target")
        *sources, dest = rest
        into = os.path.isdir(os.path.join(cwd, dest))
        for s in sources:
            if os.path.islink(os.path.join(cwd, s)) or not os.path.isfile(os.path.join(cwd, s)):
                refuse(f"{name} of `{s}`: plain files only")
            lane.path(s, cwd, write=name == "mv")
            lane.path(os.path.join(dest, os.path.basename(s)) if into else dest, cwd, write=True)
    else:
        refuse(f"`{name}` is not on the list")


def git_output(cwd, *args):
    p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else ""


def git_command(lane, cwd, args):
    if args[:1] == ["-C"] and len(args) > 2:
        cwd = lane.path(args[1], cwd)
        args = args[2:]
    if not args or args[0].startswith("-"):
        refuse("git options before the subcommand")
    sub, args = str(args[0]), args[1:]
    if os.path.realpath(git_output(cwd, "rev-parse", "--show-toplevel") or "/") != lane.wt:
        refuse("git outside the lane's own checkout")
    branch = git_output(cwd, "branch", "--show-current")
    if sub in ("add", "commit", "merge", "push") and (branch != lane.branch or branch in lane.protected):
        refuse(f"the checkout is on `{branch or 'no branch'}`, not the lane's own branch {lane.branch}")

    def revs(rest):   # revisions and paths: both stay inside, neither names a secret
        for a in rest:
            lane.path(a, cwd)

    stat = ("--stat", "--name-only", "--name-status", "--oneline", "--graph", "--decorate", "--no-color", "--check")
    if sub == "status":
        revs(split(args, "sbu", long=("--porcelain", "--short", "--branch"))[1])
    elif sub == "diff":
        revs(split(args, "pw", "U", long=(*stat, "--cached", "--staged"))[1])
    elif sub in ("log", "show"):
        revs(split(args, "p0123456789", "n", long=(*stat, "--all"), long_valued=("--format", "--pretty"))[1])
    elif sub == "rev-parse":
        split(args, "q", long=("--short", "--abbrev-ref", "--show-toplevel", "--verify"))
    elif sub == "branch":
        if split(args, "arv", long=("--show-current",))[1]:
            refuse("git branch with a name creates, renames or deletes")
    elif sub == "add":
        rest = split(args, "")[1]
        if not rest:
            refuse("git add without paths")
        for p in rest:
            if p.startswith(":"):
                refuse("git pathspec magic")
            lane.tree(p, cwd)
    elif sub == "commit":
        flags, rest = split(args, "aq", "mF", long=("--no-edit",), long_valued=("--message",))
        if rest:
            refuse("git commit with paths")
        if "-F" in flags and flags["-F"] != "-":
            lane.path(flags["-F"], cwd)
    elif sub == "fetch":
        rest = split(args, "qp", long=("--prune",))[1]
        if rest and (rest[0] != "origin" or any(":" in r or r.startswith("+") for r in rest)):
            refuse("only `git fetch origin [branch]`")
    elif sub == "merge":
        flags, rest = split(args, "q", long=("--no-edit", "--abort"))
        if rest != ([] if "--abort" in flags else [f"origin/{lane.base}"]):
            refuse(f"only `git merge origin/{lane.base}`")
    elif sub == "push":
        flags, rest = split(args, "uq", long=("--set-upstream",))
        if rest not in (["origin", lane.branch], ["origin", "HEAD"]):
            refuse(f"only `git push [-u] origin {lane.branch}`: no force, no other branch, ref or remote")
        if git_output(cwd, "config", "--get-all", "remote.origin.push") or git_output(cwd, "config", "remote.origin.mirror") == "true":
            refuse("remote.origin is configured to push elsewhere")
    else:
        refuse(f"`git {sub}` is not on the list")


def runner(lane, cwd, words):
    """The configured (or default) test/build/lint command these words are, or None."""
    for command in lane.commands:
        head = command.split()
        if not head or words[:len(head)] != head:
            continue
        extra = words[len(head):]
        alone, valued = RUNNER_ARGS.get(command, (None, None)) if lane.commands is DEFAULT_COMMANDS else (None, None)
        if not extra:
            return command
        if alone is None:
            continue
        i = 0
        while i < len(extra):
            a = extra[i]
            if a in alone:
                i += 1
            elif a in valued and i + 1 < len(extra):
                i += 2
            elif a.partition("=")[0] in valued and "=" in a:
                i += 1
            elif not a.startswith("-"):
                lane.path(a.split("::")[0], cwd)
                i += 1
            else:
                refuse(f"`{command}` with `{a}`")
        return command
    return None


def shell(lane, command, cwd):
    """The rules that allow every part of `command`; Refused when any part is not allowed."""
    cwd = lane.path(".", cwd)
    rules = []
    commands = parse(command)[0]
    if not commands:
        refuse("an empty command")
    for c in commands:
        for op, target in c.redirects:
            if target.subs:
                refuse("a computed redirect target")
            if target != "/dev/null":
                lane.path(target, cwd, write=op != "<")
                rules.append("edit" if op != "<" else "read")
        if not c.words:
            refuse("a redirect without a command")
        words = c.words
        name = str(words[0])
        for k, w in enumerate(words):
            if w.subs:
                if not (name == "git" and "commit" in words[1:4] and words[k - 1] in ("-m", "--message", "-am")):
                    refuse("`$(...)` is allowed only as a commit message")
                for inner in w.subs:
                    if len(inner) != 1 or str((inner[0].words or [""])[0]) != "cat" or inner[0].redirects:
                        refuse("a commit message may only come from `cat`")
                    if any(x.subs for x in inner[0].words):
                        refuse("nested `$(...)`")
                    file_command(lane, cwd, "cat", [str(x) for x in inner[0].words[1:]])
        if re.match(r"\w+\+?=", name):
            refuse("an environment assignment before a command")
        args = [str(w) for w in words[1:]]
        if name == "cd":
            if {c.before, c.after} & {"|", "||"} or len(args) != 1 or args[0].startswith("-") or ".." in args[0].split("/"):
                refuse("only a plain `cd <folder>` followed by `;` or `&&`")
            cwd = lane.path(args[0], cwd)
            if not os.path.isdir(cwd):
                refuse(f"`cd {args[0]}`: no such folder")
            rules.append("read")
        elif name == "git":
            git_command(lane, cwd, args)
            rules.append("git-own-branch")
        elif (found := runner(lane, cwd, [name, *args])):
            rules.append(f"project-command `{found}`")
        else:
            file_command(lane, cwd, name, args)
            rules.append("edit" if name in ("rm", "mv", "cp", "mkdir", "touch") else "read")
    return sorted(set(rules))


def classify(tool, data, cwd, lane):
    """The rules that allow this tool call."""
    if tool == "Bash":
        if data.get("dangerouslyDisableSandbox"):
            refuse("the command asks to leave the sandbox")
        return shell(lane, str(data.get("command") or ""), cwd)
    if tool in ("Read", "Edit", "Write"):
        lane.path(str(data.get("file_path") or ""), cwd, write=tool != "Read")
        return ["read" if tool == "Read" else "edit"]
    refuse(f"the tool {tool} is not on the list")


# --- the dialog on a Claude lane's screen (captured from Claude Code 2.1.346) ---

HEADERS = {"Bash command": "Bash", "Edit file": "Edit", "Create file": "Write", "Overwrite file": "Write", "Read file": "Read"}
HC_VERBS = {"Bash": "Bash", "Update": "Edit", "Edit": "Edit", "Write": "Write", "Read": "Read"}


def squash(text):
    return "".join(text.split())


def target(data):
    """What `hc` and the dialog name: the command, or the file."""
    return str(data.get("command") or data.get("file_path") or "")


def hc_names(msg):
    """(tool, one-line target) of an hc permission status (`approve Bash: <command>`)."""
    m = re.match(r"approve (\w+): (.*)", msg or "", re.S)
    if not m or m[1] not in HC_VERBS:
        refuse(f"the dialog is not a tool permission this command answers (hc: {msg or 'no message'})")
    return HC_VERBS[m[1]], " ".join(m[2].split())


def dialog(screen):
    """(tool, the lines between the header and the question) of the permission dialog at the bottom of the screen."""
    lines = [l.rstrip() for l in screen.splitlines() if not l.startswith("[hc]")]
    while lines and not lines[-1]:
        lines.pop()
    if not lines or "esc to cancel" not in lines[-1].lower():
        refuse("no permission dialog at the bottom of the screen")
    asked = [i for i, l in enumerate(lines) if l.strip().startswith("Do you want to ")]
    if not asked or "❯ 1. Yes" not in [l.strip() for l in lines[asked[-1]:]]:
        refuse("the dialog's choices are not the known ones (`❯ 1. Yes` first)")
    q = asked[-1]
    heads = [i for i in range(1, q) if lines[i].strip() in HEADERS and lines[i - 1].startswith("───")]
    if not heads:
        refuse("the dialog's top is not on the screen (too long, or an unknown dialog)")
    return HEADERS[lines[heads[-1]].strip()], lines[heads[-1] + 1:q]


def shows(tool, body, data, cwd):
    """Refused unless the dialog on the screen is for exactly this call."""
    notes = body
    if tool == "Bash":
        rules = [i for i, l in enumerate(body) if l and set(l.strip()) == {"╌"}]
        if len(rules) != 2:
            refuse("the command box on the screen is not the known one")
        a, b = rules
        shown = iter([s for l in body[a + 1:b] if (s := squash(re.sub(r"^\s*│ ?", "", l)))])
        for line in str(data.get("command")).split("\n"):   # every newline of the command starts a screen line
            want, got = squash(line), ""
            while len(got) < len(want) and (part := next(shown, None)) is not None:
                got += part
            if got != want:
                refuse("the screen shows another command than the recorded one (or only part of it)")
        if next(shown, None) is not None:
            refuse("the screen shows more than the recorded command")
        notes = body[1:a] + body[b + 1:]   # body[0] is the model's own description
    else:
        path = str(data.get("file_path"))
        want = f"Read({path})" if tool == "Read" else os.path.relpath(path, cwd)
        if want not in [l.strip() for l in (body if tool == "Read" else body[:1])]:
            refuse("the screen shows another file than the recorded one")
    if any("hook" in l.lower() for l in notes):
        refuse("a hook asks for this confirmation")
