# Panel in the Herdr app

[← README](../README.md) · What the panel shows, how it is installed, updated and removed.

The Herdr desktop app (0.1.21 or later) can keep a Lonca panel on its right side. From top to bottom it shows:

- **Waits for you**: open questions, PRs whose checks passed, and tasks or cards that wait for you. The app's icon carries their number.
- **Lanes** per project: the lead, and each lane with its task, model and state: working, needs you, stuck and for how long, CI, SHIP, ready.
  A lane has a row while it runs, waits or is paused. It also keeps one while its worktree exists, if it stopped without a report and
  nobody closed it ("stopped"), or if `lane-watch` saw an open PR of it: a lane closed before that has no row. The others are one line with their
  number; click it for their names.
  A project with a closed lead and no live lane is that line alone. Projects with a live lane or an open question come first.
  Herdr reports working and "needs you" at once; the rest is read every minute.
- **Tasks** per project, from its Markdown tasks or its Kanzo board. Click a project to open its list.
- **New for you**: the digest items the lead has not told you yet. The panel does not mark them as told.
- **Quotas**: how full the Codex plan is and when it resets, as of Codex's last turn on that machine. Claude keeps no such number on disk, so it is not shown.
- **Inbox of the leads**: the last messages that needed nothing from a lead and were not typed to it, and how many are unread.
- The machine's disk, load, memory and next cleanup, and above them any source that could not be read.

The panel shows the names, questions and tasks of **every** project on your machines. Think of that before you share your screen.
It only shows and opens: a click goes to a lead's or a lane's terminal, or opens a report. It cannot answer a question, merge or start anything.
It follows `language` in `~/.config/lonca/config.toml` (English and Turkish). While the window is hidden it reads nothing. Each machine is read on
its own, so one that hangs is named and holds up only itself.

It is a Herdr mod, so install it on the computer where the app runs, with the app open. Lonca may run there or on any machine you added to Herdr,
in `~/lonca`:

```sh
# Lonca on this computer
git -C ~/lonca fetch -q && git -C ~/lonca show origin/main:herdr/panel.sh | sh -s -- install
# or Lonca on a server
ssh server 'cd lonca && git fetch -q && git show origin/main:herdr/panel.sh' | sh -s -- install server
# optional; lonca-light for the light appearance
herdr-app do app.theme '{"name":"lonca-dark"}'
```

A mod runs with your full rights, so the script and the files it installs come from `origin/main`, which holds only merged work, never from the
working tree of `~/lonca`. The install copies the layout you see to a new one named `lonca` and switches to it: Herdr adds panels to your own
layouts only, not to the ones it ships.

- **Update**: run the same install line again. It replaces the panel's folder, so files that are gone upstream go here too. The app picks the change up by itself.
- **Remove**: the same line with `remove` in place of `install` (or of `install server`). It first goes back to the layout from before the install and stops if the app does not; only then it deletes the layout `lonca`, the panel and its themes. A theme that another
  layout still uses stays, and it says so.

The app has no web view, so the panel is drawn with the app's own elements. The Herdr TUI does not show it.
