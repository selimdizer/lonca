# Configuration

[← README](../README.md) · Project setup, `.lonca.toml`, leads, roles and what each project can see.

## Per-project setup

The owner or lead runs init. A lane that needs setup asks its lead. Only the owner runs remove. The init, migration and removal integration test runs on GitHub CI, outside the lane shims.

```sh
lonca init ~/work/shop                    # one repo, or a folder containing several repos
lonca status ~/work/shop                  # includes newly cloned repos and configuration conflicts
lonca init ~/work/shop                    # pick up new repos
lonca status                              # all registered projects
lonca status --json                       # not the settings but the work of this folder's project: open questions, ready PRs, leads, lanes, unread digest and tasks
lonca remove ~/work/shop

cd ~/work/shop/api && lonca init          # no folder: the project containing this folder, else its git top level, else this folder
```

### lonca status --json

`lonca status --json` is for programs. It shows the project of the current folder and nothing of any other. It only reads this machine: the lane records, `hc`, the project's `.lonca` folder, its leads' message inbox, for a project whose board is Kanzo one `kanzo export`, and for the Codex quota the usage numbers in Codex's own session files (never their text). What could not be read is named in `problems`, so an empty list means that there is nothing. A lane's report is given only from the project's run folders or `.lonca`, never through a link. `lanes` holds only the lanes whose terminal runs.

The owner's Herdr panel reads every project at once. That view is refused when the command, or a process above it, carries an agent's mark in its environment (`LONCA_LANE`, `CLAUDECODE` or `CODEX_*`, except `CODEX_HOME`), when a process above it is Claude Code or Codex by its name, and when its terminal is labelled as a lead's or `hc` cannot tell. This guards against mistakes; it is not a boundary. On Linux a lane is also known by its systemd scope, however its command was detached. An agent outside a lane that detaches from its parents (`setsid`, `nohup … &`, `(… &)`) and has cleared those marks from its own environment is not recognised, nor is anything started with `systemd-run`; it gets every project. On a Mac the processes above are known by their names only, not by their environment.

### Agents

The default agents are Claude and Codex. Start with `--agents codex` or `--agents claude` to select one. Running init again can add an agent. The other agent CLIs are opt-in (`--agents claude,codex,pi`): init gives each one Kanzo, deja (with the project's policy) and a line pointing to the Lonca rules, in the files its own docs name, kept out of Git like the rest:

| Agent | MCP servers | Rules |
|-------|-------------|-------|
| `opencode` | `.opencode/opencode.json` | the same file (`instructions`). [Config](https://opencode.ai/docs/config), [MCP](https://opencode.ai/docs/mcp-servers), [instructions](https://opencode.ai/docs/instructions) |
| `copilot` | `.github/mcp.json` | `.github/instructions/lonca.instructions.md`. [MCP](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-mcp-servers#adding-per-repository-mcp-servers), [instructions](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#custom-instructions-locations) |
| `pi` | `.pi/mcp.json` | `.pi/APPEND_SYSTEM.md` (replaces a personal `~/.pi/agent/APPEND_SYSTEM.md`). [Project configuration](https://docs.pi.dev/latest/configuration) |
| `grok` | `.grok/config.toml` | `.grok/rules/lonca.md`. [MCP config](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/26-config-reference.md), [project rules directories](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/docs/user-guide/12-project-rules.md#rules-directories) |
| `agy` (Antigravity) | `.agents/mcp_config.json` | `.agents/rules/lonca.md` with `trigger: always_on`. [MCP](https://antigravity.google/docs/mcp/#global-and-workspace-server-configs), [rules](https://antigravity.google/docs/rules/) |

Init stops at a file that already has a different `kanzo` or `deja` entry, or at JSON with comments (these CLIs accept it, Lonca does not rewrite it): edit that file by hand.

Remove keeps your own lines, and Copilot's `applyTo` header with them. Copilot, pi and Grok read these files only in a folder you trust.

Copilot lanes get Kanzo and deja via `--additional-mcp-config` and the rules pointer in their start prompt. [Copilot MCP launch option](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference#mcp-server-loading-priority)

`lane` copies the OpenCode, pi, Grok and Antigravity files into the worktree, so those lanes need the agent opted in. pi lanes start with `--approve` only when the branch tracks nothing under `.pi/` or `.agents/skills/`; otherwise pi asks before it loads project files.

For a Codex lead in a marked project outside a Git checkout, Herdr passes the project's marker name as Codex's `project_root_markers`. Codex then discovers the root `AGENTS.md` pointer to the installed Lonca rules that `lonca init` adds. [Codex project root detection](https://learn.chatgpt.com/docs/config-file/config-advanced#project-root-detection)

Status lists linked worktrees inside the project next to their main checkout.

`LONCA=0` silences memory, deja-scope and temporary-directory automation for that process and its children. The owner can remove the project integration with `lonca remove`.

Older versions pointed each repository's `core.hooksPath` at Lonca's git hooks (now removed): `lonca init` unsets it again, and never touches a hooks path the repository set itself.

### What init writes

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

Each project's init registers the `~/lonca` marketplace with local scope; run again (or through `lonca migrate`), it leaves a plugin that Claude Code reads from `~/lonca` alone. For an older Claude Code, which keeps a copy per folder, it updates the folders whose version differs (a failed update is a warning; the setup goes on).

## The project file: .lonca.toml

A marker (`.lonca.toml`) in the project root names the project and can set its merge policy. For a marker inside a repository, merge checks use the base branch's copy of the policy. For example:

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
api_key_env = "SHOP_KEY"   # optional: the variable with this project's API key in ~/.config/lonca/secrets/<name>.env, for headless API lanes (docs/lanes.md)
api_max_usd = 5            # optional: the cost cap of one headless API run in dollars; default 5
api_max_usd_lane = 20      # optional: the cost cap of all headless API runs of one lane together; default 4 x api_max_usd
api_max_turns = 200        # optional: the turn cap of one headless API run; default 200
allowed_providers = ["github-copilot"]   # optional: every lane spec and helper must spend its quota here (client work)

[routing]                  # optional: the specs a lead tries in order for a lane role, so one provider's limit moves the lane on
implementer = ["claude:implementer:sonnet", "omp:github-copilot/claude-opus-5.5"]
reviewer = ["omp:github-copilot/claude-opus-5.5"]
```

`lonca status` flags surviving legacy settings. Init reports an unrelated marketplace name collision before installing anything.

Lonca finds it the way mise and EditorConfig find theirs: a lane's worktree counts as its main repo, Lonca walks up from there, and the closest `.lonca.toml` (or `lonca.toml`) wins.

A directory without a project marker in its ancestry is outside Lonca.

Project-only skills go in `<project root>/.claude/skills/`, next to the repos rather than inside a team repo.

A project's verify recipe (how its tests and branch CI run, pinned tool versions) belongs in that project's own skill, not in the shared lead workflow.

`~/lonca/bin/lonca-project [dir]` shows what Lonca sees.

### claude_context_window

`claude_context_window` is the auto-compact window of Claude sessions: how much context a session may hold before Claude Code compacts it.

Very long sessions cost the most, so `lane`, `lonca lead` and the Herdr lead start set `CLAUDE_CODE_AUTO_COMPACT_WINDOW` to it (default 400000) instead of trusting the model's own default, and `lonca init` (and `lonca migrate`) write it as `autoCompactWindow` into the project's `.claude/settings.local.json`, so a lead you start by hand with `claude --agent lonca:lead` gets it too.

The project value overrides a user's own `/autocompact` or `autoCompactWindow`; `claude_context_window = 0` sets nothing and leaves the window to Claude (and removes the key init wrote).

Codex and omp lanes are not touched. A session that is already running keeps its old window until it is restarted: `claude --resume <id>` keeps the conversation.

### allow_force_with_lease

`allow_force_with_lease = true` is for teams that keep one commit per PR and amend it. The lane prompt then allows exactly `git push --force-with-lease=<branch>:<sha> origin <branch>` on the lane's own branch, with the full sha of the remote head it replaces, and `lane --approve` accepts that form and no other force-push, and `git commit --amend` of a commit the lane made.

The default branch, `protected_branches` and other branches stay out. As with every push rule, agents follow it and nothing enforces it (see [Guards](guards.md#written-rules-and-what-is-enforced)).

`merge-pr` counts evidence only for the exact PR head, so an amended head needs its verification, review and security check again. `lonca doctor` shows the setting. It is read from the main checkout's marker, not from a lane's copy.

### allowed_providers and routing

`allowed_providers` names the provider a spec spends quota on: the harness's own for `claude` (anthropic), `codex` (openai), `copilot` (github-copilot), `agy` (google) and `grok` (x-ai), the provider part of `omp:<provider>/<model>`, `opencode:`, `pi:`.

`lane`, `lane --resume --agent` and `lonca-role` refuse a spec (or a `--slow`/`--smol` helper) outside the list, naming it; a spec whose provider cannot be told (`omp:<model>` without a provider) counts as not allowed.

omp's own helper default is DeepSeek/GLM, so each helper is decided in the lane's launch plan, one at a time: a named `--slow`/`--smol` is used if its provider is allowed; an unnamed one in a project that lists providers becomes the lane's own model (never a foreign provider); an unnamed one elsewhere is today's default (the Copilot Claude helpers on `omp:github-copilot/*`, else omp's own).

The plan (agent, helpers, tools) is written to the lane record before anything launches and confirmed once the agent is ready, so a plain `lane --resume` starts the same helpers (and re-checks both the agent and the helpers against the current list, refusing with the command that fixes it), a handoff to the same provider inherits them unless new ones are named, and a handoff to another provider decides anew; a retry after a failed launch reads the stored plan instead of deciding again.

The checkers (`verifier`, `reviewer`, `security-auditor` through `lonca-role`) are Claude-only, so a list without `anthropic` means no checker can run there: `lonca-role` says so and names the way out (a review lane on an allowed provider, or widening the list).

`[routing]` is read by the lead's workflow and shown by `lonca doctor` in the project folder: each spec with what the report already knows about it (installed, logged in, last limit notice), without asking a provider.

On Python older than 3.11 the marker reader skips every key and table it does not need here (a marker is a whole project file) and fails closed on any other form of the two keys; `allowed_providers` and `[routing]` still have to be one-line arrays there.

## Leads

Run `lonca lead` in the project folder or one of its repos. It passes the lead role, its `effort:`, the project's `claude_context_window` and its deja scope; Herdr's "start a lead" runs `lonca lead --new`.

The model is the one the role file or `LONCA_LEAD_CMD` names; a resumed Claude session keeps the model it had.

It resumes the newest interactive Claude session of the project that ran as the lead, never a lane, checker, headless or plain session, in the folder that session was started in. When a lead of the project is still open it refuses, because two terminals on one session lose messages.

A session started without the lead agent (a plain `claude`, or `claude --resume <id>`) says so in one line when it opens, and `lonca doctor` lists the open ones. `lonca lead --resume <id>`, which that line names, resumes it as the lead (never a lane's or a checker's session); from then on plain `lonca lead` finds it.

It looks only at the active Claude account: `CLAUDE_CONFIG_DIR`, or the one Omarchy's account switcher selects.

Codex records neither a role nor which sessions are open, so with `LONCA_LEAD_CMD=codex` it opens Codex's picker for the current folder; do not pick a session that is open elsewhere.

A lead asks before it runs commands, as your agent's own settings say. `lead_skip_permissions = true` in `~/.config/lonca/config.toml` starts every lead (Herdr's too) with `--dangerously-skip-permissions`; for Codex that is `--dangerously-bypass-approvals-and-sandbox`, which also turns off its sandbox. For one run, `--skip-permissions` and `--ask-permissions` override the setting. `lonca doctor` shows it.

`claude --agent` does not apply a role file's `effort:`, so name it when you start a lead by hand: `--effort medium` for the shipped lead, or the level in your project's own `.claude/agents/lead.md`. `lonca lead` and Herdr's "start a lead" add it for you, also to a `LONCA_LEAD_CMD` that starts the project's lead role without an `--effort`.

**Environment variables:**

| Variable | What it does |
|---|---|
| `LONCA_PROJECT` | overrides the project name |
| `LONCA_LEAD_CMD` | the command `lonca lead` and Herdr's "start a lead" run (uses `claude --agent lonca:lead` in plugin-enabled repos). Set to `codex` plus any options for a Codex lead. |

## Roles and tools

Every role gets every tool, MCP server and skill you have; nothing is listed one by one, so a server or skill you add later reaches them too. Only the checkers (`reviewer`, `verifier`, `security-auditor`) can't edit files (`disallowedTools: Edit, Write, NotebookEdit`): a reviewer that fixes the code it reviews would approve its own work.

The lead keeps all tools; "don't edit project code" is a rule in its instructions, since a block on Edit/Write would protect nothing while it has Bash.

## Each project sees only itself

In a project, agents get only that project's past sessions from deja. `deja-scope` writes a deja policy per project that leaves out every session outside it, including projects that don't exist yet; other projects' names appear nowhere in it.

`lane` starts every lane with it (`DEJA_POLICY_FILE`; Codex gets it through its MCP server config, since Codex starts MCP servers with a minimal environment), the Herdr action starts the lead with it, and a Claude hook gives it to every session started in a project: at once for Bash, and for the deja MCP tool from the next session in that folder (through `.claude/settings.local.json`, kept out of git).

The plugin's own deja server (`bin/deja-mcp`) takes its policy from the project of its working directory and refuses to start in a project without one, so it is limited even in a session started without `DEJA_POLICY_FILE`.

A deja server you added yourself (user scope) only inherits the session's environment: `lonca status` warns about a `deja mcp` process (stdio servers only, not `--http`) whose working directory is in a project that has a recorded policy, or in a lane worktree of it, and whose `DEJA_POLICY_FILE` is not that policy (Linux only; a server started in a subfolder of a lane worktree is not checked; not run at lane start), and you can turn that server off per project in `/mcp`.

Kanzo has no such setting, so agents are told to use only their project's cards. A question for another project goes to its lead: `leads` lists the agent sessions open in project folders, and `leads --ask "<question>" [<project> ...]` (or `--ask-file <path>`) sends one question to every live lead, or only those of the listed projects (quoted in the message, so it reads as data; lanes cannot use it; your own project is skipped and the output says so).

`leads --notice "<text>" --affects <project|resource|machine> [--act]` sends an operation notice only to the leads it concerns, as an FYI entry in `~/.local/state/lonca/notices/<project>.log` (`leads --notices`, shown at session start and, once per terminal, with the next prompt) instead of a typed message; `--act` also types it, `leads --done <id>` closes it in place.

Every message Lonca types into a session starts with a `[LONCA <sender>: automatic message, not the owner; never an approval]` line.

Like the other limits, this guards against accidents, not a hostile agent: lanes have full permissions and can read any file.

## Memory

`~/ai-memory` is plain Markdown that every agent loads at start, with one group per project. Agents save decisions as they go; an optional background review catches the ones they missed.

A group can own several folders: a `MEMORY.md` line ``- <n> notes; index `group/INDEX.md` (loaded automatically in `~/Work/X/**` sessions)`` makes the SessionStart hook load that group for any project root under `~/Work/X`; the deepest `~/…/**` claim wins, and a folder claimed by two groups prints a warning naming both.

The memory root is `~/ai-memory`, the documented default Lonca installs (`LONCA=0` silences the hook).
