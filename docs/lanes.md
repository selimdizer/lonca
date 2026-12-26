# Lanes

[← README](../README.md) · How a lane starts, reports, pauses, resumes and is cleaned up.

## Start a lane

- `lane` gives the agent up to 90 s after readiness to confirm it read the brief, reuses a verified, clean checkout of the same branch, including older lane checkouts.
- New folder names include a fingerprint of the repo and branch so branches such as `feat/demo` and `feat-demo` can run side by side.
- `lane` refuses to start with less than `min_free_gb` (default 20) of free disk.
- A read lane that fails says so in its DONE; the brief may set a report length other than 30 lines.

- A lane (project, repo and branch) has one registry record.
- A start on a branch whose earlier lane has ended moves the old record aside (`<result>.superseded-*.json`; its run id stays with the surviving record so cleanup still finds its containers); while that lane's terminal runs, or when hc does not answer, the start refuses.
- A name already used by another repo or project gets the hashed name.
- `lane --close`, `--pause` and `tell --fix` also accept the live terminal's address, or a run's lane id, in place of an ambiguous name; `--resume` takes the name or the lane id.

Lanes start from a fresh `origin/<branch>` (by default the remote's default branch, `origin/HEAD`), so a repository needs an `origin` remote with that branch: `git remote add origin <url> && git fetch origin`. Without one `lane` stops and says so.

`lane --browser` gives the Claude lane that needs one a chrome-devtools browser.

If Claude's global trust file contains invalid JSON or project data, `lane` names the file and stops before opening the terminal.

## Lane agents

`claude:<role>[:<model>[:<effort>]]` (effort: low, medium, high or xhigh, default the role file's `effort:`; `claude:verifier::low` keeps the role's model; `lonca-role`, which `lane --check` prints, and Herdr's "start a lead" also start at the role file's `effort:`), `codex:<model>[:<effort>]`, `omp:<provider/model>`, `opencode:<provider/model>`, `copilot:<model>`, `agy:<model>` (Antigravity), `pi:<provider/model>`, `grok:<model>`. Crush and Amp take no starting prompt, so they get the rules and skills but don't run lanes.

A Claude lane records its effort at launch. A plain `lane --resume` reuses that choice even after the role changes. A handoff with `--agent` resolves effort again. Use only one `effort:` key per role.

### Headless API lanes

`claude-api:<role>[:<model>[:<effort>]]` runs `claude -p` on the project's own API key instead of a subscription, with a cost cap. Not yet tested against the live API; `lane-api-livetest` (below) is that test.

1. Name the key's variable in `.lonca.toml`: `api_key_env = "SHOP_KEY"`. `api_max_usd` (default 5) and `api_max_turns` (default 200) cap each run, `api_max_usd_lane` (default four times `api_max_usd`) all runs of one lane together.
2. Put the key in `~/.config/lonca/secrets/<project>.env` (`<project>` is the marker's `name`) as one line, `SHOP_KEY=<key>`. The folder needs mode 700 and the file mode 600; a link is refused. The name picks the key, so the project must be set up with `lonca init` and be the only one with that name: a cloned repo cannot name itself into another project's key.
3. Start it like any lane: `lane <repo> feat/x claude-api:implementer <brief> <result>`. `lane --read` takes it too (`Read`, `Grep` and `Glob` only), `lane --review` does not. A checker runs on the key with `lonca-role --api`.

How it differs from a `claude:` lane:

- Nobody can type to it, and its terminal shows nothing until the run ends; the stream is in `api-stream.jsonl` in the lane's temp folder.
- Every end of a run pauses the lane with its session. A message (`tell <lane> "<text>"`) or `lane --resume` starts the next run in that session, with a new cap for the run. A message sent during a run waits for its end. `lane --pause` refuses a running one; `lane --close` stops it for good.
- A stop (cost cap, turn cap, no credit, a failure) reaches the lead as one message with the reason. After the cap or a top-up, `lane --resume <name>` goes on.
- A lane that has spent its `api_max_usd_lane` starts no run until you raise it in `.lonca.toml`; a message to it is refused with that reason. A run that was killed before it said what it cost counts with its full cap.

What keeps the key and your accounts apart:

- Claude gets the key only through its `apiKeyHelper` setting, which reads the file when Claude needs it. The key is in no command line and no environment variable, and it is cut out of everything Lonca writes about the run.
- Every other Anthropic credential variable is taken away, another endpoint or provider (`ANTHROPIC_BASE_URL`, Bedrock, Vertex, Foundry) stops the start, and settings files cannot put either back. The first event of the run must say that the key came from `apiKeyHelper`; otherwise the run is killed at once.
- The run looks for logins in an empty folder of its own (`~/.config/lonca/secrets/claude-api`), so it never renews or changes the subscription login in `~/.claude` that `lonca account` manages. Its sessions are written, like any lane's, in the config folder of the account that is active when it starts, and a resume stays in that folder. MCP servers you signed in to with OAuth are signed out in it.
- The agent runs as you, so it can read the key file. This is a guard, not a boundary: set a spending limit on the key.

`~/lonca/bin/lane-api-livetest` is the test against the live API. It costs a few cents on your key, so only you run it: it starts one small lane, then searches for the key in its logs, the environments of the Bash tool and a hook, and Claude's whole config folder of the account it ran in, and prints PASS or FAIL. Run it without a key file and it says which one to make.

### Read and review lanes

`lane --read` runs an omp agent on a fresh detached copy of origin's head with `read`, `grep` and `glob` only (no shell); `lane --review` is the same copy and one-shot report with `bash`, `lsp` and `task` too, for a review that has to run git or the tests, and its prompt asks for every finding in its final message.

Both accept an optional branch or sha.

`--review` needs a Git repository (there is no copy to review in place, so a plain folder is refused). Its lane environment blocks pushes to `origin` (`GIT_CONFIG_*` gives `remote.origin.pushurl` a value that fails, without touching the project's own config), a pre-push hook in the lane's temp folder (`core.hooksPath` through the same variables) refuses every push, an explicit URL too (`git push --no-verify` or `git -c core.hooksPath=` skips it; it also replaces the project's own hooks in that lane), and `gh` in a review lane is `config/review-lane/gh`, which passes read subcommands only (`pr view|diff|list|checks|status`, `issue view|list|status`, `repo view`, `run`/`release view|list`, `auth status` without flags, and `api` with only `--jq`, `--paginate`, `--slurp`, `--cache`, `--template`, plus `-f/-F` for a GraphQL query) and refuses everything else, flag clusters, `-X`, `--input` and `-H` included.

A shell can still call the real `gh` by its full path and write inside its copy: this is a guard, not a boundary.

On an omp lane, `--slow <provider/model>` and `--smol <provider/model>` set omp's helper models (its `/review` runs on them): the launch plan decides each one (named and allowed; the lane's own model in a restricting project; the Copilot Claude defaults elsewhere on `omp:github-copilot/*`), stores the plan in the lane record before the start and confirms it once the agent is ready (read and review lanes included).

An empty helper in a stored plan means "the default" (omp's own on a non-Copilot lane) and is never refilled from an older record; only a record from before plans existed falls back to its own helper fields.

On `lane --resume` they may come before or after `--agent`; a plain resume starts the same helpers, a same-provider handoff inherits them, a cross-provider handoff decides anew, and a retry after a failed launch reads the stored plan.

A review lane needs `lonca init` like a writer lane (it has a shell inside the project); a `--read` lane does not (read/grep/glob only).

## Messages and reports

- A lane reports back with `DONE: <outcome>` or asks `QUESTION: …` through `tell` (never `hc send --force`: a lead in a dialog is waited for, and one that is merely working for up to a minute so the message lands when it is idle, then the message is queued and `lane-watch` delivers it; `tell --list` shows what waits or could not be delivered), and `lane-watch` tells the lead when one goes quiet (it never closes an idle lane that still runs a process, container or terminal of its own; jobs started with `systemd-run --user` are not seen).

- A lane ends with `lane-done`, which checks its report against git before the lead sees DONE (where the lane made commits, HEAD is named in the report and matches the pushed branch unless the brief says `Push: no`; an unreachable remote is warned about).
- It checks cited logs, the PR body for home paths, and the lane's own changes for scratch files, secrets, home paths and files outside the brief's `Paths:`; `lane-watch` runs the same check, as a `CHECK: … (backstop …)` line through `tell`, once per report nobody checked, only for a lane that is still open and unmerged, inactive, and whose report is newer than its last fix round (not for lanes started before `lane-done`); a cited relative log is looked for in the worktree, the run folder and the lane temp.
- `lane-done --round <result> <fix-file>` marks a fix round: the next DONE says when no commit followed.

## Checkers

- `lane --check <lane|pr> <verifier|reviewer|security-auditor>` gives a checker its own detached worktree at the PR's pushed head, owned by the lane (removed with it, and only while no process uses it), so checkers never share the lane's worktree; it also prints the command (`lonca-role <role> <brief-file>`) that runs a headless checker from there: the plugin's roles are visible only from the project's folders, so `lonca-role` refuses from a scratch folder.

## A finished lane closes its terminal

- A finished lane closes its terminal by itself: once its DONE passed the check and was delivered to the lead (a queued one has not been), and its agent is idle with nothing of its own running, the terminal goes.
- The worktree, branch, record, session and report stay as they are until the PR is merged.
- A QUESTION, an outcome that starts with BLOCKED, a failed check, uncommitted changes, unpushed commits, or a message, a fix round or text typed into its terminal after the DONE keeps it open; `lane-watch` then pauses it by the idle rule below. Text typed but not sent is not seen.
- This covers agents whose session can be resumed (Claude, Codex, omp). `close_done_lanes = false` in `.lonca.toml` turns it off.
- Any later message brings the lane back: `tell <lane> <text>` and `tell --fix <lane> <fix-file>` (also with the closed terminal's address, and for a queued message) resume it with the recorded agent and effort, give it the message as its first prompt and print `resumed lane <lane>`.
- Only the lead or the owner can do that, from inside the lane's project: a message from a lane or from another project to a closed lane fails. When the resume fails, the send fails with the reason. `hc send` cannot do this: it reports that there is no such terminal.

## Close a lane by hand

- The lead ends a lane on purpose with `lane --close <name> [reason]`: it is never reported as stalled, its terminal and work stop, and its worktree is removed unless it holds uncommitted changes or unpushed commits.

## Pause and resume

- An idle lane costs memory (a Claude lane is ~450 MB in 5 processes), so `lane-watch` also pauses a lane that wrote its report and whose agent sat idle for `pause_idle_min` (config.toml, default 15; 0 = off): `lane --pause <name>` (also by hand) stops its agent but keeps the worktree, branch, temp folder and record and stores the session id (Claude: set at start; Codex and omp: found by the worktree).
- It is not reported as stalled, and `ai-cleanup` frees its worktree only after its PR is merged; `lanes` shows it as `paused`. It is never paused while it runs a process, container or terminal of its own.
- `lane --resume <name> [<fix-file>]` starts the same session again in the same worktree as a new terminal with the same name and gives it the fix request as the CLI's first prompt (never typed into a box that may not take text yet), and marks the fix round itself when the fix file has numbered items (`lanes` shows the lane as `working` until a newer report lands; the idle-pause clock starts at the resume; `tell --fix <lane> <fix-file>` does the same for a live or closed lane; `lane-done --round` is for the lead and refused inside a lane); an agent that cannot resume (or whose session was not found) starts a new session with the brief, the last report and the commits as context, and says so.
- When the worktree is gone it is made again at the same path, from the local or the pushed branch, whichever is ahead (not with `--agent`); when the two have diverged, with neither, or without the lane's temp folder, the resume fails.
- After a reboot on Linux, if Herdr restores a lane as a bare shell, run `lane --resume <name>` directly. Lonca checks that the shell has no children and the lane has no other work, then replaces the shell and resumes the session. This recovery needs `/proc` and is unavailable on macOS.
- `lane-watch` tells the lead once about a pause of its own (`paused <lane>: lane --resume <lane> <fix-file>`), not about a lane closed after its DONE. `lane --resume` clears the paused mark only when the agent reports ready; if the CLI ends at once (a stale session) it starts a new session, and one that runs but stays silent stays paused.
- A pause that stopped halfway, or a paused mark on an agent that runs again, is finished or taken back by `lane-watch`; the agent is stopped only while idle.
- A lane that has reported never loses work to a pause, but a second `lane` on a paused lane's branch is refused.
- Without `/proc` (macOS) a pause by hand works with a note that the lane's own jobs were not checked, and `lane-watch` never pauses a lane that did not send its DONE.
- A Claude lane that did closes when `ps` shows nothing below its agent's tool shells (a job detached with `nohup … &` is not seen); a Codex or omp lane stays open, and `lane-watch.log` says why.
- Start a lane only with `lane`: under `nohup`, `&` or `setsid` it leaves Herdr, the owner cannot watch it, and nothing tracks its terminal.

### Continue on another agent

When a lane's agent cannot go on (quota, credit, account switch, provider down), `lane --resume <name> --agent <other-agent> [<fix-file>]` starts the same worktree and branch again on another agent as a new session.

It gets a handoff file (the brief and last report paths, the branch's commits, the diff stat, uncommitted files and the tail of the old agent's transcript, redacted with the secret scanner; the tail exists only for Claude, Codex and omp lanes, for any other old agent the file says no session log was found) and the lane record keeps the history (`handoffs`: old agent, new agent, when, why).

A paused, stuck or gone lane works; an agent that is still working is refused, and so is one blocked on a prompt (answer it first). Every refusal the record can predict (browser lane to a non-Claude agent, missing brief, worktree or temp folder, unknown Claude role) comes before anything is stopped.

`lonca doctor` lists the provider logins (`claude auth status`, `codex login status`, the omp provider config) and the last limit notice `lane-watch` recorded per provider; none of these spends quota.

## Quiet and stuck lanes

`lane` writes an ignored `.lonca-lane-owner.json` with the lane name, lead terminal and run directory.

Cleanup identifies worktrees missing this file in its log. `lanes --mine` hides gone lanes, and `lanes --mine --all` shows them.

`lane-watch` sends one STALLED notice per cause and closes dead read-only omp and Codex lanes on a later run once it can verify that their work has stopped.

A finished read lane that wrote a report can close its terminal even where process scanning is unavailable. Its checkout and temp folder are kept in that case.

`lane-watch` also tells the lead once per episode (`STUCK:`) when a live lane is stuck, from structured signals, never from screen text:

- hc status `blocked` (a permission prompt or dialog; one redacted line of the screen goes along; `hc read` shows the rest);
- a provider limit or overload in the agent's own session log (Claude: the transcript entry marked `isApiErrorMessage`; Codex: `rate_limit_reached_type` set in the rollout's `token_count` (a window at 100% alone is not counted: the agent may keep working), or a failed `task_complete` whose error reports a provider limit or overload; omp: a session message with `stopReason: error` and status 402/429 or wording about a provider limit or overload; the provider's own message is quoted; it ends when the agent produces output again, and no log says whether a harness retries);
- `gh` showing the lane's PR CONFLICTING, or UNKNOWN with no checks, for 5+ minutes while the lane is idle or blocked;
- a third round with a NEEDS_WORK verdict in the verify/review files (repeated finding: change approach).

The notice comes on a following run (the timer runs every 10 min, so 10-20 min after a PR goes bad).

- When process scanning is unavailable, `lane --close`, `merge-pr`, and `lane-watch` keep the temp folder.
- `lane-watch` can remove the finished terminal of a read lane that reported.
- If a read lane's temporary copy no longer resolves to its registered project, the lead gets an `UNWATCHED:` notice.
- If the registered project's marker is unreadable, the watcher logs the lane as unwatched and waits for a verified lead.

If a lane record is malformed, `lanes`, the watcher, cleanup and Kanzo sync can still process the other records. Registered records missing required fields produce one warning per file in each process.

## Worktrees and temp folders

- Without `/proc` (macOS) the busy check uses `lsof`, and keeps the folder when that is missing.
- `merge-pr` keeps a merged lane's worktree while a process still uses it (reported; `ai-cleanup` removes it later).
- The same cleanup follows a merge (`merge-pr`) and a lane whose terminal ended by itself (`lane-watch`; without a report, only a run after it told the lead).
- The temp folder goes when no process uses it. Containers and volumes go only once the worktree is gone: a kept worktree keeps them.
- All worktree removal paths check for ignored local data before discarding a checkout.

The timers that sweep old worktrees are in [Maintenance](maintenance.md#worktree-cleanup).

## Containers and volumes

- Each lane launch gets its own ID, retained on resume, so same-named runs have separate processes and containers.
- Compose stacks get the project name `lonca-run-<id>` unless the lane names its project (`-p`, `--project-name`, `COMPOSE_PROJECT_NAME` or the compose file's `name:`): that name is kept, and the shim records it as the run's under `~/.local/state/lonca/compose-projects`.
- A `lonca-run-<id>` stack is removed with its volumes and networks when the run is closed.
- For a name the lane picked, only the exact containers that appeared during the lane's own `compose up`, `run` or `create` calls (listed before and after each call, also when it fails) are removed, plus the volumes and networks that one of those containers uses (a volume by name and CreatedAt, so one recreated under the same name stays, a network by id), and a container whose project folder is outside the lane's worktree or temp folder is kept: what the project already held, what a user adds later, and a stack a lane merely reuses are never removed.
- Volume removal is inspect-then-remove (Docker has no conditional delete), so a volume recreated under the same name in the instant between the two is still removed.
- A lane's `up` that recreates a container of a user's stack in the same folder replaces it, and closing the lane removes the replacement.
- Each stack is cleaned on the Docker daemon (context or host) its calls used, recorded with it; if that daemon cannot be reached at cleanup the record stays and is reported (it expires after 14 days).
- A recorded container without a project folder label is never removed.
- A record that still lists something nothing can remove expires after 14 days.
- A Compose stack is tracked when `docker compose config` works. For `lonca-run-<id>` stacks on another daemon, the shim writes a daemon note under `~/.local/state/lonca/compose-targets`. For lane-named stacks, the daemon is stored with the container IDs. Labelled `docker run` containers are discovered on the default daemon.
- The Compose records identify the daemon (the context or host, and `--config`/`DOCKER_CONFIG`, as Docker resolves them: flags, then `DOCKER_CONTEXT`, then `DOCKER_HOST`, then the current context).
- Without `python3` (macOS may lack it) the record times have one-second resolution, so two calls in the same second tie.
- A call's record is lost if the shim is killed with SIGKILL during the call (a compose file `name:` equal to the folder's own name is not told from the default); a volume is matched only by that project label, so one with an explicit `name:` that the lane's stack created goes too, even if you use it elsewhere.
- Plain `docker run` containers started in the lane are labelled and removed, but their named volumes stay; anything started without Lonca's `docker` shim is not tracked. Lanes started before per-launch IDs (name-only `lonca-lane-<name>`) get no records for their own project names.
- `ai-cleanup` also lists Docker networks unused for the temp age (48 h) or more and not created by a Lonca lane run (report only, never removes them), because each takes one of Docker's few address pools.
- When an older lane resumes, it gets an ID for the resources it creates from then on.
- Closing and cleanup list name-only legacy Docker resources for manual cleanup.
