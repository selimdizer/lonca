"""When a finished lane's terminal may close, and what a message to a closed lane does. Used by tell, lane-pause and lane-watch.

A lane is finished while its delivered DONE (`done_at`, the time it was sent) is newer than everything that gives it work or
takes the DONE back: `hold_at` (a message to the lane, its QUESTION, a DONE that failed its check), a fix round, a resume, and
text someone typed into its terminal (the agent's session log shows it)."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
from lonca_registry import (RUN_ROOT, caller_project, hc_term, in_lane, key, lane_id, lane_watch_path, read_state, registered, records, save,
                            state_lock)
from lonca_stuck import input_since

BIN = Path(__file__).resolve().parent
QUEUE = RUN_ROOT / "setup/tell-queue"
RESUMING_S = 300   # a resume that takes longer has failed
# what ties a process to the terminal and lane it was started from
SESSION_ENV = {"HC_SCOPE", "HC_TERMINAL_ID", "HC_TERMINAL_SOCKET", "LONCA_LANE", "LONCA_LANE_ID", "LONCA_LANE_ENV", "LONCA_PROJECT",
               "LONCA_USER_BASH_ENV", "LONCA_TELL_AS", "BASH_ENV", "TMPDIR", "CLAUDECODE"}


def outside_env():
    return {k: v for k, v in os.environ.items() if k not in SESSION_ENV and not k.startswith(("CLAUDE_", "CODEX_COMPANION_"))}


def delivery_file(rec):
    path = lane_watch_path(rec)
    return path.with_name(path.stem + "-delivery.lock")


def delivery_lock(rec):
    """Held while a message is delivered to a lane, while an idle lane is stopped, while it gets follow-up work and while merge-pr
    removes its worktree, so none of these happens inside another."""
    return state_lock(delivery_file(rec))


def update(rec, **fields):
    path = lane_watch_path(rec)
    with state_lock(path):
        save(path, {**read_state(path), **fields})


def closes_done_lanes(rec):
    """The project's `close_done_lanes` (default on); a marker that cannot be read closes nothing."""
    p = subprocess.run([BIN / "lonca-project", "--close-done-lanes", rec["repo"]], capture_output=True, text=True)
    return p.returncode == 0 and p.stdout.strip() == "true"


def message_queued(rec):
    """True while `tell` holds a message for this lane."""
    for f in QUEUE.iterdir() if QUEUE.is_dir() else []:
        if f.suffix in (".json", ".sending"):
            try:
                if json.loads(f.read_text()).get("lane") == rec["temp"]:
                    return True
            except FileNotFoundError:
                pass   # delivered meanwhile
            except (OSError, ValueError, AttributeError):
                return True   # cannot tell whose it is
    return False


def unsaved(rec):
    """True when only the worktree holds some of the work (a change, a commit no remote has), or Git cannot tell."""
    git = lambda *a: subprocess.run(["git", "--no-optional-locks", "-C", rec["worktree"], *a], capture_output=True, text=True)
    return any(r.returncode or r.stdout for r in (git("status", "--porcelain"), git("rev-list", "-1", "HEAD", "--not", "--remotes")))


def finished(rec):
    st = read_state(lane_watch_path(rec))
    since = max(st.get(k) or 0 for k in ("hold_at", "round_at", "resumed_at", "resuming_at"))
    return (not st.get("closed") and (st.get("done_at") or 0) > since and os.path.isfile(rec["result"])
            and not input_since(rec, st["done_at"]) and closes_done_lanes(rec) and not message_queued(rec) and not unsaved(rec))


def sent_done(rec, to, text):
    """What delivering this message of the lane `rec` sets off: a request for done_delivered() when it is the DONE `lane-done`
    recorded in the lane's state after its check passed, else None. The time is the recorded one: a repeat outranks no later hold."""
    sent = read_state(lane_watch_path(rec)).get("done_sent") or {}
    if to == rec.get("lead") and sent.get("key") == key(text):
        return {"done_at": sent["at"], "result": rec["result"], "temp": rec["temp"]}
    return None


def done_delivered(request):
    """The lead has the lane's DONE: remember it and start the closer, which waits for the agent to go idle. The closer is detached:
    it must outlive the lane it stops (and lane-watch's service, whose flush delivers a queued DONE)."""
    rec = next((r for _, r in records(registered()) if r["result"] == request["result"] and r["temp"] == request["temp"]), None)
    if rec is None or rec.get("base") == "-":
        return
    update(rec, done_at=request["done_at"])
    if not finished(rec):
        return
    detached([sys.executable, str(BIN / "lane-pause"), "close-done", lane_id(rec) or rec["name"]], rec["repo"])


def detached(cmd, cwd):
    """Start a command that outlives this lane or service: in a scope and session of its own, without the lane's variables."""
    env = outside_env()
    scope = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--"]
    if shutil.which("systemd-run") and subprocess.run([*scope, "true"], env=env, capture_output=True).returncode == 0:
        cmd = scope + cmd
    subprocess.Popen(cmd, env=env, cwd=cwd, start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stopped(rec):
    """Paused, with no live terminal: a message has to resume it first."""
    st = read_state(lane_watch_path(rec))
    if not st.get("paused") or st.get("closed"):
        return False
    term, known = hc_term(rec["name"])
    return known and term.get("state") != "live"


def resuming(rec):
    """Another `lane --resume` started this lane and it is not ready: text typed now would be lost."""
    st = read_state(lane_watch_path(rec))
    return bool(st.get("paused")) and time.time() - (st.get("resuming_at") or 0) < RESUMING_S


def resume_refused(rec):
    """Why this process may not resume the lane; "" for the lead or the owner in the lane's own project."""
    if in_lane():
        return f"lane {rec['name']} is closed, and only its lead or the owner can resume it, not a lane"
    if caller_project() != rec["project"]:
        return f"lane {rec['name']} is closed and can only be resumed from inside its own project"
    return ""


def lane_of(to, term, known):
    """The lane a message to `to` is for (its name, lane id or terminal address, also the address its closed terminal had), or
    None; `term, known` is hc_term(to). ValueError when it fits several closed lanes."""
    if not known:
        return None
    if term.get("state") == "live":
        run = (term.get("labels") or {}).get("lonca.run")
        return next((r for _, r in records(registered()) if r["temp"] == run), None) if run else None
    rows = []
    for _, rec in records(registered()):
        if rec.get("base") == "-" or rec.get("check_of"):
            continue
        st = read_state(lane_watch_path(rec))
        if st.get("paused") and not st.get("closed") and to in (rec["name"], lane_id(rec), st.get("address")):
            rows.append(rec)
    if len(rows) > 1:
        project = caller_project()
        rows = [r for r in rows if r["project"] == project] or rows
    if len(rows) > 1:
        raise ValueError(f"several closed lanes fit {to}; give one of the lane ids " + ", ".join(lane_id(r) or r["result"] for r in rows))
    return rows[0] if rows else None


def resume(rec, text=None, fix=None):
    """`lane --resume` with the message as the agent's first prompt; "" when it runs, else why not. The new terminal belongs to the
    lane's lead, also when the owner or a queue flush sends the message."""
    env = outside_env()
    lead = read_state(lane_watch_path(rec)).get("lead") or rec.get("lead")
    if lead and hc_term(lead)[0].get("state") == "live":
        env["HC_TERMINAL_ID"] = lead
    r = subprocess.run([BIN / "lane", "--resume", str(lane_id(rec) or rec["name"]), *(["--message", text] if fix is None else [fix])],
                       cwd=rec["repo"], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if r.returncode == 0:
        sys.stderr.write(r.stderr)   # empty unless something is off, e.g. a new session because the old one is gone
        print(f"resumed lane {rec['name']}")
        return ""
    return f"lane {rec['name']} is closed and could not be resumed: " + (" ".join(r.stderr.split())[-600:] or f"exit {r.returncode}")
