# Changelog

All notable changes to Lonca. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

Pending changes are in `changelog.d/` (one fragment per PR); the release step folds them in.

## [0.9.7] - 2026-12-27

`lonca account` is complete: several Claude accounts on Linux and macOS (Keychain), the automatic switch at a usage limit with stopped leads and lanes going on, projects pinned to accounts, and Codex accounts; a smaller auto-loaded context for leads and lanes, with a CI budget; a merge lock per repo, and a hint plus `lonca lead --resume` for sessions opened without the lead agent.

### Added

- `lonca account` takes Codex too: `add`, `use`, `remove`, `pin`, `unpin` and `run codex`. The first account stays in `~/.codex`; each further one has a home of its own that shares sessions and settings with it. New and resumed lanes, and leads, start on the account in use or the one their project is pinned to.
- At a Codex usage limit, an idle lane is paused and its session resumed on the next account, within 10 minutes. A Codex you started yourself is not restarted: it gets the command to go on with. `account_auto_switch = false` turns the automatic part off.
- `lonca account list` and `lonca doctor` show the Codex accounts, their limits, pins and broken links.
- After `lonca account use`, leads and lanes that stopped at a usage limit go on by themselves. A `StopFailure` hook records each stop with its account and reset time, and `lane-watch` finds the ones it missed. In the usage-limit menu Lonca presses `Esc`; every other dialog is left alone and reported.
- Lanes start with Claude's "This session belongs to another account" dialog off (`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`).
- `lonca account` works on macOS: adding, switching, the automatic switch at a usage limit, and pinned projects. Logins stay in the Keychain and never go to a file; a locked Keychain stops the command and tells how to unlock it. Stopped sessions are continued 35 seconds after a switch, because Claude keeps what it read from the Keychain that long.
- `lonca account list` and `lonca doctor` tell when the Keychain is locked, a login's item is missing or too large, or an old login is left in `~/.claude/.credentials.json`.
- A Claude session opened in a Lonca project without the lead agent says so in one line and names the command that makes it the lead: `lonca lead --resume <id>`, which is new. `lonca doctor` lists such open sessions. Lanes, checkers and headless runs get no line.
- With several accounts in `lonca account`, a usage-limit stop now moves work to the next account that is not limited, and the stopped sessions go on. It is on by default; `account_auto_switch = false` in `~/.config/lonca/config.toml` turns it off. An account at its limit stays out until its reset time, and Lonca never goes back to it by itself.
- An account whose sign-in has ended, or fails once it is in use, is passed over in the same way. It shows as "needs sign-in", and the owner gets one urgent digest item with the command that signs it in again.
- When every account is at its limit, the owner gets one urgent digest item, and work goes on at the earliest reset.
- `lonca account list` and `lonca doctor` show until when an account is at its usage limit; `lonca doctor` also shows the last switch.
- `lonca account pin claude <name>` ties a project to one Claude account, or to a list (`<name>,<name>`). Its leads, lanes, resumed lanes and checkers run on it in a config folder of their own, with the history and settings of `~/.claude`. If other projects use the account too, `pin` asks for one more sign-in, or moves the one you have. `lonca account unpin claude` undoes it. It never deletes a sign-in by itself: one that cannot move back is kept, with the reason and the command that deletes it.
- At a usage limit a pinned project switches only between its own accounts. With one account it never switches: you get one urgent digest item, and work goes on after the reset. `lonca account use claude <name> --project` switches it by hand.
- A prompt in a pinned project on another account is stopped, with the command that continues the conversation on the right one. Other projects are never stopped.
- `lonca account run claude` starts Claude by hand on the account of the folder's project. `lonca account list` and `lonca doctor` show the pins.

### Changed

- `merge-pr` and the orchestrate skill call `hc` without `env -u CLAUDECODE`, which hc 0.1.23 does not need.
- Agents load less text at start: rules stand once in `AGENTS.md`, the role files and the lane prompt no longer repeat them, and the `orchestrate` skill keeps its detail in `references/`, read on demand. A lead reads about 29% less before it works, lanes 13-17% less at start.
- `AGENTS.md` opens with a named list of actions that need the owner's yes, and of what an agent does not ask about.
- Brief advice in `orchestrate` step 4 (precise numbers, the quality bar, what was dropped, an example, a better method first), and a rule is saved with the example that triggered it.
- CI checks what each role loads at start against a budget (`.github/context-size.py`).
- Agents name a better method than the one you asked for, with the reason, before they start, and let you choose.
- Agents reach other sessions only through `leads --ask` and `tell`, never through Claude Code's `SendMessage`, which can hold the message for your approval. Messages to an agent's own subagents stay allowed.

### Fixed

- A Claude lane's folder trust goes into the `.claude.json` of the account the lane runs on, and the lane is kept on that account. With another account active in Omarchy it went to `~/.claude.json`, and the first lane in a repo waited at the trust prompt.
- `merge-pr` holds its merge lock per GitHub repository instead of for the whole machine, so a long `pre_merge_check` in one project no longer fails a merge in another. While it waits it says who holds the lock: project, PR and for how long. A process that the check leaves running no longer keeps the lock.
- `ai-cleanup` stops a lane's Excalidraw canvas before it archives the lane's record with a run folder unused for 30 days, and keeps the record while a process still uses the lane's temp folder.
- A lane can no longer sign `lonca questions add` or a `tell` message as another lane by setting `LONCA_LANE` or `HOME`: in its systemd scope the name comes from the lane's registered record. The `hc`, `docker` and `lane` shims use the same name and id.
- Lanes get a `TMUX_TMPDIR` in their own temp folder (and no `TMUX`), so a tmux server a lane starts never becomes yours, and `lane --close` never ends your tmux windows. Lanes that run while you update get it only once they are resumed.
- `leads --ask` tells the other lead to answer with `tell`, not `hc send`.

### Security

- On macOS a Claude login is never on a command line, where other users of the Mac could read it: it goes to `/usr/bin/security` over stdin only. A switch whose Keychain item would be too large for that is refused before anything moves, with what to do.

## [0.9.6] - 2026-12-26

`lonca account`: several Claude accounts and switching between them (Linux); a Lonca panel in the Herdr desktop app; `lonca page`, our own HTML report pages; a clearer "While you were away" box (urgent, waiting for your decision, results; no red), the real Lonca logo and blue and teal themes; the panel shows only live lanes, and finished lane records are archived, then removed; each lane draws on its own Excalidraw canvas, several at once; on Linux a lane is recognised by its systemd scope, so a detached command can no longer sign as the lead, record the owner's answers, merge or remove Lonca; tasks step 4 (rules and merge checks for `board = "files"`); a shorter README that points into `docs/`.


### Added

- `lonca account add|use|remove claude <name>`, `lonca account list` and `lonca account forget <name>` (Linux): sign in to several Claude accounts once and switch between them. Running sessions follow on their next message. A login is moved under Claude's own locks, and a switch that a crash cut off is finished by the next command or by `lane-watch`. When Omarchy manages several Claude accounts, Lonca leaves the login in `~/.claude` alone.
- `account_auto_switch` in `~/.config/lonca/config.toml` (default: on) for the automatic switch at a usage limit, which comes in a later version.
- `lonca page new|list|open` turns an agent's Markdown into a report for the owner: one HTML file with its style, script and pictures inside, in `.lonca/pages/` or a lane's run folder. It loads nothing from the network, text in it cannot run anything, and `open` checks the file before it shows it. Every agent can write one; `AGENTS.md` says when.
- `page_viewer` in `~/.config/lonca/config.toml` is a command of your own for `lonca page open`, for example to copy the page to your laptop and open it there.
- A Lonca panel for the Herdr desktop app: what waits for you, every project's lead and lanes with their state (CI, SHIP, how long one is stuck), tasks, the unread digest, the Codex quota, the leads' inbox and the machine's health, in English or Turkish. It only shows and opens. `herdr/panel.sh install` and `remove` put it in and take it out, from merged files only. The themes `lonca-dark` and `lonca-light` come with it (README, "Panel in the Herdr app").
- `lonca status --json` prints what the project of the current folder is doing in one read: open questions, PRs ready to merge, leads and their unread messages, lanes (with CI, review and how long one is stuck), the unread digest, tasks (Markdown or Kanzo), the machine's disk, load and memory, the next cleanup and the Codex quota. A source that fails is named in `problems`; a damaged record costs only its own entry. The view of every project (`--all`) is for the owner's Herdr panel and is refused in an agent's session. `lanes --json` adds `stuck_since` and `pr_ci`; `lane-watch` keeps both.
- Lanes draw with Excalidraw on their own: the first `lonca excalidraw` drawing command in a lane starts a canvas for that lane only (its own port, token and data in the lane's temp folder), `save` writes into the lane's worktree, `render` needs no canvas, and the canvas stops with the lane. `lonca excalidraw open --lane <name>` shows the owner or lead the canvas of a running lane. Before, a lane needed its lead to enable the project's canvas.
- `lonca doctor` lists files such as `~/.claude/.credentials.json.lonca-ab12cd34`, which an older `lonca account` could leave with a login in them, with their time and the command to remove each by hand; Lonca never removes them itself.

### Changed

- The rules, agents and skills describe both work lists: a project with `board = "files"` uses `lonca tasks` and is told not to call Kanzo, one without a `board` line keeps Kanzo. The lane prompt follows the same setting.
- `merge-evidence` checks at tier high, in a project with `board = "files"`, that the LOW findings of a security result name as many different tasks that exist in `.lonca/tasks/`. For Kanzo cards it still checks only the form.
- `docs/tasks.md` describes how one project switches from Kanzo to Markdown tasks and back, and says that Kanzo support will be removed.
- `lonca tasks add` needs `board = "files"`: while a project is on Kanzo, a new task could get the number of a card.
- The README and docs/guards.md say what the uninstall guard stops (accidents, agents attached to their session) and what it cannot (an agent that detaches and types the word itself).
- The "While you were away" box has three sections with counts: urgent, waiting for your decision (each question with the lead's recommendation), results (five, then "+12 more results"). An item is one row and a click opens its full text; ids and the footer are gone, the lead's own items show no name, and the colors are calm: no red.
- `lonca digest add` needs `--title` (the row the owner sees, at most 72 characters), `--kind` is `result` or `urgent`, and `--by` can be left out for the lead's own items. A decision is refused: it goes to `lonca questions add`, which now needs `--recommend` or `--recommend-text`. `--urgent` and the kinds `finding` and `change` still work until the next release; items from before show their first sentence as the title.
- The themes `lonca-dark` and `lonca-light` take their accent from the logo, blue and teal in place of pink. The Herdr panel shows the real logo, and `lonca page` puts it on the page and in the browser tab.

### Fixed

- A read lane's DONE also tells result lines in other wording (`Final verdict: FIX`, `Verdict — FIX`, `- [x] VERDICT: FIX`, a line that starts with a color code), and the folded message is loud for them, for `PERF: — slow` and for results that were only counted. A long line is no longer cut inside a character.
- A READY that may already have reached the lead (hc timed out while typing it) starts with `[repeat?]` when `lane-watch` sends it again.
- `lane-watch` no longer repeats the merge dry run and the report check every 10 minutes while the lead has a dialog open.
- `lonca inbox` says why notes stay unread when it runs inside a sandbox that hides the terminal's processes.
- `lonca stats leads` never counts a tool result as a turn of its own.
- When `.lonca` is a file, the error says "expected a folder" instead of "refusing symlink".
- Lonca's cleanup of its own temporary files no longer deletes your backup when its name looks like one, such as `~/.claude.json.lonca-20261225`.
- `lane-watch` logs why it could not pause or close a lane once per reason, not every 10 minutes until the PR merges (a finished Codex or omp lane on macOS).
- The time in the title of the "While you were away" box is the longest gap between two of the owner's messages since the oldest new item was added. Two messages in quick succession after a long absence no longer hide it.
- Agents can read, search and mention the uninstaller again. Running it, directly or with `install.sh --uninstall`, is still refused in a lane and in a Claude Code session, and now in a Codex session too, also with a cleared environment or detached: the uninstaller checks this itself instead of a deny rule on the command's text. It now needs a terminal (over ssh: `ssh -t`) and asks you to type `uninstall` there; the README has a recipe for scripts. Run `lonca init` in a project to drop the old rules.
- `lonca excalidraw enable` warns when it moves the canvas to another port and cannot stop the old one; before, it said nothing and both kept using the same drawings.
- Not in the 0.9.5 notes: every start of the Excalidraw canvas makes a new token. After a stop, a restart of the machine or a Lonca update an open page is signed out; run `lonca excalidraw open` for the new address.
- `lonca tasks import-kanzo` refuses a card whose number is not a whole number, tags escalated cards `escalated`, and names each broken file that has a card's number instead of counting it as imported.
- `lonca tasks add` takes `--priority P0`, the highest one of an imported board.
- The nightly `.lonca` backup keeps 30 days for every project: older copies also go when the project was removed, before this version too, or its backup folder got another name, and so does what a killed run left. The newest copy of a project always stays.
- `merge-pr` leaves the tasks of a closed lane alone when it merges a later PR on a branch of the same name.
- `tell` and `lane-done`: a lane's question or blocked DONE sets its tasks to `waiting` only when it goes to its lead and is delivered or queued, and trouble with a task no longer makes `tell` send a message twice.
- A lane's tasks: a PR merged while `lane-watch` reads GitHub no longer goes back to `review`, a new PR is logged once, a task stays with a lane that starts on it while another one is closed, and a lane resumed during a `lane-watch` run is followed again.
- `lane-watch` asks GitHub once per lane and run for its PRs, also in a project with `board = "files"`.
- `lonca page new` reads at most 2 MB of the `--body-file`: a larger text, also from a pipe, is refused before it fills the memory. The limit counts bytes, no longer characters.
- `lonca remove` and `lonca migrate` refuse to run in a lane, a Claude Code or a Codex session by themselves, instead of by deny rules that also stopped agents from reading or mentioning them. Run `lonca init` in a project to drop those rules.
- `lonca init`, `lonca remove`, `lonca migrate` and other commands a lane may not run work for you over ssh again; the ssh session was taken for a lane.
- A `gocache` setting with a NUL in it no longer ends the `ai-cleanup` run: the trim reports the path and the run goes on.
- `merge-pr` also moves the tasks of a closed lane when it merges the PR they are in review for and GitHub's list had missed it.
- A task whose `url` is a link of yours gets its own log line for a PR of a second repository with the same number.
- `lonca tasks import-kanzo` reads `"0"` and `"false"` in `human` and `escalated` as no, and refuses a card whose status is not one of Lonca's.
- A digest longer than the terminal window no longer leaves its first rows behind as code, under a stray `lonca-digest` line and torn in the middle of an item: while the reply streams in, nothing of the block shows until it is whole. A block that is not drawn as the box shows without that line, too.
- The digest is drawn as the box every time: when the session had stored the owner's message before Claude Code drew it, the whole digest stayed a code block under a `lonca-digest` line.
- A digest block that a later turn repeats word for word is no longer drawn as the owner's box while it streams; only the block that turn's own `lonca digest show` printed is.
- A question from a process that only calls itself `lead` shows “lead” in quotes in the digest box, not as the lead's own. The lead's questions from before this version show the quotes, too.
- `lonca init` and `lonca migrate` no longer run `claude plugin update` when Claude Code reads the plugin from `~/lonca`, and print one line per project about it. `lonca doctor` compares that folder's version.
- Herdr panel: closed lanes no longer fill the Lanes list. It shows only lanes and leads whose terminal runs; projects with a running lane or an open question come first, and lane names wrap instead of being cut off. `lonca status --json` lists the same lanes.
- `ai-cleanup` removes the record of a lane that is over (its PR merged or closed, or none, and nothing of it left on the machine) and of its checkers' copies. Before, records stayed until their whole run folder had been unused for 30 days. A lane with an open PR or one that can be resumed keeps its record. Each record is archived in the project's `.lonca/lanes-archive/` first: `lanes --archived [WORDS]` finds it, `lanes --restore <name>` puts it back.
- `ai-cleanup` no longer reads every lane record again for each closed lane; with thousands of records that took most of its time.
- `lanes` no longer lists a lane closed without a report, or a checker's copy (`lane --check`), as open.
- `lonca account` no longer deletes your own copy of a login or state file whose name ends like `.credentials.json.lonca-20261225`. `lonca tasks import-kanzo` reads the flags `no` and `off` as no.
- The owner's digest box stays a box when a message arrives while it is being written; before, it could end as plain code.
- On Linux a lane is known by its systemd scope, so a command it detached and whose environment it cleared (`(env -i … &)`, `nohup`, `setsid -f`) is still the lane's: `lonca questions add` signs with the lane's name, and `questions answer`, `digest add`, `init`, `remove`, `migrate`, uninstall, `merge-pr`, `lanes --restore` and the other lead-only commands refuse, also when the command dropped `LONCA_LANE`. docs/guards.md names what still gets around it.

### Removed

- The weekly and manual macOS job in CI, and the report about it in `lonca doctor`. Its checks on Python 3.9 run on Ubuntu for every pull request. Lonca still supports macOS.

### Security

- The Go build cache trim opens the cache folder once, reaches each subfolder and entry only through that open folder, and follows no symlink below it. Replacing the cache folder or one of its subfolders with a symlink during a trim cannot make it delete files elsewhere.
- Folded messages: a calm look now also depends on who sent the message. READY, CHECK and paused count only from `lane-watch`, a read lane's DONE only from the lane it names, and the other calm templates only from the lane or terminal that writes them.
- `lonca digest add --by` and `lonca questions add --by` take only a plain name (1 to 40 of `A-Z a-z 0-9 . _ -`) and refuse the Turkish words for the owner, too; in the digest box `?` stands for every other character of a name in the file. A name in look-alike letters could pass for the owner.
- `lonca questions add` in a lane signs with that lane's name, whatever `--by` says. The digest box, `lonca digest` and the questions ledger show a name plainly only when Lonca has a record of that lane; any other name stands in quotes, as its writer gave it, so a spelling like `own3r` no longer passes for the owner.
- On macOS, uninstall, `lonca remove`, `lonca migrate` and `lonca status --json --all` recognise Claude Code and Codex above them by name (`ps`), also when the agent cleared its environment.

## [0.9.5] - 2026-12-25

A "While you were away" box at the start of the lead's reply; `lonca tasks`, a project's work list as Markdown files with automatic status, a Kanzo import and a nightly backup; a local Excalidraw canvas per project.

### Added

- `lonca digest show` prints what the owner has not heard as a block for the start of the lead's reply, and Claude Code draws it as a "While you were away" box: the time since the owner's previous message, then what needs them, results and what is done. Only the command's own output, in the reply to a message the owner typed, gets the box.
- `lonca digest add --urgent` marks an item in red in that box. `--by` takes at most 40 characters, and `lonca questions add` refuses the owner's name there, as the digest does.
- `language = "tr"` (or `"en"`, the default) in `.lonca.toml` or `~/.config/lonca/config.toml` sets the headings of the box.
- `lonca tasks import-kanzo --board <slug> [--dry-run]` writes a Kanzo board's cards as task files with the same numbers, closed ones included. Open cards that only mirror a GitHub issue go to `done/`. Kanzo is only read, and a second run changes no existing task.
- A nightly `lonca-backup` timer copies the `.lonca` folder of each registered project to `~/lonca-backups/<project>/` and keeps 30 days. To restore, copy one of the dated folders in place of `.lonca`. Run `install.sh --timers` once to switch it on.
- `board = "files"` in `.lonca.toml` makes `lonca tasks` the project's work list in place of Kanzo, and Lonca's commands keep the status of the tasks a lane's brief names: `lane` sets `doing`, `merge-pr` sets `done`, and `lane-watch` sets `done` for a PR merged on GitHub by hand and `todo` for one closed without a merge. A task you reopen stays open. `kanzo-sync` skips the project.
- Briefs in such a project name their work as `Task: shop#44` (`Card:` still works), or `Part of: shop#44` when the PR does not finish the task: its merge sets the task back to `todo`.
- With `board = "files"`, a task is `waiting` while its lane has an open `QUESTION:` or `BLOCKED:` (the message is in the task's log), goes on when the lead answers, and is in `review` with the PR in `url` once the lane's PR is open. A lane that is closed without ever having a PR gives its task back: `todo`. `BLOCKED: <why>` is a new message a lane may send its lead in such a project.
- `lonca tasks`: a project's work list as Markdown files in `.lonca/tasks/`, one per task and hidden from Git. It lists and searches (`--all`, `--projects`, `--json`), and has `show`, `add` and `set`. Ids look like `shop#44`; `task_prefix` in `.lonca.toml` changes the first part. No project uses it in place of its board yet.
- `lonca excalidraw enable` gives a project a local Excalidraw canvas that agents and the owner draw on together: its own port and data folder, 127.0.0.1 only, a token per canvas, other web pages refused, uploads off, diagrams saved as `.excalidraw` and `.svg` in `docs/diagrams/`. It adds an `excalidraw` skill for the project's Claude and Codex sessions.

### Fixed

- Listing or showing tasks no longer creates `.lonca/tasks/done/`.

## [0.9.4] - 2026-12-25

Leads stay quiet on automatic turns and keep an owner digest; Lonca's automatic messages fold to one line in Claude Code, with Lonca dark and light themes; `lonca lead` starts or resumes the lead; finished lanes close at once and resume on the next message; the Go cache trim no longer breaks running builds; lane starts write `~/.claude.json` under Claude's lock.

### Added

- `lonca digest`: results, findings and changes the owner has not heard yet, kept per project in `.lonca/digest.jsonl`. On a turn an automatic message started, a lead writes them there instead of in chat; at the owner's next message it gives them first, together with the questions still open. `lonca digest --all` finds an old result again.
- `lonca doctor`, run in a checkout of Lonca itself, reports the weekly macOS run: a failed one, or none in 8 days (GitHub turns schedules off in quiet repositories). It is a problem for who can push to the repository and information for everyone else. Without `gh`, a login or a network it says "not checked"; in other projects it does not ask.
- Notes of `lane-watch` that need nothing from a lead (a paused lane, READY while a fix round runs, a repeated READY) no longer wake it: `tell` keeps them in its inbox and the next typed message says how many are unread. `lonca inbox [terminal] [--all] [--follow]` shows them.
- `lonca stats leads [--since DATE]`: lead turns, how many an automatic message started, model replies and list-price cost per day.
- Lonca's automatic messages in a Claude Code chat (lanes, `lane-watch`, other leads) and background task notices show as one line with a badge, the sending terminal and "not the owner"; a click or `ctrl+o` opens them. A message is as loud as the worst word in it, and calm only when it is one of Lonca's own messages word for word with nothing cut off; what the line leaves out is counted, your own messages never fold, and the stored message does not change. One-line replies to calm messages are faint.
- Two themes for Claude Code's `/theme`, **Lonca dark** and **Lonca light**, that match the Herdr app's `graphite` and `paper`.
- The DONE of a read or review lane carries every `VERDICT`, `PERF` or `SECURITY` line of its report that is not exactly a good one (`SHIP`, `PASS`, `OK`, `CLEAN`), and marks a first line it had to cut.
- `lonca lead` resumes the project's last lead session, or starts one; `--new` always starts one and `--pick` opens the resume picker. It passes the lead role, its effort, the project's context window and deja scope, and works for Codex leads (`LONCA_LEAD_CMD=codex`), which are chosen in Codex's own picker. Herdr's "start a lead" uses the same command.
- `lead_skip_permissions` in `~/.config/lonca/config.toml` (off by default) starts leads without permission prompts; `--skip-permissions` and `--ask-permissions` override it for one run, and `lonca doctor` shows it.
- `lonca help` lists the commands.

### Changed

- With `allow_force_with_lease = true`, `lane --approve` also accepts `git commit --amend` of the lane's own commit on its own branch.
- `lonca init` and `lonca migrate` update an installed Lonca plugin to the version of `~/lonca`; before, each project folder kept its old version until someone updated it by hand. A failed update is a warning with the command to retry, and the setup goes on.
- A lane's terminal closes as soon as its DONE (check OK) reached the lead and its agent is idle, instead of staying open for 15 minutes or until the merge. Its worktree, branch, record, session and report stay as before. A QUESTION, an outcome that starts with BLOCKED, a failed check, uncommitted changes, unpushed commits, or a later message, fix round or text typed into its terminal keeps it open. `close_done_lanes = false` in `.lonca.toml` turns it off.
- `tell <lane> <text>` and `tell --fix <lane> <fix-file>` resume a closed or paused lane with its recorded agent and effort, give it the message as its first prompt and print `resumed lane <lane>`; before, a message to a paused lane failed. A lane whose worktree is gone gets it back at the same path, from its local or its pushed branch, whichever is ahead (refused when they have diverged). Only the lead or the owner can resume a lane, from inside its project; a lane is refused, also for `lane --resume`. When the resume fails, the send fails with the reason. `lane --resume <lane> --message <text>` does the same by hand.

### Fixed

- Two Lonca processes that find the same stale lock of `installed_plugins.json` can no longer both take it, and taking it over never removes a fresh lock of Claude's.
- Starting a Claude lane writes the folder trust into `~/.claude.json` under Claude Code's own lock, so neither side loses the other's change. A temporary file left by a killed Lonca write is removed at the next start; Claude's own `~/.claude.json.tmp.*` files are left alone.
- A READY, STUCK, CHECK or UNWATCHED message for a blocked lead is no longer lost when the lead's terminal is replaced: `lane-watch` marks it only once it was typed and sends it again on its next run, to the lead there is then.
- `lonca stats leads` counts the turn that a `/loop`, cron or scheduled prompt starts, as an automatic one; it was left out of the turns.
- The Go build cache trim no longer deletes entries a running build still needs. Go records a use at most once an hour, so the trim adds that hour to its age floors: 24 hours first (`go_cache_floor_hours`), then as far as the cap needs, but never an entry used in the last 2 hours (`go_cache_safe_floor_hours`).
- A Go cache folder owned by another user (left by `sudo go run`, for example) is skipped, and the same scan or removal error is logged once a day instead of every 15 minutes.
- Lonca's own tests can no longer reach the Go build cache of the person who runs them.
- `lonca lead` no longer stops with another project's error when that project has a broken `.lonca.toml` and an open lead, or a lead transcript in a folder whose name starts the same.
- On Python 3.9 and 3.10, `config.toml` strings that contain `true` or `false` are read unchanged (`/x/untrue` became `/x/unTrue`), and a line of a multi-line array that starts with `[` no longer hides the keys after it.

### Security

- `lonca inbox` inside a project opens only the inboxes of that project's leads, and marks notes read only when it runs in the lead's own terminal: a caller-set `HC_TERMINAL_ID` no longer does.
- `lonca digest` and `lonca questions` open the project's `.lonca` folder once, without following a link, and read and write relative to it: a link put in its place after the check can no longer move the write elsewhere.

## [0.9.3] - 2026-12-23

On Linux, `lane --resume` can recover lanes left as a bare shell by a host reboot; role efforts are kept on resume and the lead gets its effort on its start command; lane records can no longer steer another lane's cleanup; opt-in `--force-with-lease` on a lane's own branch; stale plugin records of removed worktrees are pruned; macOS CI runs weekly instead of per pull request.

### Added

- `.lonca.toml` `allow_force_with_lease = true` (off by default), for teams that amend one commit per PR: the lane prompt and `AGENTS.md` then allow exactly `git push --force-with-lease=<branch>:<sha> origin <branch>` on the lane's own branch, `lane --approve` accepts that form and refuses every other force-push, and `lonca doctor` shows the setting. An amended head needs its evidence again before `merge-pr` merges it.

### Changed

- One work list, written into the rules for the lead, implementers and dispatch: the board holds the work, agents search it before they create a card, and a GitHub issue is only for work someone else must see (`kanzo-sync` links it to a card). With `board = "none"` in `.lonca.toml` the project's files are the list.
- CI runs the macOS smoke suite weekly and on demand instead of on every pull request, because hosted macOS runners often failed to start and held up merges.

### Fixed

- Claude's plugin records of removed worktrees no longer pile up in `installed_plugins.json`: each worktree removal drops its own, and `lonca prune-plugins [--dry-run]` drops those of every folder that is gone, under Claude's own lock and with a backup.
- On Linux, `lane --resume` can recover a session after a reboot leaves only a shell in the lane terminal.
- Role files with duplicate `effort:` keys are rejected so an earlier value cannot hide a forbidden one.
- `lane --resume` reuses the effort saved at launch even if the role file has changed. A handoff chooses effort again.
- Herdr's "start a lead" passes the lead role's effort to a `LONCA_LEAD_CMD` that starts that role without `--effort`, and the documented start by hand names it.
- Mentioning `--effort` or `--permission-mode` in a prompt no longer suppresses the defaults in `lonca-role`.

### Security

- Lane registry: the run ids, name, repo, branch (and whether the lane created it), base and folders of a lane are kept in its registration and win over its record in the run folder, so an edited record cannot steer `ai-cleanup`, `lane --close` or `lane-watch` at another lane's containers and volumes or at a branch the lane did not create; with a damaged registration no container, volume or branch of the lane is removed.

## [0.9.2] - 2026-12-22

Claude lanes and launchers now really run at their effort: lane specs take `claude:<role>[:<model>[:<effort>]]`, and every launcher passes the role file's `effort:` as `--effort` (Claude ignores it in frontmatter), so reviewer and security-auditor run at high.

### Added

- A Claude lane spec takes an effort: `claude:<role>[:<model>[:<effort>]]` (low, medium, high or xhigh, passed as `claude --effort`), e.g. `claude:implementer:opus:high`; `claude:verifier::low` keeps the role's model. Without one, the role file's `effort:` is passed, which `claude --agent` does not apply itself; `lonca-role` (the command `lane --check` prints) and Herdr's "start a lead" pass it too. `max` is refused in a spec and in a role file.

## [0.9.1] - 2026-12-22

Claude roles move to Opus 5.6 (lead and security auditor off Fable, implementer at medium effort); sessions compact at a 400k-token window by default; lane registry and kanzo hand-off fixes.

### Added

- `claude_context_window` in `.lonca.toml` (default 400000, an integer of at least 100000): `lane` (Claude lanes, resume and handoff too) and the Herdr lead start set `CLAUDE_CODE_AUTO_COMPACT_WINDOW` to it, so sessions compact at 400k tokens instead of growing to 1M; `lonca-project --context-window` prints it and a bad value is refused with a message.

### Changed

- README: one "Guards, not boundaries" section lists the review lane shim and hook, `lane --approve` and the kanzo-sync closed-cards file.
- Claude roles on Opus 5.6: the lead and the security auditor move from `fable` to `opus` (effort medium and high), the implementer runs `opus` at medium instead of high; the routing example takes the 2026-12-22 Artificial Analysis data and GPT-6.3 Astra.

### Fixed

- Simultaneous lane starts no longer share a kanzo lock: each start reads only its own kanzo-sync output (written once, renamed into place).
- `kanzo-sync-closed.json`: an unreadable file is kept aside (the newest 3 stay) and rebuilt from the card comments instead of read as empty.
- `lane --approve`: `git -C <dir> merge ... && make test` is now seen as a write plus a build and refused, like `git merge ... && make test`.
- A lane start retires the registry record of an earlier, ended lane of the same name (moved aside as `<result>.superseded-*.json`, with one line saying so), and refuses while that lane's terminal still runs (it names the terminal and says to `lane --close` it first). Records two lanes already share are repaired the same way on the next `lane --close`, `--pause`, `--resume` or `tell --fix`, which no longer refuse with "several registered lane named X"; when several live lanes do share a name, those commands take the terminal address instead and the refusal lists the addresses.

## [0.9.0] - 2026-12-15

New: review lanes (`lane --review`, read-only `gh`, pushes refused); `protected_branches`; a Go build cache cap with LRU eviction and a host health check timer; `allowed_providers` and role fallbacks in `[routing]`; skills that stand alone without Lonca and a review loop that runs until a round finds nothing new; per-project MCP and rules for other CLIs (Codex leads outside a Git checkout); `kanzo-sync` keeps its own record so a reopened card stays open; a lane start that never waits long on Kanzo; `lane --resume --agent` handoff after a provider limit; and `lane --approve` (the lead answers a lane's permission prompt by category, a guard against mistakes, not a boundary) with the rule to edit files with the edit tools.

### Added

- `lonca questions amend Q-n "<words>"` adds to an answered question and keeps the answer and its history.
- `lonca cleanup-merged [--dry-run] [dir]` removes the worktrees of merged lanes now, with ai-cleanup's checks.
- `lanes --mine` hides gone lanes (`--all` shows them).
- `.lonca.toml` `allowed_providers = [...]`: a lane spec, a `lane --resume --agent` handoff or a `lonca-role` checker may spend its quota only on a listed provider (client work). `lane` names the list when it refuses; a helper model is checked too, and a spec whose provider cannot be told counts as not allowed. A plain `lane --resume` re-checks the recorded agent and helpers against the current list and refuses with the handoff command instead of starting outside it.
- `.lonca.toml` `[routing] <role> = ["<spec>", ...]`: the lane specs to try in order for each lane role, so one provider's limit moves the lane to the next. `lonca doctor` shows the project's routing in its `providers` section, each spec with what the report already knows (installed, logged in, last limit notice) and never by asking a provider.
- `lane --approve <lane>`: the lead answers a Claude lane's permission prompt with "Yes, this once" when the call only reads or edits inside the lane worktree, runs the project's test, build or lint commands (`approve_commands`), or uses git on the lane's own branch; anything else is refused. The command is read off the screen; build scripts or Git config the lane changed are refused. Every answer and refusal is logged to `~/.local/state/lonca/approve/<lane>.log` and the project's notices; `lane_approve = false` turns it off.
- `lane --review`: a review lane next to `--read`, on the same fresh detached copy of origin's head (a Git repository is required; a plain folder is refused; it needs `lonca init` like a writer lane) and with `bash`, `lsp` and `task` too so it can run git and the tests, and a prompt that asks for every finding in its final message. Its lane environment blocks pushes to `origin` (`GIT_CONFIG_*`, the project's own git config untouched); a shell can still push to an explicit URL and write inside its copy.
- `lane --slow <provider/model>` / `--smol <provider/model>`: an omp lane's helper models, decided per helper in one launch plan (named and allowed; the lane's own model in a project that lists providers; the Copilot Claude defaults elsewhere on `omp:github-copilot/*`). The plan (agent, helpers, tools) is stored in the lane record before the start and confirmed once the agent is ready: a resume starts the same helpers, a same-provider handoff inherits them, a cross-provider handoff decides anew, and a retry after a failed launch reads the stored plan.
- `merge-pr` refuses a PR with a CHANGES_REQUESTED review or unresolved review threads, and lists the threads.
- `.lonca.toml` `protected_branches`: a PR to one of them is high tier. High tier also covers Firebase and mobile config (firestore.rules, firebase.json, pubspec.yaml, build.gradle*, Info.plist, entitlements, fastlane/ ...) and paths with the whole words ban, role, claims, admin, moderation.
- New `deploy` skill; reviewer treats removing or renaming a shipped API field as blocking; implementer rules: stage by path, never rename an open PR's branch; orchestrate: one PR per card; README note for WSL2 without systemd.
- CI checks Lonca's own `SKILL.md` files (vendored skills skipped): `name` equals the folder, `description` is one line, and every stage ends on a "Done when" line.
- Adopt ozstack ideas (MIT, credited in README and `skills/VENDOR.md`): `standards/engineering.md` and `standards/signal.md` read by path, Focus and Risks slots in author and reviewer briefs, review rounds until one finds nothing new, a PR self-review record with no tool names, merge ordering (independent, chained, blocked), and the reviewer reading the repo's `REVIEW.md` when present.

### Changed

- merge-tier treats `claim`, `sysadmin`, `superadmin` and `banlist` in a path as risky words (measured: no extra hits in this repo's history; prefix/suffix matches would also hit urban, bank, band).
- kanzo-sync counts the "closed for this PR" marker only from comments whose author is `kanzo-sync`; this filters accidental same-text comments, it is no security boundary (any Kanzo MCP client can set an author).
- Skills stand alone without Lonca's commands: missing `lane` falls back to a subagent in its own git worktree, missing `merge-pr` to never merging (ask the owner), missing `test-slot` to running the suite directly, and non-code work needs no worktree, branch, PR or CI. README adds "Use only the skills" with which skills stand alone and how to install only them.

### Fixed

- Check the Go build cache size every 15 minutes and only trim over the cap. Stream cleanup walks to reduce memory use. Add a host health timer and show its live metrics in `lonca doctor`. Tell agents to use containers they started and name them after the lane or run.
  Existing timer installations should run `~/lonca/install.sh --yes --timers` once after updating.
- The lane start sets a brief's card to doing only when the lane's repo belongs to that card's board; another project's card is left alone with one line.
- Activate Antigravity's project rules, report remaining global CLI integrations in `lonca doctor`, and pass Lonca instructions to Codex leads launched by Herdr outside a Git checkout.
- Added a `lane --close` test with a plain host process the lane started: the worktree is kept and the reason is named.
- kanzo-sync no longer closes a card again after it was reopened (it closed that card for the same PR before), and `kanzo-sync cards` counts only refs directly after `Card:`/`Cards:`, not ones in a sentence.
- A paused lane whose agent stopped in hc state "error" on a provider limit (quota, credit, usage limit in its session log) can now be handed to another agent with `lane --resume --agent`; other "error" states still refuse.
- lane-watch no longer stops a paused-mark lane whose agent is in the provider-error state; only the lead's own pause or handoff does.
- `lonca migrate` documents what a failed apply leaves behind (nothing is rolled back; rerunning continues).
- `lonca migrate` runs its checks before creating the registry folder, so an aborted run leaves no empty `~/.local/state/lonca/projects`.
- `lane` start waits at most 5 s for kanzo-sync (one `kanzo mcp` client for all cards), tells the lines that are ready on stderr (a card left alone because its board has no linked repos shows), and never ends because kanzo-sync failed.
- Lane start no longer leaves a kanzo-sync temp file or `.late` marker behind when the background sync finishes at the wait edge: the background always removes its own temp output, and the waiter reads its lines from the log under a lock.
- A lane start killed during the kanzo-sync wait removes its waiter temp file on a signal (and releases the kanzo lock), a stale lock with a dead owner or older than a minute is recovered at once, and `ai-cleanup` sweeps stale `kanzo-sync.log.*` files older than a day.

### Security

- The guard shim denies `lonca cleanup-merged` inside a lane (a lead command).
- `kanzo-sync set`/`set-all` refuse a board with no linked repos (one warning per board) and a card the board does not list; `lonca doctor` lists boards a project uses that have no linked repos.
- Python < 3.11 marker reader refuses an `[allowed_providers]` table header or a quoted/escaped top-level key instead of reading it as no restriction.
- `lane --resume` accepts only the known tool sets from the lane record before they reach the read-lane launch command.
- Review lanes get a read-only `gh` and a pre-push hook (through `GIT_CONFIG_*`) that refuses every push, explicit URLs included.
- merge-tier treats any path word ending in admin/admins (siteadmin, webadmin) and superuser as risky; measured on this repo history: no extra hits.
- `kanzo-sync` keeps its own record of the cards it closed per PR in `~/.local/state/lonca/kanzo-sync-closed.json` (merged per card under the state lock) and uses it for the reopen rule instead of comment text or authors; existing marker comments are migrated once. A reopened card stays open no matter what anyone comments.

## [0.8.0] - 2026-12-14

New: `lane-done` scans a report and its commits for secrets; `lane-watch` sends one `STUCK:` notice per episode, judged from harness logs (blocked prompt, quota or credit error, conflicting PR, third NEEDS_WORK round); `lane --resume` gives the agent the fix request as its first prompt and `--resume --agent` hands the lane to another agent; `test-slot` has short and long classes with a fair share of long slots per project; a lane's Docker resources are removed exactly, by its own run record; `lonca doctor`; `merge-pr` takes only structured evidence and honours a project hold; at tier high a carded LOW security finding is accepted and MEDIUM asks the owner; and `kanzo-sync` finds a board by its linked repos.

### Added

- `lane-watch` sends one `STUCK:` notice per episode for a live lane that is blocked on a prompt or dialog (hc status, with the redacted screen end), reports a quota/credit/limit error in its own session log (Claude, Codex, omp), whose pushed PR is CONFLICTING or has mergeable UNKNOWN with no checks for 5+ minutes, or that reaches a third NEEDS_WORK round. Signals are structured (status, session logs, gh, verdict files), not screen text. Logic in `bin/lonca_stuck.py`.
- Heavy test slots now wait for load and memory headroom and show who holds each lock. Named locks serialize shared operations, and project shims check declared commands even with flags or GitHub CLI aliases.
- `test-slot --class short|long`: short suites use a separate short slot and never queue behind long ones; while another project waits, one project holds at most `test_slots` - 1 long slots. Wait messages show the class, queue position and rule, and `lonca status` lists the held slots per class.
- On Linux, `lane-watch` tells an agent session (outside the lanes) once when a background shell of it has run for over 24 hours, with the process names and pids (never command lines), so forgotten shells and wait loops get stopped; `hc label <address> lonca.keep-shells=1` silences it for a server you started on purpose. In lanes the guard's `pgrep` no longer lists your own shell, its parents and forks (exit codes, `-c`, `-d`, `-n`, `-o` work as before), so `kill $(pgrep -f pattern)` cannot stop the caller, and a wait that relied on matching itself needs a limit; `AGENTS.md` says to stop your background shells before you finish and to give every wait loop a hard limit. `kanzo-sync` no longer waits forever for a silent `kanzo mcp`. Claude Code's hooks have no event for a subagent's background tasks, so a subagent's shells are only caught by the 24 h report.
- `ai-cleanup` now keeps the Go build cache under `go_cache_max_gb` (default 50 GB, `0` = off, skipped when `go` is absent). Go itself has no size limit and trims only entries unused for 5 days, so parallel lanes filled the disk (1.4 TB in two days). Over the cap, the least recently used `-a`/`-d` entries go (mtime, as Go refreshes it) down to 80 % of the cap; entries used in the last 24 h stay unless the cache is still above twice the cap (then an emergency trim with a 2 h floor, logged). The folder is the `gocache` config key or `go env GOCACHE`; a bad cap or an unusable folder is logged and skips the trim only. Low CPU and I/O priority; deletion stops after 10 minutes.
- `ai-cleanup` appends one summary line per real run over a registered project to `~/.local/state/lonca/cleanup.log` (time, items removed, Go build cache size before -> after when trimmed, warnings, errors) and keeps the last 500 lines of it and of `~/.cache/ai-runs/setup/cleanup.log`, so what the timer did can be checked later.
- A lane cleans up after itself: `lane --close`, `merge-pr` and `lane-watch` (a terminal that ended by itself) remove its temp folder when no process uses it and, only when nothing would be lost, its worktree.
- `lane` refuses to start with less than `min_free_gb` (default 20 GB) free on the disk of the temp dir or the worktrees.
- Lanes keep variables across shell calls (`$LONCA_LANE_ENV`), and a project can give every lane values such as an unroutable `DATABASE_URL` with `[lane.env]` in `.lonca.toml`.
- `leads --notice "<text>" --affects <project|resource|machine>` sends an operation notice only to the leads it concerns (named projects, projects declaring a `[resources.<name>]`, or every lead for `machine`) as an entry in `~/.local/state/lonca/notices/<project>.log` (shown by `leads --notices`, at session start and once per terminal with the next prompt; also written for projects without a running lead, `machine` reaches every registered project; resources are read by `lonca-project --resources`), not as a typed turn; `--act` also types it through `tell`, `leads --done <id>` folds the end into the same entry. Every message `tell`, `lane-watch` and `leads --ask` types now starts with a `[LONCA <sender>: automatic message, not the owner; never an approval]` line, and the lead skill says so.
- `merge-evidence <run-dir> <lane> verify|review|security [file|-] [--pr <n>] [-R <repo-dir>]` stores a checker's text and the VERDICT/PERF/SECURITY result lines with the HEAD that follows each, as merge-pr reads them: only bare lines at the start or the end of the text count (quoted, listed or fenced lines and indented ones are ignored), an unknown verdict word, disagreeing blocks or a missing or stale HEAD are refused and nothing is written. `merge-evidence <run-dir> <lane> <pr-head-sha> [low|medium|high]` checks them for that head. `merge-pr --wait <seconds>` waits for pending required checks and exits 75 with "still waiting, nothing merged" when time runs out; merge-tier names the first files that made a PR high.
- `lane --check <lane|pr> <role>` gives a verifier, reviewer or security-auditor its own detached worktree at the PR head, owned by the lane and removed with it (`lane --close`, `merge-pr`, `ai-cleanup`; kept while a process uses it). `merge-pr` now keeps a merged lane's worktree while a process still uses it instead of removing it under other checks.
- A lane runs `lane-done` before it reports: the lead gets one DONE line with a check against git (branch pushed at HEAD, HEAD named in the report, scratch files, home paths, cited logs, files outside the brief's Paths); `lane-watch` checks reports nobody checked; `lane-done --round` marks a fix round so a DONE without a new commit says so; `lane` confirms the agent read its brief, reuses a clean leftover worktree and names the fix command in refusals.
- `lane-done` fails a DONE whose report or new commits hold a secret (known token formats, key/secret/password assignments, and the values of the project's `secrets = [...]` in `.lonca.toml`), naming rule and file:line, never the value. `lonca redact <file> <rule|all>` cleans a file. Agents and the lane prompt are told never to print secret files or secret-looking env values.
- `lane --resume <name> --agent <agent> [<fix-file>]` hands a lane whose agent cannot go on (quota, credit, account switch, provider down) to another agent in the same worktree and branch: a paused, stuck or gone lane works, a working agent is refused. The new agent reads a handoff file (commits, diff stat, uncommitted files, the redacted tail of the old transcript); the lane record keeps the history. `lonca doctor` shows each provider's login and the last limit notice `lane-watch` recorded (`provider-limits.json`) without spending quota; the lead skill says to check it before routing (lonca#1555).
- `bin/rmtemp <path>` removes one temporary directory (`mktemp -d` printed it) only when it is strictly inside a temp root, owned by you, no symlink on the way, not a mount point, not what ai-cleanup protects and unused; under a cache folder only Lonca's own tmpdir. Linked on install and documented in `AGENTS.md`.
- `lane_memory_max` in `.lonca.toml` gives a project's lanes their own systemd memory scope (`lonca-project --memory-max`, validated); the default stays 16G.
- `lane --pause <name>` stops an idle lane's agent but keeps its worktree, branch, temp folder and record, and stores the agent's session id; `lane --resume <name> [<fix-file>]` starts the same session again in the same worktree as a new terminal (Claude, Codex and omp; other agents start a new session with the brief, the last report and the commits) and gives it the fix request as its first prompt. `lane-watch` pauses a lane that reported and has been idle for `pause_idle_min` (default 15, 0 = off); paused lanes are not STALLED, `lanes` shows them, and `ai-cleanup` frees their worktree only once the PR is merged.
- `lonca doctor`: a read-only report of the installation, with one fix line per problem. It checks the required tools and versions (git 2.38+, Python 3.9+, `gh`, `hc`; Docker and the agent CLIs are optional), the command links `install.sh` makes, the plugin hooks and each registered project's Codex hooks, the systemd unit and timer links (Linux) or launchd jobs (macOS) for lane-watch, ai-cleanup and kanzo-sync, the state of the `~/lonca` checkout (dirty, off `main`, ahead of or behind `origin/main`, the B9 notice) and each project folder's installed plugin version against `.claude-plugin/plugin.json`. Exit 0 when healthy, 1 otherwise; it never changes anything.

### Changed

- `merge-evidence` at tier high accepts the security result only as `SECURITY: CLEAN`, or `SECURITY: FINDINGS (n), highest: LOW (<project>#<number>, ...)` with at least n distinct cards (case-insensitive) in the result line's note; cards elsewhere in the text do not count. MEDIUM at tier high needs the owner's approval. Medium and low keep the no-HIGH rule. An indented (4 spaces or tab) line is never a bare result line.
- `FINDINGS (0)` is not a security result (no findings is `CLEAN`). Cards are matched by syntax only (`lonca#12` and `lonca#012` differ).
- `bin/gh-wait-comments <repo> <n> [--user X] [--since T] [--timeout S]` waits for new comments on a pull request or issue with conditional requests: the `If-None-Match` answer 304 does not count against GitHub's 5000/h limit; `gh event listen` wakes it on a submitted review where the installed gh has it; reads are newest first and walk page 2 and later when a page is full, so more than 100 comments or reviews never hide the newest (a `--since` walk that stops at its page cap says so); the state is kept per GitHub host and a round takes a lock on it, so two watchers do not lose each other's comments; `--timeout` defaults to 1800 seconds (`0` waits without a limit); it is installed as a command like the others.
- One guard for every event wait (`bin/lonca_eventwait.py`, used by `merge-checks` and `gh-wait-comments`): a listener that returns at once or fails keeps at least `LONCA_WAIT_INTERVAL`/`--interval` between reads, says so in one stderr line, and falls back to polling after three instant returns, so neither wait can turn into a `gh` process loop.
- CI is waited for with `gh pr checks --watch` or `gh run watch` (AGENTS.md, the lane prompt, the agent files and the `orchestrate` skill), not a sleep loop over `gh api`. `merge-pr --wait` (through `bin/merge-checks`) wakes on PR check-suite events, keeps at least `LONCA_WAIT_INTERVAL` between reads and falls back to polling with one stderr line when the listener returns at once or fails, and reads the checks once more before reporting a timeout; GitHub Enterprise and an older gh use the polling path.
- `lonca status` shows the account's current core and graphql GitHub budget (`gh api rate_limit`, one free call, 4 s timeout) and says "not reachable" when gh cannot answer.
- When a lane’s worktree is gone, cleanup also removes volumes from its Compose project (`lonca-run-<id>`). Name-only legacy resources stay for manual cleanup.
- `kanzo-sync set` no longer calls a card's Kanzo project "unregistered" when the folder's Lonca project has another name (every DHL lane printed "could not set <card> to doing"): it asks the board, not the project list.
- The SessionStart memory hook follows the group `MEMORY.md` assigns to a folder (a DHL repo now loads `dhl/`), and warns when two groups claim the same folder.
- Docs: no `nohup` lanes, reload deferred tools after compaction, no durable scratchpad in `/tmp`, project verify recipes belong in the project's own skill.
- `install.sh --list-links` and `--list-timers` print the commands and jobs `lonca doctor` checks, so the installer and the check share one list; `--list-timers` applies the same tool skips as `--timers`, so an optional tool that is missing is reported as skipped, not as a broken timer (C3).
- `install.sh` also links `ai-cleanup`, `lonca-config` and `merge-evidence`, which the README and the lead skills tell you to run, so the installed commands match the documented ones (C3).
- The systemd units no longer hard-code a mise `command-wrappers` bin directory: their PATH is `~/.local/bin`, the standard mise shims, Homebrew and the system directories, so a public install finds its tools without the author's mise setup (C4).
- `monthly-card` writes its card through `kanzo mcp` with the client kanzo-sync already used, instead of starting a full-permission headless Claude session for one card (E2).
- The security check pins its scanners (`gitleaks@8.30.1`, `semgrep==1.189.0`) so a new release cannot change what a check sees (E2).
- `SECURITY.md` defines what is in scope (text or a logic flaw that makes a gate act without the agent choosing to break a rule) and what is not (an agent calling the real binary or escaping the lane check), and the README points at it (C5).
- The README gives the `origin` remote a lane starts from and the `lonca doctor` check (C2), and the timer PATH note.
- `lonca doctor` quotes every path in a fix line, so a home with a space copies and runs as printed, and an older checkout without `--list-links` is told to `git pull --ff-only` and re-run the installer instead of being cloned over.
- A checker (`verifier`, `reviewer`, `security-auditor`) that writes its result to a file also reports back to the lead (its subagent result, or `tell` as a lane), never only a file.
- The role prompts (`implementer`, `lead`, `reviewer`, `security-auditor`, `verifier`) carry the literal-path delete rule and the branch/merge rule (push your own branch, never `main`/`master`, merge only through `merge-pr` after the checks).

### Fixed

- The plugin's deja MCP server (`bin/deja-mcp`) takes its scope from the project folder, not from a `DEJA_POLICY_FILE` the session may have been started without, and refuses to start inside a project when the policy cannot be made (unreadable marker, bad project name). `lonca status` warns about a `deja mcp` process of a project, in its folders or lane worktrees, that has no policy or another project's (Linux; not run for lane start). `lonca-project` now exits 2 for a project it cannot read (including a marker that is not a readable regular file), 3 for no project (it was 1), and 0 for a project. A user-scope deja server still follows the session environment.
- The project-jobs lane-watch test names its lanes per run, so parallel test runs (or a failed run's leftover process) no longer hide a stalled lane from each other (lonca#1006).
- `merge-pr` explains evidence and lane refusals, reports red required checks against the base head, and uses the origin host for GitHub Enterprise.
- `merge-pr` supports project merge holds and reuses evidence after a locally verified clean base merge. Worktree cleanup checks the remote branch head and preserves local commits outside the merged head.
- Evidence verdict words are case-insensitive, and performance and security results can include trailing notes.
- A suite `test-slot` never ran now says `NOT RUN` on stdout as well, and lanes and checkers report a suite as passed only with its own summary line.
- Lanes started from a lead terminal start again: a rule sentence added to the lane prompt ran a bare `hc send` at lane start and stopped the lane.
- Lanes and checkers message their lead with `tell <terminal> <text>` instead of `hc send`: it never uses `--force` (which answered the lead's dialogs), waits while the lead is blocked, then queues the message for `lane-watch`; the guard refuses `hc send --force` inside a lane.
- A Compose project a lane names itself (`-p`, `--project-name`, `COMPOSE_PROJECT_NAME`, a file's `name:`) keeps its name. The docker shim lists the project's containers, volumes and networks before and after each `up`, `run` or `create` of the lane (also when it fails) and records the new containers as the run's, with the volumes (name and CreatedAt) and networks one of them uses; closing the run removes exactly those (a record nothing can remove expires after 14 days), never what the project already held or a user added, and keeps a container whose project folder is outside the lane's folders. Not tracked: stacks where `docker compose config` fails, lanes started before per-launch IDs. `ai-cleanup` lists Docker networks unused for 48 h or more and not created by a Lonca lane run (report only). Each stack is cleaned on the Docker daemon (context or host) its calls used; a lane's `up` that recreates a user's container in the same folder replaces it, and closing the lane removes the replacement.
- `ai-cleanup` again removes everything unused for 48 h in Lonca's own temp dir (`tmpdir`), not only the folders Lonca recorded: browser profiles, test configs, logs and caches no longer fill the disk. It keeps `claude-<uid>`, anything a process still uses, anything changed inside within the age, and anything on a mount point. It sweeps only a folder carrying a `.lonca-tmpdir` marker: `lane` and `session-tmpdir` mark a new or empty folder, `lonca init` and `install.sh --timers` adopt a folder inside a temp or cache folder, and any other folder needs `lonca init --adopt-tmpdir`. It skips the sweep when `hc` is missing or silent, and removes nothing on macOS yet (no `/proc`). It now runs every 6 hours instead of nightly.
- `merge-pr` judges the newest check run per GitHub App, workflow (when present), and check name. It uses run IDs when timestamps are missing and continues to judge each commit status.
- Lanes refuse more `[lane.env]` names that make a shell, loader or interpreter run other code (`LD_AUDIT`, `BASH_FUNC_*`, `BASH_XTRACEFD`, `GLOBIGNORE`, `EXECIGNORE`, `FIGNORE`, `NODE_OPTIONS` — refused even for harmless values — `GCONV_PATH`, `PYTHONPATH`/`PYTHONSTARTUP`/`PYTHONHOME`, `PERL5OPT`/`PERL5LIB`/`PERLLIB`, `RUBYOPT`/`RUBYLIB`, `NODE_PATH`, `JAVA_TOOL_OPTIONS`/`_JAVA_OPTIONS`); a broken marker names the table its parse error is in (`[lane.env]`, `[resources.NAME]`, …) instead of a fixed one, and `--lane-env` outside a project is tested to print nothing and exit 0.
- `lane-watch`'s backstop check of an unchecked report no longer sends false FAILs: it skips lanes from before `lane-done`, closed or merged lanes, lanes still working and reports older than the last fix round, finds relative logs in the run folder, and goes through `tell`.
- Clean up idle, clean worktrees across registered repositories using merged PRs and remote branch tips, while preserving ignored local data and Git records for missing checkouts. Record worktree ownership, hide removed lanes in `lanes --mine`, and close dead read-only lanes after one stall notice per cause.
- `lane --resume` gives the fix request to the agent as its first prompt instead of typing it (a resumed Claude reports idle before its input box takes text, so the request was lost), marks the fix round itself, starts the idle-pause clock at the resume, and prints the session id once; `lanes` shows a lane on a fix round as `working`; `tell --fix <lane> <fix-file>` marks a round for a live lane; `lane-done --round` is refused inside a lane; `tell` waits briefly for a working lead to be idle; `lane-pause` refuses a broken project marker instead of reading it as "no project".
- Identify each lane run separately so reusing a lane name cannot pick up another run’s jobs or remove its Docker resources. Keep legacy Docker resources whose owner cannot be identified.
- A repaired read-lane marker clears its unwatched notice, so a later interruption is reported again.
- Report read lanes whose registered project's marker cannot be read, and wait for a verified lead before delivering the notice.
- Use the default waiter freshness when its test override is invalid.
- Every lane record Lonca rejects (unparseable, not an object, a field of the wrong type, a NUL byte in a name, a non-finite `started`) is now reported once per file per process with the reason, by `lanes`, `lane-watch`, `ai-cleanup` and `kanzo-sync`, instead of vanishing silently.
- Give branches distinct lane worktree paths even when their readable names match. Verify existing checkouts before reuse and keep valid lanes visible when a record or receipt is malformed.
- Reuse lane worktrees through a symlinked home or Herdr directory, and report invalid Claude trust settings before launching a terminal.
- Remove detached read copies through the same resolved worktree root used at launch and report skipped records that lack required fields.
- Block lane startup when btrfs metadata is over 90% used and unallocated space is below `min_unallocated_gb`. Report the same pressure in `lonca status` and the cleanup log.
- `leads --ask` says when a listed project is the asker's own (skipped, or no lead there) instead of "no live lead"; `--ask-file` refuses a NUL byte or non-UTF-8 file with a message; the framing test covers an opening `<hc from=`, CR and U+2028.
- CI now smoke-tests installation, project setup, lane launches, test slots, merge checks and terminal messaging on macOS, including the Python 3.9 fallbacks. Shims share a path resolver that works without `readlink -f`.
- On macOS, `rmtemp` uses `lsof` to remove unused temporary directories and keep directories in use. Merge audit logs use UTC timestamps on both platforms.
- Lane and lead commands report broken project markers. Lane-watch tells the lead when a read lane's temporary copy can no longer be watched because its project marker no longer matches. Lane-watch skips closed, merged and active fix-round lanes for its DONE backstop, bounds its GitHub PR lookups, and shares a PR snapshot between notices. It warns once per unreadable secrets file version, reports legacy Docker resources at auto-close, and treats a blocked prompt after resume as a fresh episode.
- Lane startup gives brief acknowledgement its own wait. Lane-done checks the lane's changes after accounting for base updates and falls back to the default timeout with a warning on invalid settings.
- `gh-wait-comments` warns when a re-armed watcher reaches the comment page cap, including without `--since`.
- Report stalled terminal calls, bound Docker cleanup and board sync, and fail detached tests whose shell exits without returning a status.
- Limit stuck-PR notices to waiting lanes, mark queued fix rounds on delivery, and clean stale notice marks despite unexpected directory entries.
- Doctor on a detached checkout that is ahead of origin/main gives one fix that saves the commits to a branch first (no bare `git switch main` before it). `merge-pr` says it cannot tell where lane worktrees are when the registry fails, instead of "refused in a lane". `lane --resume` marks the fix round only after the terminal started. `lonca-project` on Python 3.9 reads an escaped quote in `name` and refuses a multi-line string instead of silently using the folder name. Agents and the orchestrate skill state that every wait loop has a deadline. The README's "Lanes you can see" bullet is split into short sub-bullets.
- `kanzo-sync` matches a Kanzo board to the registered checkouts by the board's linked repos (the name is only the fallback), so boards whose name differs from the project's, such as `lonca`, are synced again and cards close; a board linked to no registered checkout is skipped with one line. `lane` records every card the brief names after `Card:` or `Cards:` anywhere in it (`kanzo-sync cards <brief>`), sets each to doing, and `kanzo-sync` puts the PR url on each.
- A lane's PR url goes only on cards of the board that holds the lane's repo. `Cards:` reads every `<project>#<n>` to the end of the line. Doctor on a detached HEAD also saves local `main` before it moves it to origin/main, and says "cannot compare" when the ahead/behind count cannot be read. The `ai-cleanup` summary says `skipped (no go)` when Go is missing.
- `lonca doctor`'s check of `~/lonca` now gives exactly one finding per state (where it is, ahead/behind, origin/main, uncommitted changes), with ordered remedies that never drop a commit; an unreadable count is "cannot compare", never fine. A behind-only checkout is fixed with `git merge --ff-only origin/main` (no upstream needed).
- Doctor creates a missing local `main` from origin/main, and its save branches and `remote` step can be rerun after a partial failure.
- `test-slot`: a named resource or test slot stays locked while its command runs, even if the wrapper is killed with SIGKILL (the command inherits the lock; a background process it leaves running keeps the lock, and waiters see its holder text). A missing command is a message, not a traceback. A failing `gh alias list` no longer makes every `gh` call need every resource. `lane` stops when the config is broken instead of starting with an empty `TMPDIR`. `merge-evidence` prints usage for `--help` and a message for a missing `-R` folder. `rmtemp` refuses a Lonca tmpdir without its `.lonca-tmpdir` marker. `lonca-project` names a malformed `.claude/settings*.json`. A bad `min_unallocated_gb` is reported by `lonca status` and `ai-cleanup` as `lane` does.

### Removed

- `bin/history-mine` and `config/history-candidates.prompt.md`: the monthly card now asks `deja rules candidates --since 30d`, which already lists the owner's correction turns, so the duplicate miner and its prompt are gone (E3).

## [0.7.1] - 2026-12-03

Fixes: `lane --close` no longer risks deleting a live lane's worktree when Herdr or systemd does not answer, and release PRs are no longer high tier just for deleting changelog fragments.

### Fixed

- `lane --close` now waits for the stop of the terminal and its processes to land before it checks (no more "still running" on a live lane without a systemd scope), takes back only its own closed mark, counts a failed `docker ps` or network removal as a failed stop, and says when a terminal is unlabelled or when `/proc` was not checked. A lane is recognised by `LONCA_LANE` in any ancestor process too (not by the shims dir on PATH). lane-watch bounds its `hc` calls, so a stuck send cannot hold the lane's state lock.
- changelog-build: an indented `  #848` issue reference is no longer taken for a heading (only ATX headings are refused), and fragment numbers must be ASCII digits.
- merge-tier: deleting `changelog.d/` fragments (every release PR does) no longer makes the PR high tier; deleting any other file still does.

## [0.7.0] - 2026-12-02

The owner dropped enforcement in favour of written rules: AI-trace checks, merge approval codes, night mode and the git guards are gone; their rules stay in `AGENTS.md`. Changelog lines now come from one fragment per PR, CI runs once per change, and `lonca init` works without a folder argument.

### Changed

- Changelog lines go in one fragment per PR, `changelog.d/<card number>.<added|changed|fixed|removed|security>.md`, never in `CHANGELOG.md` (every PR editing the same `[Unreleased]` lines made all other open PRs conflict). The release step `bin/changelog-build X.Y.Z` folds the fragments into a `## [X.Y.Z]` section and deletes them; CI fails a PR that edits `CHANGELOG.md` outside a `release/*` branch. CI runs once per change (`pull_request` and pushes to `main`), not on every branch push as well.
- `merge-pr [--dry-run] <repo> <pr> <run-dir> <lane>` is now a plain "check, then merge" command: it checks CI and the evidence for the exact head, then merges. It no longer asks for or checks approval; the dry run shows the tier and whether the project's `auto_merge` covers it, and `merge.log` records it. It refuses to merge in a lane (a dry run is allowed). Failed CI or missing evidence always refuses.
- `lonca init` removes what older versions installed: the trace PreToolUse hook entry, the merge deny rules and the night-folder rule in the project's Claude settings, and the Codex `gh pr merge` rule. **Upgrade (plugin 0.7.0): in each project folder update the plugin (`claude plugin marketplace update lonca`, then `claude plugin update lonca@lonca --scope local`), restart the sessions, then run `lonca init` in each project.** The unused `~/.local/state/lonca/approvals/` and `~/.cache/ai-runs/night/` folders can be deleted.
- `lonca init` and `lonca remove` take the folder as an option: without one they use the registered project that contains the current folder (by its marker), else the git top level of the current folder, else the folder itself, and say which they chose. Lanes are still refused.
- `lonca init` unsets the `core.hooksPath` that older versions set to Lonca's git hooks, so each repository uses its own hooks again; a hooks path the repository set itself is never touched. It also drops the old git deny rules from the project's Claude settings and the old git rules from the Codex rules file (your own rules stay, and running init again changes nothing).

### Fixed

- Changelog fragment checks are stricter: any file in `changelog.d/` other than `README.md` must match the name rule (`843.fixed.markdown` and `.bak` files used to be dropped silently at release), the second-fragment suffix is numeric (`843-2`), the release date must be `YYYY-MM-DD`, tab-indented continuation lines are accepted and indented headings refused, and the guard handles paths with spaces.

### Removed

- AI-trace enforcement is gone: the `ai-trace-gh` PreToolUse hook, `ai-trace-check`, the `gh` shim (its merge and body/stdin checks), the `commit-msg` trace check, `merge-pr`'s title/body trace check, and the `lonca.strictTraces` / `lonca.toolNamesOk` settings. "No AI traces in any PR, issue, comment or commit message" stays a written rule in `AGENTS.md`.
- Merge enforcement is gone: the `gh pr merge`, merge-endpoint and merge-mutation deny rules (Claude settings, Codex rules, omp guard), `shims/merge-check.py`, `bin/merge-owner-typed` and every approval code (`yes`, `override`, `start <code>`; `merge-pr --code/--ask/--override`). "Never merge unless the owner approved that PR in the conversation (or `auto_merge` allows it); run the checks first" stays a written rule.
- Night mode is removed (`night-on`, the `night-mode` skill): it only existed to approve merges without codes.
- The git protections are gone too: `git-hooks/` (the pre-push block on `main`/`master`, `ALLOW_MAIN_PUSH`, and the chain links that only existed to keep each repo's own hooks working under Lonca's `core.hooksPath`), the whole `git` shim (force-push, branch deletion, `reset --hard`, `git clean`, `--no-verify`, hooksPath/include/alias config, the lane Git hook environment check, `shims/hooks-config.py`), the matching Claude deny rules, Codex rules and omp guard patterns, and the `GIT_CONFIG_*` environment lanes carried. They are written rules in `AGENTS.md`. Still enforced: `pkill`/`killall`, `lonca init/remove/migrate` and `questions answer/drop` inside lanes, docker lane labels, the deny rules for `lonca-uninstall`, `lonca migrate/remove` and `Edit ~/.local/state/lonca/**`.

## [0.6.1] - 2026-12-02

Fixes from weeks of real use: lanes are no longer closed while they still run work, the merge guard no longer blocks harmless `gh api` calls, `merge-pr` merges sooner with per-project checks and no longer refuses teammates' PRs for their text. New: `leads --ask` asks every lead at once, `lane --close` ends a lane without a false STALLED, and 12 unused vendored skills are gone. The gh AI-trace check now also reads body files and stdin bodies.

### Upgrading from 0.6.0

- In each project folder run `claude plugin marketplace update lonca` and `claude plugin update lonca@lonca --scope local`, then restart its sessions.
- Run `lonca init` in each Lonca project to drop the retired `Bash(gh api *merge*)` permission rule.
- Approval codes count only when you type the whole message `yes <code>`, `override <code>` or `start <code>` in the session that asked; codes last 1 h.
- Leads and lanes write "merge-pr", never the literal merge command, in messages and comments.
- Close finished lanes with `lane --close <name> [reason]` instead of `hc kill`.
- gh calls with `--editor`/`-e` are refused (write the body to a file first); the commit-msg hook now also checks comment (`#`) lines; in strict mode a tool name there (a branch or file name in git's template) needs `lonca.toolNamesOk`.

### Added

- `lane --close <name> [reason]` ends a lane on purpose: lane-watch records it as closed by the lead and never reports it STALLED (a killed review lane used to), then it stops the lane's terminal, systemd scope, containers and hc children and removes its worktree (a read lane's copy too) unless that has uncommitted changes or unpushed commits (kept, and it says so). When a stop fails or work still runs it takes the mark back, keeps the worktree and exits 1. Only a lead (or the owner outside every project) closes, never from inside a lane, only its project's lanes, and only a terminal that carries the lane's own label. `lane-watch` re-reads the state under a lock before it reports or saves, so a close that lands meanwhile is never overwritten. The lead skills use it instead of `hc kill` (lonca#786).
- `leads --ask "<question>" [<project> ...]` (and `--ask-file <path>`) sends one question to every live lead, or those of the listed projects, as one hc message each that names the asker and the `ANSWER from <project>` reply; it prints a line per lead sent to and per project without a live lead, skips your own terminal, and exits non-zero only if nothing was sent. The question is quoted and hc framing tags are defanged; lanes are refused (lonca#795).
- `lane claude:<role>:<model>` runs a Claude lane on another model (`claude --model`), e.g. `claude:implementer:sonnet`.
- `merge-pr --override` records owner-approved exceptions for failed CI and eligible evidence checks (lonca#552).
- `required_checks` in `.lonca.toml`: fast checks that must be green even with `wait_for_ci = false` (lonca#759); the
  README now documents merging without waiting for the full CI.
- `pre_merge_check` in `.lonca.toml`: a command `merge-pr` runs on the PR merged onto the current base right before the
  merge; non-zero refuses with its output (lonca#741).

### Changed

- The gh AI-trace check (`ai-trace-gh`) reads the gh call like the merge guard (root flags such as `-R`, gh aliases), checks the text inside `--body-file`/`-F`/`--notes-file`/`--input` files, `key=@file` fields and stdin bodies (read once, checked, handed to gh unchanged; over 16 MB refused), and refuses `--editor`/`-e` (the text does not exist yet). The hook scans the whole raw command, heredoc bodies included, instead of trusting its own shell parsing. `ai-trace-check` no longer skips `#` lines or hides text behind NUL bytes; the commit-msg hook checks the whole message, comment lines included (lonca#792).
- `lane-watch` never closes a lane that still has running work, and no longer reports it as stalled: processes of the lane (marked with its name or in its systemd scope, also detached ones), containers labelled for it and hc terminals it started. Its STALLED line names the programs (never their arguments) and, for a dead terminal, hc's exit reason, signal and code.
- Finished non-PR lanes also lose their terminal when `lane-watch` closes them; `merge-pr` says "closed <lane> after PR #N merged" and logs it in `merge.log`; `ai-cleanup` reports its own closes on its output.
- `lane` starts on a branch that exists only on origin, waits until the agent has reported ready before returning (the first `hc send` was lost), and `lane --read` reads a fresh detached worktree at origin's head of the given branch or SHA instead of your checkout.
- An approval code (`merge-pr --code`, `night-on --code`) counts only as the owner's whole message (`yes <code>`,
  `override <code>`, `start <code>`) typed in the session that asked for it, read from its transcript; a lane that unsets
  `LONCA_LANE` is refused by its worktree or parent processes. `required_checks` accepts only successful check runs
  (lonca#556).
- Merge and night mode now show `yes <code>` and `start <code>` in approval examples (lonca#552).
- `test-slot` prints each waiter's queue position (any waiter takes any free slot); checker roles wait up to 3600 s.
- Role prompts: root cause first, no symptom patches (a patch is a blocking finding for checkers; a finding that returns means the root cause was missed), focused tests locally (`required_checks` and CI cover the rest), commit and `rm` in separate commands, report at the brief's exact result path; `orchestrate` and `lead` now say merges go through `merge-pr` with the approval it requires, not "the owner merges" (lonca#774).

### Fixed

- `night-on` works through its `~/.local/bin` symlink (it looked for `merge-owner-typed` next to the link) and refuses to run when that helper is missing instead of skipping the lane check.
- The merge guard no longer denies a harmless `gh api` call. The `gh` shim judges the exact argv: a `pr` token followed by `merge`, an `api` argument with a `/merge` or `/merges` path in any spelling, a graphql payload naming `mergePullRequest`, `mergeBranch`, `enablePullRequestAutoMerge` or `enqueuePullRequest`, and any `gh` alias that expands to one (a payload it cannot read is denied), so a reply saying "merge rows by id" passes (lonca#773). The text rules deny any command whose raw text holds `gh pr merge` or a merge endpoint or mutation, with no exceptions: write "merge-pr" in messages. `lonca init` drops the old `Bash(gh api *merge*)` rule. Errors in the PreToolUse hook now deny.
- `merge-pr` checks the title and body for AI traces only on PRs your own account opened (asked on the PR's host, so a GitHub Enterprise login counts too); a teammate's or a bot's PR (Dependabot release notes) is not refused for its text. Your edits to their PRs are still checked by the `gh` shim when written; an unknown author keeps the check on.
- `merge-pr` reports the real reason when the trace check cannot run, not "AI traces" (lonca#551).

### Removed

- 12 vendored skills nobody used in 14 days (owner decision D-1, 1 Dec): `tdd`, `diagnosing-bugs`, `to-spec`, `to-tickets`, `handoff`, `research`, `code-review`, `receiving-code-review`, `verification-before-completion`, `writing-for-agents`, `wizard`, `setup-matt-pocock-skills`. They leave installed projects with the next release, after `claude plugin update lonca@lonca --scope local` in each folder and a restart (an update at an unchanged version does not recopy the plugin). Symlinks made by an old `install.sh` into `~/.claude/skills` and similar folders now dangle: `lonca uninstall`/migration still unlinks them, or delete them by hand. The useful ideas (test first and see it fail; judge each review comment on its merits) moved into the implementer and `orchestrate` prompts.
- `ROADMAP.md`: the maintainer's plan is kept outside the repo.

## [0.6.0] - 2026-11-28

The other agent CLIs get Lonca per project too, and checkers no longer leave shells running.

### Upgrading from 0.5

- Claude Code serves the plugin from the copy it installed for each project folder: in each one run
  `claude plugin marketplace update lonca` and `claude plugin update lonca@lonca --scope local`, then restart its
  sessions.
- Before `lonca migrate`, opt in the projects where you use OpenCode, Copilot, pi, Grok or Antigravity:
  `lonca init --agents <cli> <dir>`. Migration now removes their user-level Kanzo and deja entries too.

### Added

- `ROADMAP.md`: the ordered plan, its open decisions and board cards.
- `test-slot --max-wait <seconds>` (default `test_slot_max_wait` in `~/.config/lonca/config.toml`, else 1800): when no
  slot frees in time it prints who holds them and exits 75 without running the command (lonca#492).

### Changed

- Checkers (verifier, reviewer, security-auditor) start only commands that end on their own (heavy suites through
  `test-slot --max-wait 1800 -- timeout -k 60 40m`), don't poll CI, report a suite that ends with 75, 124 or 137 as
  FAIL (not verified) and report only once every shell has ended; the lead stops whatever a checker left behind
  (lonca#492).
- OpenCode, Copilot, pi, Grok and Antigravity get Kanzo, deja and the Lonca rules per project, like Claude, Codex
  and omp (lonca#361). `lonca init --agents` accepts `opencode`, `copilot`, `pi`, `grok` and `agy` and writes each
  CLI's project MCP and rules files (kept out of Git, undone by `lonca remove`); `lonca status` shows each one on or
  off per repo. Copilot lanes get the MCP servers per run; `lane` copies the OpenCode, pi, Grok and Antigravity
  files into the lane worktree (pi gets `--approve` only when the branch tracks no `.pi/` or `.agents/skills/`
  files). `lonca migrate` and uninstall remove the recorded user-level entries of all five, also OpenCode 2's
  `mcp.servers` layout and Copilot's and Antigravity's default `tools`/`disabled` fields, and Grok's user entry
  only (`--scope user`) when a project defines the same server. Init refuses a different existing `kanzo`/`deja`
  entry, and init, remove and migrate stop at a JSON file with comments instead of rewriting it.
- A Codex lead started in a project folder that is not a repository gets the Lonca rules: init adds a pointer line
  to that folder's `AGENTS.md`, the only instructions file Codex reads there; init and `migrate --dry-run` name it.

### Fixed

- The lane git guard decides by the git subcommand and its own options, not by the whole command line: words in a
  commit, tag, merge or notes message, an `--author`, a `-c` value or a path after `--` no longer get a command
  refused (`git commit -m "clean up X"`, `-m "fix: push to main later"`). Every refusal stays, and `push -d`,
  `push -uf`, `branch -Dq` and `refs/heads/main` refspecs are now refused too (lonca#414).
- ai-cleanup removes approval batch and key files older than 2 h (codes live 1 h), so unused asks no longer pile up
  until no code is free (lonca#435). A file merge-pr removes during the sweep no longer stops the cleanup.

### Security

- The lane git guard checks git aliases already in git config by their expansion: `git ci -n` with `alias.ci = commit`
  and `git br -D` with `alias.br = branch` are refused like the commands they stand for, and a `!` shell alias is
  refused when a git command in its text (also `git-<cmd>`) breaks a rule; quotes and backslashes in alias text do
  not hide a flag, and an alias named like a built-in is not expanded, as git ignores it (lonca#414).
- merge-tier rates prompts for timer-started model runs (`config/*.prompt.md`, `config/monthly-card.md`) and, in any
  project, `AGENT.md` (any case) and `.opencode/agent/*.md` as high (lonca#435).
- merge-pr ignores an exported `MERGE_PR_SEAL`: `--ask` hands its children the internal `--seal <file>` instead, so a
  stray variable no longer makes a plain run exit 0 without merging (lonca#435).

## [0.5.0] - 2026-11-25

Lonca now lives per project: nothing global, every rule, guard and hook comes from the project you are in.

### Upgrading from 0.4

- Preview with `lonca migrate --dry-run`, then run `lonca migrate`. It sets up your registered projects and removes
  the global install; what it removed is backed up under `~/.local/state/lonca/migration-backups/` (kept 30 days).
- Start leads with `claude --agent lonca:lead`.
- Sessions outside a project folder (no `.lonca.toml` above them) get no Lonca rules.
- Each new project needs `lonca init <dir>` once.
- The first Claude session in each project asks "Allow external CLAUDE.md file imports?" for `~/lonca/AGENTS.md`
  (imported by the project's `CLAUDE.local.md`): answer yes, or that project's sessions get no Lonca rules.
- A repo with its own `core.hooksPath` keeps it and gets no Lonca git hooks: unset it first, then run `lonca init`
  again. A global one needs `git config --global --unset core.hooksPath`, a repo one `git config --unset core.hooksPath`.

### Known limits

- Not tried on macOS.
- MCP servers for the other CLIs (agy, copilot, grok, opencode, pi) are still registered globally (lonca#361).
- Open low findings in the merge gate (lonca#435) and in the lane git guard (aliases, lonca#414).

### Added

- `lonca init [--agents claude,codex] <dir>` registers a marked project and installs, with local scope, the `lonca`
  plugin from the `~/lonca` marketplace, personal repo settings and local Git hooks (linked worktrees share them);
  folder roots get local lead protections. `lonca status` reports coverage and conflicts, `lonca remove <dir>` restores
  the backed-up files. A folder belongs to a project only through a marker: the hidden `.lonca.toml` (`lonca.toml`
  still works), kept next to your repos, not inside one. `LONCA=0` silences session automation; Git and attribution
  guards stay active.
- `lonca migrate --dry-run [roots...]` previews the move from the global install and `lonca migrate` does it: it
  initializes the projects and records the removed global settings. Backups expire after 30 days or on uninstall.
  Timers are opt-in and project jobs need a registered project; shared-memory commits and machine-wide history
  indexing stay available.
- `lonca questions` keeps every question for the owner in `<project root>/.lonca/questions.md` (block format: id, who
  asked and when, options with the recommended one marked, `[Answer]:`) until it is answered or dropped. `lonca init`
  hides `.lonca/` from Git at a repository root; `lonca remove` keeps the file and its exclusion. Lanes may add
  questions but not answer or drop them. Leads record each question they ask, list open ones on "açık sorular" and
  status checks, and act on an answer they did not record only after finding the owner's own message for it.
- `~/lonca/bin/test-slot [-n N] -- <command>`: heavy test suites wait for one of N machine-wide slots (`test_slots`
  in `~/.config/lonca/config.toml`, default 2); a nested call inside a held slot runs at once. It says once who holds
  the slots and passes the exit code through. The orchestrate skill, implementer and verifier send live/integration
  tests, `-race`, perf runs and full gates through it.
- Containers carry their lane: lanes get `LONCA_LANE=<lane>`, the `docker` shim adds `--label lonca.lane=<lane>` to
  `docker run`/`create` and sets `COMPOSE_PROJECT_NAME=lonca-lane-<lane>` for `docker compose` when the caller set
  none. When a lane closes (`ai-cleanup` once its worktree is gone, `lane-watch` when it closes an empty lane) its
  containers and that compose project's networks are removed and logged; named volumes stay and are named in the log.
- `lane --browser` starts a Claude lane with `--mcp-config ~/lonca-local/mcp/chrome-devtools.json` (refused when the
  file is missing; Codex and omp lanes don't take it).
- Each project sees only itself in deja: `deja-scope` writes a per-project policy that leaves out every session
  outside the project, written as the complement of the project's own names (projects created later are left out
  too, no other project's name is in the file). Lanes, the Herdr "start a lead" action and a SessionStart hook in
  every project session use it (Codex through its MCP server config); CI checks it against deja's own match rule.
  Lanes and leads use only their project's Kanzo cards.
- `leads` lists the agent sessions in project folders and outside every project (PROJECT `-`), with ROLE/DOING from
  the `lonca.role`/`lonca.does` hc labels (else the agent's own status); `leads --json` too. A lead asks another one
  ("was it you?") instead of reading its sessions, and the orchestrate skill says how to look a change up first.
  Machine-wide work (containers, cleanup, killing processes, packages, disk) is announced to every listed session
  first, then reported.
- `lanes --mine` shows only the lanes the calling lead started.
- `lane-watch` sends the lead one `READY: <repo>#<pr> head <sha>` per head when a lane's PR passes
  `merge-pr --dry-run`; the orchestrate skill says to run merge-pr on it.
- `merge-pr --ask <repo-dir> <run-dir> <pr>:<lane> ...` checks several PRs and prints one code for exactly that list
  (nothing if one is refused).
- Memory caps (Linux): every Claude and Codex session in a project moves itself into its own systemd scope (24 GB
  memory, 4 GB swap; `bin/session-scope`), and each lane runs in its own scope (16 GB memory, 4 GB swap; systemd 254
  or later), so a runaway process is killed inside it instead of systemd-oomd killing every terminal. Programs a
  session started before the move (MCP servers) stay outside the cap; where no scope can be made the lane starts
  uncapped, as before.
- Temp folders per lane (`<tmpdir>/lane-<name>`, passed to Claude and Codex through their settings override flags)
  and per Claude session (`<tmpdir>/session-<id>`, SessionStart hook `session-tmpdir`; its subagents share it).

### Changed

- `install.sh` installs only the commands and memory templates; projects are set up with `lonca init`.
- `lonca init` turns off Claude's commit and PR signature (`attribution`, `includeCoAuthoredBy`) in the project's
  personal settings and `lonca remove` takes it out again; folders without Lonca get Claude's default signature.
  Claude lanes get the same settings through `--settings`. Migration removes these values from
  `~/.claude/settings.json` (keeping `autoMemoryDirectory`), the global `session-scope` hook and the deny rules
  earlier releases shipped (`ok-merge`, `merge-grants`, `night-on`, `git push * main*`).
- Approval codes: every ask prints a new code, never one still on file; a code approves only the PRs it was printed
  for, is bound to the base branch as well as the head, and ends when the last of them merges or after 1 h. The owner
  may answer with the code in any language.
- `merge-pr` ignores `LONCA_PROJECT`; a night past its end time or cap asks the owner instead of refusing, and the
  night cap counts a merge from the moment it starts. `merge-pr --dry-run` no longer takes the merge lock or writes
  refusals to the audit log.
- Worktrees go when the work is done: `merge-pr` closes the PR's lane and removes its worktree, local branch and the
  terminals in it right after merging (a worktree with uncommitted changes is left; removals are logged).
  `ai-cleanup` also removes lane worktrees whose PR was closed unmerged (head unchanged) or whose work reached the
  default branch, and run folders in `~/.cache/ai-runs` untouched for 30 days (unless a lane of theirs still has a
  worktree); your own worktrees are touched only for merged PRs. Cleanup needs a matching ownership record. The merge
  log moved to `~/.local/state/lonca/merge.log`.
- Lanes check the project guards before launch and carry Git hooks into fresh clones. Read lanes skip that check, so
  they run on temp copies outside Git; one on an unregistered temp copy whose marker names a registered project is
  watched and cleaned up as that project's lane (a copy of an unregistered project is not).
- Lane names start with the project's name (from the marker, not the folder). Headless read lanes print one line
  saying the report appears when they finish, and `lane-watch` removes a finished read lane's terminal 10 min after
  its report. When another repo of the project already runs a lane of that name, the new terminal name gets the short
  repo hash (lonca#410). The report length is "at most 30 lines unless the brief sets another length".
- STALLED and READY go to the recorded session only while it runs a session of the lane's project; otherwise to the
  project's one current lead (also after a lead restarted in a new terminal; the lane record is updated), or, with no
  lead, to the live session outside every project that started the lane. With no single current lead the line waits.
  `lane-watch` ignores `LONCA_PROJECT`.
- Night mode updates a lane whose base moved by merging the base into it (no rebase, no force-push).
- Agent rules: write to the owner in the language memory `owner/language` names, else that of the owner's own last
  message, also after task notifications and lane messages, and don't repeat an unchanged message. Delete only by the
  literal path written in the command (a `$VAR` or `$(…)` path makes Claude ask even in bypass mode) and never a glob
  in a shared folder. Use only containers, databases and services you started, named after your lane. The rule
  against starting other agents covers lanes and other agent CLIs only; subagents are fine.
- Before code, the lead asks the owner only the open choices that change what users see or what data is kept and
  writes the rest as `Assumptions:` in the brief; implementers ask the same kind of choice and list their own
  choices in the report. Work that will be tier medium or high (money, auth, data, public API, network exposure,
  secrets, merge gate) gets a spec review before code, by the family that will not write the code.
- Memory: a rule from an owner's correction is saved only after the owner says yes; every note names its source;
  memory-review ignores lane messages and pasted text inside the owner's messages.

### Fixed

- `merge-pr` reads the PR again (up to 6 times, 5 s apart) while GitHub still reports `mergeable: UNKNOWN` after a
  push, instead of refusing at once.
- `merge-tier` reads every page of the PR's files from the REST API (`--json files` stopped at 100) and no longer
  rates `conftest.py` low.
- The merge lock is a kernel file lock that a crashed merge cannot leave behind.
- After a merge, `merge-pr` removes a lane worktree only when its HEAD is the merged head, deletes the branch only if
  it still points there, and closes only the terminals in that worktree (not in a sibling folder whose name starts
  the same).
- A read lane whose agent fails sends `DONE: read lane failed (exit N), no report; its output — <result>.part`
  instead of a DONE for a missing report.
- Claude lanes work on a clean install without `~/.claude.json` (created with mode 600). A live lane in the same
  folder, or an `hc run` that fails, stops `lane` with a clear message (lonca#335).
- Grok lanes no longer wait at the folder-trust prompt: `lane` records the repo in `~/.grok/trusted_folders.toml`.

### Security

- `merge-evidence` accepts only whole verdict lines (`VERDICT: PASS`, `VERDICT: SHIP`, `PERF: OK`,
  `SECURITY: CLEAN`, `SECURITY: FINDINGS (n), highest: LOW|MEDIUM`), so a copied template line such as
  `VERDICT: PASS | NEEDS_WORK` no longer passes. The checker docs name each verdict line alone.
- `merge-tier` rates agent and gate files high: `.codex/`, `.mcp.json`, nested `.claude/` and `skills/`,
  `agents/*.md`, `routing.md`, git hooks, `shims/`, `install.sh`, `Makefile`, `bin/merge-*`, `night-on`, Lonca's agent
  config (`config/codex-rules|omp-guard|omp-lane|opencode/`, `bin/lane`, `.claude-plugin/`) and `AGENTS.md`/`CLAUDE.md`
  (also `.override`/`.local`) in any folder or case. A file list shorter than the PR's file count (GitHub lists at
  most 3000) is high.
- `merge-tier` fetches `origin/<base>` (explicit refspec, 60 s timeout) before reading the project's `.lonca.toml`
  there, also from a lane worktree, and refuses when it cannot or the repo has no origin, instead of falling back to
  the global `auto_merge` or a working tree's copy.
- `merge-pr` and `night-on` refuse to run inside a lane (`LONCA_LANE`).
- The git shim refuses `GIT_CONFIG_PARAMETERS` that set a hooks path, an include or an alias, alias writes (an alias
  can hide a hook skip), `--no-verify` anywhere on commit, merge, pull and push (`--no-verify-signatures` still
  works), and `-n` on commit (also inside `-an`). In a lane it also refuses any git command whose environment lost
  the lane's `GIT_CONFIG_*` values (test suites that clean the git environment fail in lanes).

## [0.4.0] - 2026-11-22

Merging, simplified (after a three-family council review): risk tiers for the checks, one setting for approval.
- `merge-tier`: the PR's risk tier from its own diff. High: CI/deploy/infra, migrations and SQL, dependency manifests
  and lock files, env/secrets, auth/payment paths, agent instructions, renames/deletes, `lonca.toml`. Low: only docs
  and tests, at most 10 files and 100 lines. Medium: the rest. Projects can raise the floor (`min_tier`) or add
  `high_paths`; the lead can only raise a tier. Evidence follows the tier (PERF required for high, and for medium
  when a perf check ran).
- `merge-pr` is the only merge command. Approval: the project's `auto_merge` (off | low | medium | all; per project in
  `lonca.toml`, default in `~/.config/lonca/config.toml`), the project's night mode, or the owner's `evet <code>` in
  chat: a code bound to the PR's head for one hour; PRs asked together share one code.
- Night mode is per project: the lead runs `night-on --request <project> <HH:MM> [<max>]`, the owner answers
  `başla <code>`; until the end time every PR of the project that passes its checks merges. `night-on --off` ends it.
- `wait_for_ci = false` (per project) lets still-running CI checks pass; a failed check always blocks.
- Removed: `ok-merge` and its `--fast` grant, `night-merge`, per-night repo lists, merge caps per day.
- Agents inherit every tool, MCP server and skill. Before, `tools:` allow-lists hid all MCP servers (Kanzo, deja,
  context7, chrome-devtools…), ToolSearch, and from the checkers even skills, so Claude leads and lanes could not
  update Kanzo cards or use deja's MCP tool. Now only the checkers (reviewer, verifier, security-auditor) are
  read-only (`disallowedTools`); the lead and implementer have everything.
- deja is the first stop for any "was this decided / is anything pending" check, and every lane prompt says so; a
  status check ends with a Kanzo card for every open item.
- Kanzo and deja MCP servers in every harness you pick, through each CLI's own `mcp add` (or its documented
  `mcp.json`); uninstall removes only what Lonca added.
- Folder trust the documented way instead of keystrokes: Claude (the main checkout in its projects config, which
  covers every worktree), Copilot (`trustedFolders` = ~/.herdr/worktrees), Antigravity (`--settings
  trustedWorkspaces` per worktree). OpenCode lanes use `opencode mini --standalone --agent lonca-lane --model …
  --prompt …`, so the prompt is submitted and its tools run inside the lane with Lonca's guards.
- `lane-watch` closes a lane that wrote its report 10+ min ago and left nothing behind (no commits, no changes:
  review, council or test lanes), and removes its worktree and never-pushed branch.

## [0.3.2] - 2026-11-22

Fixes from an independent council review (three model families):
- `merge-evidence`: each verdict counts only for the `HEAD:` line right after it. Before, a PASS judged on commit A
  could pass for commit B once a later check appended `HEAD: B` to the same file.
- `ok-merge`: PR numbers after the first are plain numbers (`a/b#1 2 3`); an unquoted `#2` is a shell comment, so the
  documented batch form granted only the first PR. CI now really tests grants and the evidence gate.
- `merge-pr`/`night-merge`: one merge at a time (a lock), so two lanes can't both take the night's last merge.
- Guard shim also blocks `git push … main|master` (repos whose own hooksPath skips Lonca's pre-push).
- Lanes answer Antigravity's folder-trust prompt.

## [0.3.1] - 2026-11-22

- The guard shim and `ai-trace-gh` find Lonca from their own path, so they work from any checkout (CI has no `~/lonca`).

## [0.3.0] - 2026-11-22

Safer defaults for new users; the behaviour you had is one setting away.
- AI-trace check refuses attribution lines only; the tool-name ban is `git config --global lonca.strictTraces true`.
- `ai-cleanup` clears only Lonca's own temp dir unless `cleanup_tmp_dirs` in `~/.config/lonca/config.toml` names more.
- Opt-in: background memory review (`--memory-review`), Claude sessions' TMPDIR (`--agent-tmpdir`), Sui Move extra
  (`--sui`, now in `extras/sui/`). Lanes always use Lonca's per-user temp dir (`tmpdir` setting).
- Git hooks: every hook name Lonca doesn't use runs the repo's own `.git/hooks/<name>`; `pre-push` also protects the
  remote's default branch.
- `merge-pr` merges with the method the repo allows (or `lonca.mergeMethod`); messages name the command you ran.
- `ok-merge` takes several repos in one line (`a/b#1 #2 c/d#3`); a bare `#N` belongs to the repo before it.
- Guard shim also blocks `push +ref`, branch deletes by push, and `-c core.hooksPath=…`; more deny rules (grant files,
  `push --delete`); the main-push rule no longer catches branches that only start with `main`.
- Lanes: TMPDIR reaches the terminal (hc passes no environment), Claude's and Copilot's folder-trust prompts are
  answered, `--read` lanes fail when omp fails, the lane record is written as JSON, `lane --help`.
- Generic `routing.md` template; your own goes in `~/lonca-local/routing.md` (example in `examples/`).
- Skills and agents: consistent DONE format, base branch instead of `main`, optional scanners, full PR template.
- Removed: Gemini CLI and goose (Antigravity replaces Gemini CLI); personal configs and the gopls wrapper.

## [0.2.0] - 2026-11-21

- macOS: timers as launchd agents; portable `date`/`stat`/`realpath`/hash; Python 3.9+ (no `tomllib` needed).
- The installer asks which harnesses get Lonca: Codex, omp, OpenCode, Antigravity, Copilot CLI, Amp, Grok,
  Crush, pi (Claude Code always).
- Lane agents for OpenCode, Copilot, Antigravity, pi and Grok (each run end to end).
- Logo, icons and social preview.

## [0.1.0] - 2026-11-21

First public release.

- `lane`: one agent per git worktree and branch, as a visible Herdr terminal; `lane --read` for read-only questions;
  lanes report `DONE: <outcome>` or ask `QUESTION: …`.
- The lead (`agents/lead.md`, `skills/orchestrate`): plan, split, route, brief, verify, cross-family review, security, PR.
- One merge path: `merge-pr` / `night-merge` with `ok-merge` / `night-on` grants and per-commit evidence files.
- Night mode.
- Guards: deny rules, `gh`/`git` shims, `commit-msg` and `pre-push` hooks, AI-attribution checks.
- Shared memory template, project discovery with `lonca.toml`, background memory review.
- `kanzo-sync`, `lane-watch`, `ai-cleanup` and their timers.
- `install.sh` (with `--uninstall`) and the Herdr plugin.

[Unreleased]: https://github.com/selimdizer/lonca/compare/v0.9.7...HEAD
[0.9.7]: https://github.com/selimdizer/lonca/compare/v0.9.6...v0.9.7
[0.9.6]: https://github.com/selimdizer/lonca/compare/v0.9.5...v0.9.6
[0.9.5]: https://github.com/selimdizer/lonca/compare/v0.9.4...v0.9.5
[0.9.4]: https://github.com/selimdizer/lonca/compare/v0.9.3...v0.9.4
[0.9.3]: https://github.com/selimdizer/lonca/compare/v0.9.2...v0.9.3
[0.9.2]: https://github.com/selimdizer/lonca/compare/v0.9.1...v0.9.2
[0.9.1]: https://github.com/selimdizer/lonca/compare/v0.9.0...v0.9.1
[0.9.0]: https://github.com/selimdizer/lonca/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/selimdizer/lonca/compare/v0.7.1...v0.8.0
[0.7.1]: https://github.com/selimdizer/lonca/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/selimdizer/lonca/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/selimdizer/lonca/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/selimdizer/lonca/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/selimdizer/lonca/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/selimdizer/lonca/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/selimdizer/lonca/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/selimdizer/lonca/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/selimdizer/lonca/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/selimdizer/lonca/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/selimdizer/lonca/releases/tag/v0.1.0
