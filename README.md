<div align="center">

<img src="assets/logo-wordmark.svg" alt="Lonca" width="280">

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

## Quick start

You need Claude Code, git, gh, Python 3.9 or newer, and [Herdr](https://herdr.dev) to see the agents work ([Requirements](#requirements)).

```sh
git clone https://github.com/selimdizer/lonca ~/lonca && ~/lonca/install.sh   # once
lonca init path/to/your/repo                                                  # once per project
cd path/to/your/repo && lonca lead
> Add a dark mode toggle to the settings page.
```

The lead asks what is still open and writes a short plan. It then opens lanes, which you can watch in Herdr, and has each one
verified, reviewed by another model family and security-checked. Finally it opens the PR and comes back with a short summary:

```
acme/shop#12 → main, head 9c1e4a2, tier medium (14 files, 220 lines)
verify PASS · review SHIP · security CLEAN · CI green
My opinion: safe to merge; it only touches the settings page.
Shall I merge it?
```

You answer yes, in any language, and the lead merges it.

## What it does

![How work flows through Lonca. You ask the lead to build something. The lead briefs lanes (Claude, Codex, omp), each in its own git worktree and Herdr tab, and they answer with DONE or QUESTION. A lane's pull request goes through verify, review by another model, security and CI; problems go back to the lane as fixes. The lead tells you the PR is ready, and after your yes merge-pr checks again and merges.](docs/diagrams/lonca-flow.svg)

<details>
<summary>The same as text</summary>

```
you (usta)      "build X"  →  lead
lead (kalfa)    plan → split → route → brief  →  lanes
lanes (çırak)   Claude: UI work | Codex: backend | omp: cheap reading
                each in its own worktree, visible as a Herdr tab
                DONE / QUESTION  →  lead;  PR  →  checks
checks          verify ✔ review ✔ security ✔ CI ✔  (problems go back to the lane)
lead            "PR #12 is ready"  →  you
you             "yes": your approval of that PR  →  merge-pr
```

</details>

In an Ottoman craft guild (*lonca*) there were three ranks and one rule:

| Rank | In the guild | In Lonca |
|---|---|---|
| 🧔 **Usta** (master) | sets the standard, signs off the work | **you**: product, design, merge and prod decisions are yours |
| 🧑‍🔧 **Kalfa** (journeyman) | runs the workshop, splits the work, inspects it | **the lead**: plans, picks a model per task, briefs, verifies, reports. It does not write code |
| 🧒 **Çırak** (apprentice) | works at their own bench | **lanes**: one agent each, in its own git worktree and branch, in a terminal you can watch |

**The rule:** nothing leaves the shop without inspection. A PR merges only after verification, a review by a *different*
model family, a security pass and green CI, and only with your approval (or the project's `auto_merge` tier).

> [!IMPORTANT]
> Lanes run with full permissions as your user and can read any file. The rule above is written in `AGENTS.md`, which agents
> follow; it is not enforced. The same goes for pushing to `main`, force-pushing, deleting branches and skipping hooks.
> See [Guards, not boundaries](#guards-not-boundaries).

## Everyday use

### The lead

```sh
lonca lead          # resume the project's last lead session, or start one
lonca lead --new    # always start one
lonca lead --pick   # choose from the resume picker
lonca lead --resume <id>  # make a session started with plain `claude` the lead
```

By hand, a new lead is `claude --agent lonca:lead --effort medium`. A lead asks before it runs commands, as your agent's own
settings say; `lead_skip_permissions = true` changes that. More: [Leads](docs/configuration.md#leads).

### Lanes

You talk to the lead, and the lead starts the lanes. Each one is a [Herdr](https://herdr.dev) terminal you can open and type in.

- A lane reports with `DONE: <outcome>` or asks with `QUESTION: …`. `lane-watch` tells the lead when one goes quiet or gets stuck.
- After its DONE a lane closes its terminal by itself. The worktree and branch stay until the PR is merged, and a message brings the lane back.
- An idle lane is paused to save memory, and resumed where it was. When its provider hits a limit, another agent can take over the same branch.

```sh
lanes                            # every open lane: agent, state, card, report
tell <lane> "<message>"          # write to a lane, also a closed one
lane --close <lane> [reason]     # end it; uncommitted or unpushed work is kept
lane --resume <lane> [fix-file]  # go on, with --agent <other-agent> on another one
lane --follow-up <lane> <brief> <result>  # after the merge: new work on a new branch, same session
```

More: [Lanes](docs/lanes.md).

### Merging

`merge-pr` checks CI and the stored results for the exact PR head, then merges. A script reads the diff and sets the risk:
docs and tests are low; auth, payments, migrations, CI and dependencies are high; the rest is medium. You choose per project which tiers
merge without asking (`auto_merge`: off, low, medium or all); the default is that every PR waits for your yes.

- `merge-pr --hold "<reason>"` pauses merges for the project, `merge-pr --unhold` resumes them.
- `wait_for_ci = false` merges as soon as the evidence is ready, without waiting for the whole CI.
- `gh-wait-comments <repo> <number>` waits for comments on a PR without spending the GitHub API limit.

More: [Merging](docs/merging.md).

### What the owner has not heard yet

Lanes report while you are away. The lead collects results, findings and changes, and starts its next reply to you with a
"While you were away" box. Urgent things go to chat at once.

```sh
lonca digest          # what is new, and the open questions
lonca digest --all    # every item ever: "what were the results of the load test?"
```

More: [the digest](docs/messages.md#what-the-owner-has-not-heard-yet).

### What wakes a lead

Every message makes a lead re-read its whole context, so notes that ask for nothing wait in its inbox (`lonca inbox`).
`lonca stats leads` shows turns and cost per day. More: [What wakes a lead](docs/messages.md#what-wakes-a-lead).

### Tasks as Markdown files

`lonca tasks` keeps a project's work list in `<project root>/.lonca/tasks/`, one Markdown file per task. With `board = "files"` in
`.lonca.toml`, tasks move by themselves: *doing* when a lane starts, *waiting* when it asks, *review* when its PR opens, *done* when it merges.

```sh
lonca tasks                                              # open tasks
lonca tasks add "Coupon field loses focus" --priority P3 # prints its id, e.g. shop#45
lonca tasks set shop#45 done --note "dropped: the field is gone"
```

Without that setting `lonca tasks add` is refused, and the board is [Kanzo](https://github.com/emanuele-em/kanzo), whose cards move to *doing*, *review* and *done* the same way.
Kanzo support will be removed: Markdown tasks then become the default. To switch a project now, and back: [Switch a project](docs/tasks.md#switch-a-project-from-kanzo).
More, with backups: [Tasks and the board](docs/tasks.md).

### Pages: reports you open in a browser

`lonca page` turns an agent's Markdown into a report you look at: tables you can sort, screenshots, sections that fold, light and
dark. It is one file in the project, and nothing is uploaded.

```sh
lonca page new load-test --body-file report.md   # <project root>/.lonca/pages/load-test.html
lonca page list                                  # the project's pages, newest first
lonca page open load-test                        # or a file; the lead or you, not a lane
```

When the agents run on another computer, set `page_viewer` so that `open` shows the page on yours. More: [Pages](docs/pages.md).

### A drawing canvas for you and the agents

A local [Excalidraw](https://excalidraw.com) canvas that agents draw on and that you edit in the browser at the same time. It is
opt-in per project, needs Node.js 20 or newer, and nothing leaves your machine. Lanes need no setup: each one draws on a canvas of its
own.

```sh
lonca excalidraw enable        # in the project folder; the lead or owner. disable turns it off and keeps the drawings
lonca excalidraw open          # starts the canvas and prints its address: treat it as a password
lonca excalidraw save flow     # docs/diagrams/flow.excalidraw to edit later, flow.svg for GitHub
```

More: [the canvas](docs/excalidraw.md).

### Several Claude and Codex accounts

Sign in to each of your subscriptions once. When one reaches its usage limit, Lonca moves work to the next account and the stopped
sessions go on. An account whose sign-in has ended is passed over, and you are told how to sign in again. This is on by default; `account_auto_switch = false` in `~/.config/lonca/config.toml` turns it off. It works on
Linux and macOS.

```sh
lonca account add claude <name>    # sign in once more; the login you have becomes "main"
lonca account list                 # the accounts, which one is in use, and which are at their limit
lonca account use claude <name>    # switch by hand; leads and lanes that stopped at a usage limit go on
lonca account pin claude <name>    # in a project's folder: it runs on this account only, or on a list: <name>,<name>
```

A pinned project never leaves its accounts, also at a limit, and a prompt on another account is stopped. If other projects use the account
too, `pin` asks you to sign in once more. `lonca account unpin claude` undoes it.

The same commands take `codex`. A running Codex cannot change its account, so at a limit Lonca pauses the lane and resumes its session on the
next account. A Codex you started yourself is told the command to go on with.

Using several subscriptions of your own to get past a limit is a grey area in Anthropic's terms. That decision is yours.
More, with removing an account, pinned projects and Omarchy: [Accounts](docs/accounts.md).

### Questions for the owner

Every decision a lead asks you stays in `<project root>/.lonca/questions.md` until it is answered. The file is the only copy: never
`git clean -x` a project root without keeping `.lonca/`.

```sh
lonca questions                  # open questions of this project, oldest first
lonca questions answer Q-4 "A"   # your words, recorded by the lead
```

More: [Questions](docs/messages.md#questions-for-the-owner).

### Memory

`~/ai-memory` is plain Markdown that every agent loads at start, with one group per project. Agents save decisions as they go.
More: [Memory](docs/configuration.md#memory).

### Folded messages and themes

In a Claude Code session, Lonca's automatic messages show as one line each, marked "automatic · not the owner". What needs someone is
filled red or yellow. Click one to open it, or press `ctrl+o` for all. `/theme` lists **Lonca dark** and **Lonca light**.
More: [Folded messages](docs/messages.md#folded-messages-and-themes).

## Requirements

| Tool | Used for | If it's missing |
|---|---|---|
| Claude Code, git, gh, Python ≥ 3.9 (standard library only; macOS ships it) | everything | required |
| [Herdr](https://herdr.dev) + herdr-core (`hc`) | visible lanes and their messages | `lane` refuses to start: no hidden agents, by design |
| Other agent CLIs, any you like: Codex, omp, OpenCode, Antigravity, Copilot CLI, Amp, Grok, Crush, pi | lanes on other model families (cross-family review needs at least one) | everything runs on Claude |
| [Kanzo](https://github.com/emanuele-em/kanzo) | the board | card steps are skipped |
| [deja](https://github.com/vshulcz/deja-vu) | search across past sessions | the lead asks you instead |
| semgrep, gitleaks, govulncheck | the security check's scanners | the check lists them under "Not verified" |

A repository needs an `origin` remote with its default branch, because lanes start from a fresh `origin/<branch>`:
`git remote add origin <url> && git fetch origin`. Lonca runs on Linux, macOS and WSL2; WSL2 needs
[systemd or cron](docs/maintenance.md#timers) for the timers.

## Install

```sh
git clone https://github.com/selimdizer/lonca ~/lonca
~/lonca/install.sh
```

From inside Herdr you can instead run `herdr plugin install selimdizer/lonca` and open the **Lonca: set up** pane.

The installer links the commands in `~/.local/bin` and creates `~/ai-memory` from a template on first install. Then run
`lonca init <folder>` in your shell, or tell your lead **“set this up for Lonca.”** The bundled `lonca` skill walks through agent
selection and reports which guards are active. Outside a project, a plain terminal session starts without Lonca; opened from Herdr,
such a folder shows a setup hint when the session starts.

| Option | What it adds |
|---|---|
| `--timers` | cleanup, lane monitoring, board sync, health checks and backups, as systemd user units or launchd agents. Run `~/lonca/install.sh --yes --timers` again after an update |
| `--timers --memory-review` | a review of your recent messages for decisions worth saving; it uses your Claude plan |
| `--sui` | the Sui version selector and Move LSP launcher. In an initialized project, `claude plugin install move-lsp@lonca --scope local` adds the language server |

Timers, disk space and cleanup: [Maintenance](docs/maintenance.md).

### Migrate an existing installation

If you installed Lonca before it was set up per project, preview the change with `lonca migrate --dry-run`, then run `lonca migrate`.
Details: [Migration](docs/migration.md).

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

## Configuration

### Per-project setup

```sh
lonca init ~/work/shop      # one repo, or a folder containing several repos; again to pick up new repos
lonca status ~/work/shop    # what is active, new repos and conflicts; without a folder: every project
lonca status --json         # for programs: this folder's project, its questions, PRs, lanes and tasks
lonca remove ~/work/shop    # restore the project's own settings
```

The default agents are Claude and Codex; `--agents claude,codex,pi` adds others. The first Claude session in a project asks to allow
an external import: answer yes, or the project gets no Lonca rules. For Codex, trust the project and review the hooks in `/hooks`.

A `.lonca.toml` in the project root names the project and sets its policy. Every key is optional:

```toml
name = "shop"        # memory group and board; default: the folder's name
auto_merge = "low"   # merge PRs up to this tier without asking: off | low | medium | all
board = "files"      # the work list is `lonca tasks`; default: Kanzo
wait_for_ci = false  # needed to merge at all in a repo without CI checks
```

`lonca status --json` keeps to one project to prevent mistakes; it is [not a boundary](docs/configuration.md#lonca-status---json).
All keys, agent files, roles and project isolation: [Configuration](docs/configuration.md).

### Where things are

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
| Projects pinned to an account | `~/.config/lonca/accounts.json`, written by `lonca account pin` |

### Commands

`lonca <command> --help` explains the `lonca` commands. For the others, the usage is at the top of the script in `~/lonca/bin/`.

| Command | What it does |
|---|---|
| `lonca lead`, `init`, `status`, `remove`, `migrate` | start a lead; set up, inspect and undo a project |
| `lonca questions`, `digest`, `tasks`, `inbox`, `stats leads`, `page`, `excalidraw`, `account` | what a lead and you keep track of ([Everyday use](#everyday-use)) |
| `lonca doctor` | a read-only check of the installation, with one fix line per problem |
| `lonca cleanup-merged`, `lonca prune-plugins`, `ai-cleanup` | [clean up](docs/maintenance.md#worktree-cleanup) worktrees, temp folders and plugin records |
| `lonca redact` | [remove a secret](docs/guards.md#secrets-in-lane-reports-and-diffs) from a report or transcript |
| `lane`, `lanes`, `tell`, `lane-done`, `lonca-role` | [start, list, message and check lanes](docs/lanes.md) |
| `leads` | list the open leads, or [ask and notify them](docs/configuration.md#each-project-sees-only-itself) |
| `merge-pr`, `merge-evidence`, `gh-wait-comments` | [merge](docs/merging.md) |
| `~/lonca/bin/test-slot` | [take turns](#test-slots-and-shared-resources) with heavy suites |

## Test slots and shared resources

Heavy suites wait for a free slot and enough CPU and memory, so several lanes do not overload the machine:

```sh
~/lonca/bin/test-slot -- <command>                     # a long suite: two at a time by default
~/lonca/bin/test-slot --class short -- <command>       # a suite of a few minutes
~/lonca/bin/test-slot --resource <name> -- <command>   # exclusive use of a shared resource, such as a test deployment
```

If the wait times out, the command never starts, the output has a `NOT RUN` line and the exit code is 75.
Limits, fairness and resource locks: [Test slots](docs/test-slots.md).

## Lane permission prompts

A lane runs with full permissions, but Claude Code still asks about some calls. The lead can answer such a prompt once with
`lane --approve <lane>`: only for files inside the lane's worktree, the project's test, build and lint commands, and Git on the lane's
own branch. **What this guards:** mistakes and ordinary agent errors, not a lane that forges its own state.
`lane_approve = false` turns it off. The full list: [Lane permission prompts](docs/guards.md#lane-permission-prompts).

## Guards, not boundaries

Lanes run as your user without a sandbox, so every guard stops a mistake or an ordinary agent error, not a lane that sets out to get
around it. Few things are enforced: no `pkill`/`killall`, no `lonca init` inside a lane, no `lonca remove/migrate` or uninstall in any agent's session, lane labels on containers.
The rest are written rules. Each guard and how it is bypassed: [Guards](docs/guards.md). What counts as a security issue: [SECURITY.md](SECURITY.md).

## Lane environment

Each shell call of an agent may be a fresh shell, so tests can fall back to a shared service on localhost. Give lanes safe values in `.lonca.toml`:

```toml
[lane.env]
DATABASE_URL = "postgres://lane:lane@db.invalid:5432/none"   # .invalid never resolves
```

Don't put credentials there. A lane sets its own values once by appending an `export` line to `$LONCA_LANE_ENV`.
More: [Lane environment](docs/guards.md#lane-environment).

### Secrets in lane reports and diffs

`lane-done` scans a lane's report and new commits for secrets and names the file, line and rule, never the value. When one got through,
`lonca redact <file> <rule|all>` removes it; rotate the secret anyway. Rules, your own secrets and known limits:
[Secrets](docs/guards.md#secrets-in-lane-reports-and-diffs).

## Herdr plugin

`herdr-plugin.toml` adds three entries, all in the Herdr TUI:

- **Lonca: start a lead here** opens a new tab running the lead in the focused folder.
- **Lonca: lanes** is a popup listing every lane with its agent, state, card and report.
- **Lonca: set up** runs the installer.

## Panel in the Herdr app

The Herdr desktop app (0.1.21 or later) can keep a Lonca panel on its right side: what waits for you, the lanes and tasks of every
project, new digest items, quotas and the state of the machine. It shows and opens; the one thing it changes is that you can drop a
question. It cannot answer, merge or start anything.
It shows **every** project on your machines, so think of that before you share your screen.

Install it on the computer where the app runs, with the app open:

```sh
# Lonca on this computer
git -C ~/lonca fetch -q && git -C ~/lonca show origin/main:herdr/panel.sh | sh -s -- install
# or Lonca on a server
ssh server 'cd lonca && git fetch -q && git show origin/main:herdr/panel.sh' | sh -s -- install server
# optional; lonca-light for the light appearance
herdr-app do app.theme '{"name":"lonca-dark"}'
```

The same line updates it, and with `remove` in place of `install` (or of `install server`) removes it. More: [Panel](docs/panel.md).

## Troubleshooting

Run `lonca doctor` first, also after an upgrade: it changes nothing and prints one fix line per problem.

| Problem | What to do |
|---|---|
| `lane` stops because there is no `origin` | add the remote and fetch it ([Requirements](#requirements)) |
| `lane` refuses for disk space | free some, or change `min_free_gb`; on Btrfs see [Disk space](docs/maintenance.md#disk-space-on-btrfs) |
| A lane is stuck on a limit or a provider is down | `lane --resume <lane> --agent <other-agent>` ([more](docs/lanes.md#continue-on-another-agent)) |
| Lanes are bare shells after a reboot (Linux) | `lane --resume <lane>` |
| Old worktrees pile up | `ai-cleanup --dry-run`, or `lonca cleanup-merged` for merged PRs ([more](docs/maintenance.md#worktree-cleanup)) |
| An agent answers as if it had no Lonca rules | `lonca status <folder>`; in Claude, allow the external import; in Codex, trust the project |

## Uninstall

```sh
~/lonca/install.sh --uninstall
```

Run it in your own terminal (over ssh with `ssh -t`), not in an agent's session, and type `uninstall` when it asks.
This stops accidents, and lanes, Claude Code and Codex that run it from their session. It cannot stop an agent that detaches, opens a terminal of its own and types
the word itself; only a sandbox would, and Lonca runs agents without one. Details: [Guards](docs/guards.md#guards-not-boundaries).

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
default in `~/.config/lonca/config.toml`), and the rest take one word in chat.

**Do I need every tool?** No: see [Requirements](#requirements). Herdr is the only one lanes insist on, because you can't
stop an agent you can't see.

## Contributing

Issues and PRs are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Report security issues privately: [SECURITY.md](SECURITY.md).

CI runs the full suite on Ubuntu for every pull request. A second Ubuntu job runs part of it on Python 3.9, the oldest supported version (the TOML fallbacks).

## License

MIT © 2026 Ahmet Selim Dizer. Vendored skills keep their own licences (MIT, CC-BY-SA-4.0): see [`skills/VENDOR.md`](skills/VENDOR.md). The standards and workflow ideas adapted from [ozstack](https://github.com/selimozten/ozstack) are MIT (copyright Selim Özten).
