# Tasks as Markdown files, in place of Kanzo

A proposal, researched on 25 December 2026 against Lonca `1014917`, Backlog.md 2.0.6 and Kanzo 0.4.3.

## Answer

- **One Markdown file per task**, in `<project root>/.lonca/tasks/`. Lonca already hides `.lonca` from Git, so a public repo stays clean.
- **Our own small format**, read and written by one new command, `lonca tasks`. Backlog.md is a good tool, but it does not fit lanes in worktrees and private folders (see [the comparison](#backlogmd-or-our-own-format)).
- **Lonca's commands set the status.** Agents only create tasks.
- **GitHub Issues holds public work.** An item lives in one of the two places, and nothing copies it to the other.
- **`lonca#2600` keeps working:** imported tasks keep their number, closed ones included.
- **Kanzo runs until a project switches.** Its code goes last.

## Backlog.md or our own format

Backlog.md 2.0.6 was installed at that exact version in a throwaway folder and run with its own home folder. The CLI commands ran without network access; the web board ran on localhost.

| Question | Finding |
|---|---|
| Project | MIT licence, 7,900 stars, active. 2.0.0 came out on 19 December and 2.0.6 on 23 December. One person made nearly all the commits (1,769; the next person has 5). |
| Install | npm, Homebrew, Bun or Nix; an exact npm version can be pinned. 93 MB installed on Linux x64. Packages exist for Linux and macOS, x64 and arm64. |
| Network, telemetry | Works with no network. No telemetry found in the source. By default it fetches the repo's `origin`; that can be turned off. |
| Format | One `.md` per task with YAML front matter; description and comments sit between HTML comment markers. |
| Tools | CLI with `--json`, terminal board, local web board. The MCP server was removed in 2.0. |
| Status from a script | Works: with `task edit -s`, and by editing the file. A hand edit is missing from its status history. |
| Own statuses | Works (`todo`, `doing`, `waiting`, `review`, `done`), by editing the config file; the default status is a separate setting. |
| Old numbers | A file with `id: LONCA-2716` was accepted and the next task became 2717. Looking up `lonca#2716` fails. |
| Parallel creates | Ten at once gave ten different numbers. |
| Folder outside the repo | Refused, both as an absolute path and as `../`. A symlink works. |
| Folder ignored by Git | `.lonca/backlog` works, but needs `backlog.config.yml` in the repo root, which Git then shows. |
| **From a linked worktree** | **Fails.** With the folder ignored, a lane gets "No Backlog.md project found". With the config file committed it gets "No tasks found" and exit code 0. |
| **Commands in task files** | **A task file can run a shell command.** `onStatusChange` in the front matter ran on the next status change. Lane-written text must not be able to do that. |

| | Backlog.md | Own format |
|---|---|---|
| Private in a public repo | extra ignore rule or a symlink per repo | already solved by `.lonca` |
| Lanes in worktrees | needs a wrapper that finds the main checkout | Lonca knows the project root from the lane record |
| `lonca#2600` | needs translation | native |
| Automatic status | Lonca must call it at each event | Lonca must write it at each event |
| Dependency | 93 MB binary, optional tool on each machine | none, Python standard library |
| Board view | terminal and web, ready today | list in the terminal; the Herdr panel later |
| Code to keep | wrapper, install, doctor check, version bumps | estimate: 200 to 300 lines plus tests |

**Recommendation: our own format.** The hard part is the automatic status, and that code is needed either way. Backlog.md would save the list and the edit commands, and cost a wrapper for the two failures in bold. Its real advantage is the board, which is the lowest priority. The files are plain Markdown with front matter, so a later move to Backlog.md, or opening the folder in Obsidian, stays possible.

## Where the files live

```text
<project root>/.lonca/
├── questions.md            # exists: questions for the owner
├── digest.jsonl            # exists: what the owner has not heard
└── tasks/
    ├── 41-coupon-field-loses-focus.md
    ├── 44-round-prices-once.md
    └── done/
        └── 38-cart-total-on-mobile.md
```

- **The project root** is the folder with `.lonca.toml`. A project with several repos has one task folder.
- **Private by default.** `lonca init` lists `.lonca` in `.git/info/exclude`, which linked worktrees share. `lonca tasks` refuses to write when Git would show the folder, with the check `lonca questions` uses (`hidden_from_git`).
- **One copy.** Commands find the folder through the lane record or `lonca-project`, never through the current folder, so a lane in a worktree reaches the same files.
- **Backup.** Ignored files have no Git history, and `git clean -fdx` deletes them. A nightly `lonca-backup` job copies the `.lonca/` of each registered project that has one to `~/lonca-backups/<project>/<date and time>/` and keeps 30 days, and always the newest copy. This also covers the questions ledger. The drawing canvas's port and key are left out. `install.sh --timers` switches the job on. It runs beside `kanzo-backup`, which step 5 removes.
- **Limit:** private means "not in Git". Any process of the same user can read the files.

## A task file

```markdown
---
id: shop#44
title: "Cart: round prices once"
status: review
priority: P3
tags: review-finding
url: https://github.com/example/shop/pull/118
created: 2026-12-24 21:40
---
What is wrong, why it matters, what done looks like.

## Log
- 2026-12-25 09:10 lane fix-rounding: doing
- 2026-12-25 11:32 lane fix-rounding: review, PR 118
```

- **Front matter is flat `key: value` lines.** Python 3.9 has no YAML parser in its standard library. The title is always in double quotes, so other tools read it as valid YAML.
- **`status` is the only truth.** The `done/` folder is a shelf that keeps the open list short. If a run dies between the two steps, the next write moves the file.
- **Statuses:** `todo`, `doing`, `waiting`, `review`, `done`. Dropped work is `done` with the reason in the log.
- **Hand edits are fine.** Unknown keys and the body are kept as they are. A file with an unreadable header is listed as broken, never skipped or overwritten.
- **Nothing in a task file is ever executed.** Text from it is printed with control characters removed.
- **Writes** take a lock and replace the file in one step, like the questions ledger.

## IDs

- **Form:** `<prefix>#<number>`, the form that briefs, reports, changelog fragments and memory notes already use.
- **Prefix:** `task_prefix` in `.lonca.toml`; the default is the project's name. The setting is needed because a Kanzo board and its Lonca project can have different names. Two registered projects with the same prefix are refused.
- **Next number:** the highest number in `tasks/` and `tasks/done/`, plus one, under the lock. After the import the first new Lonca task is therefore above the highest imported card. Task files are never deleted, so a number is never reused.
- **Lookup:** `lonca tasks show lonca#2600` finds open and closed tasks. The file name starts with the number, so `ls .lonca/tasks/done/2600-*` works too.

## Automatic status

One function in `lonca_tasks.py` makes every change. The commands below call it for the tasks named in the lane's record.

| Event | Written by | New status |
|---|---|---|
| Lane started | `lane`, once its terminal runs | `doing` |
| Lane asks or is blocked | `tell`, for a lane's message to its lead that starts with `QUESTION:` or `BLOCKED:`, once delivered or queued; `lane-done`, for an outcome that starts with "blocked" | `waiting`, with the message in the log |
| Lead answers | `tell` to that lane, or `lane --resume` | `review` when it has an open PR, else `doing` |
| PR opened | `lane-done`, at DONE; `lane-watch` within 10 minutes if the lane is still running | `review`, with the PR in `url` |
| PR merged | `merge-pr`, right after the merge | `done` |
| PR merged on GitHub by hand | `lane-watch` | `done` |
| PR closed without a merge | `lane-watch` | `todo`, with the reason in the log |
| Lane closed without ever having a PR | `lane-watch`, once GitHub confirms there is none; not when the owner moved the task since, and with another open lane on the task only once that one is over | `todo`, with the reason in the log |

- **No new timer.** `lane-watch` already reads each lane's PRs every 10 minutes.
- **`BLOCKED:` is new.** Today a lane has only `QUESTION:` and the DONE line. The lane prompt gets one sentence about it.
- **Who wins:** an automatic event never reopens a `done` task; only a lane start or `lonca tasks set` does. A task reopened by hand stays open: the file keeps the PR that closed it (`closed_by`), and `lane-watch` ignores that PR. This replaces `kanzo-sync-closed.json`.
- **Stuck lanes** do not change the status. A dialog or a usage limit is a state of the lane; `lane-watch` reports it and the panel shows it.
- **An answer typed into the lane's own terminal** is not seen by `tell`. `lane-watch` moves the task on when the lane has been working again for a full tick.
- **A failed write never stops a lane or a merge.** It prints one line. The files are local, so the 5-second wait for Kanzo in `lane` goes away.

**Part of a larger task.** A design PR like this one must not close its task. A brief says `Task: shop#44` when the PR finishes the task, and `Part of: shop#44` when it does not. For the second form a merge sets `todo`, with the merged PR in the log.

## Creating tasks

```sh
lonca tasks add "Coupon field loses focus" --priority P3 --body-file -   # prints shop#45
```

- **Where:** only in a project with `board = "files"`. Before the switch Kanzo gives out the numbers, and a new task could get one of them.
- **Who:** the lead and the owner. A lane is refused and puts new work in its report, as the rules say today.
- **Search first:** `lonca tasks --all <words>` searches titles and bodies, closed tasks included.
- **In a brief:** `Task: shop#45`. The old labels `Card:` and `Cards:` stay valid, so existing briefs and paused lanes work.

**Task or GitHub issue?** One question decides: *does someone who cannot see this machine need to read it or act on it?*

| Work | Place |
|---|---|
| Internal work, follow-ups, review findings | task |
| Security finding that is not public | task |
| Reported by, or needed by, a teammate, client or user | GitHub issue |
| Work on an existing GitHub issue | that issue; the brief says `Issue: #12`, the PR says `Closes #12`, and there is no task |
| A decision for the owner | `lonca questions`, not a task |

A private task that must become public is closed with the issue's link in its log. That is one manual step, not a sync.

## How the owner sees them

- **`lonca tasks`:** the open tasks of the current project, grouped by status with `waiting` first; `--all` adds closed ones, `--projects` covers every registered project (for the owner; a lane is refused), `show <id>` prints one, `set <id> <status>` changes one.
- **Herdr panel:** `lonca tasks --json` feeds the `lonca status --json` command proposed in #110. The panel's *Waits for you* section takes `waiting` tasks and open questions.
- **Plain files:** open `.lonca/tasks/` in any editor, on the machine or over SSH. Its top level holds only open work.

```text
waiting  shop#42  Import old orders  2026-12-25 09:40 lonca tasks set: waiting, keep cancelled ones?
doing    shop#43  Faster product search
review   shop#44  Cart: round prices once  P3  PR 118
todo     shop#45  Coupon field loses focus  P3
```

A line shows the status, id, title, priority and PR or URL, and for a waiting task the last log line. It shows no lane or age; that would be later work.

## Kanzo in Lonca today

A search for `kanzo` in any case finds 35 files at `1014917`; the table adds the ones that only speak of cards. `lane-done`, `lane-watch`, `tell`, `hooks/` and `shims/` do not use Kanzo.

| Area | Where | What it does |
|---|---|---|
| Sync | `bin/kanzo-sync` (350 lines), `bin/kanzo_mcp.py` | status from GitHub, cards for the owner's issues and PRs, `set`, `set-all`, `cards` |
| Lane start | `bin/lane` | reads `Card:`/`Cards:` through `kanzo-sync cards`, tells the lane to update its card, sets `doing` beside the start with a 5 s wait |
| Lane record | `bin/lane-record`, `lane-pause`, `lanes`, `lonca_registry.py` | the `card` field; no Kanzo call |
| Merge | `bin/merge-pr` | runs `kanzo-sync` after a merge |
| LOW findings | `bin/merge-evidence`, `agents/security-auditor.md`, `skills/security-check` | at tier high, one distinct `<project>#<number>` per LOW finding; only the syntax is checked |
| Timers | `config/systemd/kanzo-sync.*`, `kanzo-backup.*`, `monthly-card.*`; `bin/project-job`, `bin/monthly-card`, `config/monthly-card.md`, `bin/launchd-units` | sync every 10 min, nightly export, monthly card |
| MCP entries, per project | `bin/lonca` (`codex_mcp`, `other_config`, `undo_file`) | `kanzo` for Codex, OpenCode, Copilot, pi, Grok and Antigravity |
| MCP entries, shipped | `.claude-plugin/plugin.json`, `config/omp-lane/mcp.json`, `bin/lane` (Codex and Copilot options) | `kanzo` for Claude, omp and lanes |
| Old global entries | `bin/lonca_legacy.py`, `bin/lonca-mcp`, `bin/lonca_doctor.py` | `lonca migrate` removes them, `lonca doctor` reports them |
| Install and health | `install.sh`, `bin/lonca_doctor.py`, `bin/lonca_health.py`, `bin/ai-cleanup` | command link, timer skip, linked-repo check, process match, stale temp files |
| Rules and skills | `AGENTS.md`, `agents/lead.md`, `agents/implementer.md`, `skills/orchestrate`, `skills/dispatch` | "one work list", `Card:` in the brief, no other project's cards |
| Docs | `README.md` (17 lines), `CONTRIBUTING.md`, `changelog.d/README.md`, `examples/dispatch-notes.example.md`, `bin/lonca-project` | setup, `board = "none"`, card numbers as fragment names |
| Tests | `.github/project-jobs.py`, `per-project.py`, `doctor.py`, `small-fixes.py`, `omp-lane.py`, `merge-gate.py`, `lane-done.py` | Kanzo stubs, card parsing, the LOW-card rule |
| History | `CHANGELOG.md` | stays as it is |

Two consequences:

- **The LOW rule gets stronger.** `merge-evidence` can check that each named task exists, because the files are local. The `lonca#12` form does not change.
- **Removing the MCP entry needs its own step.** `lonca init` only adds servers, so projects would keep a `kanzo` entry that starts nothing. Init must remove exactly the entry it wrote and leave a changed one alone.

## Migration

The switch is per project, through the existing `board` setting:

| `board` | Meaning |
|---|---|
| not set | Kanzo, until the last step; then files |
| `"files"` | tasks in `.lonca/tasks/`; `kanzo-sync` skips the project's board |
| `"none"` | no task list, as today |

Steps for one project:

1. `lonca tasks import-kanzo --board <slug> --dry-run` prints the counts, the cards that mirror a GitHub issue and the cards with images. It stops with an error on a card that does not map. The command refuses to run unless the project's `task_prefix` (by default its name) equals the board's name. Its input is `kanzo export`, which only reads.
2. The same command without `--dry-run` writes the files, keeps the export as `tasks/kanzo-export.json`, and compares the counts. A second run changes nothing that exists.
3. Set `board = "files"` in `.lonca.toml`. Do this right after the import, with no lane start in between, so no new card appears in Kanzo.

What the import does:

- **Open cards** become open tasks with the same number, status, priority, tags, URL, text and comments (in the log).
- **Closed cards** go to `done/` once, one file each, so old references resolve with the same lookup.
- **A card marked for a human** gets the tag `owner`, an escalated one the tag `escalated`. **"Waits on"** becomes a line in the body.
- **Images** stay in Kanzo; the task says how many.
- **Each imported file** carries a `kanzo:` header key, the card's creation time, so a second run can tell it is the same card.
- **An open card whose URL is a GitHub issue** goes to `done/` with a pointer to the issue, because GitHub holds that work. The dry run lists these first.
- **A board shared by several Lonca projects** is not split by guessing: a card does not say which repo it belongs to. While the board has open cards, the command stops, writes nothing and lists them; a shared board with only closed cards is imported. **To decide before the first shared board switches:** how its cards are divided. Card numbers keep the board's prefix, and two projects may not have the same prefix, so only one project can hold the old references as they are.

The Lonca board at an earlier count on 25 December: 167 cards, 24 of them open (10 todo, 2 doing, 12 review), 143 done, 506 comments, one card with "waits on", no human cards and no open card with an issue URL. The numbers run from 329 to 2716. Other boards were not read. The import's later read of the same board found 178 cards: 23 open, 155 done.

**Going back** before the last step: remove the `board` line. Kanzo's data is untouched; tasks created since the switch must be copied by hand.

## PR plan

Each step works alone. Steps 1 to 3b are merged (#122 to #125). Steps 1 to 4 change nothing for a project that has not switched, except the backup: step 2 adds a nightly one for every registered project (after `install.sh --timers`). #112, #114 and #116, which change the same files as step 3 (`lane`, `lane-done`, `lane-watch`, `tell`), are merged too.

| # | PR | Done when |
|---|---|---|
| 1 (merged, #122) | `lonca tasks`: list, search, `show`, `add`, `set`, `--json`; the file format and lock | tests cover parallel adds, hand edits, a broken file, a call from a worktree and a folder Git would show |
| 2 (merged, #123) | `import-kanzo`, and the nightly `lonca-backup` | a stub export gives the same counts; a second run changes nothing; a backup can be copied back |
| 3a (merged, #124) | `board = "files"`: `lane` sets `doing`, `merge-pr` sets `done`, `kanzo-sync` skips the project, `Task:` and `Part of:` in briefs | a test lane goes from `todo` to `done` with no agent writing a status |
| 3b (merged, #125) | `waiting` and `review`: `tell`, `lane-done`, `lane-watch` | every row of the status table has a test, plus "reopened stays open" |
| 4 | Rules, agents and skills describe both boards; `merge-evidence` checks that LOW tasks exist for `board = "files"` | a lead on a switched project never calls Kanzo |
| — | **Switch the Lonca project, use it for a week, then switch the others** | the owner did not have to ask for a status update |
| 5 | Files become the default. Remove `kanzo-sync`, `kanzo_mcp.py`, their timers, the MCP entries and the tests; `monthly-card` adds a task file | `git grep -i kanzo` finds only the changelog, the import and the clean-up of old installs |
| 6 | One release later: remove the import and the clean-up code | `git grep -i kanzo` finds only the changelog |

Step 5 needs a clean-up on installed machines: `install.sh` must stop and remove the old timers, and `lonca init` the old MCP entries. Deleting the Kanzo program and its database is the owner's own step, after the last switch.

## Decisions (owner, 25 Dec)

1. **Own format**, not Backlog.md.
2. **A PR closed without a merge** sets the task back to `todo`, because the work is not finished.
3. **Briefs may carry `Part of: <task>`.** Merging that PR does not close the task.
4. **Open Kanzo cards that only mirror a GitHub issue are archived**, not imported as open.

## Not verified

- Steps 5 and 6 are not built, and no project has switched.
- Steps 1 and 2 were not run on macOS.
- Backlog.md on macOS, and its terminal board. Its web board was tested through its local API only, not in a browser.
- "No telemetry" comes from a search of the source and runs without network, not from a traffic capture.
- Kanzo boards other than Lonca's: shared boards, human cards, images and issue cards may need more import rules.
- The Herdr panel does not exist yet (#110).
