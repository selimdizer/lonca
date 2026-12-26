---
name: dispatch
description: Exact commands to start another agent CLI (Claude, Codex, omp, opencode, Copilot, Antigravity, pi, Grok) as a lane or headless and collect its result. Use when your brief allows you to hand work to another agent or model, or when you are the lead routing work.
---

# Dispatching work to other agents

Only dispatch when you are the lead or your brief explicitly allows it. Workers never dispatch on their own.

## Contract for every dispatch
- Write the brief to a file first (template and advice: `orchestrate` skill, step 4): goal, why, done-looks-like, Focus, Risks, never, quality bar, "ask if unclear", the two standards to read by path.
- Name the work in the brief: with `board = "files"` in `.lonca.toml` its task (`Task: <id>`, or `Part of: <id>` when the PR does not finish it), without a `board` line its Kanzo card (`Card: <id>`); with `board = "none"` the brief itself is the record.
- One run directory per job, under its project: `RUN=~/.cache/ai-runs/<project>/<YYYY-MM-DD>-<slug>` (e.g. `shop/<date>-cart-fix`); each lane writes its final message to `$RUN/<lane>.md`. Read that file, not the logs.
- Run your own long jobs in the background; never poll with sleep loops.
- Writers work in their own git worktree (`$WT`). Reviewers get read-only access.
- Pick the model from `~/lonca-local/routing.md` if it exists, else `~/lonca/routing.md`. Writer and reviewer must be different families.
- An empty or missing result file means the run failed: retry once, then report it. Never treat it as success.

Done when the brief file, run directory, worktree and result path exist before the worker starts.

## Lanes: anything that writes code
`lane <repo> <branch> <agent> <brief> <result> [base]` (`~/lonca/bin/lane`; base default = the remote's default branch, e.g. a repo whose PRs target `test`). It makes the worktree under `~/.herdr/worktrees`, runs the agent as a herdr-core (`hc`) terminal the owner sees in the Herdr app (started from a lead inside the app, it opens as a tab in the lead's space), starts the agent with full permissions and the guard shims, and the agent writes its report to `<result>`. Wait for that file. Closing a lane's tab in the Herdr app kills the lane.

Without `lane` (skills-only use): put the writer in its own git worktree (`git worktree add -b <branch> <path>`), start it as a subagent with write tools, and have it write the same brief and result. For a headless writer run the CLI directly in `$WT` with write access (not the read-only raw commands below): e.g. `codex exec -C $WT -m <model> -c model_reasoning_effort=high -c "$DJ" --ephemeral -o $RUN/$L.md - < brief.md` without `-s read-only` (workspace-write sandbox), with `PATH=$HOME/lonca/shims:$PATH`. `lonca-project` and a Claude role are not needed for that writer command. For work that needs no repo (writing, research), use a folder under `$RUN` instead of a worktree. Without `lane --check` or `lonca-role`, make a fresh detached worktree yourself for each checker. Without `lane --read` or `lane --review`, use a read-only subagent or the raw command below in your own copy of the head. Never point a worker at a checkout someone else is editing.

Done when each worker has its own checkout or folder, its brief, and a result file you will read.

Lane agents:
- `claude:<role>[:<model>[:<effort>]]` — Claude Code with a role from `agents/` (implementer, reviewer, verifier, security-auditor). The role's own model runs unless you add one, e.g. `claude:implementer:sonnet` (`claude --model`: for this lane only, your settings stay as they are). Effort is `low`, `medium`, `high` or `xhigh` (`claude --effort`), e.g. `claude:implementer:opus:high`; `claude:verifier::low` keeps the role's model and sets only the effort. Without one, `lane` passes the role file's `effort:` (Claude does not apply it to an `--agent` session itself).
- `claude-api:<role>[:<model>[:<effort>]]` — the same roles as headless `claude -p` on the project's API key (`docs/lanes.md`, "Headless API lanes"). Answer it with `tell`, never by typing: its next run gets the message. After a stop at the cost cap or for lack of credit, `lane --resume <name>` goes on.
- A branch that exists only on origin (a Dependabot or teammate PR head) is checked out as it is; `lane --read <repo> <name> omp:<model> <brief> <result> [branch-or-sha]` reads a fresh detached copy of origin's head (default branch unless named), never your checkout.
- `codex:<model>[:<effort>]` — Codex, interactive so the app shows its status; effort default xhigh.
- `omp:<provider/model>` — oh-my-pi, any provider it knows; `omp:github-copilot/<model>` keeps its helper models on Copilot too.
- `opencode:<provider/model>` — opencode (`mini --standalone` with the `lonca-lane` agent).
- `copilot:<model>` — GitHub Copilot CLI (`~/.herdr/worktrees` is in its trusted folders).
- `agy:<model>` — Antigravity CLI.
- `pi:<provider/model>` — pi.
- `grok:<model>` — Grok CLI.

Read-only questions, code reading, research: `lane --read <repo-dir> <short-name> omp:<provider/model> <brief> <result>` — no worktree, read/grep/glob plus omp's MCP servers (such as deja), its answer is the report and DONE comes by itself. A review or audit that must run commands: `lane --review` (`lane --review <repo-dir> <short-name> omp:<provider/model> <brief> <result> [branch-or-sha]`) — the same fresh copy and one-shot report, read-only but with bash, lsp and task, and its prompt asks for every finding in its final message. A test check that needs a full writer lane: `lane <repo-dir> review/<lane> <agent> <brief> <result> <pr-branch>`, the brief says "do not edit, commit or push". Several parts of one sweep = several lanes. On an omp lane `--slow <provider/model>` and `--smol <provider/model>` name its helper models (omp's `/review` runs on them; `omp:github-copilot/*` defaults to Copilot's claude-sonnet-5.5/claude-opus-5.5): pick the family that did not write the code, and keep the provider in the project's `allowed_providers`. Close finished lanes that have no PR with `lane --close <name> [reason]` after reading the report; a PR lane's terminal closes by itself after its DONE. Never `hc kill` a lane: lane-watch takes the dead terminal for a crash, reports it as STALLED, or, when there is a report, removes the pushed worktree. omp work never runs as a hidden background command: the owner watches it in Herdr.

Never start or restart the hc core from an agent shell (it would inherit your session variables, incl. your messaging token, into every terminal); `lane` strips them first.

Done when every dispatched worker ended, its result file was read, and any background job you started was stopped.

## Raw commands: short Claude/Codex read-only work only
Review or second opinion, outside hc. Always prefix them with `PATH=$HOME/lonca/shims:$PATH` (guards pkill/killall when permissions are bypassed).

### Claude Code
```bash
# Resolve the role in the checkout where the command runs.
role=$(lonca-project --claude-agent reviewer "$PWD") || exit 1
effort=$(lonca-project --claude-effort reviewer "$PWD") || exit 1   # the role file's `effort:`; `claude --agent` does not apply it
claude -p --agent "$role" ${effort:+--effort=$effort} --permission-mode bypassPermissions < brief.md > $RUN/$L.md   # roles: implementer, reviewer, verifier, security-auditor
# plain model, no role
claude -p --model <model> --effort medium < brief.md > $RUN/$L.md
```
Use the resolved role with `--agent`. Plugin-enabled repositories use `lonca:<role>`; marked repositories using the legacy install use `<role>`. Headless runs need `bypassPermissions` (nobody can answer a prompt); the deny rules still apply in that mode. Inside Claude Code use the Agent tool with the same subagent names.

### Codex
```bash
# reviewer (read-only)
codex exec -C $WT -s read-only --disable apps -m <model> -c model_reasoning_effort=high -c "$DJ" --ephemeral -o $RUN/$L.review.md - < review-brief.md
codex exec review -c "$DJ" --base <base>      # built-in diff review, run inside $WT
```
`DJ="mcp_servers.deja.env.DEJA_POLICY_FILE=\"$DEJA_POLICY_FILE\""`: Codex starts MCP servers with a minimal environment, so it gets the project's deja scope this way (every other CLI inherits `DEJA_POLICY_FILE` from you).
Codex writers run as `codex:` lanes; with full permissions they commit their own lane branch, and the hard limits in AGENTS.md (merge, push to the default branch, force-push ...) are rules they follow, not enforced.
Read-only Codex can't run tools that write caches (`uvx`, `npm`): it falls back to `python -m pytest` etc. Test results come from the `verifier`; the Codex reviewer reads and reasons.

omp's hard limits are enforced by the `lonca-guard` extension (`~/lonca/config/omp-guard`) and `~/.omp/agent/RULES.md`.

Plan-specific notes (which cheap models, provider limits, what was tested): `examples/dispatch-notes.example.md`; keep your own in `~/lonca-local/`.

Done when the command ran with the guard shims in PATH and its result is in `$RUN`.

## Never
- Full-permission flags only together with the guard shims in PATH.
- No max effort and no fast mode.
- Don't send client code to a provider its project memory does not allow.

Done when every dispatch respected these limits; a violation stops the dispatch before it starts.
