# Pages: reports you open in a browser

[← README](../README.md) · `lonca page`: an agent's Markdown as one HTML file.

`lonca page` turns an agent's Markdown into a report you look at: tables you can sort, screenshots, sections that fold, light and dark
in the colors of the Lonca themes. Every agent can write one (Claude, Codex, omp, ...), and it belongs to the project, not to an account.

```sh
lonca page new load-test --body-file report.md    # <project root>/.lonca/pages/load-test.html; - for stdin, --replace overwrites
lonca page new <run folder>/result.html --body-file result.md    # a lane's page, next to its report
lonca page list                                   # the project's pages, newest first
lonca page open load-test                         # or a file; the lead or you, not a lane
```

- **One file, no network.** Style, script and pictures are inside. Nothing is uploaded, and Git does not see it: a place where it would
  show is refused.
- **Text cannot act.** All text is escaped, so HTML in a report shows as text; the exception is `<details>`/`<summary>` and `<br>`. The
  page's Content-Security-Policy runs only Lonca's own script and loads nothing. A link opens a web address only when you click it.
- **`open` checks the file first.** It writes everything around the content anew (so an old page gets the current look) and refuses content
  that `new` does not write. A file you open by hand in the file manager is not checked.
- **`--replace` overwrites only a page** that `new` wrote, in `.lonca/pages/` or a run folder (`~/.cache/ai-runs/`), never another HTML file.
- **Pictures** are PNG, JPEG, GIF or WebP files, named in the Markdown as `![what it shows](shot.png)`: at most 10 MB for one and 50 MB for
  all of a page (one shown twice is stored and counted once). One that is missing, too large or no picture is left out with a warning.
  The Markdown itself may have 2 MB.
- **On another computer.** By default a page opens with `xdg-open` or macOS `open`. When the agents run on a server, set a command of your
  own in `~/.config/lonca/config.toml`; `$1` is the page's path:

  ```toml
  page_viewer = 'scp -q "$1" laptop:Downloads/ && ssh laptop open "Downloads/$(basename "$1")"'
  ```

`lonca page --help` has the Markdown it reads.
