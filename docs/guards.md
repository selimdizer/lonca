# Guards and prompts

[← README](../README.md) · What Lonca enforces, what is only a written rule, and how each guard can be bypassed.

## Written rules and what is enforced

Pushing to the default branch, force-pushes, branch deletes, skipped hooks, merging without your approval and AI traces (no AI tool or model names, co-author lines or "Generated with" lines in PRs, issues, comments or commits) are rules in `AGENTS.md` that agents follow, not enforced.

Still enforced: no `pkill`/`killall` (in lanes `pgrep` never lists your own shell), on Linux a note in your session when a background shell of it has run for over 24 h (label `lonca.keep-shells` silences it), no `lonca init` inside a lane and no `lonca remove/migrate` in any agent's session, lane labels on containers. An agent that deliberately calls the real binary or escapes the lane check is out of scope for a security report; [SECURITY.md](../SECURITY.md) says what is in scope.

## Guards, not boundaries

Lanes run as your user without a sandbox (owner decision, lonca#1736), so every guard below stops a mistake or an ordinary agent error, not a lane that sets out to get around it. Each line: what it stops, how it is bypassed.

- **Review lane `gh` shim and pre-push hook** (`lane --review`): stop a review lane from pushing or writing to GitHub. Bypassed by the real `gh` by its full path, `git push --no-verify`, or `git -c core.hooksPath=`.
- **`lane --approve`**: stops the lead from approving a command outside its list. Bypassed by a lane that forges its own launch note, run record or logs, or answers its own dialog (`env -u LONCA_LANE`, the real `hc` by its full path).
- **`kanzo-sync-closed.json`** (`~/.local/state/lonca/`): stops `kanzo-sync` from closing a card again after you reopened it. A lane can edit or delete it (same user); the next run then rebuilds it from the card comments, which a lane can erase too, and the card is closed again.
- **Lane registry** (`~/.local/state/lonca/activity/`): stops an edit of a lane's record (`<result>.lane.json` in the run folder, where the lane writes its report) from pointing the removal of containers and volumes at another lane's, or from getting a branch deleted that the lane did not create. The registration keeps the lane's run ids, name, repo, branch (and whether the lane created it), base and folders, and those values win; with a damaged registration no container, volume or branch of the lane is removed. Bypassed by a lane that edits the registration itself (same user). The record's other fields (agent, session, card, ...) are taken as written, and so is the whole record of a lane that an older Lonca started.
- **Uninstall, `lonca remove` and `lonca migrate`**: stop an accident, and a lane or a Claude Code or Codex agent that is still attached to its session. They refuse in a lane and in a Claude Code or Codex session, judged by the processes above them, by their session leader and by the lane's systemd scope (see below), so clearing the environment (`env -i`) or `nohup … &` does not hide the agent. `install.sh --uninstall` also refuses without a terminal, where a `setsid` run ends up, and goes on only after the word `uninstall` is typed in that terminal.
  They cannot stop an agent outside a lane that first detaches from its session, opens a terminal of its own and types the word itself: `setsid -f` with `script`, `tmux send-keys`, `hc open` and `hc send`, `ssh -tt localhost`. `lonca remove` and `lonca migrate` ask nothing, so for them `setsid -f` alone is enough. Only a sandbox would stop that, and Lonca runs without one (owner decision, see above).
  On macOS, which has no `/proc`, the processes above are known by their names only (`ps`), not by their environment. An agent whose program has another name there is not recognised once it clears its environment, nor is a lane that unsets `LONCA_LANE` by the commands that refuse only lanes.
- **Lead-only commands** (`lonca questions answer`, `lonca digest add`, `lonca init`, `lane --close`, `lanes --restore`, `merge-pr`, ...), the PATH shims `hc`, `docker` and `lane`, the author of `lonca questions add` and the sender of `tell`: stop a lane from acting or signing as the lead or as another lane. On Linux `lane` starts every lane in a systemd scope of its own (`lonca-lane-<id>-<pid>.scope`), and whatever runs in that scope is the lane: `env -i`, `(… &)`, `nohup`, `setsid -f` and a double fork do not leave it. The lane's name comes from the registered record that has the scope's id, never from `LONCA_LANE`, and the registry is the one in the user's own home folder, whatever `HOME` says; without such a record the lane counts as a lane of unknown name and cannot sign. Bypassed by a lane that has its command run outside the scope: `systemd-run --user` (with or without `--scope`), moving a process to another cgroup by hand (one moved into another lane's scope counts as that lane, and so does a scope started under its name), or a program that already runs elsewhere (`hc open`, a tmux server of yours named by its socket). A lane that edits the files itself (`.lonca/questions.md`) needs no command at all. Only a sandbox would stop these.
  Where there is no such scope (macOS, no user systemd), a lane is known by `LONCA_LANE`, the processes above and the session leader only, and a command that detaches and clears its environment is not recognised. `merge-pr` also refuses in a lane's worktree. The shims only see a command that finds them in `PATH`.
- **Messages between sessions** (`leads --ask`, `tell`, never Claude Code's `SendMessage` to another session): a written rule only, no hook. `SendMessage` takes a plain name for a subagent and for another local session alike, so a hook cannot tell which one a call is for.

This is not the full list: the PATH shims (see [Test slots](test-slots.md#shared-resources)) and the other guards named in their own sections are guards too.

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

**What this guards.** `lane --approve` guards against mistakes and ordinary agent errors: a command that is not what it looks like, a slip, a prompt injection that makes a lane ask for something outside the list.

It is **not** a boundary against a lane that deliberately forges its own state. Lanes run as the same user without a sandbox, and such a lane can already answer its own dialog: the guard refuses `lane --approve`, `hc keys`/`hc send` to the lane's own terminal, `hc connect` and `hc label` in a lane, but `env -u LONCA_LANE` or an absolute path to the real `hc` gets around that.

Inputs a lane can forge, as with the other guards (lonca#1736): the lead's launch note under `~/.local/state/lonca/approve/`, `lane.env`, `hc` calls and labels, the hook's record (`permissions.jsonl`), the logs, the session logs, and the run folder.

The command is read off the screen, not the record, and the worktree, branch and base come from the launch note, so a forged run record alone does not widen what is approved.

Limits: the folder a command runs in is not on the dialog, so the hook record's `cwd` is trusted (relative paths count only when it says the worktree's root), and a forged record can say so; tests run the lane's own code; dependencies under `node_modules`/`.venv` are not compared.

Codex and omp lanes are refused: their dialogs are not read (Codex asks `Would you like to run the following command?` with `› 1. Yes, proceed (y)`; omp's has not been captured).

## Lane environment

Each shell call an agent makes may be a fresh shell, so an `export` from an earlier call is gone, and tests then use their built-in defaults, often a shared service on localhost. Two things help:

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

## Secrets in lane reports and diffs

Agents must not print secret files or secret-looking env values (`AGENTS.md` and the lane prompt say so): whatever a command prints lands in the agent's transcript. `lane-done` also scans the result file and the lane's new commits (added lines only) with a stdlib scanner in the style of gitleaks: private keys, AWS/GCP/GitHub/GitLab/npm/SendGrid/Slack/Stripe/OpenAI/Anthropic-style keys, JWTs, URIs with a password inline, and `*key/secret/token/password` assignments of a quoted literal (or an uppercase `NAME=value` line) that looks random; calls, lookups, identifiers and placeholders are not hits.

A hit makes the DONE check say `FAIL: secret scan: … file:line rule`, never the value; `lonca:allow-secret` on a line skips it.

A project can add its own secrets in `.lonca.toml`:

```toml
secrets = ["STRIPE_TEST_PASSWORD", "~/.config/shop/test-credentials"]   # env names, or files (NAME=value lines)
```

Their values are read from the environment or the file when the check runs, held in memory only, and matched literally (values under 8 characters are skipped). The scan only helps for secrets present in the checking shell.

When one got through, the lead redacts it: `lonca redact <file> <rule|all>` replaces what the rule matches with `[REDACTED:<rule>]` (rules: `private-key` (the whole block), `aws-access-key gcp-api-key github-token gitlab-token npm-token sendgrid-key slack-token stripe-key sk-key webhook-secret jwt db-uri-password generic-secret-assignment project-secret:<ENV_NAME>`; run it in the project folder for the declared ones; an unknown rule or an unset env name exits 1, and only UTF-8 text files are accepted).

Rotate the secret anyway. A branch that changes `bin/lane-done`, `bin/lonca_done.py` or `bin/lonca_secrets.py` must run `<worktree>/bin/lane-done` instead of the installed one, which is the old code.

Known limits: a name ending in `url`, `uri`, `arn`, `hash`, `algorithm`, `name`, `header`, `file`, `path` or `endpoint` is never flagged, and one ending in `id` or `ref` only when the value is not a UUID (dashed or 32 hex digits) and is at least 20 characters of random-looking text; a random value of letters only is not caught (the generic rule wants a digit or symbol too); a lower-case run-together name like `apikey=` is not a keyword (`api_key`, `apiKey`, `API_KEY` are).

Agent transcripts to redact too: Claude `~/.claude/projects/<folder-with-dashes>/*.jsonl`, Codex `~/.codex/sessions/<yyyy>/<mm>/<dd>/*.jsonl`, omp `~/.omp/agent/sessions/`, pi `~/.pi/agent/sessions/`, opencode `~/.local/share/opencode/` (a database: `redact` refuses it; delete the session in opencode instead), Copilot `~/.copilot/session-state/`. Close the lane first; a running agent keeps its transcript open.
