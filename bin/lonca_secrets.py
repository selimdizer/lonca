"""Secret scan for lane reports and diffs (lonca#1554). Stdlib only; rules follow gitleaks/detect-secrets practice:
known token formats, a generic key/secret/token/password assignment with an entropy check, and the literal values of the
project's declared secrets. A hit names the rule and the place, never the value. A line holding `lonca:allow-secret` is
skipped (gitleaks' `gitleaks:allow`)."""
import math, os, re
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
# a name holding key/secret/token/password, then = or :, then a quoted literal, or (a .env-style line) an unquoted NAME=value at the
# line start. Calls, lookups and identifiers are not literals. Group 1 is the quoted value, group 2 the unquoted one.
GENERIC = re.compile(r"""(?ix)(?:\b[\w.-]*(?:key|secret|token|passw(?:or)?d|pwd)[\w.-]*["']?\s*[:=]\s*["']([^"'\s]{8,})["']
    |^\s*(?:export\s+)?(?:[\w.-]*[^A-Za-z])?(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD)[\w.-]*\s*[=:]\s*([^\s"'`$(){}\[\]]{8,})\s*$)""")
# a URI with a password inline: scheme://user:password@host
DB_URI = re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?)://([^\s:/@]+):([^\s@/]{4,})@")
PLACEHOLDER = re.compile(r"(?i)^[$<{%(]|example|changeme|placeholder|redacted|xxxx|your[_-]|\.\.\.|\*\*\*|^(?:none|null|true|false)$")

# a path or file name is not a secret; neither is a well-known placeholder credential in a URI
PATH = re.compile(r"(?i)^(?:~|\.{0,2})/|^[\w.-]+\.(?:pub|pem|key|crt|txt|json|env|toml|ya?ml|conf|cfg|log|sh|py)$")
WELL_KNOWN = {"password", "passwd", "postgres", "root", "admin", "secret", "example", "test", "pass", "mysql", "redis", "guest", "user", "dummy", "changeme"}


def _entropy(s):
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def _looks_secret(v):
    """A literal, not a variable or a word: a letter plus a digit or a symbol other than . _ -; entropy over 2.5."""
    if PLACEHOLDER.search(v) or PATH.search(v) or _entropy(v) < 2.5:
        return False
    return bool(re.search(r"[A-Za-z]", v) and re.search(r"[\d]|[^\w.-]", v))


def declared(project, warns=None):
    """[(rule, value)] for the project's `secrets = [...]` in .lonca.toml: an env name (value read now from the environment) or
    a file (every NAME=value line's value, else the line itself; a relative path is the project folder's). Values live in memory
    only; those under 8 chars are skipped. A file that cannot be read as text adds a note to `warns`."""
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
                try:
                    lines = (Path(project) / os.path.expanduser(item)).read_text().splitlines()
                except (OSError, ValueError) as e:
                    if warns is not None:
                        warns.append(f"declared secrets file {item} was not scanned for: {type(e).__name__}")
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
    if any(_looks_secret(m.group(1) or m.group(2)) for m in GENERIC.finditer(line)):
        hits.append("generic-secret-assignment")
    if any(not PLACEHOLDER.search(m.group(2)) and m.group(2).lower() not in WELL_KNOWN and m.group(2) != m.group(1) for m in DB_URI.finditer(line)):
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
    new = text
    if want("private-key"):
        new = PRIVATE_BLOCK.sub("[REDACTED:private-key]", new)
    for n, rx in RULES.items():
        if want(n):
            new = re.sub(rx, f"[REDACTED:{n}]", new)
    if want("generic-secret-assignment"):
        new = GENERIC.sub(lambda m: m.group(0).replace(m.group(1) or m.group(2), "[REDACTED:generic-secret-assignment]") if _looks_secret(m.group(1) or m.group(2)) else m.group(0), new)
    if want("db-uri-password"):
        new = DB_URI.sub(lambda m: m.group(0).replace(":" + m.group(2) + "@", ":[REDACTED:db-uri-password]@") if not PLACEHOLDER.search(m.group(2)) and m.group(2).lower() not in WELL_KNOWN and m.group(2) != m.group(1) else m.group(0), new)
    for r, v in lits:
        if want(r):
            new = new.replace(v, f"[REDACTED:{r}]")
    tmp = Path(str(path) + ".redact.tmp")
    tmp.write_text(new)
    os.replace(tmp, path)
    return new.count("[REDACTED:") - text.count("[REDACTED:")
