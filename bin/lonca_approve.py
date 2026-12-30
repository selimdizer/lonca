"""What `lane --approve` may say Yes to (lonca#1757). An allowlist: whatever is not understood is refused.

`shows()` reads the command off the dialog (every way its line breaks can be meant); `classify(tool, input, cwd, lane)` returns the rules that allow one pending tool call, or raises Refused with the reason.
The shell is read by `parse`, a small subset of sh: words, quotes, `;` `&&` `||` `|`, plain redirects and quoted heredocs.
Everything that makes text into something else at run time ($VAR, $(...), backticks, globs, ~, braces, subshells, `&`)
is refused; the one `$(...)` allowed is a heredoc or file read that becomes a commit message."""
import hashlib, os, re, subprocess
from lonca_registry import GENERATED_CONFIG, PROJECT_MARKERS, WORKTREE_OWNER, launch_file, save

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
GUARD_PARTS = {n.casefold() for n in (".git", ".claude", ".codex", ".opencode", ".pi", ".grok", ".agents", ".mcp.json", WORKTREE_OWNER, *PROJECT_MARKERS)}
SECRET_NAME = re.compile(r"(?i)^(\.env(\..*)?|.+\.env|\.netrc|\.npmrc|\.pypirc|\.git-credentials|\.pgpass|id_(rsa|ed25519|ecdsa|dsa)"
                         r"|.+\.(pem|key|p12|pfx|jks|keystore|tfstate)|auth\.json|.*(credential|secret|passwd|password|token)s?(\.(?!(py|go|rs|ts|js|md|sh)$)\w+)?)$")
WALK_MAX = 20000
NOWHERE = "/nonexistent/lonca-unknown-folder"   # the folder of a call that cannot be told: relative paths are refused
# A test, build or lint command runs these; one that differs from the base commit is code the lead has not seen (lonca#1757).
BUILD_NAME = re.compile(r"(?i)^(gnumakefile|makefile.*|.+\.mk|\.?justfile|package\.json|pyproject\.toml|setup\.py|setup\.cfg|tox\.ini|pytest\.ini"
                        r"|conftest\.py|cargo\.toml|build\.rs|.+\.sh)$")
BUILD_DIRS = {"scripts", ".cargo"}
INTERPRETERS = {"python", "python3", "node", "ruby", "perl", "php", "sh", "bash", "zsh", "deno", "bun"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv"}
# The only keys a repository's own Git config may hold for a git approval; anything else can run a program or send elsewhere.
SAFE_CONFIG = re.compile(r"(?i)^(core\.(repositoryformatversion|filemode|bare|logallrefupdates|ignorecase|precomposeunicode|symlinks|autocrlf"
                         r"|eol|quotepath|untrackedcache|sharedrepository)|extensions\.(worktreeconfig|objectformat)|user\.(name|email)"
                         r"|remote\..+\.(url|fetch|prune|gh-resolved)|branch\..+\.(remote|merge|rebase|description|gh-merge-base|vscode-merge-base"
                         r"|github-pr-owner-number)|gc\.auto|init\.defaultbranch|pull\.rebase|push\.(default|autosetupremote))$")


def parts_of(rel):
    return [p.casefold() for p in rel.split(os.sep) if p != "."]


def ci_config(rel):
    p = parts_of(rel)
    return bool(p) and (p[-1] == ".gitlab-ci.yml" or p[0] == ".circleci" or p[:2] in ([".github", "workflows"], [".github", "actions"]))


def guarded(rel):
    """A guard, agent configuration, CI or Git path, in any letter case (macOS opens `.Claude` as `.claude`)."""
    p = parts_of(rel)
    return bool(GUARD_PARTS.intersection(p)) or "/".join(p) in {g.casefold() for g in GENERATED_CONFIG} or ci_config(rel)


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
    if not all(c == "\n" or " " <= c <= "~" for c in text):
        refuse("the command holds characters beyond printable ASCII (the screen cannot show what they are)")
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
    def __init__(self, worktree, branch, base="main", protected=(), commands=None, secret_files=(), base_commit=None, origin=(), outer="", lease=False):
        self.wt = os.path.realpath(worktree)
        self.branch, self.base = branch, base
        self.protected = {"main", "master", base, *protected}
        self.commands = DEFAULT_COMMANDS if commands is None else commands
        self.secret_files = {os.path.realpath(f).casefold() for f in secret_files}
        self.lease = lease   # the project's allow_force_with_lease
        self.start_cwd = ""   # where the call began, as recorded
        self.base_commit, self.origin, self.outer = base_commit, list(origin), outer   # as they were when the lead started the lane

    def inside(self, real):
        return real == self.wt or real.startswith(self.wt + os.sep)

    def path(self, text, cwd, write=False):
        """The real path of `text`; refused when it leaves the worktree, names a secret, or (write) is a guard file."""
        if not text:
            refuse("an empty path")
        if ".." in text.split("/"):
            refuse(f"`{text}`: `..` is not followed")
        if cwd.startswith(NOWHERE) and not os.path.isabs(text):
            refuse(f"`{text}` is relative and the folder the command runs in cannot be told")
        real = os.path.realpath(os.path.join(cwd, text))
        if os.path.normpath(os.path.join(cwd, text)) != real and not cwd.startswith(NOWHERE):
            refuse(f"`{text}` goes through a link")
        if not self.inside(real):
            refuse(f"`{text}` is outside the lane worktree")
        rel = [p for p in os.path.relpath(real, self.wt).split(os.sep) if p != "."]
        for part in [*re.split(r"[/:]", text), *rel]:
            if SECRET_NAME.match(part):
                refuse(f"`{text}` looks like a secrets file")
        if real.casefold() in self.secret_files:
            refuse(f"`{text}` is a declared secrets file")
        if ".git" in [p.casefold() for p in rel] or write and guarded(os.sep.join(rel)):
            refuse(f"`{text}` is Git's, a guard's or CI's own file")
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
                full = os.path.join(root, name)
                if SECRET_NAME.match(name) or guarded(os.path.relpath(full, self.wt)) or full.casefold() in self.secret_files:
                    refuse(f"`{text}` holds a secrets, guard or CI file ({name})")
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
            real = lane.tree(p, cwd)
            # Claude Code's own check stops at the folder it runs in and its parents: not for us to say Yes to
            if any(here == real or here.startswith(real + os.sep) for here in (cwd, lane.start_cwd)):
                refuse(f"rm of `{p}`: it is the folder the command runs in, or one of its parents")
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
    elif name in INTERPRETERS:
        refuse(f"`{name}` runs code that cannot be judged (a heredoc edit, for one): tell the lane to use the Edit tool")
    else:
        refuse(f"`{name}` is not on the list")


def git_output(cwd, *args, feed=None):
    p = subprocess.run(["git", "--no-replace-objects", "-C", cwd, *args], input=feed, capture_output=True, text=True, errors="surrogateescape")
    return p.stdout.strip() if p.returncode == 0 else ""


def differing(lane, matches):
    """The first file that `matches(relative path, full path)` and is not as in the lane's base commit (read from the files, not the index)."""
    listed = git_output(lane.wt, "ls-tree", "-r", "-z", "--full-tree", lane.base_commit) if lane.base_commit else ""
    if not listed:
        refuse("the commit the lane started from is not known, so its build and CI files cannot be checked")
    base = {path: meta.split()[2] for meta, _, path in (e.partition("\t") for e in listed.split("\0") if e)}
    here, seen = [], 0
    for root, dirs, files in os.walk(lane.wt):
        links = [d for d in dirs if os.path.islink(os.path.join(root, d))]
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and d not in links]
        for name in files + links:
            seen += 1
            if seen > 10 * WALK_MAX:
                refuse("the worktree is too big to check")
            full = os.path.join(root, name)
            rel = os.path.relpath(full, lane.wt)
            if "\n" in rel:   # git takes the names to hash one per line
                refuse("a newline in a file name: the build files cannot be compared")
            if name != ".git" and matches(rel, full):
                here.append(rel)
    shas = git_output(lane.wt, "hash-object", "--no-filters", "--stdin-paths", feed="".join(p + "\n" for p in here if os.path.isfile(os.path.join(lane.wt, p))))
    found = dict(zip([p for p in here if os.path.isfile(os.path.join(lane.wt, p))], shas.split()))
    for rel in here:
        if rel not in found or found[rel] != base.get(rel):
            return rel
    return next((rel for rel in base if rel not in here and not SKIP_DIRS.intersection(rel.split("/")) and matches(rel, None)), None)


OUTER_KEYS = re.compile(r"(?i)^(url\..*\.(push)?insteadof|core\.(sshcommand|hookspath)|credential\..*)$")


def outer_config(cwd):
    """A hash of the global and system Git config that can redirect or run something (not printed: credential values)."""
    entries = git_output(cwd, "config", "--list", "--show-scope", "-z", "--includes").split("\0")
    mine = sorted(f"{scope} {entry}" for scope, entry in zip(entries[::2], entries[1::2])
                  if scope in ("global", "system") and OUTER_KEYS.match(entry.split("\n")[0]))
    return hashlib.sha256("\0".join(mine).encode()).hexdigest()


def save_launch(rec, first={}):
    """Write what the lead started the lane with, outside the folders the lane writes to. `first`: the settings to keep from its first start."""
    ask = lambda *args: subprocess.run(["git", "-C", rec["worktree"], *args], capture_output=True, text=True).stdout.strip()
    save(launch_file(rec["name"]), {**{k: rec[k] for k in ("name", "worktree", "branch", "base", "repo", "project", "temp", "result", "agent")},
                                    "base_commit": ask("rev-parse", "--verify", "-q", f"origin/{rec['base']}^{{commit}}") or rec.get("start_head", ""),
                                    "origin": ask("config", "--get-all", "remote.origin.url").split("\n"),
                                    "outer": outer_config(rec["worktree"]), **first})


def safe_git(lane, cwd):
    """A lane can write its repository's config and hooks: a git approval needs both to be ordinary."""
    entries = git_output(cwd, "config", "--list", "--show-scope", "--includes", "-z").split("\0")
    for scope, entry in zip(entries[::2], entries[1::2]):
        key = entry.split("\n")[0]
        if scope in ("local", "worktree") and not SAFE_CONFIG.match(key):
            refuse(f"the repository's Git config sets `{key}`")
    if outer_config(cwd) != lane.outer:
        refuse("the global or system Git config (url rewrites, ssh command, hooks path, credentials) is not what it was when the lane started")
    if git_output(cwd, "config", "--get-all", "remote.origin.url").split("\n") != (lane.origin or [""]):
        refuse("remote.origin.url is not what it was when the lane started")
    hooks = git_output(cwd, "rev-parse", "--path-format=absolute", "--git-path", "hooks")
    if os.path.isdir(hooks) and any(not n.endswith(".sample") for n in os.listdir(hooks)):
        refuse(f"Git hooks would run ({hooks})")


def git_command(lane, cwd, args):
    if args[:1] == ["-C"] and len(args) > 2:
        cwd = lane.path(args[1], cwd)
        args = args[2:]
    if not args or args[0].startswith("-"):
        refuse("git options before the subcommand")
    sub, args = str(args[0]), args[1:]
    if os.path.realpath(git_output(cwd, "rev-parse", "--show-toplevel") or "/") != lane.wt:
        refuse("git outside the lane's own checkout")
    safe_git(lane, cwd)
    branch = git_output(cwd, "branch", "--show-current")
    if sub in ("add", "commit", "merge", "push") and (branch != lane.branch or branch in lane.protected):
        refuse(f"the checkout is on `{branch or 'no branch'}`, not the lane's own branch {lane.branch}")

    def rewrites(what):   # replaces commits: only where the project allows it, and never on the remote's default branch
        if not lane.lease:
            refuse(f"`{what}`: the project does not set allow_force_with_lease = true")
        if git_output(cwd, "symbolic-ref", "refs/remotes/origin/HEAD") == f"refs/remotes/origin/{lane.branch}":
            refuse(f"{lane.branch} is the remote's default branch")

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
        flags, rest = split(args, "aq", "mF", long=("--no-edit", "--amend"), long_valued=("--message",))
        if "--amend" in flags:
            rewrites("git commit --amend")
            if not git_output(cwd, "rev-list", "-1", "HEAD", "--not", f"refs/remotes/origin/{lane.base}"):
                refuse(f"`git commit --amend`: HEAD is a commit of origin/{lane.base}, not the lane's own")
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
        if args and args[0].startswith("--force-with-lease"):
            rewrites("git push --force-with-lease")
            expected = args[0].removeprefix(f"--force-with-lease={lane.branch}:")
            if args[1:] != ["origin", lane.branch] or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", expected):
                refuse(f"only `git push --force-with-lease={lane.branch}:<full sha> origin {lane.branch}`")
        elif split(args, "uq", long=("--set-upstream",))[1] not in (["origin", lane.branch], ["origin", "HEAD"]):
            refuse(f"only `git push [-u] origin {lane.branch}`: no force, no other branch, ref or remote")
        if found := differing(lane, lambda rel, full: ci_config(rel)):
            refuse(f"the push would run changed CI configuration ({found})")
    else:
        refuse(f"`git {sub}` is not on the list")
    return sub   # after `-C <dir>` is taken off, so the caller sees the real subcommand


def runner_check(lane, cwd, command):
    """A test, build or lint command runs only the base's build and script files, from a folder that is known."""
    if cwd.startswith(NOWHERE):
        refuse(f"`{command}`: the folder it runs in cannot be told")
    named = {os.path.normpath(w) for w in command.split()}

    def build(rel, full):
        p = parts_of(rel)
        return bool(BUILD_NAME.match(p[-1]) or BUILD_DIRS.intersection(p[:-1]) or rel in named
                    or full and p[-1].endswith(".go") and os.path.isfile(full) and b"//go:generate" in open(full, "rb").read())

    if found := differing(lane, build):
        refuse(f"`{command}` would run {found}, which differs from the lane's base")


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
    # The dialog does not show the folder: relative paths count only for a call recorded at the worktree's root.
    lane.start_cwd = os.path.realpath(cwd)
    cwd = lane.wt if lane.start_cwd == lane.wt else NOWHERE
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
            sub = git_command(lane, cwd, args)
            rules.append("git-own-branch")
            if sub == "merge":
                rules.append("edit")   # a merge rewrites files in the worktree
        elif (found := runner(lane, cwd, [name, *args])):
            runner_check(lane, cwd, found)
            rules.append(f"project-command `{found}`")
        else:
            file_command(lane, cwd, name, args)
            rules.append("edit" if name in ("rm", "mv", "cp", "mkdir", "touch") else "read")
    if "edit" in rules and any(r.startswith("project-command") for r in rules):
        # the build files were checked before the command, not after what it writes: a write and a build never share one approval
        refuse("a command that writes files is not approved together with a test, build or lint command: run them separately")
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


def target(data):
    """What `hc` and the dialog name: the command, or the file."""
    return str(data.get("command") or data.get("file_path") or "")


def hc_names(msg):
    """(tool, one-line target) of an hc permission status (`approve Bash: <command>`)."""
    m = re.match(r"approve (\w+): (.*)", msg or "", re.S)
    if not m or m[1] not in HC_VERBS:
        refuse(f"the dialog is not a tool permission this command answers (hc: {msg or 'no message'})")
    return HC_VERBS[m[1]], m[2]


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


def readings(box, recorded, width):
    """Every command the screen lines of a Bash box can stand for; refused when the recorded one differs by more than wraps.

    A line break on screen is a wrap only when the next word no longer fitted on the line before it. Such a break can also
    be a real newline (padding makes the two look the same), so both are returned and every one must be allowed."""
    text = recorded.rstrip("\n")
    if not box or not text.startswith(box[0]):
        refuse("the screen shows another command than the recorded one")
    pos, found = len(box[0]), [box[0]]
    for before, line in zip(box, box[1:]):
        word = len(re.match(r" ?[^ ]*", line)[0]) + (not line.startswith(" "))
        full = len(before) + word > width - 2
        if text.startswith("\n" + line, pos):
            pos += 1
        elif full and not line.startswith(" ") and text.startswith(" " + line, pos):
            pos += 1
        elif not (full and text.startswith(line, pos)):
            refuse("the screen shows another command than the recorded one (or only part of it)")
        pos += len(line)
        joins = ["\n"]
        if full:
            joins += [""] if line.startswith(" ") else [" ", ""] if len(before) >= width - 2 else [" "]
        found = [v + j + line for v in found for j in joins]
        if len(found) > 64:
            refuse("too many wrapped lines to be sure what the command is")
    if pos != len(text):
        refuse("the screen shows only part of the recorded command")
    return found


def shows(tool, body, data, wt, cols):
    """The calls the dialog on the screen can be for (each must be allowed); refused when it is not the recorded one."""
    rules = [i for i, l in enumerate(body) if l and set(l.strip()) == {"╌"}]
    # only the dialog's own note lines, below its box: the description, a path or a diff may well say "hook"
    if any("hook" in l.lower() for l in body[rules[-1] + 1 if rules else 0:]):
        refuse("a hook asks for this confirmation")
    if tool == "Bash":
        if len(rules) != 2:
            refuse("the command box on the screen is not the known one")
        box = body[rules[0] + 1:rules[1]]
        boxed = [re.fullmatch(r" │(?: (.*))?", l) for l in box]
        if all(boxed):
            box = [m[1] or "" for m in boxed]
        elif len(box) == 1 and box[0].startswith(" "):
            box = [box[0][1:]]
        else:
            refuse("the command box on the screen is not the known one")
        if not isinstance(cols, int):
            refuse("hc does not tell the terminal's width")
        return [{**data, "command": c} for c in readings(box, str(data.get("command")), cols - 4)]
    path = str(data.get("file_path"))
    want = f"Read({path})" if tool == "Read" else os.path.relpath(path, wt)
    if want not in [l.strip() for l in (body if tool == "Read" else body[:1])]:
        refuse("the screen shows another file than the recorded one")
    return [data]
