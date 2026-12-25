"""`lonca stats leads`: lead turns and their list-price cost per day, from Claude Code's transcripts. Prints numbers only."""
import argparse, collections, json, os, re
from datetime import date, datetime, timedelta
from pathlib import Path

# $ per million tokens: input, 5-minute cache write, 1-hour cache write, cache read, output (list prices, 2026-12-24).
# The longest matching prefix wins.
PRICES = {"fable-5-2": (8, 10, 16, .2, 40), "fable-5-1": (10, 12.5, 20, .25, 50), "fable-5": (10, 12.5, 20, 1, 50),
          "opus-5-6": (4, 5, 8, .2, 20), "opus-5-5": (4, 5, 8, .2, 20), "opus": (5, 6.25, 10, .5, 25),
          "sonnet-5-6": (2, 2.5, 4, .1, 10), "sonnet-5-5": (2, 2.5, 4, .1, 10), "sonnet-5": (2, 2.5, 4, .2, 10), "sonnet-4": (3, 3.75, 6, .3, 15),
          "haiku-5-5": (.1, .125, .2, .01, .5), "haiku-4": (1, 1.25, 2, .1, 5)}
HAIKU_LONG = (.5, .625, 1, .05, 2.5)   # haiku-5-5 above 100k tokens of context
AUTO = ("<hc from=", "[LONCA", "<task-notification>", "[SYSTEM NOTIFICATION")   # how an automatic message starts


def price(model, context):
    name = model.replace("claude-", "")
    if name.startswith("haiku-5-5") and context > 100_000:
        return HAIKU_LONG
    return next((PRICES[k] for k in sorted(PRICES, key=len, reverse=True) if name.startswith(k)), None)


def words(content):
    """The text of a message; None for a tool result, which starts nothing."""
    if isinstance(content, list):
        if any(b.get("type") == "tool_result" for b in content if isinstance(b, dict)):
            return None
        return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content or ""


def automatic(text, origin, meta):
    """True or False for what started the turn, None when the entry starts none. A prompt that a cron or /loop fired has no text of
    its own to know it by: Claude Code marks it isMeta with `turnOrigin: scheduled`."""
    if text is None:   # a tool result, whatever started the turn it is in
        return None
    text = text.lstrip()
    if text.startswith(AUTO) or origin in ("task-notification", "peer", "scheduled"):
        return True
    if not text or meta or text.startswith(("<command-", "<local-command", "[Request interrupted", "Caveat:")):
        return None
    return False


def started(o):
    """`automatic()` for one transcript entry, typed or queued; None when it starts no turn."""
    if o.get("type") == "user" and not o.get("isCompactSummary"):
        return automatic(words(o["message"].get("content")), (o.get("origin") or {}).get("kind") or o.get("turnOrigin"), o.get("isMeta"))
    a = o.get("attachment") or {}
    if o.get("type") == "attachment" and a.get("type") == "queued_command":
        return automatic(words(a.get("prompt")), (a.get("origin") or {}).get("kind") or a.get("commandMode"), a.get("isMeta"))
    return None


def projects():
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def owner_away(session, added=()):
    """The longest time between two of the owner's messages in this Claude Code session since the oldest item was `added` (as the digest
    writes it: local time), so that a second message soon after the first does not hide it. Without an item, the time between the last
    two; None when it cannot be read."""
    path = next(projects().glob(f"*/{session}.jsonl"), None) if re.fullmatch(r"[\w-]+", session) else None
    times = []
    with open(path or os.devnull, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"user"' in line or "queued_command" in line:
                try:
                    o = json.loads(line)
                    if started(o) is False:
                        times.append(datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")).astimezone())
                except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                    continue   # still being written, or not an entry as Claude Code writes them
    since = []
    for at in added:
        try:
            since.append(datetime.strptime(at, "%Y-%m-%d %H:%M").astimezone())
        except (ValueError, OverflowError):
            continue   # written by hand
    gaps = [later - earlier for earlier, later in zip(times, times[1:])]
    return max((gap for gap, end in zip(gaps, times[1:]) if since and end >= min(since)), default=gaps[-1] if gaps else None)


def lead_turns(path):
    """{message id: reply} of a lead's transcript, {} for any other session. The first reply after a message to the lead opens a turn."""
    turns, lead, auto, opens = {}, False, False, True
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if not any(k in line for k in ('"assistant"', '"user"', "queued_command", '"agent-setting"')):
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue   # a line still being written
            kind = o.get("type")
            if kind == "agent-setting":
                lead = lead or str(o.get("agentSetting", "")).split(":")[-1] == "lead"
            elif (by := started(o)) is not None:
                auto, opens = by, True
            elif kind == "assistant" and (u := o["message"].get("usage")) and o["message"].get("model") != "<synthetic>":
                m = o["message"]
                written = u.get("cache_creation_input_tokens") or 0
                hour = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0
                used = [u.get("input_tokens") or 0, written - hour, hour, u.get("cache_read_input_tokens") or 0, u.get("output_tokens") or 0]
                day = datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")).astimezone().date().isoformat()
                # one reply is logged once per content block, its output count growing
                t = turns.setdefault(m.get("id") or o.get("uuid"), {"day": day, "model": m.get("model", "?"), "auto": auto, "opens": opens, "used": used})
                opens = False
                t["used"] = [max(a, b) for a, b in zip(t["used"], used)]
    return turns if lead else {}


def main(argv):
    p = argparse.ArgumentParser(prog="lonca stats", description="Lead turns, model replies and their cost at list price per day. "
                                "A turn starts at each message to the lead, typed or queued; automatic: not from the owner. A lead is a Claude Code "
                                "session started with the lead agent; its subagents, lanes and leads on other CLIs are not counted.")
    p.add_argument("what", choices=["leads"])
    p.add_argument("--since", type=date.fromisoformat, default=date.today() - timedelta(days=13), help="YYYY-MM-DD, default: the last 14 days")
    args = p.parse_args(argv)
    since = args.since.isoformat()
    files = [(f.stat().st_mtime, f) for f in projects().glob("*/*.jsonl")]
    turns, days, unpriced = {}, collections.defaultdict(lambda: [0, 0, 0, 0.0]), collections.Counter()
    for changed, f in sorted(files):
        if date.fromtimestamp(changed).isoformat() >= since:
            turns = {**lead_turns(f), **turns}   # a resumed session repeats earlier replies: the first file keeps them
    for t in turns.values():
        if t["day"] < since:
            continue
        rates = price(t["model"], sum(t["used"][:4]))
        if rates is None:
            unpriced[t["model"]] += 1
        for row in (days[t["day"]], days["total"]):
            row[0] += t["opens"]
            row[1] += t["opens"] and t["auto"]
            row[2] += 1
            row[3] += sum(n * r for n, r in zip(t["used"], rates or (0,) * 5)) / 1e6
    print(f"{'day':<10} {'turns':>7} {'automatic':>9} {'replies':>8} {'usd':>9}")
    for day in sorted(days):   # "total" sorts after every date
        turned, auto, replies, usd = days[day]
        print(f"{day:<10} {turned:>7} {auto:>9} {replies:>8} {usd:>9.2f}")
    if unpriced:
        print("no price known, counted as 0: " + ", ".join(f"{m if re.fullmatch(r'[A-Za-z0-9._-]+', m) else '?'} ({n} replies)" for m, n in sorted(unpriced.items())))
