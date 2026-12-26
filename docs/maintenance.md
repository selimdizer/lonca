# Maintenance

[← README](../README.md) · `lonca doctor`, timers, the health check, worktree cleanup and disk space.

## lonca doctor

Run `lonca doctor` after an upgrade or when something looks off: it checks the required tools and versions, the command links, the hooks, the timers, the state of `~/lonca` (dirty, off `main`, ahead of or behind `origin/main`) and each project's plugin version, prints one fix line per problem and changes nothing (exit 0 when healthy). It shows each [Claude account](accounts.md) of `lonca account`, until when it is at its usage limit, whether it needs a new sign-in, and the last switch. It also lists login files that an older `lonca account` left unfinished, with their time and the command to remove each by hand.

It never fetches, so "equal to `origin/main`" compares against the last fetch; the report shows how old that fetch is (run `git fetch` to compare).

## Timers

Timers run as systemd user units on Linux and as launchd agents on macOS; pass `--timers` to enable them.

On WSL2 with systemd off (the default on older installs) the user units cannot run: enable systemd in `/etc/wsl.conf` (`[boot]` `systemd=true`, then `wsl --shutdown`), or run the same jobs from cron (`crontab -e`, calling `~/lonca/bin/ai-cleanup`, `lane-watch` and `kanzo-sync` on their intervals).

- `--timers` enables cleanup and lane monitoring for registered projects, board sync for their Kanzo slugs, and backups.
- Worktree and temp cleanup runs every 6 hours. A separate 15-minute timer measures the Go build cache and triggers a trim when the allocated size exceeds `go_cache_max_gb` (default 50 GiB, 0 disables it).
- The folder is `gocache` from the config if set, else `go env GOCACHE` (the timer has none of your shell exports, so use `go env -w` or the config).
- Without a working `hc`, the temp sweep is skipped because live lanes' temp dirs are unknown.
- The monthly maintenance card requires its configured project to be registered. A read lane on a temp copy counts as the registered project its marker names.
- If you already installed timers, run `~/lonca/install.sh --yes --timers` once after updating to install the new cache, health and `.lonca` backup jobs.
- `--timers --memory-review` also reviews recent owner messages from registered projects. It uses your Claude plan.

### Go build cache

- The trim evicts the least recently used entries first: entries unused for 24 hours (`go_cache_floor_hours`) down to 80% of the cap. If those cannot bring the cache under its cap, it evicts younger entries too, only down to the cap and never one used in the last 2 hours (`go_cache_safe_floor_hours`), so the cap is a soft target.
- A running build opens cache entries long after it looked them up: keep the safe floor above your longest `go` command. Go records a use at most once an hour, so the trim adds that hour to both values.
- Cache checks share a separate cache lock. The 6-hour worktree and temp sweep can run while a cache trim is in progress. Cache-only ticks add a cleanup log line when they trim or encounter a scan or trim error.
- An over-cap cache with no removable entries past the safe floor is logged at most once an hour, and the same scan or removal error at most once a day.
- To preview the cache check by itself, run `ai-cleanup --go-cache-only --dry-run`.

### Memory and session index

With `--timers`, `ai-memory-commit` commits changes in `~/ai-memory` hourly. If deja is available, `deja-index` indexes machine-wide session history every 30 minutes. Project policy limits which sessions an agent can recall at read time.

## Health check

The 15-minute health timer logs a sample to `~/.local/state/lonca/health.log`. `lonca doctor` displays the same live metrics. A metric must breach its limit for two consecutive samples before the timer sends a machine FYI. Two consecutive healthy readings re-arm that metric. Failed notices retry after 30, 60, then 120 minutes while the metric is still breached.

- Linux alerts use the 60-second averages for memory and I/O PSI, available RAM, swap use, disk use and btrfs space. Defaults require substantial stalls (20% memory `some` or 10% `full`, 30% I/O `some` or 15% `full`) or low headroom (available RAM below 10%, swap or disk at 90%, or btrfs unallocated space below `min_unallocated_gb` together with metadata usage over 90%).
- Load per CPU, Docker container count and age, and suspected orphan browser and MCP processes are informational.
- macOS checks estimated RAM headroom, swap and disk space. It displays sampled disk transaction latency, including external disks. Set `health_io_ms` above zero to enable latency alerts.
- All probes are read-only and mark unavailable measurements. Set limits and sample counts in `~/.config/lonca/config.toml` (see `lonca-config --help`).

## Worktree cleanup

Run `ai-cleanup --dry-run` to preview linked worktree cleanup for registered repositories, including worktrees created outside `lane`.

Worktree discovery requires Git 2.36 or newer. It keeps primary, dirty, locked, recently changed and in-use worktrees, and skips repositories whose primary checkout cannot be verified.

A full cleanup over a registered project adds one line on a live run to `~/.local/state/lonca/cleanup.log`: time, items removed, the Go build cache size (before and after when measured, or the reason it was skipped), warnings and errors. Cache-only runs log trims, errors, and up to one line per hour when the age floor blocks a trim. The longer log in `~/.cache/ai-runs/setup/cleanup.log` lists individual actions; both keep their last 500 lines.

`worktree_age_hours` in the Lonca config sets the minimum idle age (24 hours by default). A clean checkout is eligible when its commit is included in a merged PR confirmed by `gh`, is merged into the remote base by ancestry when there is no PR state, matches its remote branch tip, or is detached at a commit contained in a remote branch.

An open PR is eligible when its branch matches the remote tip and the checkout passes the same local-data check.

Cleanup keeps ignored `.env*`, `*.db`, `*.sqlite*`, `*.pem` and `*.key` paths anywhere, and other ignored files outside `node_modules`, `dist`, `build`, `.next`, `target`, `__pycache__`, `.venv`, `coverage`, `.cache` and `.turbo`.

The shared check also allows Lonca's worktree owner record, the exact configuration paths provisioned by `lonca init` or copied by `lane`, and cache directories under `.codex` and `.omp`. It still protects local data inside those caches.

A confirmed merged PR can also retire a local branch created by the recorded lane. When the process scan is unavailable (including on macOS), cleanup keeps the worktree and reports why.

Git removes each deleted worktree's metadata. Cleanup preserves the records of missing checkouts and logs prunable entries once.

### Lane records

A lane's record (`<report>.lane.json` in its run folder, with its registration and watch state) goes in the same `ai-cleanup` run, a day after the lane ended: its PR merged or was closed, or it never had one; its worktree, temp folder and terminal are gone; and it was closed, wrote its report, or its lead was told that it stopped. A checker's copy goes with its lane.

A record stays while the lane has an open PR, is paused and can be resumed, still has a task or containers to settle, or wrote a digest item you have not seen, and also when `gh`, `hc`, Docker or the digest cannot be read. Reports stay until their run folder has been unused for 30 days. `lonca cleanup-merged` removes no records.

Every record is archived before it is removed, also when its whole run folder goes: one line in `<project root>/.lonca/lanes-archive/<YYYY-MM>.jsonl` with the lane's name, branch, brief, report, removal time, the record exactly as it was and its watch state. `lonca-backup` copies it with the rest of `.lonca`. When the archive cannot be written, or Git would show it, the record stays and the cleanup log says why. Nothing removes old archive files.

```sh
lanes --archived              # this project's archived lanes, newest first
lanes --archived coupon 2026  # only those with every word
lanes --restore coupon-focus  # put one record back; also by its id or its report's path
```

Restoring is for the lead or the owner. It brings back the record, its registration and its watch state, not the worktree, branch or report. It refuses when a lane of that name has a record now. `ai-cleanup` leaves a restored record alone for a day and then judges it again. The archive keeps its line.

### Merged PRs right away

`lonca cleanup-merged [--dry-run] [dir]` runs the same checks for the worktrees of merged PRs now (merged, clean including untracked files, nothing running, no live terminal), without waiting for the idle age.

Of the lanes it removes it also clears their containers, lane branch, temp folder and check copies; it touches nothing of a lane it keeps and does no network, temp, run or Go cache sweep. A folder that is not a registered project is an error.

## Disk space on Btrfs

`lane` also checks the filesystems holding its temp dir and worktrees when `btrfs` is installed. It refuses to start if either has less than `min_unallocated_gb` (20 GiB by default, 0 disables the check) and more than 90% of its metadata space is used. `lonca status` and `ai-cleanup` give the same warning.

Reading usage needs no root access. If usage is unavailable, `lane` can still check free space with `min_free_gb`.

The warning gives a filtered balance command to run as root. [btrfsmaintenance](https://github.com/kdave/btrfsmaintenance) can schedule filtered balances.

## Claude's plugin records

Claude Code keeps a record per folder a plugin is installed in (`~/.claude/plugins/installed_plugins.json`, read at every start) and never drops one when the folder goes. Every Lonca command that removes a worktree drops that worktree's records.

`lonca prune-plugins [--dry-run]` does it once for every folder that no longer exists, in every project, and keeps the old file beside it (`installed_plugins.json.lonca-<time>.bak`; put it back to undo).

A folder on a drive that is not mounted looks gone too: mount it first. The edit takes Claude's own lock and replaces the file in one step.

Plugin versions in the cache that no record names any more are Claude's to delete: it marks them at its next start and removes them 14 days later.
