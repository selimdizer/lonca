# A drawing canvas for you and the agents

[← README](../README.md) · `lonca excalidraw`: a local Excalidraw canvas per project, and one for each lane.

Opt-in per project, ready by itself in every [lane](#in-a-lane): a local [Excalidraw](https://excalidraw.com) canvas that agents draw on and check with screenshots, and that you edit in the browser at the same time. It runs [`mcp-excalidraw-server`](https://github.com/yctimlin/mcp_excalidraw) (MIT) 2.2.0, with every dependency pinned by hash in `config/excalidraw/package-lock.json`. It needs Node.js 20 or newer.

```sh
lonca excalidraw enable        # in the project folder; the lead or owner. disable turns it off and keeps the drawings
lonca excalidraw open          # starts the canvas and prints its address, with the SSH or Tailscale command for another computer
lonca excalidraw save flow     # docs/diagrams/flow.excalidraw to edit later, flow.svg for GitHub
lonca excalidraw help          # the drawing commands agents use
```

## In a lane

A lane draws without a setup step: its first drawing command (`open`, `add`, `save`, ...) installs the package if it is missing and starts a
canvas of the lane's own, so several lanes can draw at the same time.

- It has its own port, key and data folder in the lane's temp folder. The project's canvas and other lanes' canvases are not touched, and
  the project needs no `enable`.
- `save flow` writes `docs/diagrams/flow.excalidraw` and `.svg` into the lane's worktree, for its PR. `render` needs no canvas.
- It stops when the lane ends, is paused, or its terminal closes after DONE. Its data goes with the temp folder; saved files stay. The drawing
  of a paused lane is back after `lane --resume`.
- Without Node.js 20 or newer the command says so in one line and fails; the rest of the lane does not need it.
- You open any running lane's canvas from your own terminal. An agent's session opens those it started and those of its own project, told by
  the terminal it runs in and not by the current folder:

```sh
lonca excalidraw open --lane shop-feat-cart   # the lane's name as `lanes` shows it
```

A lane is refused `--lane`. Like the other lane guards this stops mistakes: every lane runs as your user and could read another's files.

## How it works

- **Per project.** Each project has its own port and data folder (`<project root>/.lonca/excalidraw/`), and a command refuses a port that
  another project's canvas holds. `enable` adds an `excalidraw` skill for the project's Claude and Codex sessions; it adds no MCP server,
  whose 27 tools would fill every session's context. The package itself is installed once, in `~/.local/share/lonca/excalidraw/`.
- **Who can reach it.** It listens on 127.0.0.1 only, and `config/excalidraw/guard.mjs` answers only who has the canvas's token: the address
  `open` prints carries it and leaves a cookie, and the commands send it by themselves. Treat that address as a password. Requests from
  other web pages are refused with the cookie too; the host names it accepts are this machine's own and `*.ts.net` (for `tailscale serve`).
  A command makes the program on the port prove that it is the canvas before it sends the token or a drawing, on the same connection.
  A browser cannot: it sends its cookie to every port of a host, and also to a program that takes the port of a stopped canvas while the
  page is still open. So every start of the canvas makes a new token, as Jupyter does: after a stop, a restart of the machine or a Lonca
  update, an open page is out until you open the new address from `open`, and an old address or cookie lets nobody in. On a machine you
  share, still close the page before you stop the canvas.
- **Nothing leaves the machine.** `share` is refused, and the package's code can call no address but the canvas. The page may load and send
  nothing outside itself: fonts come from the package instead of esm.sh, so Nunito, Lilita One, Comic Shanns and Chinese, Japanese and Korean text show in a system font.
- **In Herdr.** Its app has no web view, so the canvas opens in your browser: click the address `open` prints.
- **Slides.** Put each slide in a frame, export the frames as SVG and use them in Slidev or Marp.
- An SVG carries its whole font (about 220 KB), so commit a diagram when it is settled, not after every change.
- **Turning it off.** `disable` and `lonca remove` stop the canvas and keep its drawings in `.lonca/excalidraw/`, still hidden from Git; delete
  that folder yourself when you do not need them. `enable` replaces the package (about 70 MB) of an older Lonca version (a canvas still running from it
  shows "Bad request" in the browser until the next command restarts it), and uninstall removes it.
- **Known advisories.** `npm audit` lists five high ones in the package's dependencies, without a fixed release: four concern an MCP HTTP server
  that is never started, and `zod` and `parse5` can be made to use too much memory or CPU by a client that has the token.

The diagram at the top of the [README](../README.md) is drawn with it: [lonca-flow.excalidraw](diagrams/lonca-flow.excalidraw).
