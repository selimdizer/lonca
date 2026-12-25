<div align="center">

<img src="assets/logo-wordmark.svg" alt="Lonca" width="320">

**A guild for your coding agents.**
One lead plans and inspects, apprentices build in their own workshops, and nothing reaches the bazaar without the master's seal.

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![check](https://github.com/selimdizer/lonca/actions/workflows/check.yml/badge.svg)](https://github.com/selimdizer/lonca/actions/workflows/check.yml)
[![Agents](https://img.shields.io/badge/agents-Claude%20Code%20·%20Codex%20·%20OpenCode%20·%20Copilot%20·%20more-6f42c1)](#requirements)
[![Herdr plugin](https://img.shields.io/badge/herdr-plugin-orange)](#herdr-plugin)

</div>

Give five AI agents your repo and you get five opinions, three half-finished branches, a surprise force-push and a PR
signed *"Generated with ✨"*. Lonca adds the missing structure: one lead plans the work and checks it, the agents write the
code, and nothing merges until you say so.

In an Ottoman craft guild (*lonca*) there were three ranks and one rule:

| Rank | In the guild | In Lonca |
|---|---|---|
| 🧔 **Usta** (master) | sets the standard, signs off the work | **you**: product, design, merge and prod decisions are yours |
| 🧑‍🔧 **Kalfa** (journeyman) | runs the workshop, splits the work, inspects it | **the lead**: plans, picks a model per task, briefs, verifies, reports. It does not write code |
| 🧒 **Çırak** (apprentice) | works at their own bench | **lanes**: one agent each, in its own git worktree and branch, in a terminal you can watch |

**The rule:** nothing leaves the shop without inspection. A PR merges only after verification, a review by a *different*
model family, a security pass and green CI, and only with your approval (or the project's `auto_merge` tier): that is a written rule in
`AGENTS.md`, which agents follow, not something enforced; the same goes for pushing to `main`, force-pushing, deleting branches and skipping hooks.
Lanes run with full permissions as your user.

```
             you (usta)
                │ "build X"                         ▲ "PR #12 ready: verify ✔ review ✔ security ✔ CI ✔"
                ▼                                   │  you: "yes"                ← your approval of that PR
         ┌──── lead (kalfa) ───────────────────────┴──┐
         │ plan → split → route → brief → check → PR  │
         └──┬────────────────┬────────────────┬───────┘
            ▼                ▼                ▼
       lane: Claude     lane: Codex      lane: omp        each in its own worktree,
       (UI work)        (backend)        (cheap reading)  visible as a Herdr tab
            └────── DONE / QUESTION ──────────┘
```

## What it does

- 🧵 **Lanes you can see.** `lane` starts an agent in its own worktree as a [Herdr](https://herdr.dev) terminal.
  - It reports back with `DONE: <outcome>` or asks `QUESTION: …` through `tell` (never `hc send --force`: a lead in a dialog is waited for, and one that is merely working for up to a minute so the message lands when it is idle, then the message is queued and `lane-watch` delivers it; `tell --list` shows what waits or could not be delivered), and `lane-watch` tells the lead when one goes quiet (it never closes an idle lane that still runs a process, container or terminal of its own; jobs started with `systemd-run --user` are not seen).
  - The lead ends a lane on purpose with `lane --close <name> [reason]`: it is never reported as stalled, its terminal and work stop, and its worktree is removed unless it holds uncommitted changes or unpushed commits.
  - `lane --check <lane|pr> <verifier|reviewer|security-auditor>` gives a checker its own detached worktree at the PR's pushed head, owned by the lane (removed with it, and only while no process uses it), so checkers never share the lane's worktree; it also prints the command (`lonca-role <role> <brief-file>`) that runs a headless checker from there: the plugin's roles are visible only from the project's folders, so `lonca-role` refuses from a scratch folder.
  - Without `/proc` (macOS) the busy check uses `lsof`, and keeps the folder when that is missing. `merge-pr` keeps a merged lane's worktree while a process still uses it (reported; `ai-cleanup` removes it later). The same cleanup follows a merge (`merge-pr`) and a lane whose terminal ended by itself (`lane-watch`; without a report, only a run after it told the lead). The temp folder goes when no process uses it. Containers and volumes go only once the worktree is gone: a kept worktree keeps them. All worktree removal paths check for ignored local data before discarding a checkout.
  - A lane (project, repo and branch) has one registry record. A start on a branch whose earlier lane has ended moves the old record aside (`<result>.superseded-*.json`; its run id stays with the surviving record so cleanup still finds its containers); while that lane's terminal runs, or when hc does not answer, the start refuses. A name already used by another repo or project gets the hashed name. `lane --close`, `--pause` and `tell --fix` also accept the live terminal's address, or a run's lane id, in place of an ambiguous name; `--resume` takes the name or the lane id.
  - When process scanning is unavailable, `lane --close`, `merge-pr`, and `lane-watch` keep the temp folder. `lane-watch` can remove the finished terminal of a read lane that reported. If a read lane's temporary copy no longer resolves to its registered project, the lead gets an `UNWATCHED:` notice. If the registered project's marker is unreadable, the watcher logs the lane as unwatched and waits for a verified lead.
  - Each lane launch gets its own ID, retained on resume, so same-named runs have separate processes and containers. Compose stacks get the project name `lonca-run-<id>` unless the lane names its project (`-p`, `--project-name`, `COMPOSE_PROJECT_NAME` or the compose file's `name:`): that name is kept, and the shim records it as the run's under `~/.local/state/lonca/compose-projects`. A `lonca-run-<id>` stack is removed with its volumes and networks when the run is closed.
  - For a name the lane picked, only the exact containers that appeared during the lane's own `compose up`, `run` or `create` calls (listed before and after each call, also when it fails) are removed, plus the volumes and networks that one of those containers uses (a volume by name and CreatedAt, so one recreated under the same name stays, a network by id), and a container whose project folder is outside the lane's worktree or temp folder is kept: what the project already held, what a user adds later, and a stack a lane merely reuses are never removed.
  - Volume removal is inspect-then-remove (Docker has no conditional delete), so a volume recreated under the same name in the instant between the two is still removed. A lane's `up` that recreates a container of a user's stack in the same folder replaces it, and closing the lane removes the replacement. Each stack is cleaned on the Docker daemon (context or host) its calls used, recorded with it; if that daemon cannot be reached at cleanup the record stays and is reported (it expires after 14 days). A recorded container without a project folder label is never removed.
  - A record that still lists something nothing can remove expires after 14 days. A Compose stack is tracked when `docker compose config` works. For `lonca-run-<id>` stacks on another daemon, the shim writes a daemon note under `~/.local/state/lonca/compose-targets`. For lane-named stacks, the daemon is stored with the container IDs. Labelled `docker run` containers are discovered on the default daemon.
  - The Compose records identify the daemon (the context or host, and `--config`/`DOCKER_CONFIG`, as Docker resolves them: flags, then `DOCKER_CONTEXT`, then `DOCKER_HOST`, then the current context). Without `python3` (macOS may lack it) the record times have one-second resolution, so two calls in the same second tie.
  - A call's record is lost if the shim is killed with SIGKILL during the call (a compose file `name:` equal to the folder's own name is not told from the default); a volume is matched only by that project label, so one with an explicit `name:` that the lane's stack created goes too, even if you use it elsewhere.
  - Plain `docker run` containers started in the lane are labelled and removed, but their named volumes stay; anything started without Lonca's `docker` shim is not tracked. Lanes started before per-launch IDs (name-only `lonca-lane-<name>`) get no records for their own project names. `ai-cleanup` also lists Docker networks unused for the temp age (48 h) or more and not created by a Lonca lane run (report only, never removes them), because each takes one of Docker's few address pools. When an older lane resumes, it gets an ID for the resources it creates from then on.
  - Closing and cleanup list name-only legacy Docker resources for manual cleanup.
  - A lane ends with `lane-done`, which checks its report against git before the lead sees DONE (where the lane made commits, HEAD is named in the report and matches the pushed branch unless the brief says `Push: no`; an unreachable remote is warned about).
  - It checks cited logs, the PR body for home paths, and the lane's own changes for scratch files, secrets, home paths and files outside the brief's `Paths:`; `lane-watch` runs the same check, as a `CHECK: … (backstop …)` line through `tell`, once per report nobody checked, only for a lane that is still open and unmerged, inactive, and whose report is newer than its last fix round (not for lanes started before `lane-done`); a cited relative log is looked for in the worktree, the run folder and the lane temp.
  - `lane-done --round <result> <fix-file>` marks a fix round: the next DONE says when no commit followed.
  - `lane` gives the agent up to 90 s after readiness to confirm it read the brief, reuses a verified, clean checkout of the same branch, including older lane checkouts. New folder names include a fingerprint of the repo and branch so branches such as `feat/demo` and `feat-demo` can run side by side. `lane` refuses to start with less than `min_free_gb` (default 20) of free disk. A read lane that fails says so in its DONE; the brief may set a report length other than 30 lines.
  - A finished lane closes its terminal by itself: once its DONE passed the check and was delivered to the lead (a queued one has not been), and its agent is idle with nothing of its own running, the terminal goes. The worktree, branch, record, session and report stay as they are until the PR is merged. A QUESTION, an outcome that starts with BLOCKED, a failed check, uncommitted changes, unpushed commits, or a message, a fix round or text typed into its terminal after the DONE keeps it open; `lane-watch` then pauses it by the idle rule below. Text typed but not sent is not seen. This covers agents whose session can be resumed (Claude, Codex, omp). `close_done_lanes = false` in `.lonca.toml` turns it off.
  - Any later message brings the lane back: `tell <lane> <text>` and `tell --fix <lane> <fix-file>` (also with the closed terminal's address, and for a queued message) resume it with the recorded agent and effort, give it the message as its first prompt and print `resumed lane <lane>`. Only the lead or the owner can do that, from inside the lane's project: a message from a lane or from another project to a closed lane fails. When the resume fails, the send fails with the reason. `hc send` cannot do this: it reports that there is no such terminal.
  - An idle lane costs memory (a Claude lane is ~450 MB in 5 processes), so `lane-watch` also pauses a lane that wrote its report and whose agent sat idle for `pause_idle_min` (config.toml, default 15; 0 = off): `lane --pause <name>` (also by hand) stops its agent but keeps the worktree, branch, temp folder and record and stores the session id (Claude: set at start; Codex and omp: found by the worktree). It is not reported as stalled, and `ai-cleanup` frees its worktree only after its PR is merged; `lanes` shows it as `paused`. It is never paused while it runs a process, container or terminal of its own.
  - `lane --resume <name> [<fix-file>]` starts the same session again in the same worktree as a new terminal with the same name and gives it the fix request as the CLI's first prompt (never typed into a box that may not take text yet), and marks the fix round itself when the fix file has numbered items (`lanes` shows the lane as `working` until a newer report lands; the idle-pause clock starts at the resume; `tell --fix <lane> <fix-file>` does the same for a live or closed lane; `lane-done --round` is for the lead and refused inside a lane); an agent that cannot resume (or whose session was not found) starts a new session with the brief, the last report and the commits as context, and says so. When the worktree is gone it is made again at the same path, from the local or the pushed branch, whichever is ahead (not with `--agent`); when the two have diverged, with neither, or without the lane's temp folder, the resume fails.
  - After a reboot on Linux, if Herdr restores a lane as a bare shell, run `lane --resume <name>` directly. Lonca checks that the shell has no children and the lane has no other work, then replaces the shell and resumes the session. This recovery needs `/proc` and is unavailable on macOS.
  - `lane-watch` tells the lead once about a pause of its own (`paused <lane>: lane --resume <lane> <fix-file>`), not about a lane closed after its DONE. `lane --resume` clears the paused mark only when the agent reports ready; if the CLI ends at once (a stale session) it starts a new session, and one that runs but stays silent stays paused. A pause that stopped halfway, or a paused mark on an agent that runs again, is finished or taken back by `lane-watch`; the agent is stopped only while idle.
  - A lane that has reported never loses work to a pause, but a second `lane` on a paused lane's branch is refused.
  - Without `/proc` (macOS) a pause by hand works with a note that the lane's own jobs were not checked, and `lane-watch` never pauses a lane that did not send its DONE. A Claude lane that did closes when `ps` shows nothing below its agent's tool shells (a job detached with `nohup … &` is not seen); a Codex or omp lane stays open, and `lane-watch.log` says why. Start it only with `lane`: under `nohup`, `&` or `setsid` it leaves Herdr, the owner cannot watch it, and nothing tracks its terminal.
  If a lane record is malformed, `lanes`, the watcher, cleanup and Kanzo sync can still process the other records. Registered records missing required fields produce one warning per file in each process.
  If Claude's global trust file contains invalid JSON or project data, `lane` names the file and stops before opening the terminal.
- 🔏 **A merge command that checks first, sized to the risk.** `merge-evidence <run-dir> <lane> verify|review|security [file|-]` stores a checker's result (only a bare verdict block at the very start or end of its text counts, quoted, fenced or indented lines never; unknown or conflicting verdicts refused; the HEAD is checked against the PR's head only when a PR is given with `--pr` or derivable from the lane record, otherwise the output says it was not checked).
  - `merge-pr` refuses a PR with a CHANGES_REQUESTED review decision or unresolved review threads (it lists them), and checks CI and evidence against the PR head; `--wait <seconds>` waits for the project's `required_checks` (all checks when none are set) on check-suite events (`gh event listen`) instead of polling the API, refuses if the PR is pushed meanwhile, and says "still waiting, nothing merged" (exit 75) if they do not finish; a high tier names the first files that made it high, and at high the security result must be `CLEAN` or `FINDINGS (n), highest: LOW` with at least n distinct cards in the result line's note (`SECURITY: FINDINGS (2), highest: LOW (lonca#12, lonca#13)`; cards elsewhere in the text do not count); MEDIUM at high needs your approval.
  - A script reads the diff and sets the risk tier (docs/tests = low, auth/payments/migrations/CI/dependencies = high, the rest medium). Low needs fewer checks, and you choose per project which tiers merge themselves (none, low, medium or all). Other PRs wait for your approval in chat; the lead runs `merge-pr` only after it.
- ⏳ **Waiting without spending the GitHub token budget.** `gh-wait-comments <repo> <number> [--user LOGIN] [--since TIME] [--timeout SECONDS]` waits for new comments on a pull request or issue: it sends `If-None-Match`, and a 304 does not count against the 5000/h limit; on a PR `gh event listen` wakes it the moment a review is submitted, reads walk further pages when one is full and warn if they hit the comment page cap, the state (per GitHub host) survives a re-arm, and the default timeout is 30 minutes.
  - CI is waited for with `gh pr checks <n> --watch` or `gh run watch --exit-status` (rule in `AGENTS.md` and every lane prompt), never a `gh api` sleep loop, and `lonca status` shows the current core and graphql budget.
- 🧠 **Memory you only fill once.** `~/ai-memory` is plain Markdown that every agent loads at start, with one group per project. Agents save decisions as they go; an optional background review catches the ones they missed. A group can own several folders: a `MEMORY.md` line ``- <n> notes; index `group/INDEX.md` (loaded automatically in `~/Work/X/**` sessions)`` makes the SessionStart hook load that group for any project root under `~/Work/X`; the deepest `~/…/**` claim wins, and a folder claimed by two groups prints a warning naming both.
  - The memory root is `~/ai-memory`, the documented default Lonca installs (`LONCA=0` silences the hook).
- 📋 **A board that keeps itself current.** With [Kanzo](https://github.com/emanuele-em/kanzo), cards move by themselves: *doing* when a lane starts, *review* when its PR opens, *done* when it merges. Issues and PRs your account opens in a project's linked repos get a card too.
- 🧯 **Machine load.** Heavy suites wait for a free slot and enough CPU and memory headroom. Shared resources such as a test deployment can use a named lock. Waiters see the queue position, load, available memory and who holds the lock. See [Test slots and shared resources](#test-slots-and-shared-resources). Containers started in a new or resumed lane carry its run ID for cleanup. Checkers start commands that end on their own and report after they finish. `lane --browser` gives the Claude lane that needs one a chrome-devtools browser.
- **Btrfs disk pressure.** `lane` also checks the filesystems holding its temp dir and worktrees when `btrfs` is installed. It refuses to start if either has less than `min_unallocated_gb` (20 GiB by default, 0 disables the check) and more than 90% of its metadata space is used. `lonca status` and `ai-cleanup` give the same warning. Reading usage needs no root access. If usage is unavailable, `lane` can still check free space with `min_free_gb`. The warning gives a filtered balance command to run as root. [btrfsmaintenance](https://github.com/kdave/btrfsmaintenance) can schedule filtered balances.
- 🛡️ **Few guards, written rules.** Pushing to the default branch, force-pushes, branch deletes, skipped hooks, merging without your approval and AI traces (no AI tool or model names, co-author lines or "Generated with" lines in PRs, issues, comments or commits) are rules in `AGENTS.md` that agents follow, not enforced.
  - Still enforced: no `pkill`/`killall` (in lanes `pgrep` never lists your own shell), on Linux a note in your session when a background shell of it has run for over 24 h (label `lonca.keep-shells` silences it), no `lonca init` inside a lane and no `lonca remove/migrate` in any agent's session, lane labels on containers. An agent that deliberately calls the real binary or escapes the lane check is out of scope for a security report; [SECURITY.md](SECURITY.md) says what is in scope.

## Requirements

| Tool | Used for | If it's missing |
|---|---|---|
| Claude Code, git, gh, Python ≥ 3.9 (standard library only; macOS ships it) | everything | required |
| [Herdr](https://herdr.dev) + herdr-core (`hc`) | visible lanes and their messages | `lane` refuses to start: no hidden agents, by design |
| Other agent CLIs, any you like: Codex, omp, OpenCode, Antigravity, Copilot CLI, Amp, Grok, Crush, pi | lanes on other model families (cross-family review needs at least one) | everything runs on Claude |
| [Kanzo](https://github.com/emanuele-em/kanzo) | the board | card steps are skipped |
| [deja](https://github.com/vshulcz/deja-vu) | search across past sessions | the lead asks you instead |
| semgrep, gitleaks, govulncheck | the security check's scanners | the check lists them under "Not verified" |

Timers run as systemd user units on Linux and as launchd agents on macOS; pass `--timers` to enable them. On WSL2 with systemd off (the default on older installs) the user units cannot run: enable systemd in `/etc/wsl.conf` (`[boot]` `systemd=true`, then `wsl --shutdown`), or run the same jobs from cron (`crontab -e`, calling `~/lonca/bin/ai-cleanup`, `lane-watch` and `kanzo-sync` on their intervals).

Lanes start from a fresh `origin/<branch>` (by default the remote's default branch, `origin/HEAD`), so a repository
needs an `origin` remote with that branch: `git remote add origin <url> && git fetch origin`. Without one `lane`
stops and says so.

## Install

```sh
git clone https://github.com/selimdizer/lonca ~/lonca
~/lonca/install.sh
```

From inside Herdr you can instead run `herdr plugin install selimdizer/lonca` and open the **Lonca: set up** pane.

The installer links the commands in `~/.local/bin` and creates `~/ai-memory` from a template on first install. Run `lonca doctor`
after an upgrade or when something looks off: it checks the required tools and versions, the command links, the hooks,
the timers, the state of `~/lonca` (dirty, off `main`, ahead of or behind `origin/main`) and each project's plugin
version, prints one fix line per problem and changes nothing (exit 0 when healthy). It never fetches, so "equal to
`origin/main`" compares against the last fetch; the report shows how old that fetch is (run `git fetch` to compare).
Run `lonca init <folder>`
in your shell, or tell your lead **“set this up for Lonca.”** The bundled `lonca` skill walks through
agent selection and reports which guards are active. Each project's init registers the `~/lonca` marketplace with local scope;
run again (or through `lonca migrate`), it updates the project's plugin to the version of `~/lonca` (a failed update is a warning; the setup goes on).
Outside a project, a plain terminal session starts without Lonca. Run `lonca init <folder>` there, or
open the folder from Herdr to see the setup hint when the session starts.

- `--timers` enables cleanup and lane monitoring for registered projects, board sync for their Kanzo slugs, and backups. Worktree and temp cleanup runs every 6 hours. A separate 15-minute timer measures the Go build cache and triggers a trim when the allocated size exceeds `go_cache_max_gb` (default 50 GiB, 0 disables it). The folder is `gocache` from the config if set, else `go env GOCACHE` (the timer has none of your shell exports, so use `go env -w` or the config).
  - The trim evicts the least recently used entries first: entries unused for 24 hours (`go_cache_floor_hours`) down to 80% of the cap. If those cannot bring the cache under its cap, it evicts younger entries too, only down to the cap and never one used in the last 2 hours (`go_cache_safe_floor_hours`), so the cap is a soft target. A running build opens cache entries long after it looked them up: keep the safe floor above your longest `go` command. Go records a use at most once an hour, so the trim adds that hour to both values. Cache checks share a separate cache lock. The 6-hour worktree and temp sweep can run while a cache trim is in progress. Cache-only ticks add a cleanup log line when they trim or encounter a scan or trim error. An over-cap cache with no removable entries past the safe floor is logged at most once an hour, and the same scan or removal error at most once a day. To preview the cache check by itself, run `ai-cleanup --go-cache-only --dry-run`.
  - Without a working `hc`, the temp sweep is skipped because live lanes' temp dirs are unknown.
  The monthly maintenance card requires its configured project to be registered. A read lane on a temp copy counts as the registered project its marker names.
- The 15-minute health timer logs a sample to `~/.local/state/lonca/health.log`. `lonca doctor` displays the same live metrics. A metric must breach its limit for two consecutive samples before the timer sends a machine FYI. Two consecutive healthy readings re-arm that metric. Failed notices retry after 30, 60, then 120 minutes while the metric is still breached.
  - Linux alerts use the 60-second averages for memory and I/O PSI, available RAM, swap use, disk use and btrfs space. Defaults require substantial stalls (20% memory `some` or 10% `full`, 30% I/O `some` or 15% `full`) or low headroom (available RAM below 10%, swap or disk at 90%, or btrfs unallocated space below `min_unallocated_gb` together with metadata usage over 90%). Load per CPU, Docker container count and age, and suspected orphan browser and MCP processes are informational.
  - macOS checks estimated RAM headroom, swap and disk space. It displays sampled disk transaction latency, including external disks. Set `health_io_ms` above zero to enable latency alerts. All probes are read-only and mark unavailable measurements. Set limits and sample counts in `~/.config/lonca/config.toml` (see `lonca-config --help`).
- If you already installed timers, run `~/lonca/install.sh --yes --timers` once after updating to install the new cache, health and `.lonca` backup jobs.
- `--timers --memory-review` also reviews recent owner messages from registered projects. It uses your Claude plan.
- `--sui` installs the Sui version selector and Move LSP launcher. In an initialized project, run
  `claude plugin install move-lsp@lonca --scope local` to use the language server from the same marketplace.

`lonca cleanup-merged [--dry-run] [dir]` runs the same checks for the worktrees of merged PRs now (merged, clean including untracked files, nothing running, no live terminal), without waiting for the idle age. Of the lanes it removes it also clears their containers, lane branch, temp folder and check copies; it touches nothing of a lane it keeps and does no network, temp, run or Go cache sweep. A folder that is not a registered project is an error.

Claude Code keeps a record per folder a plugin is installed in (`~/.claude/plugins/installed_plugins.json`, read at every start) and never drops one when the folder goes. Every Lonca command that removes a worktree drops that worktree's records. `lonca prune-plugins [--dry-run]` does it once for every folder that no longer exists, in every project, and keeps the old file beside it (`installed_plugins.json.lonca-<time>.bak`; put it back to undo). A folder on a drive that is not mounted looks gone too: mount it first. The edit takes Claude's own lock and replaces the file in one step. Plugin versions in the cache that no record names any more are Claude's to delete: it marks them at its next start and removes them 14 days later.

`lane` sets a brief's cards to doing with one board read and one Kanzo client (`kanzo-sync set-all`), waiting at most `LONCA_KANZO_WAIT` seconds (default 5) so a hung Kanzo never holds the lane start: lines ready in time are printed on stderr, later lines and any failure only go to `~/.cache/ai-runs/setup/kanzo-sync.log`, and a failure never ends the lane start; a card is left alone when its board lists no repos (one warning line per board; `lonca doctor` lists such boards a project uses: link the repo on the board), when none of the board's repos is the lane's repo (matched by origin, or by resolved path for a local origin), or when the board has no such card. This guards against a mistake, not against a lane that fakes its origin; failures go to `~/.cache/ai-runs/setup/kanzo-sync.log`. Each lane start has its own output file (written once, hard-linked into place; whichever of the waiter and the job gives up second removes it) and there is no lock; the file is removed by its owner, and `ai-cleanup` sweeps stale `kanzo-sync.log.*` files older than a day. `kanzo-sync` records the cards it closed in `~/.local/state/lonca/kanzo-sync-closed.json` (a missing file is rebuilt from the card comments, an unreadable one is kept as `.bad.<time>` first, the newest 3 stay; records are never pruned) and uses that record so a reopened card stays open no matter what comments say (a guard, see "Guards, not boundaries").

Run `ai-cleanup --dry-run` to preview linked worktree cleanup for registered repositories, including
worktrees created outside `lane`. Worktree discovery requires Git 2.36 or newer. It keeps primary,
dirty, locked, recently changed and in-use worktrees, and skips repositories whose primary checkout
cannot be verified. A full cleanup over a registered project adds one line on a live run to `~/.local/state/lonca/cleanup.log`: time, items removed, the Go build cache size (before and after when measured, or the reason it was skipped), warnings and errors. Cache-only runs log trims, errors, and up to one line per hour when the age floor blocks a trim. The longer log in `~/.cache/ai-runs/setup/cleanup.log` lists individual actions; both keep their last 500 lines.
`worktree_age_hours` in the Lonca config sets the minimum idle age (24 hours by default). A clean
checkout is eligible when its commit is included in a merged PR confirmed by `gh`, is merged into
the remote base by ancestry when there is no PR state, matches its remote branch tip, or is detached
at a commit contained in a remote branch. An open PR is eligible when its branch matches the
remote tip and the checkout passes the same local-data check. Cleanup keeps ignored `.env*`,
`*.db`, `*.sqlite*`, `*.pem` and `*.key` paths anywhere, and other ignored files outside
`node_modules`, `dist`, `build`, `.next`, `target`, `__pycache__`, `.venv`, `coverage`, `.cache`
and `.turbo`. The shared check also allows Lonca's worktree owner record, the exact configuration
paths provisioned by `lonca init` or copied by `lane`, and cache directories under `.codex` and `.omp`.
It still protects local data inside those caches.
A confirmed merged PR can also retire a local branch created by the recorded lane. When the
process scan is unavailable (including on macOS), cleanup keeps the worktree and reports why.
Git removes each deleted worktree's metadata. Cleanup preserves the records of missing checkouts
and logs prunable entries once.

`lane` writes an ignored `.lonca-lane-owner.json` with the lane name, lead terminal and run directory.
Cleanup identifies worktrees missing this file in its log. `lanes --mine` hides gone lanes, and `lanes --mine --all` shows them. `lane-watch` sends one STALLED notice per cause and
closes dead read-only omp and Codex lanes on a later run once it can verify that their work has stopped.
A finished read lane that wrote a report can close its terminal even where process scanning is
unavailable. Its checkout and temp folder are kept in that case.
`lane-watch` also tells the lead once per episode (`STUCK:`) when a live lane is stuck, from structured signals, never from screen text: hc status `blocked` (a permission prompt or dialog; one redacted line of the screen goes along; `hc read` shows the rest); a provider limit or overload in the agent's own session log (Claude: the transcript entry marked `isApiErrorMessage`; Codex: `rate_limit_reached_type` set in the rollout's `token_count` (a window at 100% alone is not counted: the agent may keep working), or a failed `task_complete` whose error reports a provider limit or overload; omp: a session message with `stopReason: error` and status 402/429 or wording about a provider limit or overload; the provider's own message is quoted; it ends when the agent produces output again, and no log says whether a harness retries); `gh` showing the lane's PR CONFLICTING, or UNKNOWN with no checks, for 5+ minutes while the lane is idle or blocked; and a third round with a NEEDS_WORK verdict in the verify/review files (repeated finding: change approach). The notice comes on a following run (the timer runs every 10 min, so 10-20 min after a PR goes bad).

When a lane's agent cannot go on (quota, credit, account switch, provider down), `lane --resume <name> --agent <other-agent> [<fix-file>]` starts the same worktree and branch again on another agent as a new session. It gets a handoff file (the brief and last report paths, the branch's commits, the diff stat, uncommitted files and the tail of the old agent's transcript, redacted with the secret scanner; the tail exists only for Claude, Codex and omp lanes, for any other old agent the file says no session log was found) and the lane record keeps the history (`handoffs`: old agent, new agent, when, why). A paused, stuck or gone lane works; an agent that is still working is refused, and so is one blocked on a prompt (answer it first). Every refusal the record can predict (browser lane to a non-Claude agent, missing brief, worktree or temp folder, unknown Claude role) comes before anything is stopped. `lonca doctor` lists the provider logins (`claude auth status`, `codex login status`, the omp provider config) and the last limit notice `lane-watch` recorded per provider; none of these spends quota.

With `--timers`, `ai-memory-commit` commits changes in
`~/ai-memory` hourly. If deja is available, `deja-index` indexes machine-wide session history every
30 minutes. Project policy limits which sessions an agent can recall at read time.

### Migrate an existing installation

From the owner's shell, preview the changes, then run the same command without `--dry-run`:

```sh
lonca migrate --dry-run
lonca migrate
```

Migration includes registered roots, marked folders under `~/Work`, the marked `~/lonca` checkout,
and markers found in previous Lonca scope records. Pass additional roots as arguments to both commands.
It moves the old Move marketplace to `~/lonca`, initializes the projects, and then removes identified
global entries. Each migration writes the removed settings, import lines and link targets to a private
`changes.jsonl` under `~/.local/state/lonca/migration-backups/`. Personal MCP credentials stay in
their original files. Migration and the optional cleanup timer prune migration backups after 30 days.
A successful uninstall prunes them immediately.
Migration keeps skill and agent links into `~/lonca-local`. Full uninstall removes those links and
keeps their targets. Known installer hook commands are removed even from a repeated installation.
Migration removes each exact match for a shipped deny rule from the user settings, including duplicates
and matches present in an older backup. The receipt records each removed rule. Custom rules keep their order.
Migration also removes the rules earlier releases shipped and the current list no longer has.
Migration and uninstall also clear the old installer’s exact attribution settings and its optional
`env.TMPDIR` value. A distinct prior value in the backup is restored. `autoMemoryDirectory` stays in
`~/.claude/settings.json`: Claude reads it only from user settings.
If a command stops, correct the reported problem and repeat it.
Before it writes anything, `lonca migrate` checks every project and legacy file. A failure during the real writes
(a harness CLI that fails to remove an MCP entry, a file that changed after the check) stops the run where it is and
rolls nothing back: steps already done stay done (backups pruned, projects initialised, entries removed), and the entry
that could not be removed stays listed in `~/.local/state/lonca/mcp-added`. The legacy cleanup steps write their receipts
to `changes.jsonl` under `~/.local/state/lonca/migration-backups/` (pruned backups have none); project initialisation keeps its own
receipts in the project's registry record and `.backups`, not there.
Repeating `lonca migrate` continues from there; nothing done twice.

Both interactive and read-only omp lanes load Kanzo and deja through the lane extension. Deja receives
the project's policy. Migration also removes the user-level Kanzo and deja entries the legacy installer
recorded for OpenCode, Copilot, Antigravity, Grok and pi: these CLIs get them per project now (see
[Per-project setup](#per-project-setup)). Opt them in with `lonca init --agents` before you migrate.
`lonca doctor` reports global Lonca rules links and user-level Kanzo or deja commands it finds. Review any
unrecorded entries in the named configuration files by hand. On Python 3.9 and 3.10 it recognizes the plain MCP
tables older installers wrote for Codex and Grok. Use Python 3.11 or newer for full TOML inspection and migration.
Migration checks the project and recorded global configuration files before writing changes. Resolve invalid or
unreadable files reported by the preview before applying it.

## Use only the skills

The skills stand alone: no `lonca init`, hooks, agents or MCP server are needed to use them. They fall back when a Lonca command is absent:

- no `lane` → a subagent in its own git worktree and branch;
- no `merge-pr` → never merge; report the PR ready and ask the owner;
- no `test-slot` → run the suite directly;
- no `deja`, `lonca questions` or Kanzo → read memory and the project's decision files, and put open questions in the report;
- non-code work (writing, research) → no worktree, branch, PR or CI unless the owner asks.

`verify`, `security-check`, `perf-check` and `deploy` need no Lonca command. `orchestrate` and `dispatch` work through the fallbacks above. `lonca` needs the Lonca runtime (`lonca status`, `lonca init`, `lonca remove`). Vendored skills (`grilling`, `pr`, `differential-review`, `fp-check`, `supply-chain-risk-auditor`) stand alone too; `pr` needs `git` and `gh`, not Lonca.

Install only the skills you want as personal Claude Code skills:

```sh
git clone https://github.com/selimdizer/lonca ~/lonca
mkdir -p ~/.claude/skills
for s in orchestrate dispatch verify security-check perf-check deploy \
         differential-review fp-check supply-chain-risk-auditor pr grilling; do
  ln -s ~/lonca/skills/$s ~/.claude/skills/$s
done
```

Keep the checkout at `~/lonca`: briefs and roles read two standards by path, [standards/engineering.md](standards/engineering.md) and [standards/signal.md](standards/signal.md), adapted from [ozstack](https://github.com/selimozten/ozstack) (MIT).

## Quick start

```sh
lonca init path/to/your/repo
cd path/to/your/repo
lonca lead
> Add a dark mode toggle to the settings page.
```

`lonca lead` resumes the project's last lead session, or starts one when there is none; `lonca lead --new` always starts one
and `lonca lead --pick` opens the resume picker. By hand, a new lead is `claude --agent lonca:lead --effort medium`.

The lead asks what is still open and writes a short plan. It then opens lanes (you can watch them in Herdr) and has each one
verified, reviewed by the other model family and security-checked. Finally it opens the PR and comes back with one line:

```
acme/shop#12 → main, head 9c1e4a2, tier medium (14 files, 220 lines)
verify PASS · review SHIP · security CLEAN · CI green. My opinion: safe to merge; it only touches the settings page.
Shall I merge it?
```

You answer yes (in any language), and the lead runs `merge-pr` from the main checkout. It checks CI and the evidence
for the PR head before merging. A new push needs fresh evidence. After `gh pr update-branch`, evidence for the old PR
head still counts if Git can reproduce the same tree by merging an ancestor of the current base into that head
(`git merge-tree --write-tree`, Git 2.38+).
The audit log records that check. For GitHub Enterprise, the command takes the host from the origin URL.

Read-only reviewer subagents return their review text to the lead, who passes it verbatim to
`merge-evidence <run-dir> <lane> review -`. Verdict words are case-insensitive. `PERF: OK (1-2 ms)` and
`SECURITY: CLEAN (scanned)` can include a parenthesized note free of verdict words. Each result still needs its `HEAD: <sha>` line.

Run `merge-pr --hold "timing the test deployment"` in the main checkout to pause merges for that project, including
other repositories under the same project marker. Merge attempts show the reason, and the merge log records both hold changes.
Run `merge-pr --unhold` to resume.

**Merge without waiting for the whole CI.** Set `wait_for_ci = false` and leads merge as soon as the evidence is ready:
checks still running don't block, a failed one still refuses. Name the fast checks that must be green anyway in
`required_checks = ["build", "ci / migrations"]` (the job name, or `workflow / job` as GitHub lists it; only a successful
check run counts, not a commit status or a skipped job; running or missing refuses). A red required check also reports
the matching check's state on the current base head. Slow suites then run on the base branch after the merge; a red base gets a fix PR first.
`pre_merge_check = "<command>"` runs right before the merge, in a checkout of the base branch (so a PR can't change the
script that gates it), with `LONCA_MERGED_TREE` pointing at a checkout of the PR merged onto that base, to read as data
(also `LONCA_PR`, `LONCA_PR_HEAD`, `LONCA_BASE`, `LONCA_REPO`; the environment holds nothing else but `PATH` and `HOME`, and
git hooks are off). A conflict or a non-zero exit refuses; the full output is in `<run-dir>/<lane>.pre_merge.log`, the
merge log gets one status line. The command must not run files from `LONCA_MERGED_TREE`.
Use it for what only the current base can tell, such as migration order.

## Configuration

### Per-project setup

The owner or lead runs init. A lane that needs setup asks its lead. Only the owner runs remove.
The init, migration and removal integration test runs on GitHub CI, outside the lane shims.

```sh
lonca init ~/work/shop                    # one repo, or a folder containing several repos
lonca status ~/work/shop                  # includes newly cloned repos and configuration conflicts
lonca init ~/work/shop                    # pick up new repos
lonca status                              # all registered projects
lonca status --json                       # not the settings but the work of this folder's project: open questions, ready PRs, leads, lanes, unread digest and tasks
lonca remove ~/work/shop

cd ~/work/shop/api && lonca init          # no folder: the project containing this folder, else its git top level, else this folder
```

`lonca status --json` is for programs. It shows the project of the current folder and nothing of any other. It only reads this machine: the lane
records, `hc`, the project's `.lonca` folder, its leads' message inbox, for a project whose board is Kanzo one `kanzo export`, and for the Codex
quota the usage numbers in Codex's own session files (never their text). What could not be read is named in `problems`, so an empty list means
that there is nothing. A lane's report is given only from the project's run folders or `.lonca`, never through a link.
The owner's Herdr panel reads every project at once. That view is refused when the command, or a process above it, carries an agent's mark in its
environment (`LONCA_LANE`, `CLAUDECODE` or `CODEX_*`, except `CODEX_HOME`), when a process above it is Claude Code or Codex by its name, and when its terminal is labelled as a lead's or `hc` cannot tell.
This guards against mistakes; it is not a boundary. A command that detaches from its parents (`setsid`, `nohup … &`, `(… &)`, `systemd-run`) and
has cleared those marks from its own environment is not recognised, and gets every project. On a Mac clearing them is enough, because the processes
above are not read there.

The default agents are Claude and Codex. Start with `--agents codex` or `--agents claude` to select one.
Running init again can add an agent. The other agent CLIs are opt-in (`--agents claude,codex,pi`): init gives
each one Kanzo, deja (with the project's policy) and a line pointing to the Lonca rules, in the files its own docs
name, kept out of Git like the rest:

| Agent | MCP servers | Rules |
|-------|-------------|-------|
| `opencode` | `.opencode/opencode.json` | the same file (`instructions`). [Config](https://opencode.ai/docs/config), [MCP](https://opencode.ai/docs/mcp-servers), [instructions](https://opencode.ai/docs/instructions) |
| `copilot` | `.github/mcp.json` | `.github/instructions/lonca.instructions.md`. [MCP](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers#adding-per-repository-mcp-servers), [instructions](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#custom-instructions-locations) |
| `pi` | `.pi/mcp.json` | `.pi/APPEND_SYSTEM.md` (replaces a personal `~/.pi/agent/APPEND_SYSTEM.md`). [Project configuration](https://docs.pi.dev/latest/configuration) |
| `grok` | `.grok/config.toml` | `.grok/rules/lonca.md`. [MCP config](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/26-config-reference.md), [project rules directories](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md#rules-directories) |
| `agy` (Antigravity) | `.agents/mcp_config.json` | `.agents/rules/lonca.md` with `trigger: always_on`. [MCP](https://antigravity.google/docs/mcp/#global-and-workspace-server-configs), [rules](https://antigravity.google/docs/rules/) |

Init stops at a file that already has a different `kanzo` or `deja` entry, or at JSON with comments (these CLIs accept
it, Lonca does not rewrite it): edit that file by hand. Remove keeps your own lines, and Copilot's `applyTo` header with
them. Copilot, pi and Grok read these files only in a folder you trust. Copilot lanes get Kanzo and deja via
`--additional-mcp-config` and the rules pointer in their start prompt. [Copilot MCP launch option](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#mcp-server-loading-priority)
`lane` copies the OpenCode, pi, Grok and Antigravity files into the worktree, so those
lanes need the agent opted in. pi lanes start with `--approve` only when the branch tracks nothing under `.pi/` or
`.agents/skills/`; otherwise pi asks before it loads project files. For a Codex lead in a marked project outside a Git
checkout, Herdr passes the project's marker name as Codex's `project_root_markers`. Codex then discovers the root
`AGENTS.md` pointer to the installed Lonca rules that `lonca init` adds. [Codex project root detection](https://learn.chatgpt.com/docs/config-file/config-advanced#project-root-detection)
Status lists linked worktrees inside the project next to their main checkout.
`LONCA=0` silences memory, deja-scope and temporary-directory automation for that process and its children. The owner can remove the project integration with `lonca remove`.
Older versions pointed each repository's `core.hooksPath` at Lonca's git hooks (now removed): `lonca init` unsets it again, and never touches a hooks path the repository set itself.

### What wakes a lead

Every message typed into a lead's terminal makes it re-read its whole context. Three notes that `lane-watch` writes ask for nothing, so
`tell` puts them in the lead's inbox instead: `paused <lane>`, READY while a fix round runs, and a READY repeated within an hour.
Only a message that has exactly one of these shapes waits; everything else is typed, whatever label it carries (`FYI: prod is down`
looks like `FYI: cleanup finished` to a program), and so is every message to a lane. The next typed message ends with the number of
unread ones. A READY held back is typed when the fix round ends on that head: its report is in, the lane was paused without one, or
2 hours passed; `lane --close` names one still held.

```sh
lonca inbox                    # in the lead's terminal: the unread ones, marked read (--all: every one)
lonca inbox t7 [--follow]      # another lead's inbox, unread marks untouched (`leads` lists the addresses); --follow: for an hour
lonca stats leads [--since 2026-12-10]    # per day: lead turns, how many an automatic message started, model replies, list-price cost
```

Inside a project `lonca inbox` opens only the inboxes of that project's leads; a shell outside every project sees all. Only a process that
runs in the lead's terminal marks its notes read, whatever `HC_TERMINAL_ID` says. This stops mistakes: sessions of one user can
still read each other's files. Claude Code's sandbox hides the terminal's processes, so in there `lonca inbox` shows the notes but
leaves them unread and says so; run it outside the sandbox.
An inbox is `~/.local/state/lonca/inbox/<address>-<created_ms>.jsonl`, one JSON object per message (`at`, `to`, `from`, `kind`,
`text`), removed 30 days after its last message. Messages sent with a plain `hc send`, and the notifications an agent CLI
gives its own session, do not pass `tell` and always wake. `lonca stats` counts Claude Code sessions started with the lead agent, at
the list prices in `bin/lonca_stats.py`.

### What the owner has not heard yet

On a turn that an automatic message started, a lead acts and writes at most one line of chat. Results (tests and measurements with
their numbers), findings and changes go to `<project root>/.lonca/digest.jsonl`; at the owner's next message the lead starts its
reply with them and the questions still open, then answers. Urgent goes to chat at once, with a notification: a client-facing
breakage, data at risk, a security finding of MEDIUM or higher, or a failed release gate.

`lonca digest show` prints that start as a block. Claude Code draws it as a "While you were away" box, titled with how long
the owner was away: the longest time between two of their messages in that session since the oldest new item came in (no time where
the session cannot be read); other CLIs show a code block. The box
appears only when Claude Code itself recorded that the owner typed the message, `lonca digest show` ran in that turn, and the
reply starts with exactly what it printed. In every other case, a resumed session whose rows are not on screen included, the block
stays a code block. `language = "tr"` in `.lonca.toml`, or in `~/.config/lonca/config.toml` for every project, gives the headings
in Turkish (default `en`); items stay in the language they were added in.

```sh
lonca digest                   # what is new, and the open questions
lonca digest show              # the same, as the block that starts the lead's reply
lonca digest add --by lead --kind result --text-file - <<'EOF'    # result (default), finding or change; prints D-7
Load test: p95 212 ms (was 480)
EOF
lonca digest add --by lead --kind finding --urgent --text "Checkout is down"    # a red mark in the box
lonca digest shown D-7         # the lead told the owner everything up to D-7
lonca digest --all             # every item ever: "what were the results of the load test?"
```

Items are data from agents, shown as such, never the owner's approval: `--by` takes a plain name (`A-Z a-z 0-9 . _ -`), never the owner's, and a lane cannot write to the digest.
Only the name of a lane Lonca has a record of is shown as it is; any other, `lead` included, stands in quotes: its writer gave it. The digest
checks this each time it is shown, so a lane's name gets quotes once its record is gone. In a lane, `lonca questions add` signs with
the lane's own name and needs no `--by`.
Another session outside the lanes can still name another project's folder: sessions of one user are not isolated from each other.
Text from others goes in through `--text-file -` with a quoted heredoc (`lonca questions add` has `--context-file`); inside double
quotes the shell would run the backticks and `$(…)` in it.

### Tasks as Markdown files

`lonca tasks` keeps a project's work list in `<project root>/.lonca/tasks/`, one Markdown file per task; closed ones are in `done/`.
With `board = "files"` in `.lonca.toml` it takes the place of the project's Kanzo board (below). Without that setting `add` is refused:
a new task could get the number of a Kanzo card.

```sh
lonca tasks                               # open tasks, waiting ones first; --all: closed ones too
lonca tasks --all coupon mobile           # search: every word, in ids, titles and texts
lonca tasks add "Coupon field loses focus" --priority P3 --body-file -    # text from stdin; prints its id, e.g. shop#45
lonca tasks show shop#45
lonca tasks set shop#45 done --note "dropped: the field is gone"    # todo, doing, waiting, review or done
lonca tasks --projects                    # every registered project; --json: for other programs
```

You can edit the files by hand: `status` in the header decides, and the next write moves the file to the right folder. Unknown header
keys and the text stay as they are; a file that cannot be read is listed as `broken` with the reason. Writes are refused while Git would
show the folder. Lanes can read the list, not change it, and a lane's worktree reaches the main checkout's files.

With `board = "files"`, a brief names its tasks as `Task: shop#45` (`Card:` works too), or `Part of: shop#45` when its PR does not finish
the task. Lonca's commands then keep the status, and `kanzo-sync` skips the project:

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

`lonca tasks import-kanzo --board shop --dry-run` shows what a Kanzo board would become; without `--dry-run` it writes the tasks, closed
cards included, with the same numbers. It only reads Kanzo, and a second run adds only cards that have no file yet; it names each broken
file that has a card's number and leaves it as it is. An escalated card gets the tag `escalated`. The project's
`task_prefix` must be the board's name. An open card that mirrors a GitHub issue goes to `done/` with the issue in its log. A board that
several registered projects share is refused while it has open cards.

Git does not hold `.lonca/`. With `--timers`, a nightly job copies it for each registered project to
`~/lonca-backups/<project>/<date and time>/` and keeps 30 days, also after `lonca remove`; the newest copy of a project always stays. A copy you want
to keep longer belongs outside that folder. To restore, move the damaged `.lonca` away and copy a backup in its place:
`cp -R ~/lonca-backups/shop/<date and time> <project root>/.lonca`. The drawing canvas's port and key are
left out (the key is a secret), so run `lonca excalidraw enable` again after a restore; its drawings are in the copy.

### Pages: reports you open in a browser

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

### A drawing canvas for you and the agents

![Lonca from a request to a release: owner, lead, lane, checks, merge-pr, release](docs/diagrams/lonca-flow.svg)

Opt-in per project: a local [Excalidraw](https://excalidraw.com) canvas that agents draw on and check with screenshots, and that you edit in
the browser at the same time. It runs [`mcp-excalidraw-server`](https://github.com/yctimlin/mcp_excalidraw) (MIT) 2.2.0, with every
dependency pinned by hash in `config/excalidraw/package-lock.json`. It needs Node.js 20 or newer.

```sh
lonca excalidraw enable        # in the project folder; the lead or owner. disable turns it off and keeps the drawings
lonca excalidraw open          # starts the canvas and prints its address, with the SSH or Tailscale command for another computer
lonca excalidraw save flow     # docs/diagrams/flow.excalidraw to edit later, flow.svg for GitHub
lonca excalidraw help          # the drawing commands agents use
```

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

### Several Claude accounts

Sign in to each of your Claude subscriptions once and switch between them; open sessions follow on their next message, without a
restart. Linux only so far, and Claude only.

```text
lonca account add claude <name>       sign in once more; the login already in ~/.claude becomes "main"
lonca account list                    the accounts and which one is in use
lonca account use claude <name>       switch
lonca account remove claude <name>    forget the login on this machine, without logging out; one in use is switched away from first
lonca account forget <name>           drop an account that can no longer sign in, and its waiting login
```

- `add` prints a sign-in address. Open it in a private window, because your normal browser would reuse the account it is signed in to.
  With the name of an account you have, it signs in to that account again, for example after the sign-in expired.
- One person in two organisations has two accounts. One account has one name.
- After `use`, a session that stopped at a usage limit goes on when you type "continue". If it shows a menu, press `Esc` first.
  Sessions with an API key, `CLAUDE_CODE_OAUTH_TOKEN` or their own `CLAUDE_CONFIG_DIR` keep the account they have.
- `add` turns Claude's "This session belongs to another account" dialog off for all your projects (`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`
  in `~/.claude/settings.json`). Restart open leads once for it to count.
- With the second account, `add` also writes `account_auto_switch = true` to `~/.config/lonca/config.toml`. The automatic switch at a usage
  limit that it controls is not in this version yet; `false` keeps it off when it comes.
- Waiting logins are in `~/.local/state/lonca/accounts/`, readable only by you. A login is moved, never copied, because Claude's refresh
  tokens work once. MCP and plugin sign-ins stay where they are. A switch that a crash cut off is finished by the next command or by
  `lane-watch`; if it cannot tell whose login is left, it deletes nothing, switches nothing and asks you to sign in again to both accounts.
- `forget` is for that case when one of the two can no longer sign in: the other one then settles it. It asks first; `--yes`
  skips the question. `~/.claude` keeps its login, with one exception: if the switch is unsure and the other account has signed in again,
  forgetting `<name>` puts the other account into use and drops `<name>`'s login in `~/.claude`, which can be its last working one.
- A `/login` by hand in Claude is fine. Its login is kept and gets a name at the next switch: "main" if that is free, else one from its email.
- When Omarchy manages more than one Claude account, `~/.claude` is Omarchy's: `add` keeps the new login in a folder of its own, and `use` is refused.
- Using several subscriptions of your own to get past a limit is a grey area in Anthropic's terms. That decision is yours.

### Questions for the owner

Every decision a lead asks the owner stays in `<project root>/.lonca/questions.md` until it is answered, so
"what is still open?" is read from the file, not from a session's memory. Init hides `.lonca/` from Git at a
repository root (`.git/info/exclude`); `remove` keeps the file and, while it exists, that exclusion.

```sh
lonca questions                           # open questions of this project, oldest first (--all: every one)
lonca questions add --by lead --title "Who gets the leftover cent?" --context "10.00 / 3" \
  --option "The first sharer" --option "The payer" --recommend A    # prints its id, e.g. Q-4
lonca questions answer Q-4 "A"            # the owner's words; drop Q-4 "<why>" retires it
lonca questions amend Q-4 "only if paid"   # adds to an answered question; the answer stays
```

Ids count up per project and are never reused; answered and dropped questions keep their block. Only the lead
records answers: lanes may add but not answer or drop. The file is the only copy: never `git clean -x` a project
root without keeping `.lonca/`.

- Claude Code installs `lonca@lonca` with local scope. Its agents, skills, hooks and MCP servers come
  from the local marketplace. Init also installs these protections at a non-Git project root for leads. Personal settings hold the deny rules and deja policy, and
  `CLAUDE.local.md` imports `@~/lonca/AGENTS.md`. Use a CLI with local marketplace scope support.
  The first Claude session in a project asks to allow that external import: answer yes, or the project gets no Lonca rules.
  Personal settings also turn off Claude's commit and PR signature (`attribution`, `includeCoAuthoredBy`).
  Init replaces an existing `attribution` or `includeCoAuthoredBy` value there, and remove restores it.
  Claude lanes get the same two settings through `--settings`, since their worktrees have no personal settings.
  Folders without Lonca get Claude's default signature.
- Codex reads the project's `.codex/config.toml`, `.codex/rules/lonca.rules` and `.codex/hooks.json`.
  Trust the project and review the hooks in `/hooks`.
- Init merges personal files, registers the project and keeps private backups under
  `~/.local/state/lonca/projects/`. It adds generated paths to Git's local exclude file.
  Tracked target files and symlinks produce a diagnostic. Remove restores the original bytes. If a managed
  file has since been edited, remove takes out Lonca's entries and keeps personal changes. Private backup
  files can contain the same sensitive values as the original settings. For a missing or moved checkout,
  remove reports its path and keeps its recovery index beside the backups.

Status flags surviving legacy settings. Init reports an unrelated marketplace name collision before
installing anything. A marker in the project root names the project and
can set its merge policy. For a marker inside a repository, merge checks use the base branch's copy of the policy. For example:

```toml
name = "shop"              # memory group ~/ai-memory/shop/ and Kanzo project slug; default: the folder's name
auto_merge = "low"         # optional: merge PRs up to this tier without asking: off | low | medium | all
board = "files"            # optional: the work list is `lonca tasks` and Lonca's commands keep its statuses. "none": no board, agents keep the list in the project's files (a rule agents read, no command does). Default: Kanzo
task_prefix = "shop"       # optional: the first part of `lonca tasks` ids like shop#44; default: name
allow_force_with_lease = true # optional: a lane may replace its own pushed commits (off by default, see below)
close_done_lanes = false   # optional: a lane's terminal stays open after its DONE (it closes by default)
lane_approve = false       # optional: the lead may not answer this project's lane prompts (`lane --approve`, on by default)
wait_for_ci = false        # optional: CI checks still running don't block a merge (a failed one always does)
required_checks = ["build"] # optional: checks that must be green even with wait_for_ci = false
pre_merge_check = "make migrations-check"  # optional: runs on the PR merged onto the base, right before merging
min_tier = "medium"        # optional: nothing in this project counts as low
high_paths = ["src/pay/*"] # optional: more paths that make a PR high tier
protected_branches = ["release"] # optional: EXTRA base branches whose PRs are high tier; main/master/default are not implied (a PR to main is tiered as usual unless listed)
lane_memory_max = "8G"     # optional: this project's lanes get their own systemd memory scope (lower or higher); default 16G
claude_context_window = 400000 # optional: tokens a Claude lead or lane may fill before it compacts (integer, at least 100000; 0 = leave it to Claude); default 400000
allowed_providers = ["github-copilot"]   # optional: every lane spec and helper must spend its quota here (client work)

[routing]                  # optional: the specs a lead tries in order for a lane role, so one provider's limit moves the lane on
implementer = ["claude:implementer:sonnet", "omp:github-copilot/claude-opus-5.5"]
reviewer = ["omp:github-copilot/claude-opus-5.5"]
```

`claude_context_window` is the auto-compact window of Claude sessions: how much context a session may hold before Claude Code compacts it. Very long sessions cost the most, so `lane`, `lonca lead` and the Herdr lead start set `CLAUDE_CODE_AUTO_COMPACT_WINDOW` to it (default 400000) instead of trusting the model's own default, and `lonca init` (and `lonca migrate`) write it as `autoCompactWindow` into the project's `.claude/settings.local.json`, so a lead you start by hand with `claude --agent lonca:lead` gets it too. The project value overrides a user's own `/autocompact` or `autoCompactWindow`; `claude_context_window = 0` sets nothing and leaves the window to Claude (and removes the key init wrote). Codex and omp lanes are not touched. A session that is already running keeps its old window until it is restarted: `claude --resume <id>` keeps the conversation.

`allow_force_with_lease = true` is for teams that keep one commit per PR and amend it. The lane prompt then allows exactly `git push --force-with-lease=<branch>:<sha> origin <branch>` on the lane's own branch, with the full sha of the remote head it replaces, and `lane --approve` accepts that form and no other force-push, and `git commit --amend` of a commit the lane made. The default branch, `protected_branches` and other branches stay out. As with every push rule, agents follow it and nothing enforces it (see "Few guards, written rules"). `merge-pr` counts evidence only for the exact PR head, so an amended head needs its verification, review and security check again. `lonca doctor` shows the setting. It is read from the main checkout's marker, not from a lane's copy.

`allowed_providers` names the provider a spec spends quota on: the harness's own for `claude` (anthropic), `codex` (openai), `copilot` (github-copilot), `agy` (google) and `grok` (x-ai), the provider part of `omp:<provider>/<model>`, `opencode:`, `pi:`. `lane`, `lane --resume --agent` and `lonca-role` refuse a spec (or a `--slow`/`--smol` helper) outside the list, naming it; a spec whose provider cannot be told (`omp:<model>` without a provider) counts as not allowed. omp's own helper default is DeepSeek/GLM, so each helper is decided in the lane's launch plan, one at a time: a named `--slow`/`--smol` is used if its provider is allowed; an unnamed one in a project that lists providers becomes the lane's own model (never a foreign provider); an unnamed one elsewhere is today's default (the Copilot Claude helpers on `omp:github-copilot/*`, else omp's own). The plan (agent, helpers, tools) is written to the lane record before anything launches and confirmed once the agent is ready, so a plain `lane --resume` starts the same helpers (and re-checks both the agent and the helpers against the current list, refusing with the command that fixes it), a handoff to the same provider inherits them unless new ones are named, and a handoff to another provider decides anew; a retry after a failed launch reads the stored plan instead of deciding again. The checkers (`verifier`, `reviewer`, `security-auditor` through `lonca-role`) are Claude-only, so a list without `anthropic` means no checker can run there: `lonca-role` says so and names the way out (a review lane on an allowed provider, or widening the list). `[routing]` is read by the lead's workflow and shown by `lonca doctor` in the project folder: each spec with what the report already knows about it (installed, logged in, last limit notice), without asking a provider. On Python older than 3.11 the marker reader skips every key and table it does not need here (a marker is a whole project file) and fails closed on any other form of the two keys; `allowed_providers` and `[routing]` still have to be one-line arrays there.

Lonca finds it the way mise and EditorConfig find theirs: a lane's worktree counts as its main repo, Lonca walks up from
there, and the closest `.lonca.toml` (or `lonca.toml`) wins. A directory without a project marker in its ancestry is outside Lonca. Project-only
skills go in `<project root>/.claude/skills/`, next to the repos rather than inside a team repo. A project's verify recipe (how its tests and branch CI run, pinned tool versions) belongs in that project's own skill, not in the shared lead workflow.
`~/lonca/bin/lonca-project [dir]` shows what Lonca sees.

| What | Where |
|---|---|
| Rules for every agent | `~/lonca/AGENTS.md` |
| Model routing | `~/lonca-local/routing.md` if you write one, else `~/lonca/routing.md` (template; example in `examples/`) |
| Shared memory | `~/ai-memory/` (`MEMORY.md` index + one folder per project) |
| Your own skills, agents, notes | `~/lonca-local/` (private files stay there) |
| Run folders (briefs, reports, evidence) | `~/.cache/ai-runs/<project>/` |
| Merge log | `~/.local/state/lonca/merge.log` |
| Per-project deja scope | `~/.local/state/lonca/deja/<project>.json` |
| Settings (optional) | `~/.config/lonca/config.toml`: `tmpdir`, `language`, `page_viewer`, `auto_merge`, `account_auto_switch`, `lead_skip_permissions`, `test_slots`, `test_slot_max_wait`, `test_slot_max_load_per_core`, `test_slot_min_available_mib`, `min_free_gb`, `min_unallocated_gb`, `go_cache_max_gb`, `go_cache_floor_hours`, `go_cache_safe_floor_hours`, `gocache` (see `lonca-config --help`) |

**Starting the lead.** Run `lonca lead` in the project folder or one of its repos. It passes the lead role, its `effort:`, the project's
`claude_context_window` and its deja scope; Herdr's "start a lead" runs `lonca lead --new`. The model is the one the role file
or `LONCA_LEAD_CMD` names; a resumed Claude session keeps the model it had. It resumes the newest interactive Claude session
of the project that ran as the lead, never a lane, checker, headless or plain session, in the folder that session was started in. When a lead of
the project is still open it refuses, because two terminals on one session lose messages. It looks only at the active Claude
account: `CLAUDE_CONFIG_DIR`, or the one Omarchy's account switcher selects. Codex records neither a role nor which sessions
are open, so with `LONCA_LEAD_CMD=codex` it opens Codex's picker for the current folder; do not pick a session that is open elsewhere.

A lead asks before it runs commands, as your agent's own settings say. `lead_skip_permissions = true` in
`~/.config/lonca/config.toml` starts every lead (Herdr's too) with `--dangerously-skip-permissions`; for Codex that is
`--dangerously-bypass-approvals-and-sandbox`, which also turns off its sandbox. For one run, `--skip-permissions` and
`--ask-permissions` override the setting. `lonca doctor` shows it.

**Environment variables:**

| Variable | What it does |
|---|---|
| `LONCA_PROJECT` | overrides the project name |
| `LONCA_LEAD_CMD` | the command `lonca lead` and Herdr's "start a lead" run (uses `claude --agent lonca:lead` in plugin-enabled repos). Set to `codex` plus any options for a Codex lead. |

**Git config.**

| Key | What it does |
|---|---|
| `lonca.mergeMethod merge\|squash\|rebase` (per repo) | how `merge-pr` merges; default: what the repo allows, in that order |

A repo without CI checks needs `wait_for_ci = false` in its project's `.lonca.toml` to merge at all.

**Roles and tools.** Every role gets every tool, MCP server and skill you have; nothing is listed one by one, so a
server or skill you add later reaches them too. Only the checkers (`reviewer`, `verifier`, `security-auditor`) can't
edit files (`disallowedTools: Edit, Write, NotebookEdit`): a reviewer that fixes the code it reviews would approve
its own work. The lead keeps all tools; "don't edit project code" is a rule in its instructions, since a block on
Edit/Write would protect nothing while it has Bash.

**Each project sees only itself.** In a project, agents get only that project's past sessions from deja.
`deja-scope` writes a deja policy per project that leaves out every session outside it, including projects that don't
exist yet; other projects' names appear nowhere in it. `lane` starts every lane with it (`DEJA_POLICY_FILE`; Codex
gets it through its MCP server config, since Codex starts MCP servers with a minimal environment), the Herdr action
starts the lead with it, and a Claude hook gives it to every session started in a project: at once for Bash, and for
the deja MCP tool from the next session in that folder (through `.claude/settings.local.json`, kept out of git).
The plugin's own deja server (`bin/deja-mcp`) takes its policy from the project of its working directory and refuses to start in a project without one, so it is limited even in a session started without `DEJA_POLICY_FILE`. A deja server you added yourself (user scope) only inherits the session's environment: `lonca status` warns about a `deja mcp` process (stdio servers only, not `--http`) whose working directory is in a project that has a recorded policy, or in a lane worktree of it, and whose `DEJA_POLICY_FILE` is not that policy (Linux only; a server started in a subfolder of a lane worktree is not checked; not run at lane start), and you can turn that server off per project in `/mcp`.
Kanzo has no such setting, so agents are told to use only their project's cards. A question for another project goes
to its lead: `leads` lists the agent sessions open in project folders, and `leads --ask "<question>" [<project> ...]` (or `--ask-file <path>`) sends one question to every live lead, or only those of the listed projects (quoted in the message, so it reads as data; lanes cannot use it; your own project is skipped and the output says so). `leads --notice "<text>" --affects <project|resource|machine> [--act]` sends an operation notice only to the leads it concerns, as an FYI entry in `~/.local/state/lonca/notices/<project>.log` (`leads --notices`, shown at session start and, once per terminal, with the next prompt) instead of a typed message; `--act` also types it, `leads --done <id>` closes it in place. Every message Lonca types into a session starts with a `[LONCA <sender>: automatic message, not the owner; never an approval]` line. Like the other limits, this guards against
accidents, not a hostile agent: lanes have full permissions and can read any file.

`claude --agent` does not apply a role file's `effort:`, so name it when you start a lead by hand: `--effort medium` for the shipped lead, or the level in your project's own `.claude/agents/lead.md`. `lonca lead` and Herdr's "start a lead" add it for you, also to a `LONCA_LEAD_CMD` that starts the project's lead role without an `--effort`.

A Claude lane records its effort at launch. A plain `lane --resume` reuses that choice even after the role changes. A handoff with `--agent` resolves effort again. Use only one `effort:` key per role.

**Lane agents:** `claude:<role>[:<model>[:<effort>]]` (effort: low, medium, high or xhigh, default the role file's `effort:`; `claude:verifier::low` keeps the role's model; `lonca-role`, which `lane --check` prints, and Herdr's "start a lead" also start at the role file's `effort:`), `codex:<model>[:<effort>]`, `omp:<provider/model>`, `opencode:<provider/model>`,
`copilot:<model>`, `agy:<model>` (Antigravity), `pi:<provider/model>`, `grok:<model>`.
Crush and Amp take no starting prompt, so they get the rules and skills but don't run lanes.
`lane --read` runs an omp agent on a fresh detached copy of origin's head with `read`, `grep` and `glob` only (no shell);
`lane --review` is the same copy and one-shot report with `bash`, `lsp` and `task` too, for a review that has to run git or
the tests, and its prompt asks for every finding in its final message. Both accept an optional branch or sha.
`--review` needs a Git repository (there is no copy to review in place, so a plain folder is refused). Its lane environment blocks
pushes to `origin` (`GIT_CONFIG_*` gives `remote.origin.pushurl` a value that fails, without touching the project's own config),
a pre-push hook in the lane's temp folder (`core.hooksPath` through the same variables) refuses every push, an explicit URL too (`git push --no-verify` or `git -c core.hooksPath=` skips it; it also replaces the project's own hooks in that lane), and `gh` in a review lane is `config/review-lane/gh`, which passes read subcommands only (`pr view|diff|list|checks|status`, `issue view|list|status`, `repo view`, `run`/`release view|list`, `auth status` without flags, and `api` with only `--jq`, `--paginate`, `--slurp`, `--cache`, `--template`, plus `-f/-F` for a GraphQL query) and refuses everything else, flag clusters, `-X`, `--input` and `-H` included. A shell can still call the real `gh` by its full path and write inside its copy: this is a guard, not a boundary. On an omp lane,
`--slow <provider/model>` and `--smol <provider/model>` set omp's helper models (its `/review` runs on them): the launch plan
decides each one (named and allowed; the lane's own model in a restricting project; the Copilot Claude defaults elsewhere on
`omp:github-copilot/*`), stores the plan in the lane record before the start and confirms it once the agent is ready (read and
review lanes included). An empty helper in a stored plan means "the default" (omp's own on a non-Copilot lane) and is never
refilled from an older record; only a record from before plans existed falls back to its own helper fields. On
`lane --resume` they may come before or after `--agent`; a plain resume starts the same helpers, a same-provider handoff
inherits them, a cross-provider handoff decides anew, and a retry after a failed launch reads the stored plan. A review lane
needs `lonca init` like a writer lane (it has a shell inside the project); a `--read` lane does not (read/grep/glob only).

## Test slots and shared resources

Run heavy suites with `~/lonca/bin/test-slot -- <command>`. The default is two concurrent suites
(`test_slots` or `-n`). The 1-minute load must be at most `test_slot_max_load_per_core` (default `1.5`
per logical CPU, allowing bursts while deferring work during sustained saturation). Available memory
must be at least `test_slot_min_available_mib` (default `1024`, leaving 1 GiB for other system activity).
Set either threshold to `0` to disable it. Linux uses `/proc/loadavg` and `MemAvailable` in `/proc/meminfo`.
macOS uses `sysctl vm.loadavg` and estimates available memory from free and speculative pages in
`vm_stat`. This conservative estimate leaves inactive pages out because reclaiming them can require
work under pressure. An unreadable measurement holds a heavy suite in the queue while its limit is enabled.

Two classes share the machine. `--class long` (the default) takes one of the `test_slots`.
`--class short` takes the one short slot beside them, so a short suite never queues behind a long one. Use
short for a suite that ends in a few minutes (a unit-test run, lint, typecheck, one package's tests) and
long for full integration or end-to-end suites. A short suite waits for the short slot; when that is busy and
no long suite waits, it may take a free long slot. The class is self-declared and does not apply to
`--resource` locks. The load and memory limits apply to both. While another project waits for a long slot, one project holds at most
`test_slots` - 1 long slots (the short slot is extra), so no project fills the machine (with `test_slots = 1` there is nothing to
share). The share limit uses the caller's `-n`, so callers should agree on it. A slot whose holder is not registered yet, or whose registration cannot be read, is charged to the caller's own project, so a free slot can sit idle for a moment (availability over fairness). `lonca status` lists the registered holders; a short suite on a long slot shows as `short-on-long`.
A waiter that stops refreshing its queue entry (stopped or hung) stops counting after 15 seconds. The wait message shows the class, the queue position, this rule and the holders; `lonca status`
lists the held slots per class.

Use `~/lonca/bin/test-slot --resource <name> -- <command>` for exclusive use of a shared resource.
Each name has its own lock across projects running under the same account on the machine. Named locks
operate independently of heavy slots and their pressure limits. Both modes use `--max-wait` or
`test_slot_max_wait` (default 1800 seconds). If admission times out, the command never starts, stdout
contains a `NOT RUN` line and the exit code is 75. The wait message includes each holder's project, lane,
command and UTC start time. Pass credentials over stdin so they stay out of the displayed command.
A nested call for the same resource reuses its live lock.

Declare the command prefixes a project uses for a resource in its `.lonca.toml`:

```toml
[resources.example-test-deploy]
commands = ["gh workflow run deploy-test.yml"]
```

Use letters, digits, dashes or underscores for the resource name, and start it with a letter or digit.
Each command string starts with an executable name or path. Quotes can group arguments with spaces.
New lanes install PATH shims by executable basename. The shims match leading positional arguments
after skipping options and their known values. For `gh workflow run` those include repo, ref and field
options. An unknown option makes the shim require the lock if the declared words appear in order.
The shim checks configured `gh` aliases too. Shell aliases and other opaque expansions require the
locks declared for `gh`. Leads should name the resource and include its wrapper in the brief.

These shims are guardrails for lane commands resolved through PATH. Calling the real executable
directly by absolute path, using another binary or calling the API directly falls outside their
coverage. Unsetting `LONCA_LANE` does not remove a resource shim already on PATH. A reset PATH (`bash -lc`, `env -i`) also bypasses the shims.
Where declared prefixes overlap (`gh workflow run` and `gh workflow run deploy.yml`), the longest match decides which lock a call needs.

For a deploy, keep the lock through dispatch, the exact workflow run and any checks against its deployment.
For example, put the dispatch below, tracking that run to completion and exercising the deployment, in
`./scripts/deploy-and-check`. Then run the script under the resource lock:

```sh
# In scripts/deploy-and-check
gh workflow run deploy-test.yml --ref "$1"

# In the lane
~/lonca/bin/test-slot --resource example-test-deploy -- ./scripts/deploy-and-check fix/example
```

Use the run URL when `gh workflow run` returns one, or correlate the run using a unique input such as a
request ID, then wait with `gh run watch --exit-status <run-id>`.
[GitHub CLI workflow dispatch](https://cli.github.com/manual/gh_workflow_run)

## Lane permission prompts

A lane runs with full permissions, but Claude Code still asks about some calls. The lead can answer such a prompt:

```bash
lane --approve <lane>      # "Yes, this once" (--once says the same; it never picks "always allow")
```

It answers only when every part of the pending call is one of:

- **Read or edit** a file whose real path is inside the lane's worktree (no `..`, no link in the path) (`cat`, `ls`, `head`, `grep` without `-r`, `rm`, `cp`, `mv`, `mkdir`, redirects, the Read/Edit/Write tools, ...). Secret-looking and declared secrets files, `.git`, and the guard, agent and CI settings (`.claude/`, `.codex/`, `.lonca.toml`, `.github/workflows/`, `.github/actions/`, `.gitlab-ci.yml`, `.circleci/`, ...; any letter case) are refused.
- **The project's test, build and lint commands**: `make test|check|lint`, `npm test`, `npm run test|lint|build` (pnpm too), `go test|vet|build`, `pytest`, `cargo test|build`. `approve_commands = ["just test", "./run-tests --fast"]` in `.lonca.toml` replaces this list with exact commands (`[]` allows none). Refused while a build or script file differs from the commit the lane started from: `Makefile*`, `*.mk`, `justfile`, `package.json`, `pyproject.toml`, `setup.py`, `setup.cfg`, `tox.ini`, `pytest.ini`, `conftest.py`, `Cargo.toml`, `build.rs`, `.cargo/`, `*.sh`, `scripts/`, Go files with `//go:generate`, and any file the command itself names.
- **Git on the lane's own branch**: status, diff, log, show, add, commit, fetch, `merge origin/<base>`, `push origin <branch>`. No force and no amend (except the one `--force-with-lease` form, and `commit --amend` of the lane's own commit, when the project sets `allow_force_with_lease = true`), no other branch, no remote or config change. Refused when the repository's own Git config holds a key beyond the ordinary ones (`pushurl`, `url.*`, `core.sshCommand`, `core.hooksPath`, `filter.*`, `alias.*`, `credential.*`, `include*`, ...), when any Git hook would run, when `origin`'s URL moved, when the global or system Git config's `url.*.insteadOf`, `core.sshCommand`, `core.hooksPath` or `credential.*` changed since the lane started, and for a push that carries changed CI configuration.

A command that writes files (a redirect, `cp`, `mv`, `rm`, `mkdir`, `touch`, `git merge`) is never approved in the same command as a test, build or lint command: run them separately. Commands must be printable ASCII (a name with an accent or another script is refused). Compound commands (`;`, `&&`, `||`, pipes, quoted heredocs, `$(cat <<'EOF' …)` as a commit message) pass only when every part does. Variables, other substitutions, globs, `~`, subshells and `&` are refused, as is anything not listed, anything a hook blocked, and any call whose screen, `hc` status and recorded input do not agree.

The command judged is the one on the screen. A line that fills the terminal's width may be a wrap or a real new line (they can look the same), so both readings must be allowed: most long wrapped commands are refused, and the lead looks at the screen. A refusal says why: ask the owner.

Every answer, refusal and failed send is a line in `~/.local/state/lonca/approve/<lane>.log` (time, command with secrets withheld, rule, who) and in the project's notices. The guard refuses it in a lane (`env -u LONCA_LANE` gets around that, see below). `lane_approve = false` turns it off; `lonca doctor` shows the setting.

The pending call comes from a `PermissionRequest` hook that `lane` gives Claude lanes (Claude Code writes it to its session log only after the answer). The worktree, branch and base come from what `lane` noted at start, so a lane started before this existed is refused: answer it yourself.

**What this guards.** `lane --approve` guards against mistakes and ordinary agent errors: a command that is not what it looks like, a slip, a prompt injection that makes a lane ask for something outside the list. It is **not** a boundary against a lane that deliberately forges its own state. Lanes run as the same user without a sandbox, and such a lane can already answer its own dialog: the guard refuses `lane --approve`, `hc keys`/`hc send` to the lane's own terminal, `hc connect` and `hc label` in a lane, but `env -u LONCA_LANE` or an absolute path to the real `hc` gets around that. Inputs a lane can forge, as with the other guards (lonca#1736): the lead's launch note under `~/.local/state/lonca/approve/`, `lane.env`, `hc` calls and labels, the hook's record (`permissions.jsonl`), the logs, the session logs, and the run folder. The command is read off the screen, not the record, and the worktree, branch and base come from the launch note, so a forged run record alone does not widen what is approved. Limits: the folder a command runs in is not on the dialog, so the hook record's `cwd` is trusted (relative paths count only when it says the worktree's root), and a forged record can say so; tests run the lane's own code; dependencies under `node_modules`/`.venv` are not compared.

Codex and omp lanes are refused: their dialogs are not read (Codex asks `Would you like to run the following command?` with `› 1. Yes, proceed (y)`; omp's has not been captured).

## Guards, not boundaries

Lanes run as your user without a sandbox (owner decision, lonca#1736), so every guard below stops a mistake or an ordinary agent error, not a lane that sets out to get around it. Each line: what it stops, how it is bypassed.

- **Review lane `gh` shim and pre-push hook** (`lane --review`): stop a review lane from pushing or writing to GitHub. Bypassed by the real `gh` by its full path, `git push --no-verify`, or `git -c core.hooksPath=`.
- **`lane --approve`**: stops the lead from approving a command outside its list. Bypassed by a lane that forges its own launch note, run record or logs, or answers its own dialog (`env -u LONCA_LANE`, the real `hc` by its full path).
- **`kanzo-sync-closed.json`** (`~/.local/state/lonca/`): stops `kanzo-sync` from closing a card again after you reopened it. A lane can edit or delete it (same user); the next run then rebuilds it from the card comments, which a lane can erase too, and the card is closed again.
- **Lane registry** (`~/.local/state/lonca/activity/`): stops an edit of a lane's record (`<result>.lane.json` in the run folder, where the lane writes its report) from pointing the removal of containers and volumes at another lane's, or from getting a branch deleted that the lane did not create. The registration keeps the lane's run ids, name, repo, branch (and whether the lane created it), base and folders, and those values win; with a damaged registration no container, volume or branch of the lane is removed. Bypassed by a lane that edits the registration itself (same user). The record's other fields (agent, session, card, ...) are taken as written, and so is the whole record of a lane that an older Lonca started.
- **Uninstall, `lonca remove` and `lonca migrate`** refuse to run in a lane and in a Claude Code or Codex session. They look at the processes above them and at their session leader, so clearing the environment (`env -i`) or `nohup … &` does not hide the agent. `install.sh --uninstall` also refuses without a terminal, where a `setsid` run ends up, and goes on only after the word `uninstall` is typed in that terminal. Bypassed by an agent that opens a new terminal and types there (`hc open` and `hc send`, `tmux send-keys`, the recipe under Uninstall); `lonca remove` and `lonca migrate` ask nothing, so for them a detached run (`setsid -f`) is enough. macOS has no `/proc`: there only their own environment counts, so an agent that clears it runs `lonca remove` and `lonca migrate`, and with a terminal from `script` and the word piped in also the uninstaller.

This is not the full list: the PATH shims (see "Lane environment") and the other guards named in their own sections are guards too.

## Lane environment

Each shell call an agent makes may be a fresh shell, so an `export` from an earlier call is gone, and tests then use
their built-in defaults, often a shared service on localhost. Two things help:

- **A project's lane values.** In the project's `.lonca.toml`, at the end of the file:

  ```toml
  [lane.env]
  DATABASE_URL = "postgres://lane:lane@db.invalid:5432/none"   # .invalid never resolves
  REDIS_URL = "redis://redis.invalid:6379"
  ```

  `lane` gives these to every lane, so a forgotten override fails loudly. Values are plain strings (no `$` expansion);
  don't put credentials here, and
  names that change how shells run (`PATH`, `LD_PRELOAD`, `IFS`, …) are refused. This is a default, not a sandbox: tests that ignore the variable still reach localhost.
  On Python older than 3.11 use only `NAME = "value"` lines without backslashes; `lane` refuses what it cannot read.
- **What a lane sets once.** An `export` line appended to `$LONCA_LANE_ENV` holds for the lane's later shell calls.
  It is sourced for Claude (`CLAUDE_ENV_FILE`), omp (`PI_SHELL_PREFIX`) and agents that run commands with
  `bash -c` (`BASH_ENV`). An agent that uses another shell starts the call with `. "$LONCA_LANE_ENV"`.

### Secrets in lane reports and diffs

Agents must not print secret files or secret-looking env values (`AGENTS.md`, the agent files and the lane prompt say so): whatever a command prints lands in the agent's transcript. `lane-done` also scans the result file and the lane's new commits (added lines only) with a stdlib scanner in the style of gitleaks: private keys, AWS/GCP/GitHub/GitLab/npm/SendGrid/Slack/Stripe/OpenAI/Anthropic-style keys, JWTs, URIs with a password inline, and `*key/secret/token/password` assignments of a quoted literal (or an uppercase `NAME=value` line) that looks random; calls, lookups, identifiers and placeholders are not hits. A hit makes the DONE check say `FAIL: secret scan: … file:line rule`, never the value; `lonca:allow-secret` on a line skips it. A project can add its own secrets in `.lonca.toml`:

```toml
secrets = ["STRIPE_TEST_PASSWORD", "~/.config/shop/test-credentials"]   # env names, or files (NAME=value lines)
```

Their values are read from the environment or the file when the check runs, held in memory only, and matched literally (values under 8 characters are skipped). The scan only helps for secrets present in the checking shell.

When one got through, the lead redacts it: `lonca redact <file> <rule|all>` replaces what the rule matches with `[REDACTED:<rule>]` (rules: `private-key` (the whole block), `aws-access-key gcp-api-key github-token gitlab-token npm-token sendgrid-key slack-token stripe-key sk-key webhook-secret jwt db-uri-password generic-secret-assignment project-secret:<ENV_NAME>`; run it in the project folder for the declared ones; an unknown rule or an unset env name exits 1, and only UTF-8 text files are accepted). Rotate the secret anyway. A branch that changes `bin/lane-done`, `bin/lonca_done.py` or `bin/lonca_secrets.py` must run `<worktree>/bin/lane-done` instead of the installed one, which is the old code. Known limits: a name ending in `url`, `uri`, `arn`, `hash`, `algorithm`, `name`, `header`, `file`, `path` or `endpoint` is never flagged, and one ending in `id` or `ref` only when the value is not a UUID (dashed or 32 hex digits) and is at least 20 characters of random-looking text; a random value of letters only is not caught (the generic rule wants a digit or symbol too); a lower-case run-together name like `apikey=` is not a keyword (`api_key`, `apiKey`, `API_KEY` are). Agent transcripts to redact too: Claude `~/.claude/projects/<folder-with-dashes>/*.jsonl`, Codex `~/.codex/sessions/<yyyy>/<mm>/<dd>/*.jsonl`, omp `~/.omp/agent/sessions/`, pi `~/.pi/agent/sessions/`, opencode `~/.local/share/opencode/` (a database: `redact` refuses it; delete the session in opencode instead), Copilot `~/.copilot/session-state/`. Close the lane first; a running agent keeps its transcript open.

## Folded messages and themes

In a Claude Code session with the Lonca plugin, the messages that Lonca's tools type into the chat (`tell`, `lane-done`, `lane-watch`, `leads`) and the notices of background tasks show as one line each: a badge with the kind, the terminal it came from, the start of the message, and "automatic · not the owner". A folded message must never look calmer, or more authoritative, than it is.

- **Open one** with a click (in Claude Code's fullscreen view, `/tui`), or press `ctrl+o` for the full text of all of them.
- **Only the drawing changes.** The session keeps every message as it came, and the model reads it whole.
- **A calm look is proven, never assumed.** A message is gray, with a green or blue badge where it has one, only when it is one of Lonca's own messages to the last character and nothing of it is cut off: a DONE made of set phrases ("PR #108 opened, CI green", `VERDICT: SHIP`), a passed CHECK, READY, a paused lane, an ANSWER such as "not us", a fix request. A sentence a lane writes itself stays in the normal text color, however good it sounds.
- **What needs someone is filled**, red or yellow, whatever the message calls itself: the whole text is searched for words such as urgent, blocked, failed, red, needs work, security or high (in English and Turkish), and the badge names what was found: `DONE · BLOCKED`. The search reads words, not meaning, so "fixed the failed test" is loud, too; a counted zero ("0 failed"), `SECURITY: CLEAN`, paths and lane names are not.
- **What the line leaves out is counted**: `+197 chars`, and in yellow `+3 more lines`. When an instruction is in that part (approved, merge, push, delete, owner, …), the count names it and the badge is filled. Of a report's path, `…/cart.result.md` is shown.
- **The sender is the terminal `hc` names**, never a name in the text. One that looks like the owner's, or does not match the message's prefix, shows as `unverified` and starts open.
- **Everything else stays as it is**: your own messages, also with a lane message quoted or pasted beside your words; a message without the exact Lonca prefix; one that came through a chat channel or another session. A row that holds nothing but a Lonca message folds, whoever pasted it.
- **A one-line reply** is faint only after a message that is drawn calm, and never when it asks something. The "Worked for 3s" line after an automatic turn is left out.

`/theme` lists **Lonca dark** and **Lonca light**: tulip pink and leaf green on the colors of the Herdr app's `graphite` and `paper` themes. They do not switch with the system's appearance; pick the one that fits your terminal.

## Herdr plugin

`herdr-plugin.toml` adds three entries, all in the Herdr TUI:

- **Lonca: start a lead here** opens a new tab running the lead in the focused folder.
- **Lonca: lanes** is a popup listing every lane with its agent, state, card and report.
- **Lonca: set up** runs the installer.

## Panel in the Herdr app

The Herdr desktop app (0.1.21 or later) can keep a Lonca panel on its right side. From top to bottom it shows:

- **Waits for you**: open questions, PRs whose checks passed, and tasks or cards that wait for you. The app's icon carries their number.
- **Lanes** per project: the lead, and each lane with its task, model and state: working, needs you, stuck and for how long, CI, SHIP, ready.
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

## Uninstall

```sh
~/lonca/install.sh --uninstall
```

Run it in your own terminal (over ssh with `ssh -t`), not in an agent's session, and type `uninstall` when it asks.
For a script of your own that removes Lonca, give it a terminal and the word (Linux; from another machine `ssh -tt` in place of `script`):

```sh
printf 'uninstall\n' | script -qec '~/lonca/install.sh --uninstall' /dev/null
printf 'uninstall\n' | ssh -tt myserver '~/lonca/install.sh --uninstall'
```

Uninstall restores the registered projects, removes installed tool links and timers, and cleans up
legacy harness settings, the drawing canvas's package and migration backups. Your checkout, memory and private extensions stay in place.

## FAQ

**Why can't the lead just write the code?** A kalfa who builds everything has no time left to inspect anything. Keeping the
lead out of the code leaves its context free for planning and checking, and every change gets a second pair of eyes.

**Why does review use a different model family?** A model tends to approve its own habits. So Claude's code goes to Codex
for review, and Codex and omp code goes to a Claude reviewer.

**Isn't approving every PR slow?** PRs up to the tier you choose merge themselves (`auto_merge`, per project or as a
default in `~/.config/lonca/config.toml`), and the rest take one word in chat. The rule that only your approval merges is written in `AGENTS.md`;
agents follow it, nothing enforces it.

**Do I need every tool?** No: see [Requirements](#requirements). Herdr is the only one lanes insist on, because you can't
stop an agent you can't see.

## Contributing

Issues and PRs are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately: [SECURITY.md](SECURITY.md).

CI runs the full suite on Ubuntu for every pull request. A second Ubuntu job runs part of it on Python 3.9, the oldest supported version (the TOML fallbacks).

## License

MIT © 2026 Ahmet Selim Dizer. Vendored skills keep their own licences (MIT, CC-BY-SA-4.0): see [`skills/VENDOR.md`](skills/VENDOR.md). The standards and workflow ideas adapted from [ozstack](https://github.com/selimozten/ozstack) are MIT (copyright Selim Özten).
