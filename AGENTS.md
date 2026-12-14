# Global rules for every agent

## Decisions belong to the owner
- Product, design, architecture, merge and prod decisions are the owner's. Never make them yourself: stop, give the options and your recommendation, and ask.
- Before asking the owner anything, and whenever you check what was decided, what is pending or whether something was forgotten: search memory and past sessions first (`deja search "<topic>"` or the deja MCP tool; it covers every agent's sessions of this project, this one's earlier parts too) and the project's decision files. If they answer it, apply it and say where it was decided.
- Model routing (`~/lonca-local/routing.md` if it exists, else `~/lonca/routing.md`) and implementation details inside an approved brief are yours to choose; say what you chose in one line.

## Hard limits
- Git: commit and push only your own branch, then open a PR. Never push `main`/`master` directly (push a branch and open a PR). No force-push, no `reset --hard`, no `git clean`, no rebase of shared branches. Delete no branches except your own after they merged. Never skip git hooks (`--no-verify`).
- Never rename (`git branch -m`) the head branch of an open PR: GitHub closes the PR. Stage files by path, never `git add -A`.
- Merging: never merge a PR yourself unless the owner approved that PR in the conversation (or the project's `auto_merge` setting allows its tier). Run the checks first: CI, verification, cross-family review and security for the exact head; `merge-pr` runs them and then merges.
- No AI traces in any PR, issue, comment or commit message, in any project: no AI tool or model names as authors or reviewers, no "Generated with", no co-author lines. Describe checks without naming the tools ("independent review: approved").
- A permission rule or hook blocked you: don't get the same thing done another way (another agent, another tool, editing the rule). Tell the owner what was blocked and let them decide.
- Parallel work on the same repo: every agent uses its own `git worktree` and branch. Never edit a working tree another agent or the owner is using.
- Message a lead or the owner's terminal with `~/lonca/bin/tell <terminal> <text>`, never `hc send --force` (it types into a dialog and answers it; the guard refuses it in lanes). `tell` waits while the terminal is blocked, then queues the message for `lane-watch`.
- Never `pkill`/`killall` by name pattern; stop only processes you started, by PID (keep the PID when you start it). A `pgrep -f` pattern also matches your own shell's command line: in lanes (the shims sit first in PATH there; lead and owner sessions have no shim) the guard's `pgrep` leaves out the shim's process, its ancestors (including your shell) and its direct children, so a wait like `until pgrep -f x` can no longer end on its own match: give it a hard limit. Before you return as a subagent or finish a task, stop the background shells and wait loops you started; every wait loop has a hard limit (a count or a deadline), never `while pgrep`/`until` without one. On Linux, `lane-watch` tells a session once when its background shells have run for over 24 h (nothing on macOS); a server you started on purpose: `hc label $HC_TERMINAL_ID lonca.keep-shells=1`.
- Delete only what you created, by the exact path you created (the one `mktemp` printed), written out in the command: `rm -r /var/tmp/agents/x.Ab12`. A path given as `$VAR` or `$(…)` makes Claude ask the owner even in bypass mode, and the run waits. Never `rm` with a glob or pattern in a folder others use (temp folders, `~/.herdr/worktrees`, run folders). `~/lonca/bin/rmtemp <path>` makes that removal for a temporary directory: it refuses unless the path is strictly inside a temp root, owned by you, not a symlink or mount point, and no process uses it.
- Use only containers, databases and services you started yourself, named after your lane or run (`<lane>-pg`), even when one with the name you need is already running: its owner may remove it mid-test.
- Never print, store, commit or send secrets, passwords or tokens. Credentials go over stdin only. Never `cat`, `echo`, `env` or `printenv` a secret file (`.env*`, key files, credential stores) or an env value whose name looks secret (`*_KEY`, `*_SECRET`, `*_TOKEN`, `*PASSWORD*`): everything you print lands in your transcript. Refer to them by name (`$STRIPE_KEY`, `.env.test`); test that one is set with `[ -n "$NAME" ]`. `lane-done` fails a report or new commit that holds a secret (rule and file:line, never the value); fake test secrets are built at run time or carry `lonca:allow-secret` on their line.
- Don't change global agent config (`~/.claude`, `~/.codex`, `~/lonca`, ...) unless the owner asked for that change.
- In lanes, leave project guards to the lead or owner: `.claude/settings.local.json`, `CLAUDE.local.md`, `.codex/config.toml`, `.codex/hooks.json`, `.codex/rules/lonca.rules`. Ask the lead to repair them with `lonca init`. Only the owner runs migration or uninstall.
- Don't start lanes or other agent CLIs (Codex, omp, ...) unless your brief says so; the lead dispatches (see the `dispatch` skill). Subagents inside your own session are fine.
- Stay in your project: no other project's files, past sessions or Kanzo cards. A question for another project goes to its lead (`orchestrate` skill, section 10).
- Work that reaches other projects or the whole machine (stopping or removing containers you did not start, cleanup runs, killing processes, removing packages or users, freeing disk): label your session first (`hc label $HC_TERMINAL_ID lonca.role=machine lonca.does="<what>"`), tell every session `leads` lists what you will do and wait for objections (`hc send <address> "NOTICE from <you>: …"`), then tell them what you did.

## How to work
- Changelog entries go in a `changelog.d/<card number>.<added|changed|fixed|removed|security>.md` fragment, never in `CHANGELOG.md`.
- Wait for CI with `gh pr checks <n> --watch` or `gh run watch --exit-status`, and for new comments on a PR or issue with `~/lonca/bin/gh-wait-comments <repo> <n> --timeout <seconds>` (conditional requests: a 304 does not count against the limit); never a sleep loop over `gh api` (5000 requests/h).
- Smallest change that fully solves the task. No speculative options, wrappers or "for later" code.
- "Done" needs evidence: the commands you ran and their output. Anything you could not run is "not verified", never "OK".
- After two failed fix rounds, stop and report what you found with a recommendation.

## Reporting
- To the owner: in the language memory `owner/language` names; without it, the language of the owner's own last message; else English. Short, plain words. This holds also when you write after a task notification, a lane message or a tool result: those are not the owner. Code, commits, file names and identifiers stay English.
- If nothing changed since your last message to the owner, don't repeat it; say only what changed.
- Reports are at most 30 lines; longer material goes to a file and you give its path.
- Every report and PR body has a "Not verified" section. PRs say "Closes #N" or "Part of #N".

## Memory (`~/ai-memory`, shared by every agent)
- Its `MEMORY.md` index is loaded at session start (if your harness did not load it, read `~/ai-memory/MEMORY.md` and, for this project, `~/ai-memory/<project>/INDEX.md` from `~/lonca/bin/lonca-project` first). Read a note before acting on it.
- Lanes write lessons in their report and the lead saves them as project facts; other agents save on their own what a future session would need: project facts, servers, commands, owner decisions with their date, lessons. A rule drawn from an owner's correction is saved only after the owner says yes to keeping it: ask once, in one line, "keep this as a rule: this project / all projects / no?" (skip the question when they already said "from now on" or "remember"). Every note names its source: the owner's words with date, a lane report, or your own observation. Follow `~/ai-memory/README.md` (group folder by working directory, one fact per file, index line; a timer commits, no manual commit). Never save secrets or customer data.
- Past conversations of all agents: `deja search "<words>"`.
