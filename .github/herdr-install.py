#!/usr/bin/env python3
"""herdr/panel.sh: install, update and remove the panel, against a fake Herdr app and a real git checkout (throwaway HOME)."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
APP = """#!/usr/bin/env python3
import json, os, shutil, sys
from pathlib import Path
home = Path(os.environ["HOME"]); app = home / ".config/herdr-app"; state = home / "app.json"
if not state.exists():
    sys.exit("herdr-app: no window is open")
s = json.loads(state.read_text())
if sys.argv[1] == "status":
    print(json.dumps({"tab": "layout", "layout": s["layout"], "overlays": ["layout"], "errors": []}, indent=2)); sys.exit()
name, args = sys.argv[2], json.loads(sys.argv[3])
layout = lambda n: app / "layouts" / (n + ".json")
if name == "layout.clone":
    if layout(args["as"]).exists(): sys.exit("cannot clone layout")
    shutil.copy(layout(args["name"]), layout(args["as"])); s["layout"] = args["as"]
elif name == "layout.switch" and layout(args["name"]).exists() and not (home / "app-stuck").exists():
    s["layout"] = args["name"]
state.write_text(json.dumps(s))
"""

with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    (h / "bin").mkdir()
    # `ssh box <command>` runs it in the server's home. Like the real one it reads its stdin to the end.
    for name, text in (("herdr-app", APP), ("ssh", '#!/bin/sh\ncat >/dev/null\n[ "$1" = box ] || exit 255\ncd "$HOME/server" && HOME=$PWD exec sh -c "$2"\n')):
        (h / "bin" / name).write_text(text)
        (h / "bin" / name).chmod(0o755)
    env = {"HOME": str(h), "PATH": f"{h / 'bin'}:/usr/local/bin:/usr/bin:/bin", "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "XDG_CONFIG_HOME": "", "TMPDIR": str(h)}

    def git(folder, *args):
        subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t@t", *args], env=env, check=True, capture_output=True)

    def panel(*args, ok=True):
        p = subprocess.run(["sh", SRC / "herdr/panel.sh", *args], env=env, capture_output=True, text=True, cwd=h, stdin=subprocess.DEVNULL)
        assert (p.returncode == 0) == ok, (args, p.stdout, p.stderr)
        assert not list(app.glob("lonca-new*")), "a half-made copy stayed"
        return p.stdout + p.stderr

    def shown():
        return json.loads((h / "app.json").read_text())["layout"]

    # What is merged is in `origin`; the checkout on this computer has work in progress.
    origin, checkout, app = h / "origin", h / "lonca", h / ".config/herdr-app"
    shutil.copytree(SRC / "herdr/app", origin / "herdr/app")
    shutil.copy(SRC / "herdr/panel.sh", origin / "herdr/panel.sh")
    (origin / "herdr/app/mods/lonca/old.js").write_text("// goes upstream\n")
    (origin / "herdr/app/themes/lonca-old.json").write_text("{}")
    (origin / "herdr/app/themes/lonca-worn.json").write_text("{}")
    git(origin, "init", "-q", "-b", "main")
    git(origin, "add", ".")
    git(origin, "commit", "-q", "-m", "one")
    git(h, "clone", "-q", str(origin), str(checkout))
    shutil.copytree(checkout, h / "server/lonca")
    (checkout / "herdr/app/mods/lonca/main.js").write_text("// half-written\n")
    (checkout / "herdr/app/mods/lonca/draft.js").write_text("// untracked\n")
    for lonca in (checkout, h / "server/lonca"):
        (lonca / "herdr/panel.sh").write_text("echo from the working tree; exit 9\n")
    for name in ("main", "mine"):
        (app / "layouts").mkdir(parents=True, exist_ok=True)
        (app / "layouts" / f"{name}.json").write_text(json.dumps({"mods": [name]}))
    (app / "themes").mkdir()
    (app / "themes/own.json").write_text("{}")
    (app / "themes/lonca-by-hand.json").write_text("{}")   # the person's own, whatever its name
    mod, themes = app / "mods/lonca", app / "themes"
    names = lambda folder: sorted(p.name for p in folder.iterdir())

    assert "open the Herdr app" in panel("install", ok=False) and not mod.exists()
    (h / "app.json").write_text('{"layout": "mine"}')

    # Install: the merged files, not the checkout's; in a copy of the shown layout, which then shows.
    panel("install")
    merged = names(origin / "herdr/app/mods/lonca")
    assert names(mod) == merged and (mod / "main.js").read_bytes() == (origin / "herdr/app/mods/lonca/main.js").read_bytes()
    assert shown() == "lonca" and json.loads((app / "layouts/lonca.json").read_text()) == {"mods": ["mine"]}
    assert set(names(themes)) == {"own.json", "lonca-by-hand.json", *names(origin / "herdr/app/themes")}

    # Update: files that went upstream go here too; a theme in use stays; the layout the person looks at stays.
    git(origin, "rm", "-q", "herdr/app/mods/lonca/old.js", "herdr/app/themes/lonca-old.json", "herdr/app/themes/lonca-worn.json")
    git(origin, "commit", "-q", "-m", "two")
    (app / "layouts/lonca.json").write_text(json.dumps({"theme": {"dark": "lonca-worn", "light": "lonca-light"}}))
    (h / "app.json").write_text('{"layout": "main"}')
    assert "lonca-worn" in panel("install")
    assert "old.js" not in names(mod) and names(mod) == names(origin / "herdr/app/mods/lonca")
    assert "lonca-old.json" not in names(themes) and {"lonca-worn.json", "own.json", "lonca-by-hand.json"} <= set(names(themes)) and shown() == "main"

    # From a server; and when that fails, what is installed stays as it was.
    (h / "app.json").write_text('{"layout": "lonca"}')
    panel("install", "box")
    before = {p: p.read_bytes() for p in app.rglob("*") if p.is_file()}
    panel("install", "nowhere", ok=False)
    panel("install", "-oProxyCommand=x", ok=False)
    assert {p: p.read_bytes() for p in app.rglob("*") if p.is_file()} == before

    # Remove: nothing goes while the panel's layout still shows.
    (h / "app-stuck").touch()
    assert "still shows" in panel("remove", ok=False)
    assert {p: p.read_bytes() for p in app.rglob("*") if p.is_file()} == before
    (h / "app-stuck").unlink()
    # The layout from before the install is back; a theme another layout uses stays.
    (app / "layouts/main.json").write_text(json.dumps({"theme": {"dark": "lonca-dark", "light": "x"}}))
    assert "lonca-dark" in panel("remove")
    assert shown() == "mine" and not mod.exists() and names(app / "layouts") == ["main.json", "mine.json"]
    assert names(themes) == ["lonca-by-hand.json", "lonca-dark.json", "own.json"], names(themes)
    assert "not installed" in panel("remove", ok=False)

    # Its layout from before is gone meanwhile: the app's own one.
    (h / "app.json").write_text('{"layout": "mine"}')
    panel("install")
    (app / "layouts/mine.json").unlink()
    panel("remove")
    assert shown() == "main"
    assert "usage" in panel(ok=False)

    # The README's own lines: script and files from origin/main, whatever the working trees hold.
    lines = [line for line in (SRC / "README.md").read_text().splitlines() if "panel.sh" in line and line.startswith(("git ", "ssh "))]
    assert len(lines) == 2, lines
    for line in lines:
        line = line.replace("ssh server", "ssh box").replace("install server", "install box")
        for command, there in ((line, True), (line.replace("install box", "remove").replace("install", "remove"), False)):
            p = subprocess.run(["sh", "-c", command], env=env, capture_output=True, text=True, cwd=h, stdin=subprocess.DEVNULL)
            assert p.returncode == 0 and mod.exists() == there and (shown() == "lonca") == there, (command, p)

print("herdr install: ok")
