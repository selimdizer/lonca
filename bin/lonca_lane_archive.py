"""The archive of removed lane records, `<project root>/.lonca/lanes-archive/<YYYY-MM>.jsonl`: `ai-cleanup` writes each record there before it
removes it, `lanes --archived` finds one and `lanes --restore` puts it back. Nothing else reads it, so an archived lane is never a live one."""
import json
import os
import sys
import time
from pathlib import Path

from lonca_ledger import flat, ledger_folder, open_at, read_at, shown_in_git, subfolder
from lonca_registry import (STATE, caller_project, identity, in_lane, key, lane_watch_path, read_state, records, registered, save,
                            state_lock)

FOLDER = ".lonca/lanes-archive"
_known = {}   # per project: what its archive held when this process first wrote to it, and what was added since


def receipt_path(root, file):
    return STATE / "activity" / key(root) / "lane" / (key(file) + ".json")


def same(entry):
    return json.dumps([entry.get(k) for k in ("file", "record", "pinned", "watch")], sort_keys=True)


def read_months(root, folder):
    """Every entry of the archive, oldest first. A line that cannot be read is named and left out."""
    for name in sorted(n for n in os.listdir(folder) if n.endswith(".jsonl")):
        path = root / FOLDER / name
        for number, line in enumerate((read_at(folder, path) or b"").split(b"\n"), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if not all(isinstance(entry[k], str) for k in ("name", "file", "record", "removed")) or not isinstance(json.loads(entry["record"]), dict):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                print(f"lanes: skipped line {number} of {path}: not an archived record", file=sys.stderr)
                continue
            yield entry


def archive(root, file, rec):
    """Write the lane's record, its registered values and its watch state to the archive, on disk when this returns. Raises OSError or
    ValueError when that fails: the caller then keeps the record. A record that is already there as it is now is not written again."""
    root = Path(root)
    if str(root) not in _known and shown_in_git(root, FOLDER):
        raise ValueError(f"{root / FOLDER} would show in git; run lonca init {root}")
    entry = {"name": rec["name"], "branch": rec["branch"], "brief": rec.get("brief", ""), "result": rec["result"], "lane_id": rec.get("lane_id", ""),
             "removed": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "file": str(file), "record": file.read_bytes().decode(),
             "pinned": read_state(receipt_path(root, file)).get("pinned"), "watch": read_state(lane_watch_path(rec))}
    path = root / FOLDER / f"{entry['removed'][:7]}.jsonl"
    with ledger_folder(root) as top:
        folder = subfolder(top, path.parent)
        try:
            if str(root) not in _known:
                _known[str(root)] = {same(e) for e in read_months(root, folder)}
            if same(entry) in _known[str(root)]:
                return
            with os.fdopen(open_at(folder, path.name, os.O_RDWR | os.O_APPEND | os.O_CREAT, path), "ab") as out:
                size = os.fstat(out.fileno()).st_size
                # A write that broke off earlier left half a line: it must not swallow this one.
                cut = size and os.pread(out.fileno(), 1, size - 1) != b"\n"
                out.write((b"\n" if cut else b"") + json.dumps(entry).encode() + b"\n")
                out.flush()
                os.fsync(out.fileno())
            if not size:
                os.fsync(folder)
                os.fsync(top)
        finally:
            os.close(folder)
    _known[str(root)].add(same(entry))


def archived(root):
    """The archived lanes, newest first, one entry per record file; not the ones whose record is back in place."""
    if not (root / FOLDER).is_dir():
        return []
    with ledger_folder(root) as top:
        folder = subfolder(top, root / FOLDER, create=False)
        try:
            latest = {}
            for entry in read_months(root, folder):
                latest.pop(entry["file"], None)
                latest[entry["file"]] = entry
        finally:
            os.close(folder)
    return [e for e in reversed(list(latest.values())) if not os.path.lexists(e["file"])]


def show(entries):
    for e in entries:
        print(f"{flat(e['name'])}  removed {flat(e['removed'])}  id {flat(str(e.get('lane_id') or '-'))}\n"
              f"  branch {flat(str(e.get('branch')))}  brief {flat(str(e.get('brief') or '-'))}\n  report {flat(str(e.get('result')))}")


def restore(root, who):
    if in_lane():
        sys.exit("lanes: only the lead or the owner restores a lane's record")
    found = [e for e in archived(root) if who in (e["name"], e.get("lane_id"), e.get("result"))]
    if not found:
        sys.exit(f"lanes: no archived lane {who} in {root} (lanes --archived lists them)")
    if len(found) > 1:
        show(found)
        sys.exit(f"lanes: {len(found)} archived lanes match {who}; name one by its id or its report")
    entry = found[0]
    projects = {root: registered()[root]}
    if any(rec["name"] == entry["name"] for _, rec in records(projects)):
        sys.exit(f"lanes: a lane named {entry['name']} has a record now; nothing was restored")
    file, rec = Path(entry["file"]), {**json.loads(entry["record"]), "project": str(root)}
    if not isinstance(rec.get("temp"), str) or file != Path(f"{rec.get('result')}.lane.json"):
        sys.exit(f"lanes: the archived record of {entry['name']} is damaged; nothing was restored")
    watch, receipt = lane_watch_path(rec), receipt_path(root, file)
    with state_lock(watch):
        file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with open(file, "x", encoding="utf-8", newline="") as out:   # never over another record
            out.write(entry["record"])
            out.flush()
            os.fsync(out.fileno())
        save(receipt, {"path": str(file), "identity": identity(file), **({"pinned": entry["pinned"]} if entry.get("pinned") is not None else {})}, sync=True)
        # `restored_at`: ai-cleanup leaves the record alone for a day.
        save(watch, {**(entry.get("watch") or {}), "restored_at": time.time()}, sync=True)
        if not any(f == file for f, _ in records(projects)):
            for path in (file, receipt, watch):
                path.unlink(missing_ok=True)
            sys.exit(f"lanes: {entry['name']} no longer fits this project (its repo or folder changed); nothing was restored")
    print(f"restored the record of lane {entry['name']}: {file}")


def main(args):
    if args[0] == "--restore" and len(args) != 2:
        sys.exit("usage: lanes --restore <name, id or report>")
    root = caller_project()
    if not root or Path(root) not in registered():
        sys.exit("lanes: run this in a folder of a registered Lonca project")
    root = Path(root)
    try:
        if args[0] == "--restore":
            return restore(root, args[1])
        words = [w.lower() for w in args[1:]]
        found = [e for e in archived(root) if all(w in " ".join(str(e.get(k)) for k in ("name", "branch", "brief", "result", "lane_id", "record")).lower() for w in words)]
    except (OSError, ValueError) as error:
        sys.exit(f"lanes: {error}")
    show(found)
    if not found:
        print("No archived lanes" + (f" match {' '.join(args[1:])}." if words else "."))
