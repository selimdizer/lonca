# Tasks and the board

[← README](../README.md) · A project's work list: Markdown files, or a Kanzo board.

## Tasks as Markdown files

`lonca tasks` keeps a project's work list in `<project root>/.lonca/tasks/`, one Markdown file per task; closed ones are in `done/`. With `board = "files"` in `.lonca.toml` it takes the place of the project's Kanzo board (below). Without that setting `add` is refused: a new task could get the number of a Kanzo card.

```sh
lonca tasks                               # open tasks, waiting ones first; --all: closed ones too
lonca tasks --all coupon mobile           # search: every word, in ids, titles and texts
lonca tasks add "Coupon field loses focus" --priority P3 --body-file -    # text from stdin; prints its id, e.g. shop#45
lonca tasks show shop#45
lonca tasks set shop#45 done --note "dropped: the field is gone"    # todo, doing, waiting, review or done
lonca tasks --projects                    # every registered project; --json: for other programs
```

You can edit the files by hand: `status` in the header decides, and the next write moves the file to the right folder. Unknown header keys and the text stay as they are; a file that cannot be read is listed as `broken` with the reason. Writes are refused while Git would show the folder. Lanes can read the list, not change it, and a lane's worktree reaches the main checkout's files.

What was left out on purpose and does not need you the same day, or that you put off, is kept here too, as tasks titled `Left out: …`: `lonca tasks --left-out` is the list your lead shows you before a release. A project on Kanzo keeps it as cards with the same title start, which the lead reads from the board; there the command says so instead of showing an empty list.

### Status by itself

With `board = "files"`, a brief names its tasks as `Task: shop#45` (`Card:` works too), or `Part of: shop#45` when its PR does not finish the task. Lonca's commands then keep the status, and `kanzo-sync` skips the project:

| Event | New status |
|---|---|
| `lane` started the lane's terminal | `doing` |
| The lane sent `QUESTION:` or `BLOCKED:` to its lead with `tell` (once it is delivered or queued), or a DONE that starts with "blocked" | `waiting`, with the message in the log |
| You or the lead answered with `tell`, or resumed the lane | `review` when its PR is open, else `doing` |
| Someone answered in the lane's own terminal, and it has worked for 10 minutes since | the same, from `lane-watch` |
| The lane's PR is open: at its DONE, or when `lane-watch` sees a new one | `review`, with the PR in `url` (another link there stays) |
| `merge-pr` merged the lane's PR, or `lane-watch` sees that you merged it on GitHub | `done`; after `Part of:` it is `todo`, with the PR in the log |
| `lane-watch` sees the PR closed without a merge | `todo` |
| `lane-watch` sees that the lane is closed and never had a PR (GitHub must answer), no other open lane has the task, and you did not move it since | `todo` |

- Only a new lane or `lonca tasks set` reopens a `done` task.
- A task keeps the PRs whose end it has seen (`closed_by`, `unmerged` in its header), so one you reopen stays open.
- Once a lane is closed and none of its PRs is open, a later PR on a branch of the same name moves none of its tasks when `merge-pr` merges it.
- An answer with `tell` counts from the lead's terminal or from inside the lane's project, never from another lane.
- A status set after a PR was closed without a merge is newer and stays.
- Lanes that only read (`--read`, `--review`) move no task.
- A task that cannot be written gets one line on stderr; the lane start or merge goes on.

### Switch a project from Kanzo

Kanzo support will be removed in a later version (step 5 of [the plan](design/tasks.md#pr-plan)); Markdown tasks then become the default. Until then each project switches on its own:

1. Look at what the import would write: `lonca tasks import-kanzo --board shop --dry-run`.
2. Import: the same command without `--dry-run`.
3. Right after it, with no lane start in between, set `board = "files"` in the project's `.lonca.toml`. A card made in Kanzo after the import is not in the files.

From then on Lonca's commands and rules use only the files for this project; its lead and lanes are told not to use Kanzo.

**Going back** works until Kanzo support is removed: delete the `board` line. The import and the switch change nothing in Kanzo, so its cards are as they were at the switch. Copy tasks added since, and status changes, to Kanzo by hand. The task files stay where they are.

### What the import does

`lonca tasks import-kanzo --board shop --dry-run` shows what a Kanzo board would become; without `--dry-run` it writes the tasks, closed cards included, with the same numbers. It only reads Kanzo, and a second run adds only cards that have no file yet; it names each broken file that has a card's number and leaves it as it is. An escalated card gets the tag `escalated`. The project's `task_prefix` must be the board's name. An open card that mirrors a GitHub issue goes to `done/` with the issue in its log. A board that several registered projects share is refused while it has open cards.

### Backup and restore

Git does not hold `.lonca/`. With `--timers`, a nightly job copies it for each registered project to `~/lonca-backups/<project>/<date and time>/` and keeps 30 days, also after `lonca remove`; the newest copy of a project always stays. A copy you want to keep longer belongs outside that folder.

To restore, move the damaged `.lonca` away and copy a backup in its place: `cp -R ~/lonca-backups/shop/<date and time> <project root>/.lonca`. The drawing canvas's port and key are left out (the key is a secret), so run `lonca excalidraw enable` again after a restore; its drawings are in the copy.

## Kanzo

With [Kanzo](https://github.com/emanuele-em/kanzo), cards move by themselves: *doing* when a lane starts, *review* when its PR opens, *done* when it merges. Issues and PRs your account opens in a project's linked repos get a card too.

`lane` sets a brief's cards to doing with one board read and one Kanzo client (`kanzo-sync set-all`), waiting at most `LONCA_KANZO_WAIT` seconds (default 5) so a hung Kanzo never holds the lane start: lines ready in time are printed on stderr, later lines and any failure only go to `~/.cache/ai-runs/setup/kanzo-sync.log`, and a failure never ends the lane start.

A card is left alone when its board lists no repos (one warning line per board; `lonca doctor` lists such boards a project uses: link the repo on the board), when none of the board's repos is the lane's repo (matched by origin, or by resolved path for a local origin), or when the board has no such card.

This guards against a mistake, not against a lane that fakes its origin; failures go to `~/.cache/ai-runs/setup/kanzo-sync.log`.

Each lane start has its own output file (written once, hard-linked into place; whichever of the waiter and the job gives up second removes it) and there is no lock; the file is removed by its owner, and `ai-cleanup` sweeps stale `kanzo-sync.log.*` files older than a day.

`kanzo-sync` records the cards it closed in `~/.local/state/lonca/kanzo-sync-closed.json` (a missing file is rebuilt from the card comments, an unreadable one is kept as `.bad.<time>` first, the newest 3 stay; records are never pruned) and uses that record so a reopened card stays open no matter what comments say (a guard, see [Guards, not boundaries](guards.md#guards-not-boundaries)).
