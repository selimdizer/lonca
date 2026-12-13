"""Secret scan for lane reports and diffs (lonca#1554). Stdlib only; rules follow gitleaks/detect-secrets practice:
known token formats, a generic key/secret/token/password assignment with an entropy check, and the literal values of the
project's declared secrets. A hit names the rule and the place, never the value. A line holding `lonca:allow-secret` is
skipped (gitleaks' `gitleaks:allow`)."""
import math, os, re, stat
from pathlib import Path

RULES = {
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----",
    "aws-access-key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "gcp-api-key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "github-token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b",
    "slack-token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "stripe-key": r"\b[sr]k_(?:live|test)_[0-9A-Za-z]{16,}\b",
    "sk-key": r"\bsk-[A-Za-z0-9_-]{32,}",   # OpenAI and Anthropic
    "gitlab-token": r"\bglpat-[A-Za-z0-9_-]{20,}",
    "npm-token": r"\bnpm_[A-Za-z0-9]{36}\b",
    "sendgrid-key": r"\bSG\.[A-Za-z0-9_-]{22}\.[A-Za-z0-9_-]{43}\b",
    "webhook-secret": r"\bwhsec_[A-Za-z0-9]{24,}",
    "jwt": r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
}
# a name holding key/secret/token/password as a whole word or name segment (not `keyboard`, `monkey`; `apiKey` and `passwords` count), then
# = or :, then a quoted literal, or (a .env-style line) an unquoted NAME=value on its own line. Calls, lookups and identifiers are not
# literals. Group 1 is the quoted value, group 2 the unquoted one. re.M: the same pattern runs over a whole file in `redact`.
_KW = r"(?:(?<![A-Za-z])|(?<=(?-i:[a-z]))(?=(?-i:[A-Z])))(?:key|secret|token|passw(?:or)?d|pwd)s?(?:(?![A-Za-z])|(?=(?-i:[A-Z][a-z])))"
GENERIC = re.compile(r"""(?imx)(?:\b[\w.-]*""" + _KW + r"""[\w.-]*["']?\s*[:=]\s*["']([^"'\s]{8,})["']
    |^[ \t]*(?:export[ \t]+)?[\w.-]*?""" + _KW + r"""[\w.-]*[ \t]*[=:][ \t]*([^\s"'`$(){}\[\]]{8,})[ \t]*(?:[ \t]\#.*)?$)""")
# a URI with a password inline: scheme://user:password@host
DB_URI = re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?)://([^\s:/@]+):([^\s@/]{4,})@")
PLACEHOLDER = re.compile(r"(?i)^[$<{%(]|example|changeme|placeholder|redacted|xxxx|your[_-]|\.\.\.|\*\*\*|^(?:none|null|true|false)$")

# a path or file name is not a secret
PATH = re.compile(r"(?i)^(?:~|\.{0,2})/|^[\w.-]+\.(?:pub|pem|key|crt|txt|json|env|toml|ya?ml|conf|cfg|log|sh|py)$")


def _entropy(s):
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def _looks_secret(v):
    """A literal, not a variable or a word: a letter plus a digit or a symbol other than . _ -; entropy over 2.5."""
    if PLACEHOLDER.search(v) or PATH.search(v) or _entropy(v) < 2.5:
        return False
    return bool(re.search(r"[A-Za-z]", v) and re.search(r"[\d]|[^\w.-]", v))


MAX_SECRETS_FILE = 1 << 20
ID_KIND = {"id", "ref"}   # quiet for a UUID or a value under 20 chars; a longer random one is a secret
UUID = re.compile(r"(?i)^[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}$")
NOT_SECRET_KIND = {"file", "path", "endpoint", "url", "uri", "arn", "hash", "algorithm", "name", "header"}


def _generic_value(m):
    """The matched value when it looks like a secret, else None. The last word of the name says what the value is: a location, a
    reference, an identifier or a hash (`token_url`, `secret_arn`, `password_hash`) is not the secret; neither is a URL or ARN value."""
    name = re.split(r"[=:]", m.group(0), 1)[0].strip(" \t\"'")
    last = re.split(r"[_.-]|(?<=[a-z])(?=[A-Z])", name)[-1].lower().rstrip("s")
    v = m.group(1) or m.group(2)
    if last in ID_KIND and (UUID.match(v) or len(v) < 20):
        return None
    return None if last in NOT_SECRET_KIND or re.match(r"(?i)(?:[a-z][a-z0-9+.-]*://|arn:)", v) or not _looks_secret(v) else v


def _uri_password(m):
    """The password of a DB URI match when it is not a placeholder (the same entropy rule as any literal), else None."""
    return m.group(2) if _looks_secret(m.group(2)) and m.group(2) != m.group(1) else None


def declared(project, warns=None, *, unreadable=None):
    """[(rule, value)] for the project's `secrets = [...]` in .lonca.toml: an env name (value read now from the environment) or
    a file (every NAME=value line's value, else the line itself; a relative path is the project folder's). Values live in memory
    only; those under 8 chars are skipped. An unreadable file adds a note to `warns` and its metadata to `unreadable`."""
    out = []
    for marker in (".lonca.toml", "lonca.toml"):
        try:
            text = (Path(project) / marker).read_text()
        except (OSError, TypeError, ValueError):
            continue
        m = re.search(r"^secrets\s*=\s*\[(.*?)\]", text, re.M | re.S)
        for item in re.findall(r'"([^"]+)"', re.sub(r"#.*", "", m.group(1))) if m else []:
            if re.fullmatch(r"[A-Za-z_]\w*", item):
                out.append((f"project-secret:{item}", os.environ.get(item, "")))
            else:
                sig = None
                try:
                    f = Path(project) / os.path.expanduser(item)
                    st = f.stat()
                    sig = [st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size]
                    if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_SECRETS_FILE:
                        raise ValueError("not a regular file, or over 1 MiB")
                    lines = f.read_text().splitlines()
                except (OSError, ValueError) as e:
                    warning = f"declared secrets file {item} was not scanned for: {type(e).__name__}"
                    if warns is not None:
                        warns.append(warning)
                    if unreadable is not None:
                        unreadable[warning] = sig
                    continue
                for l in lines:
                    l = l.strip()
                    if l and not l.startswith("#"):
                        out.append((f"project-secret-file:{item}", re.sub(r"^[\w.-]+\s*=\s*", "", l).strip("\"'")))
    return [(r, v) for r, v in out if len(v) >= 8]


def scan_line(line, literals=()):
    """Rule names that match one line (each once)."""
    if "lonca:allow-secret" in line:
        return []
    hits = [n for n, rx in RULES.items() if re.search(rx, line)]
    if any(_generic_value(m) for m in GENERIC.finditer(line)):
        hits.append("generic-secret-assignment")
    if any(_uri_password(m) for m in DB_URI.finditer(line)):
        hits.append("db-uri-password")
    hits += list(dict.fromkeys(r for r, v in literals if v in line))
    return hits


def scan_text(text, where, literals=()):
    """['where:line rule', ...]"""
    return [f"{where}:{i} {r}" for i, l in enumerate(text.splitlines(), 1) for r in scan_line(l, literals)]


def scan_diff(diff, literals=()):
    """The same for the added lines of a `git diff -U0`: 'file:line rule'."""
    out, path, n = [], "", 0
    for l in diff.splitlines():
        if l.startswith("+++ "):
            path = l[4:].removeprefix("b/")
        elif l.startswith("@@"):
            n = int(re.search(r"\+(\d+)", l).group(1))
        elif l.startswith("+"):
            out += [f"{path}:{n} {r}" for r in scan_line(l[1:], literals)]
            n += 1
    return out


PRIVATE_BLOCK = re.compile(r"-----BEGIN ([A-Z ]*PRIVATE KEY(?: BLOCK)?)-----.*?(?:-----END \1-----|\Z)", re.S)


def redact(path, name, project="."):
    """Replace every match of rule `name` (a RULES name, `generic-secret-assignment`, `db-uri-password`, a declared `project-secret...`
    name, or `all`) in the text file with [REDACTED:name], a private key from BEGIN to END; returns the number of replacements.
    ValueError for an unknown rule, a declared name that is not set, or a file that is not text."""
    lits = declared(project)
    known = [*RULES, "generic-secret-assignment", "db-uri-password"]
    if name != "all" and name not in known and name not in [r for r, _ in lits]:
        raise ValueError(f"unknown rule or declared secret not set: {name} (rules: {' '.join(known)}, project-secret:<ENV_NAME>)")
    raw = Path(path).read_bytes()
    if b"\0" in raw:
        raise ValueError(f"{path} is not a text file")
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text")
    want = lambda n: name in ("all", n)
    new, count = text, 0

    def sub(rx, repl, rule):   # repl(match) -> the text to cut out of the match (None: leave it); `count` is the matched spans
        nonlocal new, count

        def one(m):
            nonlocal count
            v = repl(m)
            if v is None:
                return m.group(0)
            count += 1
            return m.group(0).replace(v, f"[REDACTED:{rule}]", 1)
        new = rx.sub(one, new)
    if want("private-key"):
        sub(PRIVATE_BLOCK, lambda m: m.group(0), "private-key")
    for n, rx in RULES.items():
        if want(n):
            sub(re.compile(rx), lambda m: m.group(0), n)
    if want("generic-secret-assignment"):
        sub(GENERIC, _generic_value, "generic-secret-assignment")
    if want("db-uri-password"):
        sub(DB_URI, _uri_password, "db-uri-password")
    for r, v in lits:
        if want(r):
            sub(re.compile(re.escape(v)), lambda m: m.group(0), r)
    tmp = Path(str(path) + ".redact.tmp")
    tmp.write_text(new)
    tmp.chmod(os.stat(path).st_mode & 0o7777)   # a 0600 transcript stays 0600
    os.replace(tmp, path)
    return count
