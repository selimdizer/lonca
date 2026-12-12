"""Secret scan for lane reports and diffs (lonca#1554). Stdlib only; rules follow gitleaks/detect-secrets practice:
known token formats, a generic key/secret/token/password assignment with an entropy check, and the literal values of the
project's declared secrets. A hit names the rule and the place, never the value. A line holding `lonca:allow-secret` is
skipped (gitleaks' `gitleaks:allow`)."""
import math, os, re
from pathlib import Path

RULES = {
    "private-key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "aws-access-key": r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
    "gcp-api-key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "github-token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b",
    "slack-token": r"\bxox[abprs]-[A-Za-z0-9-]{10,}",
    "stripe-key": r"\b[sr]k_(?:live|test)_[0-9A-Za-z]{16,}\b",
    "jwt": r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
}
# NAME(_KEY|_SECRET|_TOKEN|PASSWORD...) = value; group 1 is the value
GENERIC = re.compile(r"""(?ix)\b[\w.-]*(?:key|secret|token|passw(?:or)?d|pwd)[\w.-]*["']?\s*[:=]\s*["']?([^\s"'`,;)]{8,})""")
PLACEHOLDER = re.compile(r"(?i)^[$<{%(]|example|changeme|placeholder|redacted|xxxx|your[_-]|\.\.\.|\*\*\*|^(?:none|null|true|false)$")


def _entropy(s):
    return -sum(s.count(c) / len(s) * math.log2(s.count(c) / len(s)) for c in set(s))


def _looks_secret(v):
    """A literal, not a variable or a word: a letter plus a digit or a symbol other than . _ -; entropy over 2.5."""
    if PLACEHOLDER.search(v) or _entropy(v) < 2.5:
        return False
    return bool(re.search(r"[A-Za-z]", v) and re.search(r"[\d]|[^\w.-]", v))


def declared(project):
    """[(rule, value)] for the project's `secrets = [...]` in .lonca.toml: an env name (value read now from the environment) or
    a file (every NAME=value line's value, else the line itself). Values live in memory only; those under 8 chars are skipped."""
    out = []
    for marker in (".lonca.toml", "lonca.toml"):
        try:
            text = (Path(project) / marker).read_text()
        except (OSError, TypeError):
            continue
        m = re.search(r"^secrets\s*=\s*\[(.*?)\]", text, re.M | re.S)
        for item in re.findall(r'"([^"]+)"', re.sub(r"#.*", "", m.group(1))) if m else []:
            if re.fullmatch(r"[A-Za-z_]\w*", item):
                out.append((f"project-secret:{item}", os.environ.get(item, "")))
            else:
                try:
                    lines = Path(os.path.expanduser(item)).read_text().splitlines()
                except OSError:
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
    if any(_looks_secret(m.group(1)) for m in GENERIC.finditer(line)):
        hits.append("generic-secret-assignment")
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


def redact(path, name, project="."):
    """Replace every match of rule `name` (a RULES name, `generic-secret-assignment`, a `project-secret...` name, or `all`) in the
    file with [REDACTED:name]; returns the number of lines changed. Writes a temp file, then renames it over the original."""
    lits = declared(project)
    want = lambda n: name in ("all", n)
    out, changed = [], 0
    for line in Path(path).read_text(errors="replace").splitlines(keepends=True):
        new = line
        for n, rx in RULES.items():
            if want(n):
                new = re.sub(rx, f"[REDACTED:{n}]", new)
        if want("generic-secret-assignment"):
            new = GENERIC.sub(lambda m: m.group(0).replace(m.group(1), "[REDACTED:generic-secret-assignment]") if _looks_secret(m.group(1)) else m.group(0), new)
        for r, v in lits:
            if want(r):
                new = new.replace(v, f"[REDACTED:{r}]")
        changed += new != line
        out.append(new)
    tmp = Path(str(path) + ".redact.tmp")
    tmp.write_text("".join(out))
    os.replace(tmp, path)
    return changed
