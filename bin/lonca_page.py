"""lonca page: a report the owner opens in a browser, as one HTML file that loads nothing and that every agent can write.

  lonca page new <slug|file.html> [--title T] --body-file F|-   write it from Markdown and print its path; --replace overwrites
  lonca page list                                               the project's pages, newest first
  lonca page open <slug|file.html>                              show it to the owner (lead or owner)

A slug is a page of the project, <project root>/.lonca/pages/<slug>.html, which git does not see. A file is for a lane's run folder.
The title is --title, or a `# heading` on the first line. The body is GitHub's Markdown: headings, lists, tables (a click on a heading
sorts), code, quotes, links, `> [!NOTE]` boxes (also TIP, IMPORTANT, WARNING, CAUTION; words after it are the box's title),
<details> with <summary> on lines of their own, and pictures: ![what it shows](shot.png) puts a PNG, JPEG, GIF or WebP file into the
page, its path counted from the Markdown file. Other HTML shows as text.
"""
import argparse
import base64
from datetime import datetime
import fcntl
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from lonca_ledger import atomic_at, clean, flat, hidden_from_git, owner_project, read_at, shown_in_git, text_of

SRC = Path(__file__).resolve().parent.parent
PAGES = ".lonca/pages"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")   # a viewer command may hand it to another shell (ssh)
DEEPEST = 20   # blocks inside blocks; deeper ones show as text
LARGEST = 10 * 1024 * 1024   # one picture
PICTURES = {"png": rb"\x89PNG\r\n\x1a\n", "jpeg": rb"\xff\xd8\xff", "gif": rb"GIF8[79]a", "webp": rb"RIFF....WEBP"}
KINDS = ("note", "tip", "important", "warning", "caution")

INLINE = re.compile(r"""
    (?<!`)(?P<ticks>`+)(?!`)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)
  | \\(?P<plain>[!-/:-@\[-`{-~])
  | !\[(?P<alt>[^\[\]]*)\]\((?P<picture>[^)\s]+)\)
  | \[(?P<label>[^\[\]]+)\]\((?P<link>[^)\s]+)\)
  | <(?P<angled>https?://[^\s<>]+)>
  | (?P<url>https?://[^\s<>"]*[^\s<>".,;:!?)'\]*])
  | \*\*(?=\S)(?P<strong>.+?)(?<=\S)\*\*
  | (?<![\w*])\*(?P<em>[^\s*](?:[^*]*[^\s*])?)\*(?![\w*])
  | ~~(?P<del>[^~]+)~~
  | (?P<br><br\s?/?>)
""", re.X | re.S)
FENCE = re.compile(r"(\s*)(`{3,}|~{3,})[^`]*")
HEADING = re.compile(r"\s{0,3}(#{1,6})(?:\s+(.*?))?(?:\s+#+)?\s*")
RULE = re.compile(r"\s{0,3}([-*_])(?:\s*\1){2,}\s*")
ITEM = re.compile(r"(\s*)([-*+]|(\d{1,9})[.)])(?:(\s+)(.*)|$)")
QUOTE = re.compile(r"\s{0,3}>\s?")
CALLOUT = re.compile(r"\s*\[!(" + "|".join(KINDS) + r")\]\s*(.*)", re.I)
DETAILS = re.compile(r"\s*<details( open)?>\s*(<summary>.*</summary>)?\s*")
CLOSED = re.compile(r"\s*</details>\s*")
SUMMARY = re.compile(r"\s*<summary>(.*)</summary>\s*")
CELLS = re.compile(r"(?<!\\)\|")

# Every tag Lonca writes into the content. `open` refuses a page with any other `<`, so a changed file cannot add one.
WRITTEN = re.compile(r"""</?(?:p|h[2-6]|ul|li|pre|code|strong|em|del|blockquote|table|thead|tbody|tr|th|td|details|summary)>|</(?:ol|a|div)>|<[hb]r>
  |<ol(?:\ start="\d+")?>|<t[hd]\ class="num">|<p\ class="kind">|<details\ open>|<div\ class="(?:table|""" + "|".join(KINDS) + r""")">
  |<a\ href="(?:https?://|mailto:)[^"<>]*">|<img\ src="data:image/(?:""" + "|".join(PICTURES) + r""");base64,[A-Za-z0-9+/=]*"\ alt="[^"<>]*">""", re.X)
PAGE = re.compile(r'<h1>([^<]*)</h1>\n<p class="made">(\d{4}-\d\d-\d\d \d\d:\d\d)</p>\n(.*)</main>', re.S)


class Markdown:
    """Markdown from an agent as HTML. Text is escaped wherever it goes; the only tags are the ones written here."""

    def __init__(self, folder):
        self.folder, self.missing = folder, []

    def picture(self, name):
        """The file as a data: address, None when it is not a picture we can put in."""
        try:
            path = self.folder / name
            if not path.is_file():   # also a web address: the page loads nothing
                raise ValueError("no such file")
            if path.stat().st_size > LARGEST:
                raise ValueError(f"larger than {LARGEST >> 20} MB")
            data = path.read_bytes()
            kind = next((k for k, start in PICTURES.items() if re.match(start, data, re.S)), None)
            if not kind:
                raise ValueError(f"not a picture ({', '.join(PICTURES)})")
        except (OSError, ValueError) as error:
            self.missing.append(f"{name}: {getattr(error, 'strerror', None) or error}")
            return None
        return f"data:image/{kind};base64,{base64.b64encode(data).decode()}"

    def inline(self, text):
        out, at = [], 0
        for m in INLINE.finditer(text):
            out += [html.escape(text[at:m.start()]), self.token(m)]
            at = m.end()
        return "".join(out) + html.escape(text[at:])

    def token(self, m):
        kind = m.lastgroup
        value = m[kind]
        if kind == "code":
            return f"<code>{html.escape(value.strip() or value)}</code>"
        if kind == "plain":
            return html.escape(value)
        if kind == "br":
            return "<br>"
        if kind == "picture" and (data := self.picture(value)):
            return f'<img src="{data}" alt="{html.escape(m["alt"])}">'
        if kind in ("angled", "url") or kind == "link" and re.match("https?://|mailto:", value):
            return f'<a href="{html.escape(value)}">{self.inline_in_link(m["label"]) if kind == "link" else html.escape(value)}</a>'
        if kind in ("strong", "em", "del"):
            return f"<{kind}>{self.inline(value)}</{kind}>"
        return html.escape(m[0])

    def inline_in_link(self, text):
        return re.sub(r"</?a\b[^>]*>", "", self.inline(text))   # a link holds no other link

    def blocks(self, lines, depth=0):
        if depth > DEEPEST:
            return f"<p>{html.escape(' '.join(lines))}</p>"
        out, i = [], 0
        while i < len(lines):
            line = lines[i]
            if not line.strip():
                i += 1
            elif m := FENCE.fullmatch(line):
                end = fence_end(lines, i)
                code = "".join(l[min(len(m[1]), indent(l)):] + "\n" for l in lines[i + 1:end])
                out.append(f"<pre><code>{html.escape(code)}</code></pre>")
                i = end + 1
            elif m := HEADING.fullmatch(line):
                level = max(2, len(m[1]))   # the page's title is its only h1
                out.append(f"<h{level}>{self.inline(m[2] or '')}</h{level}>")
                i += 1
            elif RULE.fullmatch(line):
                out.append("<hr>")
                i += 1
            elif QUOTE.match(line):
                end = next((n for n in range(i, len(lines)) if not QUOTE.match(lines[n])), len(lines))
                out.append(self.quote([QUOTE.sub("", l, count=1) for l in lines[i:end]], depth))
                i = end
            elif ITEM.fullmatch(line):
                html_, i = self.list(lines, i, depth)
                out.append(html_)
            elif (m := DETAILS.fullmatch(line)) and (end := details_end(lines, i)):
                inside = ([m[2]] if m[2] else []) + lines[i + 1:end]
                first = next((n for n, l in enumerate(inside) if l.strip()), None)
                s = SUMMARY.fullmatch(inside[first]) if first is not None else None
                body = self.blocks(inside[first + 1:] if s else inside, depth + 1)
                out.append(f"<details{m[1] or ''}>\n<summary>{self.inline_in_link(s[1]) if s else 'Details'}</summary>\n{body}\n</details>")
                i = end + 1
            elif columns := table_columns(lines, i):
                end = next((n for n in range(i + 2, len(lines)) if "|" not in lines[n]), len(lines))
                out.append(self.table(columns, [cells(l) for l in [line, *lines[i + 2:end]]]))
                i = end
            else:
                end = i + 1
                while end < len(lines) and lines[end].strip() and not starts_block(lines, end):
                    end += 1
                text = "\n".join(l.strip() for l in lines[i:end])
                out.append(f"<p>{self.inline(text)}</p>")
                i = end
        return "\n".join(out)

    def quote(self, lines, depth):
        m = CALLOUT.fullmatch(lines[0])
        if not m:
            return f"<blockquote>\n{self.blocks(lines, depth + 1)}\n</blockquote>"
        kind = m[1].lower()
        return f'<div class="{kind}">\n<p class="kind">{self.inline(m[2] or kind.capitalize())}</p>\n{self.blocks(lines[1:], depth + 1)}\n</div>'

    def list(self, lines, i, depth):
        first = ITEM.fullmatch(lines[i])
        base, ordered, items = len(first[1]), bool(first[3]), []
        while i < len(lines):
            line, m = lines[i], ITEM.fullmatch(lines[i])
            if m and len(m[1]) <= base:
                if bool(m[3]) != ordered or RULE.fullmatch(line):
                    break
                width = len(m[1] + m[2]) + min(len(m[4] or " "), 4)
                items.append([re.sub(r"^\[([ xX])\] ", lambda box: ("☐" if box[1] == " " else "☑") + "\ufe0e ", m[5] or "")])
            elif not line.strip():
                items[-1].append("")
            elif indent(line) > base:
                items[-1].append(line[min(width, indent(line)):])
            elif lines[i - 1].strip() and not starts_block(lines, i):
                items[-1].append(line)
            else:
                break
            i += 1
        out = []
        for item in items:
            while item and not item[-1]:
                item.pop()
            body = self.blocks(item, depth + 1)
            if "" not in item:   # a list without blank lines is a tight one
                body = re.sub(r"^<p>(.*?)</p>", r"\1", body, count=1, flags=re.S)
            out.append(f"<li>{body}</li>")
        name = "ol" if ordered else "ul"
        start = f' start="{int(first[3])}"' if ordered and int(first[3]) != 1 else ""
        return f"<{name}{start}>\n" + "\n".join(out) + f"\n</{name}>", i

    def table(self, columns, rows):
        def row(texts, tag):
            texts = texts + [""] * (len(columns) - len(texts))
            right = [' class="num"' if n < len(columns) and columns[n] else "" for n in range(len(texts))]
            return "<tr>" + "".join(f"<{tag}{r}>{self.inline(t)}</{tag}>" for r, t in zip(right, texts)) + "</tr>\n"
        return ('<div class="table">\n<table>\n<thead>\n' + row(rows[0], "th") + "</thead>\n<tbody>\n"
                + "".join(row(r, "td") for r in rows[1:]) + "</tbody>\n</table>\n</div>")


def indent(line):
    return len(line) - len(line.lstrip())


def fence_end(lines, i):
    """The line that closes the code block opened on line i; the end of the text when none does."""
    mark = FENCE.fullmatch(lines[i])[2]
    return next((n for n in range(i + 1, len(lines)) if lines[n].strip().startswith(mark) and not lines[n].strip().strip(mark[0])), len(lines))


def details_end(lines, i):
    """The line that closes the <details> opened on line i, None when none does."""
    level, n = 0, i
    while n < len(lines):
        if FENCE.fullmatch(lines[n]):
            n = fence_end(lines, n)
        elif DETAILS.fullmatch(lines[n]):
            level += 1
        elif CLOSED.fullmatch(lines[n]):
            level -= 1
            if not level:
                return n
        n += 1
    return None


def cells(line):
    line = line.strip()
    line = line[1:] if line.startswith("|") else line
    found = [c.strip().replace("\\|", "|") for c in CELLS.split(line)]
    return found[:-1] if len(found) > 1 and not found[-1] else found


def table_columns(lines, i):
    """For each column whether it is right-aligned, when a table starts on line i."""
    if "|" not in lines[i] or i + 1 == len(lines):
        return None
    marks = cells(lines[i + 1])
    if len(marks) != len(cells(lines[i])) or not all(re.fullmatch(":?-+:?", m) for m in marks):
        return None
    return [m.endswith(":") and not m.startswith(":") for m in marks]


def starts_block(lines, i):
    """Whether line i ends the paragraph above it. A number does only as `1.`, so a year at the start of a line stays text."""
    line, item = lines[i], ITEM.fullmatch(lines[i])
    return bool(FENCE.fullmatch(line) or HEADING.fullmatch(line) or RULE.fullmatch(line) or QUOTE.match(line) or DETAILS.fullmatch(line)
                or CLOSED.fullmatch(line) or item and item[5] and item[3] in (None, "1") or table_columns(lines, i))


def styled():
    """The stylesheet with the colors it uses taken from the Lonca themes."""
    css = (SRC / "config/page/page.css").read_text(encoding="utf-8")
    used = sorted(set(re.findall(r"var\(--(\w+)\)", css)))

    def colors(base):
        theme = json.loads((SRC / f"themes/lonca-{base}.json").read_text(encoding="utf-8"))["overrides"]
        return ":root { " + "; ".join(f"--{name}:{theme[name]}" for name in used) + " }"
    return f"{colors('light')}\n@media (prefers-color-scheme: dark) {{ {colors('dark')} }}\n{css}"


def whole(title, made, body):
    """The page around its content. The policy stands before everything it governs; it lets in this style and this script by their
    hash, and nothing from anywhere else."""
    css, js = styled(), (SRC / "config/page/page.js").read_text(encoding="utf-8")
    style, script = (base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() for text in (css, js))
    title = html.escape(title)
    return f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{script}'; style-src 'sha256-{style}'; img-src data:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{css}</style>
</head>
<body>
<main>
<h1>{title}</h1>
<p class="made">{made}</p>
{body}</main>
<script>{js}</script>
</body>
</html>
"""


def content(data):
    """(title, made, body) of a page; ValueError when it holds anything Lonca does not write."""
    m = PAGE.search(data.decode())
    if not m or "<" in WRITTEN.sub("", m[3]):
        raise ValueError("it is not what `lonca page new` writes")
    return flat(html.unescape(m[1])), m[2], m[3]


def pages_folder(parser):
    root = owner_project(parser, Path.cwd())[1].resolve()
    folder = root / PAGES
    if folder.resolve() != folder:
        raise ValueError(f"refusing symlink: {folder}")
    return root, folder


def placed(parser, name, create=False):
    """Where a slug or file name points, checked."""
    is_file = "/" in name or name.endswith(".html")
    path = Path(name)
    if not NAME.fullmatch(path.name) or is_file and path.suffix != ".html":
        parser.error(f"{name!r}: give a name of letters, digits, '.', '_' and '-', or a file with such a name that ends in .html")
    if is_file:
        path = path.parent.resolve() / path.name
        if create and path.parent.is_dir() and shown_in_git(path.parent, path.name):
            parser.error(f"{path} would show in git; give a name instead of a file, or a file in the lane's run folder")
        return path
    root, folder = pages_folder(parser)
    path = folder / f"{name}.html"
    if create:
        hidden_from_git(parser, root, f"{PAGES}/{path.name}")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def new(parser, args):
    text = clean(text_of(parser, args.body_file).replace("\r\n", "\n").expandtabs(4))
    lines = text.split("\n")
    first = next((i for i, line in enumerate(lines) if line.strip()), 0)
    heading = HEADING.fullmatch(lines[first])
    heading = flat(heading[2] or "") if heading and len(heading[1]) == 1 else ""
    title = flat(args.title or "") or heading
    if not title:
        parser.error("no title: start the text with `# Title` or give --title")
    if heading == title:
        lines = lines[first + 1:]
    path = placed(parser, args.page, create=True)
    markdown = Markdown(Path.cwd() if args.body_file == "-" else Path(args.body_file).resolve().parent)
    page = whole(title, f"{datetime.now():%Y-%m-%d %H:%M}", markdown.blocks(lines) + "\n")
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(folder, fcntl.LOCK_EX)   # two agents that pick the same name: the second one is told
        if read_at(folder, path) is not None and not args.replace:
            parser.error(f"{path} exists; choose another name, or --replace to overwrite it")
        atomic_at(folder, path, page.encode())
    finally:
        os.close(folder)
    for problem in markdown.missing:
        print(f"lonca page: picture left out, its Markdown shows as text: {problem}", file=sys.stderr)
    print(path)


def listed(parser):
    folder = pages_folder(parser)[1]
    rows = []
    for path in folder.glob("*.html"):
        try:
            title, made, _ = content(path.read_bytes())
        except (OSError, ValueError):
            title, made = "(not a Lonca page)", ""
        rows.append((made, flat(path.stem), title))
    for made, name, title in sorted(rows, reverse=True):
        print(f"{name}  {made}  {title}")
    if not rows:
        print("No pages.")


def show(path):
    from lonca_settings import config_path, read_settings
    try:
        viewer = read_settings(("page_viewer",)).get("page_viewer")
    except (ValueError, SyntaxError) as error:
        sys.exit(f"lonca page: {config_path()}: {error}")
    if viewer is not None:
        if not isinstance(viewer, str) or not viewer.strip():
            sys.exit(f"lonca page: page_viewer in {config_path()} is not a shell command")
        code = subprocess.run(["sh", "-c", viewer, "lonca-page", path], stdin=subprocess.DEVNULL).returncode
        if code:
            sys.exit(f"lonca page: page_viewer in {config_path()} failed ({code}); the page is {path}")
        return
    if sys.platform != "darwin" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        sys.exit(f"lonca page: no screen here; the page is {path}. To see pages on another computer, set page_viewer (lonca-config --help)")
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        # xdg-open can be the browser itself and run until it is closed, so only an early failure is waited for (as Python's webbrowser does)
        code = subprocess.Popen([opener, path], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True).wait(5)
    except subprocess.TimeoutExpired:
        return
    except OSError as error:
        code = error.strerror
    if code:
        sys.exit(f"lonca page: {opener} failed ({code}); the page is {path}")


def open_page(parser, name):
    from lonca_registry import in_lane
    if in_lane():
        parser.error("only the lead or the owner opens a page; put its path in your report")
    path = placed(parser, name)
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        data = read_at(folder, path)
        if data is None:
            parser.error(f"no page {path}")
        try:
            page = whole(*content(data)).encode()
        except ValueError as error:
            sys.exit(f"lonca page: {path} is not a Lonca page, not opened: {error}")
        if page != data:   # written by another Lonca version, or changed outside its content
            atomic_at(folder, path, page)
    finally:
        os.close(folder)
    show(path)
    print(path)


def main(argv):
    parser = argparse.ArgumentParser(prog="lonca page", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("new", help="write a page from Markdown")
    make.add_argument("page", metavar="slug|file.html")
    make.add_argument("--title")
    make.add_argument("--body-file", required=True, metavar="FILE", help="the Markdown, - for stdin")
    make.add_argument("--replace", action="store_true", help="overwrite the page of that name")
    commands.add_parser("list", help="the project's pages")
    commands.add_parser("open", help="show a page to the owner").add_argument("page", metavar="slug|file.html")
    args = parser.parse_args(argv)
    if args.action == "new":
        new(parser, args)
    elif args.action == "list":
        listed(parser)
    else:
        open_page(parser, args.page)
