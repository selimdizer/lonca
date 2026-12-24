"""What wakes a lead and what waits (lonca#2691): `tell` types a message only when it asks for something. Every typed message
makes the lead re-read its whole context, so informational ones go to its inbox, ~/.local/state/lonca/inbox/
<address>-<created_ms>.jsonl: one line per message, {"at", "to", "from", "kind", "text"}. The name holds the terminal's creation
time, so a reused address starts empty. The .json beside it holds how many lines the lead has read and what was typed lately."""
import argparse, json, os, re, sys, time
from lonca_registry import STATE, hc_term, key, read_state, save, state_lock

INBOX = STATE / "inbox"
KEEP, REPEAT = 30 * 86400, 3600   # an inbox nothing was added to for this long goes; a repeat within this time is a duplicate
# Only these wait. Everything else wakes, known (DONE, QUESTION, BLOCKED, STUCK, STALLED, CHECK, READY, ...) or not:
# a missed DONE costs more than a wake.
LANE_WATCH = {"paused": re.compile(r"paused \S+: lane --resume \S+ <fix-file>"),
              "ready-in-fix-round": re.compile(r"READY \(fix round running\): ")}
LABELLED = {"fyi": re.compile(r"FYI\b"), "progress": re.compile(r"(PROGRESS|STATUS)\b"),
            "notice": re.compile(r"NOTICE\b[^\n]*\(no answer needed\)")}
MATTERS = re.compile(r"\b(DONE|QUESTION)\b|\b(?i:urgent|blocked|fail(s|ed|ing|ure|ures)?)\b")   # in a labelled message: the label is wrong
REPEATABLE = re.compile(r"(READY|NOTICE)\b")   # a repeated DONE, QUESTION or STUCK can be a new event with the same words


def informational(text):
    """The kind of a message that needs nothing from the lead; None: it wakes the lead."""
    for kind, pattern in LANE_WATCH.items():
        if pattern.match(text):
            return kind
    if MATTERS.search(text):
        return None
    return next((kind for kind, pattern in LABELLED.items() if pattern.match(text)), None)


def inbox_file(term):
    """The inbox of the terminal hc described; None for a lane (nobody reads one there) or a terminal without an identity."""
    address, created = str(term.get("address") or ""), term.get("created_ms")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", address) or not isinstance(created, int) or "lonca.run" in (term.get("labels") or {}):
        return None
    return INBOX / f"{address}-{created}.jsonl"


def entries(path):
    out = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            out.append({})   # still counted: the read mark is a number of lines
    return out


def keep(path, to, sender, text):
    """True when the message was put in the inbox instead of being typed."""
    kind = informational(text)
    try:
        if not kind and REPEATABLE.match(text) and time.time() - read_state(path.with_suffix(".json")).get("typed", {}).get(key(text), 0) < REPEAT:
            kind = "duplicate"
        if not kind:
            return False
        with state_lock(path), open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.time(), "to": to, "from": sender, "kind": kind, "text": text}) + "\n")
        return True
    except OSError as e:
        print(f"tell: cannot write {path}: {e.strerror}; typing the message instead", file=sys.stderr)
        return False


def typed(path, text):
    """Remember a delivered message whose repeat would be a duplicate."""
    if REPEATABLE.match(text):
        change(path, lambda s: {**s, "typed": {**{k: at for k, at in s.get("typed", {}).items() if time.time() - at < REPEAT},
                                               key(text): time.time()}})


def change(path, update):
    state = path.with_suffix(".json")
    try:
        with state_lock(state):
            save(state, update(read_state(state)))
    except OSError as e:
        print(f"lonca: cannot write {state}: {e.strerror}", file=sys.stderr)


def unread_line(path):
    n = len(entries(path)) - read_state(path.with_suffix(".json")).get("read", 0)
    return f"\n(inbox: {n} unread, nothing to do for them; `lonca inbox` shows them)" if n > 0 else ""


def prune():
    for f in INBOX.glob("*") if INBOX.is_dir() else []:
        if f.suffix == ".jsonl" and time.time() - f.stat().st_mtime > KEEP:
            for old in (f, f.with_suffix(".json"), f.with_suffix(".lock")):
                old.unlink(missing_ok=True)


def show(rows):
    for r in rows:
        text = "".join(c if c.isprintable() or c == "\n" else " " for c in str(r.get("text", "unreadable line")))
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r.get("at", 0)))
        print(f"{when} [{r.get('kind', '?')}] {r.get('from', '?')}: " + text.replace("\n", "\n    "), flush=True)


def main(argv):
    p = argparse.ArgumentParser(prog="lonca inbox", description="Messages for a lead that needed nothing from it and were not typed.")
    p.add_argument("terminal", nargs="?", help="a lead's address (see `leads`); default: this terminal, whose unread ones are shown and marked read")
    p.add_argument("--all", action="store_true", help="this terminal: also the ones already read")
    p.add_argument("--follow", action="store_true", help="keep printing new ones until Ctrl-C")
    args = p.parse_args(argv)
    me = os.environ.get("HC_TERMINAL_ID", "")
    if not (args.terminal or me):
        p.error("name the lead's terminal (`leads` lists them)")
    term, known = hc_term(args.terminal or me)
    if not known or not term:
        p.error(f"no terminal {args.terminal or me}" if known else "hc did not answer")
    path = inbox_file(term)
    if not path:
        p.error(f"{args.terminal or me} has no inbox (a lane's messages are always typed)")
    mine = term["address"] == me
    seen = read_state(path.with_suffix(".json")).get("read", 0) if mine and not args.all else 0
    try:
        while True:
            rows = entries(path)
            show(rows[seen:])
            if not rows[seen:] and not args.follow:
                print("No unread messages." if mine else "No messages.")
            if mine and rows[seen:]:
                change(path, lambda s: {**s, "read": len(rows)})
            seen = len(rows)
            if not args.follow:
                return
            time.sleep(2)
    except KeyboardInterrupt:
        pass
