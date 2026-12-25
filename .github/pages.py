#!/usr/bin/env python3
"""`lonca page` in a throwaway HOME: what a page looks like, hostile text, embedded pictures, changed files, and the viewer."""
import base64
import hashlib
import re
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

LONCA = Path(__file__).resolve().parents[1] / "bin/lonca"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lane may not open pages
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class Tags(HTMLParser):
    """Every element of a page as a browser would see it, and its text."""
    def __init__(self, page):
        super().__init__()
        self.found, self.text = [], ""
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.found.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text += data

    def named(self, name):
        return [attrs for tag, attrs in self.found if tag == name]


with tempfile.TemporaryDirectory() as tmp:
    h = Path(tmp).resolve()
    root, bin_ = h / "shop", h / "bin"
    (root / "sub").mkdir(parents=True)
    bin_.mkdir()
    (root / ".lonca.toml").write_text('name = "shop"\n')
    env = {"HOME": str(h), "XDG_CONFIG_HOME": str(h / ".config"), "GIT_CONFIG_GLOBAL": str(h / ".gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
           "PATH": f"{bin_}:/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8", "DISPLAY": ":fake"}
    pages, opened = root / ".lonca/pages", h / "opened"
    for name in ("xdg-open", "open"):
        (bin_ / name).write_text(f'#!/bin/sh\nprintf "%s\\n" "$1" > "{opened}"\n')
        (bin_ / name).chmod(0o755)

    def page(*args, body=None, ok=True, cwd=root, **more):
        p = subprocess.run([sys.executable, LONCA, "page", *map(str, args)], input=body, capture_output=True, text=True, cwd=cwd, env={**env, **more})
        assert (p.returncode == 0) == ok and "Traceback" not in p.stderr, (args, p.returncode, p.stdout, p.stderr)
        return p.stdout.strip() if ok else p.stderr

    def new(name, body, *args, **more):
        path = Path(page("new", name, "--body-file", "-", *args, body=body, **more))
        return path, path.read_text()

    assert page("list") == "No pages." and not pages.exists()

    # A report: every block an agent uses.
    path, text = new("load-test", """# Load test & result

First **bold** and `a < b`, *soft*, [docs](https://example.com/?a=1&b=2), snake_case_name.
Same paragraph.

| run | ms |
|---|--:|
| one `a\\|b` | 12 |
| two | 9 |

- [x] done
- open
  1. nested

3. three
4. four

> [!WARNING]
> Watch **this**.

> quoted

<details>
<summary>Full log</summary>

```sh
if x; then
	echo "<b>"
```

</details>

---
#### Small
""", cwd=root / "sub")
    assert path == pages / "load-test.html" and path.stat().st_mode & 0o777 == 0o600
    tags = Tags(text)
    assert "<title>Load test &amp; result</title>" in text and text.count("Load test &amp; result") == 2   # the first heading is the title, once
    for part in ("<strong>bold</strong>", "<code>a &lt; b</code>", "<em>soft</em>", '<a href="https://example.com/?a=1&amp;b=2">docs</a>', "snake_case_name",
                 "<td>one <code>a|b</code></td>", '<th class="num">ms</th>', '<td class="num">12</td>', "<li>☑\ufe0e done</li>", "<li>open\n<ol>\n<li>nested</li>",
                 '<ol start="3">', '<div class="warning">', "<blockquote>\n<p>quoted</p>", "<details>\n<summary>Full log</summary>",
                 "<pre><code>if x; then\n    echo &quot;&lt;b&gt;&quot;\n</code></pre>", "<hr>", "<h4>Small</h4>"):
        assert part in text, (part, text)

    # One file that loads nothing: the policy comes first and allows only this page's own style and script, by hash.
    policy = next(a["content"] for a in tags.named("meta") if a.get("http-equiv") == "Content-Security-Policy")
    assert text.index("Content-Security-Policy") < min(text.index("<title"), text.index("<style"), text.index("<script"))
    rules = dict(r.strip().split(" ", 1) for r in policy.split(";"))
    for name, tag in (("script-src", "script"), ("style-src", "style")):
        inside = re.search(f"<{tag}>(.*?)</{tag}>", text, re.S)[1]
        assert rules.pop(name) == "'sha256-" + base64.b64encode(hashlib.sha256(inside.encode()).digest()).decode() + "'", name
        assert not re.search(r"url\(|@import|https?:|innerHTML|fetch|eval", inside), name
    assert rules == {"default-src": "'none'", "img-src": "data:", "base-uri": "'none'", "form-action": "'none'"}
    # The colors are the themes' own.
    assert "--claude:#c22f5a" in text and "--claude:#ea7a98" in text and "prefers-color-scheme:dark" in text.replace(" ", "")

    # Hostile text stays text, wherever it stands.
    evil = """<script>alert(1)</script> <img src=x onerror=alert(1)> <meta http-equiv="refresh" content="0;url=https://evil.example">
[a](javascript:alert(1)) [b](data:text/html,x) [c](https://e.example/"onmouseover="x) [d](file:///etc/passwd) ![e](https://evil.example/p.png)
</main></body><style>*{}</style> `</code><script>` **<b onclick=x>** <!-- c --> \x1b[31m \u202e """
    _, text = new("evil", f"""{evil}

# {evil.splitlines()[0]}

| {evil.splitlines()[0]} | x |
|---|---|
| </td><iframe src="https://evil.example"> | y |

- </li><object data=x>

> [!NOTE]
> </div><svg onload=x>

<details open onclick="x">
<details>
<summary></summary><script>x</script></summary>

```"><script>
</code></pre><script>x</script>
```
""", "--title", '</title><script>alert(1)</script>"')
    tags = Tags(text)
    assert not {t for t, _ in tags.found} & {"img", "iframe", "object", "svg", "b", "link", "base", "form"}, tags.found
    assert len(tags.named("script")) == len(tags.named("style")) == len(tags.named("main")) == 1
    assert [a.get("http-equiv") for a in tags.named("meta")].count("refresh") == 0
    assert all(a["href"].startswith("https://") and set(a) == {"href"} for a in tags.named("a")), tags.named("a")
    assert not any(k.startswith("on") for _, a in tags.found for k in a)
    assert "\x1b" not in text and "\u202e" not in text and "javascript:alert(1)" in tags.text and "<!-- c -->" in tags.text
    page("open", "evil")   # what the command writes always passes its own check

    # Input built to break the reader ends in a page, not a crash or a hang.
    for body in ("> " * 3000 + "x", "\n".join(" " * n + "- x" for n in range(300)), "<details>\n" * 500, "*" * 20000, "`" * 20000, "[" * 20000,
                 "|" * 5000 + "\n" + "|-" * 5000, "```\nnever closed", "# \n#\n-\n>\n1.\n|\n"):
        new("odd", body, "--title", "t", "--replace")
        page("open", "odd")

    # Pictures: only real ones, embedded; the path counts from the Markdown file. Anything else stays text, with a warning.
    run = h / "runs/lane"
    run.mkdir(parents=True)
    (run / "shot.png").write_bytes(PNG)
    (run / "secret.png").write_text("not a picture: hunter2")
    (run / "report.md").write_text('# R\n\n![before "x"](shot.png)\n\n![s](secret.png) ![gone](gone.png)\n')
    p = subprocess.run([sys.executable, LONCA, "page", "new", run / "report.html", "--body-file", run / "report.md"], capture_output=True, text=True, cwd=root, env=env)
    text = (run / "report.html").read_text()
    assert p.returncode == 0 and p.stdout.strip() == str(run / "report.html"), p
    assert [a["alt"] for a in Tags(text).named("img")] == ['before "x"'] and base64.b64encode(PNG).decode() in text
    assert "hunter2" not in text and "![gone](gone.png)" in text and "secret.png" in p.stderr and "gone.png" in p.stderr, p.stderr

    # Names, titles, overwriting.
    before = path.read_bytes()
    assert "--replace" in page("new", "load-test", "--body-file", "-", body="# other", ok=False) and path.read_bytes() == before
    new("load-test", "# Second", "--replace")
    assert "Second" in path.read_text()
    assert "--title" in page("new", "untitled", "--body-file", "-", body="no heading", ok=False)
    for name in ("Bad Name", "../up", "x;y", ".hidden", str(run / "a b.html"), str(run / "$(x).html"), str(run / "report.txt")):
        page("new", name, "--body-file", "-", body="# x", ok=False)
        page("open", name, ok=False)
    page("new", h / "missing/x.html", "--body-file", "-", body="# x", ok=False)
    page("new", "x", "--body-file", "-", body="# x", ok=False, cwd=h)   # no project here

    # The list: newest first, one line each, also for a file that is no page.
    (pages / "load-test.html").write_text(re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d", "2020-01-02 03:04", path.read_text()))
    (pages / "broken.html").write_text("<h1>\x1b[31mx</h1>")
    listed = page("list").splitlines()
    assert len(listed) == 4 and listed[-2].split() == ["load-test", "2020-01-02", "03:04", "Second"], listed
    assert listed[-1].split(maxsplit=1) == ["broken", "(not a Lonca page)"], listed

    # Git: refused where the page would show, fine once hidden.
    subprocess.run(["git", "init", "-q", root], check=True, env=env)
    assert "would show in git" in page("new", "shown", "--body-file", "-", body="# x", ok=False)
    assert "would show in git" in page("new", root / "sub/x.html", "--body-file", "-", body="# x", ok=False)
    (root / ".git/info/exclude").write_text("/.lonca\n")
    new("shown", "# x")

    # Open: by name or by file, in the system's browser.
    page("open", "load-test")
    assert opened.read_text().strip() == str(path)
    page("open", run / "report.html")
    assert opened.read_text().strip() == str(run / "report.html")
    # A page somebody changed: what lies outside the content is written anew, and content Lonca does not write is refused.
    good = path.read_text()
    path.write_text(good.replace("<head>", '<head><script src="https://evil.example/x.js"></script>').replace("default-src 'none'", "default-src *"))
    page("open", "load-test")
    assert path.read_text() == good
    opened.unlink()
    for bad in ('<meta http-equiv="refresh" content="0;url=https://evil.example">', "<scr<p>ipt>x</script>", '<img src="https://evil.example/x.png" alt="">',
                '<a href="javascript:x">y</a>', '<p onclick="x">', '<iframe srcdoc="&lt;script&gt;">', "<SCRIPT>x</SCRIPT>", "</main><script>x</script><main>", "<!-- -->"):
        path.write_text(good.replace("</main>", bad + "</main>"))
        assert "not a Lonca page" in page("open", "load-test", ok=False), bad
        assert not opened.exists()
    path.write_text(good)
    page("open", "gone", ok=False)
    path.unlink()
    path.symlink_to(run / "report.html")
    assert "symlink" in page("open", "load-test", ok=False)
    assert "symlink" in page("new", "load-test", "--replace", "--body-file", "-", body="# x", ok=False)
    path.unlink()

    # A lane writes pages; only the lead or the owner opens them.
    new("from-lane", "# L", LONCA_LANE="1")
    assert "path in your report" in page("open", "from-lane", ok=False, LONCA_LANE="1") and not opened.exists()

    # No screen: the path and what to set. With a viewer of your own: that command, no quoting surprises, its failure told.
    if sys.platform != "darwin":
        assert "page_viewer" in page("open", "from-lane", ok=False, DISPLAY="") and not opened.exists()
    config = h / ".config/lonca/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f"""page_viewer = 'printf "%s|%s" "$1" "$(basename "$1")" > "{h}/viewed"'\n""")
    page("open", "from-lane", DISPLAY="")
    assert (h / "viewed").read_text() == f"{pages}/from-lane.html|from-lane.html" and not opened.exists()
    config.write_text('page_viewer = "exit 3"\n')
    assert "page_viewer" in page("open", "from-lane", ok=False)
    config.write_text("page_viewer = 5\n")
    assert "page_viewer" in page("open", "from-lane", ok=False)

    # A `.lonca/pages` that leads elsewhere is refused.
    other = h / "other"
    (other / ".lonca").mkdir(parents=True)
    (other / ".lonca.toml").write_text('name = "other"\n')
    (other / ".lonca/pages").symlink_to(run)
    for args in (("list",), ("open", "report"), ("new", "x", "--title", "x", "--body-file", "-")):
        assert "symlink" in page(*args, body="", ok=False, cwd=other)
print("pages: ok")
