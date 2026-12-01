"""Private project registrations and the resources created for their sessions."""
import hashlib
import json
import os
import secrets
from pathlib import Path
import subprocess
import tempfile

HOME = Path.home().resolve()
STATE = HOME / ".local/state/lonca"
REGISTRY = STATE / "projects"
BIN = Path(__file__).resolve().parent
CGROUP = Path("/sys/fs/cgroup")


def in_lane():
    guards = {(BIN.parent / "shims").resolve(), (HOME / "lonca/shims").resolve()}
    return bool(os.environ.get("LONCA_LANE")) or any(Path(p).resolve() in guards for p in os.get_exec_path())


def key(path):
    return hashlib.sha256(os.fsencode(path)).hexdigest()


def identity(path):
    st = path.stat()
    return [st.st_dev, st.st_ino]


def registered():
    result = {}
    for record in REGISTRY.glob("*.json"):
        data = json.loads(record.read_bytes())
        root = Path(data["root"])
        if root.resolve() == root and record.stem == key(root) and any(
            (root / marker).is_file() for marker in (".lonca.toml", "lonca.toml")
        ):
            result[root] = data
    return result


def names(projects):
    result = set()
    for root in projects:
        proc = subprocess.run([BIN / "lonca-project", root], capture_output=True, text=True,
                              env={k: v for k, v in os.environ.items() if k != "LONCA_PROJECT"})
        if proc.returncode == 0:
            result.add(proc.stdout.rstrip("\n").split("\t")[0])
    return result


def save(path, data):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(data, out)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def remember(root, kind, path):
    directory = STATE / "activity" / key(root) / kind
    receipt = {"path": str(path), "identity": identity(path)}
    if kind == "temp":
        # A deleted directory's inode may be reused by an unrelated replacement.
        receipt["token"] = secrets.token_hex(16)
        with (path / ".lonca-temp-owner").open("x") as marker:
            marker.write(receipt["token"])
    save(directory / (key(path) + ".json"), receipt)


def forget_activity(root):
    directory = STATE / "activity" / key(root)
    if directory.resolve() != directory:
        raise ValueError(f"refusing symlink: {directory}")
    for kind in ("lane", "temp", "watch", "backup"):
        subdir = directory / kind
        if not subdir.is_dir() or subdir.is_symlink():
            continue
        for file in subdir.glob("*.json"):
            if len(file.stem) == 64 and all(c in "0123456789abcdef" for c in file.stem) and not file.is_symlink():
                file.unlink()
        if not any(subdir.iterdir()):
            subdir.rmdir()
    if directory.is_dir() and not any(directory.iterdir()):
        directory.rmdir()


def forget_resource(root, kind, path):
    (STATE / "activity" / key(root) / kind / (key(path) + ".json")).unlink(missing_ok=True)


def resources(root, kind):
    for receipt in (STATE / "activity" / key(root) / kind).glob("*.json"):
        try:
            data = json.loads(receipt.read_bytes())
            path = Path(data["path"])
            if path.resolve() == path and receipt.stem == key(path) and data["identity"] == identity(path):
                if kind == "temp":
                    marker = path / ".lonca-temp-owner"
                    if marker.is_symlink() or not marker.is_file() or marker.read_text() != data["token"]:
                        continue
                yield path
        except (OSError, ValueError, KeyError):
            continue


def records(projects):
    for root, project in projects.items():
        name = None
        for file in resources(root, "lane"):
            try:
                rec = json.loads(file.read_bytes())
                # Fields every record reader uses; anything else is not a lane record.
                if not all(isinstance(rec[k], str) for k in ("name", "worktree", "result", "repo", "project", "temp")):
                    continue
                repo = Path(rec["repo"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if rec["project"] != str(root) and rec.get("base") == "-" and file == Path(rec["result"] + ".lane.json"):
                # A read lane on a temp copy whose marker carries this project's name counts as this project's.
                name = names([root]) if name is None else name
                copy = Path(rec["project"])
                if copy.resolve() == copy and repo.resolve() == repo and repo.is_relative_to(copy) and names([copy]) == name:
                    yield file, {**rec, "project": str(root)}
                continue
            entry = project["repos"].get(str(repo), {})
            if not (rec["project"] == str(root) and entry.get("ready") and
                    file == Path(rec["result"] + ".lane.json") and repo.resolve() == repo and
                    (repo / ".git").is_dir() and identity(repo / ".git") == entry["identity"]):
                continue
            yield file, rec


def lane_worktree(rec):
    repo, wt = Path(rec["repo"]), Path(rec["worktree"])
    if rec.get("base") == "-":
        return False
    branch = rec["branch"]
    expected = HOME / ".herdr/worktrees" / f"{repo.parent.name}-{repo.name}" / branch.replace("/", "-")
    if not wt.is_dir() or wt.resolve() != wt or wt != expected or identity(wt) != rec.get("worktree_id"):
        return False
    git = subprocess.run(["git", "-C", wt, "rev-parse", "--path-format=absolute", "--git-common-dir",
                          "--symbolic-full-name", "HEAD"], capture_output=True, text=True)
    return git.returncode == 0 and git.stdout.splitlines() == [str(repo / ".git"), "refs/heads/" + branch]


def remove_lane_containers(closed, dry=False):
    """Remove the containers (and compose networks) of closed lanes: label lonca.lane=<lane> or the reserved compose
    project lonca-lane-<lane> (both set by the docker shim). Nothing else is touched; volumes stay. Returns log lines."""
    closed = {n for n in closed if n}
    if not closed:
        return []
    fmt = '{{.ID}}\t{{.Names}}\t{{.Label "lonca.lane"}}\t{{.Label "com.docker.compose.project"}}'
    try:
        ps = subprocess.run(["docker", "ps", "-a", "--no-trunc", "--format", fmt], capture_output=True, text=True)
    except FileNotFoundError:
        return []
    if ps.returncode:
        return []
    out = []
    for row in ps.stdout.splitlines():
        cid, cname, label, project = (row.split("\t") + ["", "", ""])[:4]
        lane = label if label in closed else project[len("lonca-lane-"):] if project.startswith("lonca-lane-") else None
        if lane not in closed:
            continue
        inspect = subprocess.run(["docker", "inspect", "-f",
                                  '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}} {{end}}{{end}}', cid],
                                 capture_output=True, text=True)
        volumes = inspect.stdout.split()
        kept = f"; kept volumes: {' '.join(volumes)}" if volumes else ""
        if dry:
            out.append(f"would remove container {cname} of closed lane {lane}{kept}")
        elif subprocess.run(["docker", "rm", "-f", cid], capture_output=True).returncode == 0:
            out.append(f"removed container {cname} of closed lane {lane}{kept}")
        else:
            out.append(f"could not remove container {cname} of closed lane {lane}")
    # compose networks hold no data, but each takes one of docker's few address pools
    for lane in sorted(closed):
        ls = subprocess.run(["docker", "network", "ls", "--format", "{{.Name}}",
                             "--filter", "label=com.docker.compose.project=lonca-lane-" + lane], capture_output=True, text=True)
        for net in ls.stdout.split():
            if dry:
                out.append(f"would remove network {net} of closed lane {lane}")
            elif subprocess.run(["docker", "network", "rm", net], capture_output=True).returncode == 0:
                out.append(f"removed network {net} of closed lane {lane}")
    return out


def lane_work(name, fg_pid):
    """What a lane still runs besides its idle agent: short labels (program names and container names, never command
    lines: they may hold tokens), or None where /proc is missing (macOS).

    Root cause of the earlier misses: "is the lane working?" was asked of one trace (an environment variable), and a lane's
    work leaves several. The lane's work is therefore everything the lane's own records tie to it:
    - host processes: those carrying LONCA_LANE=<name> (also detached ones) and those in the lane's own systemd scope (`lane`
      starts each lane in one), so `env -i`, a tmux server or setsid started from the lane are found too;
    - containers labelled lonca.lane=<name> or in the compose project lonca-lane-<name> (the docker shim sets both);
    The agent itself and its MCP servers (the agent's children whose command line has an `mcp` word) are not work.
    Hc terminals the lane started are the caller's to add (they need hc).
    shortcut: a unit started with `systemd-run --user` (no --scope) or an MCP server not named *mcp* is not seen, when one shows up."""
    proc = Path("/proc")
    if not proc.is_dir():
        return None
    mark = b"LONCA_LANE=" + str(name).encode() + b"\0"
    pids = set()
    try:   # the lane's scope: run-<id>.scope (a shared unit such as Herdr's own is not the lane's)
        line = (proc / str(fg_pid) / "cgroup").read_text().strip().splitlines()[0]
        path = line.partition("::")[2]
        if fg_pid and os.path.basename(path).startswith("run-") and path.endswith(".scope"):
            pids |= {int(x) for x in (CGROUP / path.lstrip("/") / "cgroup.procs").read_text().split()}
    except (OSError, ValueError, IndexError):
        pass
    for p in proc.iterdir():
        try:
            if p.name.isdigit() and mark in (p / "environ").read_bytes() + b"\0":
                pids.add(int(p.name))
        except OSError:
            pass   # gone meanwhile, or not ours to read
    info = {}
    for pid in pids - {fg_pid}:
        try:
            rest = (proc / str(pid) / "stat").read_text(errors="replace").rpartition(")")[2].split()
            argv = (proc / str(pid) / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except (OSError, IndexError):
            continue
        if rest and rest[0] not in "ZX" and argv[0]:
            info[pid] = (int(rest[1]), [a for a in argv if a])

    def mcp(argv):
        return any(a == "mcp" or a.endswith("-mcp") or "mcp-server" in a for a in argv)

    agent_side, grew = {fg_pid}, True
    while grew:   # the agent's MCP servers, and what they start
        grew = False
        for pid, (ppid, argv) in info.items():
            if pid not in agent_side and ppid in agent_side and (mcp(argv) or ppid != fg_pid):
                agent_side.add(pid)
                grew = True
    found = sorted({os.path.basename(argv[0]) for pid, (ppid, argv) in info.items() if pid not in agent_side})
    return found + lane_containers(name)


def lane_containers(name):
    """Names of the running containers of a lane (label lonca.lane or compose project lonca-lane-<name>)."""
    fmt = '{{.Names}}\t{{.Label "lonca.lane"}}\t{{.Label "com.docker.compose.project"}}'
    try:
        ps = subprocess.run(["docker", "ps", "--format", fmt], capture_output=True, text=True)
    except FileNotFoundError:
        return []
    rows = [(row.split("\t") + ["", ""])[:3] for row in ps.stdout.splitlines()] if ps.returncode == 0 else []
    return [f"container {n}" for n, label, project in rows if name in (label, project[len("lonca-lane-"):] if project.startswith("lonca-lane-") else None)]
