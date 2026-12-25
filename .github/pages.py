#!/usr/bin/env python3
"""`lonca page` in a throwaway HOME: what a page looks like, hostile text, embedded pictures, changed files, and the viewer."""
import base64
import hashlib
import re
import subprocess
import sys
import tempfile
import time
from html.parser import HTMLParser
from pathlib import Path

LONCA = Path(__file__).resolve().parents[1] / "bin/lonca"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lead_shell import lead_shell  # noqa: E402

lead_shell()   # a lane may not open pages
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class Tags(HTMLParser):
    """Every element of a page as a browser would see it, and its text; Lonca's own logo apart."""
    def __init__(self, page):
        super().__init__()
        self.found, self.text, self.logo = [], "", []
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("class") == "logo" or attrs.get("rel") == "icon":
            self.logo.append((tag, attrs.get("src") or attrs.get("href")))
        else:
            self.found.append((tag, attrs))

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

First **bold** and `a < b`, *soft*, [docs](https://example.com/?a=1&b=2), [wiki](https://example.com/A_(b)), snake_case_name.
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
    for part in ("<strong>bold</strong>", "<code>a &lt; b</code>", "<em>soft</em>", '<a href="https://example.com/?a=1&amp;b=2">docs</a>', '<a href="https://example.com/A_(b)">wiki</a>', "snake_case_name",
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
    logo = "data:image/svg+xml;base64," + base64.b64encode((LONCA.parents[1] / "assets/logo.svg").read_bytes()).decode()
    assert Tags(text).logo == [("link", logo), ("img", logo)]   # in the tab and on the page, from the file itself
    assert "--claude:#2858d6" in text and "--claude:#7d9df2" in text and "prefers-color-scheme:dark" in text.replace(" ", "")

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

    # The words of a box in Turkish capitals are no box (İ is not i), and the page still opens.
    for word, box in (("TİP", None), ("TıP", None), ("WARNİNG", None), ("CAUTİON", None), ("TIP", "tip"), ("Warning", "warning")):
        _, text = new("box", f"> [!{word}] İpucu\n> metin", "--title", "t", "--replace")
        assert (f'<div class="{box}">\n<p class="kind">İpucu</p>' if box else f"<blockquote>\n<p>[!{word}] İpucu") in text, (word, text)
        page("open", "box")

    # Twice the text takes about twice the time: 80 KB of what makes a reader look for an end again and again.
    size = 80_000
    for body in ("**a ", "**a** **b ", "*a ", "~~a ", "[a](", "[a](b ", "[a]((b)", "![a](", "`a``b ", "<https://a", "https://a.", "<details>\n", "<details>\n<details>\n</details>\n",
                 "<details><summary>", "```\n", "> ", "- ", "1. ", "| a ", "\\", "<"):
        started = time.monotonic()
        new("long", body * (size // len(body)), "--title", "t", "--replace")
        assert time.monotonic() - started < 2, (body, time.monotonic() - started)
    for body in ("# a" + " " * size + "b", "# a" + " #" * (size // 2) + "b", "<details>" + " " * size + "x", "<summary>" + " " * size, "- " + " " * size + "x",
                 "".join("`" * n + "a" for n in range(1, 400)), "|" * (size // 4) + "\n" + "|-" * (size // 4) + "\n" + "|\n" * (size // 4)):
        started = time.monotonic()
        path_, text = new("long", body, "--title", "t", "--replace")
        assert time.monotonic() - started < 2 and len(text) < 20 * size, (body[:12], time.monotonic() - started, len(text))
        page("open", "long")
    started = time.monotonic()   # and a changed file does not hold `open` or `list` up either
    path_.write_text('<h1>a</h1>\n<p class="made">2026-01-01 00:00</p>\n' * 20000)
    assert "not a Lonca page" in page("open", "long", ok=False) and "not a Lonca page" in page("list") and time.monotonic() - started < 4
    path_.unlink()
    assert "2 MB" in page("new", "huge", "--title", "t", "--body-file", "-", body="word " * 420_000, ok=False)
    # A text over the limit is refused after 2 MB of it: a log of any size, from a file or a pipe, does not fill the memory.
    log = root / "big.log"
    with log.open("wb") as file:
        file.truncate(600 * 1024 * 1024)
    for source, stdin in ((log, "/dev/null"), ("-", log)):
        with open(stdin, "rb") as file:
            p = subprocess.run(["sh", "-c", 'ulimit -v 400000; exec "$@"', "sh", sys.executable, LONCA, "page", "new", "huge", "--title", "t", "--body-file", source],
                               stdin=file, capture_output=True, text=True, cwd=root, env=env)
        assert p.returncode == 2 and "2 MB" in p.stderr and "Traceback" not in p.stderr, (source, p.returncode, p.stderr[-300:])
    log.unlink()
    new("full", "ş" * (1024 * 1024), "--title", "t")[0].unlink()   # exactly 2 MB
    assert "2 MB" in page("new", "over", "--title", "t", "--body-file", "-", body="ş" * (1024 * 1024) + "x", ok=False)

    # Pictures: only real ones, embedded; the path counts from the Markdown file. Anything else stays text, with a warning.
    run = h / ".cache/ai-runs/shop"
    run.mkdir(parents=True)
    (run / "shot.png").write_bytes(PNG)
    (run / "secret.png").write_text("not a picture: hunter2")
    (run / "report.md").write_text('# R\n\n![before "x"](shot.png)\n\n![s](secret.png) ![gone](gone.png)\n')
    p = subprocess.run([sys.executable, LONCA, "page", "new", run / "report.html", "--body-file", run / "report.md"], capture_output=True, text=True, cwd=root, env=env)
    text = (run / "report.html").read_text()
    assert p.returncode == 0 and p.stdout.strip() == str(run / "report.html"), p
    assert [a["alt"] for a in Tags(text).named("img")] == ['before "x"'] and base64.b64encode(PNG).decode() in text
    assert "hunter2" not in text and "![gone](gone.png)" in text and "secret.png" in p.stderr and "gone.png" in p.stderr, p.stderr

    def pictures(body, name="album"):
        """(the page's size, its img tags, the warnings) for a page of pictures in the run folder."""
        (run / "album.md").write_text(body)
        p = subprocess.run([sys.executable, LONCA, "page", "new", run / f"{name}.html", "--title", "t", "--replace", "--body-file", run / "album.md"],
                           capture_output=True, text=True, cwd=root, env=env)
        assert p.returncode == 0, p.stderr
        text = (run / f"{name}.html").read_text()
        page("open", run / f"{name}.html")
        return len(text), Tags(text).named("img"), p.stderr.splitlines()

    # A picture shown a hundred times is in the file once, whatever its path is called; the others point to it.
    for n in range(7):
        (run / f"big{n}.png").write_bytes(PNG + bytes(9 * 1024 * 1024))
    total, shown, warned = pictures("![x](big0.png)\n\n" * 50 + f"![x]({run}/big0.png)\n\n" * 50)
    assert total < 13 * 1024 * 1024 and len(shown) == 100 and not warned, (total, len(shown), warned)
    assert shown[0]["src"].startswith("data:image/png") and all("src" not in a and a["data-picture"] == shown[0]["id"] for a in shown[1:])
    # All pictures of a page together have a limit, and so has one; a small one still fits after a large one did not.
    _, shown, warned = pictures("".join(f"![x](big{n}.png)\n" for n in range(7)) + "![x](big6.png) ![x](shot.png)")
    assert len(shown) == 6 and len(warned) == 2 and all("50 MB" in w for w in warned) and "big5.png" in warned[0] and "big6.png" in warned[1], (len(shown), warned)
    (run / "big0.png").write_bytes(PNG + bytes(10 * 1024 * 1024))
    _, shown, warned = pictures("![x](big0.png)")
    assert not shown and "10 MB" in warned[0], warned

    # Names, titles, overwriting.
    before = path.read_bytes()
    assert "--replace" in page("new", "load-test", "--body-file", "-", body="# other", ok=False) and path.read_bytes() == before
    new("load-test", "# Second", "--replace")
    assert "Second" in path.read_text()
    # Only a page Lonca wrote is replaced, and only where pages live: not a build's index.html that git ignores, not a page moved elsewhere.
    site = root / "dist"
    site.mkdir()
    for file, data in ((run / "site.html", b"<h1>Site</h1>"), (pages / "site.html", b"<!doctype html><title>x</title>"), (run / "bytes.html", b"\xff\xfe"),
                       (site / "index.html", b"<h1>Build</h1>"), (site / "page.html", before)):
        file.write_bytes(data)
        assert "not replaced" in page("new", file, "--replace", "--body-file", "-", body="# x", ok=False), file
        assert file.read_bytes() == data
        file.unlink()
    new(run / "report.html", "# Third", "--replace")
    assert "Third" in (run / "report.html").read_text()
    new(pages / "load-test.html", "# Second", "--replace")   # the same page by its file name
    assert "--title" in page("new", "untitled", "--body-file", "-", body="no heading", ok=False)
    for name in ("Bad Name", "../up", "x;y", ".hidden", str(run / "a b.html"), str(run / "$(x).html"), str(run / "report.txt")):
        page("new", name, "--body-file", "-", body="# x", ok=False)
        page("open", name, ok=False)
    assert "no folder" in page("new", h / "missing/x.html", "--body-file", "-", body="# x", ok=False)
    page("new", "x", "--body-file", "-", body="# x", ok=False, cwd=h)   # no project here

    # The list: newest first, one line each, also for a file that is no page.
    (pages / "load-test.html").write_text(re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d", "2020-01-02 03:04", path.read_text()))
    (pages / "broken.html").write_text("<h1>\x1b[31mx</h1>")
    listed = page("list").splitlines()
    assert len(listed) == 5 and listed[-2].split() == ["load-test", "2020-01-02", "03:04", "Second"], listed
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
