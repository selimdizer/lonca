# Several accounts per agent CLI: switching, and pinning projects

**Status: decided. All six [steps](#9-steps) are built; the key for the account dialog, macOS and Codex wait for the live test.** Card: lonca#1954. The answered questions are in [Decisions (25 Dec)](#decisions-25-dec).

A user with several Claude or Codex subscriptions signs in to each one once. When the account in use hits its usage limit, Lonca moves to the next account and the stopped leads and lanes go on. This is on by default and works as soon as a second account is added. A user can also tie a project to an account.

Fixed by the owner: Lonca builds this itself and does not depend on Omarchy; it runs on Linux and macOS; accounts are real logins, not setup tokens; sharing history between organisations needs no extra guard; pins are per user and per project, and never in the repo.

## The design in short

- **A seat is a Claude config folder that sessions run in.** A login is moved into the seat. Sessions stay in their seat for life; the login under them changes. The normal seat is `~/.claude`.
- **A Claude session follows a switch without a restart**, on its next message (on macOS after up to about 30 seconds).
- **One sign-in is only ever in one place.** Refresh tokens are single use, so a copy dies at the first renewal.
- **A pinned project gets a seat of its own**, with its own sign-ins. A switch in one seat never touches another.
- **Codex cannot follow a switch.** Each Codex account has its own home, and only new or resumed lanes use another account.
- **The automatic switch reacts to a real limit stop, never to a percentage.** That is what keeps it from going back and forth.

```text
  ~/.claude  (normal seat)          pins/<list>/home  (seat of a pinned project)
  login of A  <-- sessions of       login of C  <-- sessions of project X
     ^            every unpinned       ^
     | moved      project              | moved, only within the project's list
  parked: B, D                      parked: (C is alone: nothing)

  projects/, history.jsonl, settings.json, skills, plugins ... : one set, in ~/.claude, linked from every other seat
```

## What was measured

Claude Code 2.1.355 and codex-cli 0.179.0 on Linux, in throwaway homes with invented logins, against a local mock API with no network. No real login was read, moved or used.

| Question | Result |
|---|---|
| Does a running Claude session follow a login swapped under it? | Yes. The next message went out as the new account, without a restart |
| Does it work after a session-limit stop? | Yes. A typed "continue" replaced Claude's own wait and ran on the new account |
| After a weekly limit? | **Not by typing alone.** Claude opens a menu ("What do you want to do?") that swallows the text. After `Esc`, "continue" ran on the new account |
| Can we read the limit and its reset time? | Yes. The transcript entry has `apiError: usage_limit_reached`, `quotaLimits.resetsAt` (Unix time) and `rateLimitType` (`five_hour`, `seven_day`, ...) |
| Is there an event for it? | Yes. The `StopFailure` hook ran with `error: rate_limit`, the session id and the transcript path, and it sees `HC_TERMINAL_ID` |
| Can the seat be a symlink to the account's login? | **No.** The first renewal replaced the link with a regular file and left the target with the dead token. Logins have to be moved |
| Which locks does Claude take to renew a login? | `<seat>/.oauth_refresh.lock`, `<seat>.lock`, `<seat>/.storage-write.lock`; for `.claude.json`, `.claude.json.lock` |
| Does Claude respect them when we hold them? | Yes. With an expired login and the locks held, it waited, did not spend the old refresh token, and used the login we had put there |
| Can a session in another config folder resume a conversation started in `~/.claude`? | Yes, with `projects/` linked. Both sessions kept their own account at the same time |
| Can a Codex session be resumed from another `CODEX_HOME`? | Yes, with `sessions/` linked. The first conversation was in the request |

Not reproduced: the "This session belongs to another account" dialog. It did not appear in a throwaway home, so what turns it off is taken from documentation and goes into the live test.

## 1. Commands and files

```text
lonca account add    claude|codex <name>            sign in once more; the login already there becomes "main" (not with Omarchy, section 7)
lonca account list                                  accounts, which one each seat uses, limits and reset times, pins
lonca account use    claude|codex <name>            switch now, and continue the stopped sessions
lonca account remove claude|codex <name>            forget the login on this machine
lonca account forget <name>                         drop an account that cannot sign in any more
lonca account pin    claude|codex <name>[,<name>]   tie the current project to one account, or to a list
lonca account unpin  claude|codex
lonca account run    claude|codex [args...]         start the CLI by hand in the right seat for this folder
```

**What an account is.** For Claude, an account is the pair (`accountUuid`, `organizationUuid`) from `oauthAccount`: one user in two organisations is two accounts. State, pin lists, the journal and every check use the pair. `add` refuses a sign-in whose pair is already signed in under another name, and `list` shows each account's organisation.

`use` takes `--project` to switch a pinned project within its list. `remove` moves the seat to another account first, and never runs the CLI's logout, which would revoke the login (Omarchy does the same). The only account cannot be removed.

`add` runs the CLI's own login in a new folder with a permanent, random name. The folder is **never renamed**: on macOS the Keychain item is named after the folder path. The command asks the user to open the sign-in page in a private window, because the normal browser would silently reuse the account it is signed in to (from Omarchy).

The output of `add` says that the automatic switch is now on and how to turn it off (`account_auto_switch = false` in `~/.config/lonca/config.toml`). For Claude it also says that the account dialog is now off for the whole user (section 3).

When Omarchy owns `~/.claude` (section 7), `add` only does the new sign-in, into a new Lonca seat. No "main" is taken, and no login moves into or out of `~/.claude`. Its output then says that the automatic switch works only for pinned projects.

### Where things live

| What | Where | Why there |
|---|---|---|
| Automatic switch on (default) or off | `~/.config/lonca/config.toml`: `account_auto_switch` | The user's settings file; read by `lonca-config` |
| Pins | `~/.config/lonca/accounts.json` | A user setting, written by the command. JSON, because the TOML reader on Python 3.9 (macOS) reads only simple keys |
| Accounts and their order, who is seated, limits, unfinished moves | `~/.local/state/lonca/accounts/state.json` | State. Holds names, each account's two ids and times, never a token |
| Parked logins | `~/.local/state/lonca/accounts/claude/` | Folders 0700, files 0600 |
| Seat of a pin list: config folder, parked logins, state | `~/.local/state/lonca/accounts/pins/<hash of the names>/`: `home/`, `claude/`, `state.json` | As above. A state of its own, so a crash or an unsure move in one seat never stops another |
| Codex account homes | `~/.local/state/lonca/accounts/codex/<id>/` | As above |

Pins use the project's root path as key, the same one Lonca's project registry uses. Nothing is written into the repo.

### What is shared

Every seat other than `~/.claude` links these back to it:

`projects`, `history.jsonl`, `file-history`, `paste-cache`, `todos`, `plans`, `sessions`, `settings.json`, `keybindings.json`, `CLAUDE.md`, `rules`, `skills`, `agents`, `commands`, `plugins`, `hooks`, `themes`, `output-styles`

There is one history, so deja, `lane --resume` and the stuck-lane checks need no change: they read `~/.claude/projects`. The list is Omarchy's plus `rules`, `paste-cache` and `sessions`. With `CLAUDE_CONFIG_DIR` set, Claude reads all personal files from that folder, so a missing link means the user's rules silently do not apply. A real file already in the way is left alone and reported.

### Keeping `.claude.json` in sync

This file mixes the account's profile (`oauthAccount`) with MCP servers and folder trust, so it cannot be linked.

- **Unpinned projects have no drift.** They all run in `~/.claude` and use the one `~/.claude.json`. A switch replaces only `oauthAccount` in it. In Omarchy the file is copied once per home and then drifts; here that copy is not used for normal sessions.
- **A pinned seat is synced at every start**, one way, from `~/.claude.json`: user MCP servers, and per project the trust and MCP approval keys. A server that Lonca copied earlier and that is gone from the source is removed. A server that exists only in the pinned seat is kept, and `list` names it. One-way copying at each launch is claude-swap's method.
- `bin/lane` writes folder trust to `~/.claude.json` today without taking Claude's lock. It must take `.claude.json.lock`; otherwise it can write back an old `oauthAccount` over a switch.

## 2. Moving a login into a seat

The method is Omarchy's `seat()`, with four changes: one more lock, only the account's part of the file moves, a journal for crashes, and a Keychain version.

**Only the account's part moves.** `.credentials.json` also holds the sign-ins of MCP servers and plugin secrets. Omarchy moves the whole file, so those would change with the account. Lonca moves `claudeAiOauth` and any unknown key with the account. The keys known to belong to the machine (`mcpOAuth`, `mcpOAuthClientConfig`, `mcpXaaIdp`, `mcpXaaIdpConfig`, `pluginSecrets`, `keychainOverflow`) stay in the seat. The key list is from claude-swap.

```text
move(seat, target)
  take Lonca's lock for the CLI
  finish or undo an unfinished move (section 6)
  take Claude's locks on the parked folder and the seat; touch them while held; give up after 15 s
  stop if a running process uses the target's parked folder
  journal: from, to (each with its id pair), step
  1  park the seated login                     (written next to the old one, then renamed)
  2  write the target's login into the seat
  3  write its oauthAccount into the seat's .claude.json
  4  state: seated = target, since = now
  5  delete the target's parked copy
  clear the journal; release the locks
```

If the seat's `.claude.json` cannot be parsed, nothing is moved: writing it from empty would lose the user's settings.

### Linux

Logins are files, replaced by an atomic rename with mode 0600. Claude re-reads the file when it changes, so running leads and lanes follow on their next message.

### macOS

Claude keeps the login in the Keychain, one item per config folder.

| | Item |
|---|---|
| Service, `~/.claude` with `CLAUDE_CONFIG_DIR` unset | `Claude Code-credentials` |
| Service, any other folder | `Claude Code-credentials-` + first 8 hex digits of the SHA-256 of the exact `CLAUDE_CONFIG_DIR` text |
| Account | the user name (`$USER`) |

The first name was seen on a real Mac (names only). The docs confirm one item per folder. The hash rule is from claude-swap's code and is not measured here.

- **Move** = read one item, write the other, delete the first, with `/usr/bin/security` (`find-generic-password -w`, `add-generic-password -U`, `delete-generic-password`). Claude uses the same tool, so no permission window appears. A move between seats cannot be a rename here: `carry.json` holds the two folders and a hash of the login, and the next command deletes the first item once the second one has that login.
- **The secret goes in through stdin only** (`security -i`), never on the command line (lonca#2766). That tool reads at most 4095 bytes of a line and takes the rest for another command (Apple's source, `SecurityTool/macOS/security.c`). Parked logins hold only the account's part and are small. A seat's item also holds the MCP sign-ins, which have to be written again with it. Three measures:
  - The item is written as quoted text (`-w '...'`), not as hex as Claude does, so about 3900 bytes fit instead of 1950.
  - A move that would write a larger item is refused before the first change, with what to do. Claude 2.1.331 and later keeps large machine keys elsewhere and leaves a pointer (`keychainOverflow`) in the item, so its items stay small (claude-swap's source; the behaviour is not measured here).
  - Every write is read back before the old item is deleted.
- **Not used: Apple's framework from Python.** It has no size limit, but it makes the item Python's: claude-swap measured on macOS 27.2.1 that after `SecKeychainItemModifyAttributesAndData` the next `security find-generic-password -w`, which is how Claude reads, waits on a permission window. A switch that is refused with a reason is better than running sessions that hang on a window. A larger item on the command line, as Claude does it, was ruled out: `ps` shows it to every user of the Mac.
- **A leftover file.** When the Keychain was locked, for example over SSH, Claude writes `~/.claude/.credentials.json` instead, and it can stay there next to the Keychain item. The Mac that was checked has both. The item counts, as for Claude; without an item, the file does. A move removes the login from the file and keeps its machine keys.
- **A locked Keychain** stops the move with a message on how to unlock it. Lonca never falls back to a file. A Keychain that does not answer in 10 seconds counts as locked: a window can be waiting for a password.
- **Following takes longer.** Claude caches the Keychain for about 30 seconds (changelog), so Lonca waits 35 seconds before it sends "continue".
- **Which session is in which seat** comes from `ps -E`, as macOS has no `/proc`. It shows the environment of the user's own programs, except those that macOS protects (`sysctl_procargsx` in Apple's kernel source). A session whose environment is hidden is in no seat and is left alone. The text of `CLAUDE_CONFIG_DIR` has to be the seat's own, because the text names the item.
- **One place for the platform:** `bin/lonca_logins.py`. The tests of Linux run again with `--macos` on a fake `security` and `ps`.

### Where following is not possible

- A session started by hand with its own `CLAUDE_CONFIG_DIR`, an API key or `CLAUDE_CODE_OAUTH_TOKEN` is not in a Lonca seat. It is left alone.
- Remote Control stops when the account changes (changelog).
- claude.ai connectors and artifacts belong to the account, so a session loses access to the ones of the old account.
- The prompt cache is per account, so the first message after a switch costs more. Thinking is tied to the organisation, so after a switch to another one Claude may have to go on without its earlier thinking (docs, errors page).

## 3. The automatic switch

Setting: `account_auto_switch = true` in `~/.config/lonca/config.toml`. Per user; default: on, also when the key is absent. It works as soon as a second account is added, with nothing else to set up; the output of `add` says so and how to turn it off (`account_auto_switch = false`).

### Detecting the stop

- **Right away:** a `StopFailure` hook with matcher `rate_limit|authentication_failed` in Lonca's plugin records the session, terminal, seat and transcript, and starts the check in the background. It covers leads and lanes.
- **As a backstop:** `lane-watch` runs the same check every 10 minutes. It also acts when a reset time passes.

Only `apiError: usage_limit_reached` with a rejected quota counts. `limit_message()` in `lonca_stuck.py` is too wide for this: it also matches overload (529) and "server is temporarily limiting requests", which another account does not solve. It keeps its job of telling the lead.

### Deciding

```text
check(seat)
  for each new limit stop in this seat
    which account was it?   stop time after "since" -> the seated one
                            same window and reset time as the previous account's stop,
                            within 60 s of the switch -> the previous one (a request that was under way)
    limited[account] = window, reset time

  if the seated account is not limited         -> only continue the stopped sessions
  next = first account in the user's order, in this seat's list, signed in and not limited
  if there is one                              -> move(seat, next), then continue the stopped sessions
  else                                         -> no switch; one urgent digest item for the owner, with the earliest reset time
```

**It cannot go back and forth.** Every switch needs a new limit stop on the seated account, and that account is then out until its reset time. When the old account resets, nothing happens: Lonca stays where it is until this one stops too. With N accounts there are at most N-1 switches before all are out.

**All accounts out:** the earliest reset time is recorded. When it passes, the check seats that account and continues the sessions. A session limit also has Claude's own wait ("Continuing automatically at 3:45pm"); a message from Lonca replaces that wait, so nothing continues twice.

A limit without a reset time, such as a spend limit, takes the account out until the user runs `use` on it.

### Continuing the stopped sessions

For each session whose **last** transcript entry is the limit stop and whose terminal is alive:

1. If a menu blocks it, close the menu (below).
2. Send "The usage limit stop is over. Continue what you were doing." with `tell`, which marks it as automatic and not from the owner.
3. Look at the transcript on the next run. If the session stopped again, try once more; after that, tell the lead.

Sessions that are working, waiting on a permission prompt, or finished get nothing. A paused lane gets nothing; it uses the seated account when it is resumed.

### The two dialogs

Lonca's rule is that nothing types into a blocked terminal. These two cases, and no others, are the exception ([decision 3](#decisions-25-dec)). Lonca never sends Enter.

| Dialog | Avoid it | If it is there anyway |
|---|---|---|
| **"This session belongs to another account"** | `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG=1`, named in Claude's changelog for this. `lonca account add` puts it in `env` of `~/.claude/settings.json` and says so; `bin/lane` also sets it for each lane. claude-swap uses the same switch. It counts only for sessions started afterwards, so `add` asks the user to restart open leads once | Choose the row that starts with "Continue, and don't ask again", with that row's own key, never Enter (the live test records which key that is). Claude stores the answer per pair of accounts, in one direction |
| **The usage-limit menu** (weekly limits) | No setting found | Press `Esc`. **Never Enter or a number:** one row switches to paid usage credits |

Lonca presses a key only if the session's last transcript entry fits, `hc` says the terminal is blocked, and the exact row is on the screen. Otherwise it tells the lead. In the account dialog, if the row has no key of its own, or the live test has not yet recorded the key and the row's text, nothing is pressed and the lead is told.

The first dialog matters most for `lane --resume`: a lane stopped on account A and resumed after the switch is where it was seen on 17 December.

## 4. Codex

**New and resumed lanes only.** A Codex process loads `auth.json` once and keeps it. If the file later belongs to another account, Codex skips the reload and fails at the next renewal with "you have since logged out or signed in to another account" (`codex-rs/login/src/auth/manager.rs`). Seating would break running sessions.

- The first account stays in `~/.codex`. Each further one has its own home, chosen with `CODEX_HOME`. A login never moves.
- The homes link `sessions`, `archived_sessions`, `history.jsonl`, `config.toml`, `hooks.json`, `AGENTS.md`, `rules`, `prompts`, `skills` and `plugins`. `auth.json` and the SQLite files stay per home (Omarchy's list).
- **No home is deleted on a guess.** Each further home holds its account's name (`lonca-account.json`). A home the state does not name comes back under that name by its login, or is kept and reported. Lonca removes one unasked only when its folder still ends in `.new`, the mark of an unfinished `add`, and has no `auth.json`.
- **Which home a Codex runs in** is read from its environment. Codex can hide that; then the lane's record or what `run` noted (`running.json`) counts, and a Codex nothing is known of blocks a removal or a replaced login.
- `use codex <name>` changes which home new lanes get.
- **At the limit**, a lane is paused and resumed with the same session in the next account's home. It has to be idle, which `lane --pause` already checks. The reset time is in the rollout file (`rate_limits.primary.resets_at`).
- **A Codex lead is not restarted.** Lonca cannot restart a terminal the user started. It gets a message with the exact `lonca account run codex resume <id>` line.
- **The stop** is a last turn that ended with `usage_limit_exceeded` (`task_complete.error.codex_error_info`), after the process started: a resumed session carries its old stop along. The reset time is the latest `resets_at` of the windows at 100 %.
- **Read in the source of 0.179, not measured:** the login is in `auth.json` on macOS too, unless `cli_auth_credentials_store` says otherwise; then `add` refuses. `cli_resume_account_check`, off by default, refuses to resume a session under another account. Lonca does not turn it off when a later version turns it on.

## 5. Projects tied to an account

```text
lonca account pin claude work            this project always runs on "work"
lonca account pin claude work,private    this project may use only these two
```

### Why a seat of its own

A seat is one login for everything in it, so two projects pinned to different accounts cannot share `~/.claude`. Any session there would follow the next switch, also away from its pinned account. So a pinned project always runs in its own seat, even when `~/.claude` happens to hold the right account.

Projects with the same list share one seat. Within it everything works as in sections 2 and 3: running sessions follow, but only within the list. A list of one account never switches.

### The account's second sign-in

Account "work" may be pinned to project X while unpinned projects use it too. Then it is needed in two seats at once, and one sign-in cannot be in two places. Claude's locks are per config folder, so two folders with the same sign-in would both spend its refresh token.

`pin` therefore asks for one more sign-in, and offers moving the existing one as the other choice:

1. **Sign in to "work" once more**, for this seat. It must end in the same pair, or it is refused. Two sign-ins of one account are independent, like a laptop and a desktop. Limits are kept per account, so a stop in one seat counts in both.
2. **Move the sign-in here.** Unpinned projects then no longer use "work".

`--sign-in` and `--move` answer the question beforehand. The pin is written only after every sign-in has worked. `pin` again signs in to an account of the list whose sign-in has ended. A seat no project is pinned to any more is emptied, by `unpin`, `pin` or `lane-watch`, once no session runs in it, and removed when no login is left in it.

**A login leaves a pinned seat only by being moved.** It moves to `~/.claude`'s accounts, under the locks and the journal, if they have no login for that account, or one that is known to have ended: the very login that failed (its hash was noted), or one past its end date. Whether another login "works" is a guess, so it decides nothing. In every other case the seat stays: the account has a sign-in in both places (normal after "sign in once more"), the failed login was not noted, a switch is unsure (section 6), the seat's state is lost, or Omarchy manages the login. `unpin`, `list` and `lonca doctor` say why. The same `pin` uses the seat again; `unpin --forget <seat>` is the user's own word to delete what cannot move.

### Each case

| | Unpinned project | Pinned to one account | Pinned to a list |
|---|---|---|---|
| **Seat** | `~/.claude` | its own | its own |
| **Lead started from Herdr** | as today | `herdr/lead.sh` sets `CLAUDE_CONFIG_DIR` | same |
| **Lead started by hand** | as today | `lonca account run claude ...`; plain `claude` is stopped with a message, see below | same |
| **New lane** | `bin/lane` clears `CLAUDE_*`, as today | after that it sets the project's seat, writes trust to that seat's `.claude.json`, and stores the seat in the lane record | same |
| **`lane --resume`** | seated account of `~/.claude` | the seat is looked up again, so a changed pin applies; the conversation is found through the linked `projects/` | same |
| **At the limit** | next account in the user's order | no switch. The lead hears the reset time; the session is continued after it | next account in the list; all out: as for one account |
| **`lonca account use`** | moves `~/.claude` only | refused for an account outside the pin | with `--project`, within the list |

`bin/lonca-role` and `bin/memory-review` also start Claude and use the same lookup.

**A pin is a promise, so it is checked.** Lonca's prompt hook compares the session's config folder with the pin, and the seat's (`accountUuid`, `organizationUuid`) pair with the project's account list. In a pinned project on the wrong seat it stops the prompt and shows the command that opens the same conversation in the right one. If a `/login` put an account from outside the list, also the same user in another organisation, into the pinned seat, it stops the prompt and asks for a `/login` with an account of the list. The hook cannot move a running session: the folder is fixed at start, and Claude ignores `CLAUDE_CONFIG_DIR` in project settings.

**Changing a pin** does not touch running sessions. The command lists them; lanes move at their next pause and resume, leads when restarted.

**Codex pins** are simpler: the lane gets that account's `CODEX_HOME`. No login moves, so there is no second sign-in. A list changes the home at resume, as in section 4.

**Not covered:** Claude started outside Lonca's commands by an editor extension or the desktop app. Those use `~/.claude`.

## 6. When things go wrong

| Case | What happens |
|---|---|
| **Two switches at once** | One file lock per CLI (`flock`). The second one waits, reads the state again, and usually finds nothing left to do |
| **Claude renews a login during a move** | Both take Claude's locks, so one waits. If Lonca cannot get them in 15 s, it changes nothing and tries on the next run |
| **A crash in the middle of a move** | The next command or `lane-watch` run reads the journal and compares the logins in memory. Seat equals the target's parked copy: finish steps 3 to 5. Seat equals the old account's parked copy: undo |
| **The same, and Claude has renewed since** | Neither copy matches. The journal's step says who was seated, and the parked copy of that login is dead and is deleted. If the crash fell exactly between writing the seat and noting it, Lonca deletes nothing, switches nothing in this seat, and asks the user to sign in to both again; the seat's login is replaced only after that, because it can be either account's only living one. `lonca account forget <name>` drops an account that cannot sign in any more, so the other one can settle it; if that one has signed in again already, it is put into use at once and the forgotten account's login in the seat is dropped. The seat is emptied before it is written then, so that a login found there after a crash can only be the new one |
| **All accounts at their limit** | No switch; one message with the earliest reset time; continued when it passes |
| **Refresh token rotation** | One sign-in in one place, always moved and never copied. Lonca never renews a token itself |
| **A parked login has expired** | An expired access token is normal: Claude renews it on first use. An account without a refresh token, or whose `refreshTokenExpiresAt` has passed, is not picked. If the renewal fails in use, the session reports `authentication_failed` and Claude clears the login; the account is marked "needs sign-in" and the next one is used. A request sent before the last switch does not count against the new account. The owner is told once per account. A new sign-in, with `add` or `/login`, clears the mark. For `/login` Lonca compares a hash of the login with that of the one that failed, not the file's time: MCP logins are in the same file |
| **The user runs `/login` in a seat** | Seen before the next move by comparing the seat's (`accountUuid`, `organizationUuid`) pair with the state. Lonca takes the new login as it is, and shows the overwritten account as signed out. In a pinned seat, an account outside the project's list is not used: the prompt hook stops the prompt (section 5) |
| **A new Claude version stores logins differently** | An unknown layout stops the move and changes nothing. `lonca doctor` reports it. The mock test below runs against the installed version |

No command prints a token, writes one to a log, or passes one as an argument.

**Risk outside the code:** using several of one's own subscriptions to get past a limit is a grey area in Anthropic's terms. No confirmed ban for it was found. The README should say so.

## 7. Together with Omarchy

Both tools would move logins in and out of `~/.claude`, and each would undo what the other one recorded. **One owner per folder:**

- If Omarchy has more than one Claude account in `~/.local/state/omarchy/agents/accounts/claude.json`, it owns `~/.claude`. Lonca then never moves a login into or out of `~/.claude`: `add` only does a new sign-in into a new Lonca seat and takes no "main", `use` for the normal seat is refused, it is not switched automatically, and Lonca says why. `add` still sets `CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` in `~/.claude/settings.json` ([decision 4](#decisions-25-dec)): that is a setting, not a login. The automatic switch then works only in Lonca's own seats, those of pinned projects. It still continues stopped sessions after a switch made in Omarchy.
- **Pinned seats keep working.** Omarchy's dispatcher leaves an explicit `CLAUDE_CONFIG_DIR` or `CODEX_HOME` alone, and Lonca always sets one for them.
- If Omarchy has no extra accounts, Lonca owns `~/.claude`. It checks again before every move and holds Omarchy's `.claude.lock` during it if that folder exists. An account added in Omarchy later makes Lonca step back, and `lonca doctor` says so.
- Codex needs no such rule. Neither tool moves a Codex login, and each has its own extra homes.
- Lonca installs no `claude` wrapper in `PATH`. A second wrapper next to Omarchy's already caused an endless loop once.

## 8. Test plan

**Automatic, in CI.** Fake `claude`, `codex`, `hc` and `security` commands, a temporary `HOME`, invented logins built at run time.

- Move: login, profile and state agree; MCP sign-ins stay; exactly one copy exists afterwards.
- A kill after each step of a move, then recovery, with and without a renewal in between.
- Two switches started together: one move.
- The switch is on when `account_auto_switch` is absent, and off when it is `false`; the output of `add` says it is on and how to turn it off.
- Decision table: which account a stop belongs to, late replies, all out, a reset passing, overload (529) causing no switch, a pin never left.
- Continuing: only sessions whose last entry is the limit; `Esc` only on the menu; never Enter.
- Pins: seat in the lane record, on resume and after a pin change; the sync of `.claude.json`; the prompt hook, also after a `/login` to an account outside the list, including the same user in another organisation.
- `add` refuses a pair that is already signed in, and accepts the same user in another organisation.
- Omarchy's registry with more than one account: the login and `oauthAccount` in `~/.claude` and `~/.claude.json` do not change.
- macOS: the same tests with a fake `security` that has the 4096-byte limit, a locked state and a leftover file.

**On a developer's machine, before a release.** The real Claude CLI in a throwaway home against a mock API without network, as in the measurements above. This catches a new Claude version that changes a file, lock or menu.

**One live test by the owner** on Linux, then steps 2 to 4 on the Mac:

1. `lonca account add claude <name>` for a second account, with the private window.
2. With a lead and a lane open: `lonca account use claude <name>`. Send a message in both; `/status` shows the new account in both.
3. Pause a lane, switch, resume it. The account dialog must not appear.
   Then make it appear once, to record its row and key. In a Herdr terminal, in a trusted folder:
   1. `claude --setting-sources project,local`: leaves out `~/.claude/settings.json`, and with it the setting that turns the dialog off. Nothing has to be put back afterwards. Send "hi", then `/exit`; it prints the session id.
   2. Switch the account, then `claude --setting-sources project,local --resume <id>` and send "hello".
   3. When the dialog is there, press nothing. From another terminal: `hc read <terminal> > ~/account-dialog.txt`.
   4. Press the number of the row "Continue, and don't ask again", without Enter. The message has to go out as the new account (`/status`).
   5. If it did, the row goes into `ACCOUNT_ROW` in `bin/lonca_stops.py` as a pattern with the number as group 1: for `❯ 2. Continue, and don't ask again for ...` that is `r"(?:❯ ?)?(\d)\. Continue, and don['’]t ask again.*"`. If the number did nothing, or no dialog came, it stays `None` and Lonca presses nothing.
4. Switch back. Neither account asks for a new sign-in, also not the next day, after a renewal.
5. Pin a test project with a second sign-in of an account that is also in `~/.claude`. Use both for a day. Neither is signed out.
   1. In the project's folder: `lonca account pin claude <name>`. Answer 1, open the address in a private window and sign in to that same account.
      When Omarchy manages the accounts there is no question: run `lonca account add claude <name>` first, sign in there, then `pin`.
   2. `lonca account list` shows the project under "Pinned to <name>". `lonca lead --new` there: `/status` shows the account. Start a lane too.
   3. Plain `claude` in that folder: the first prompt is stopped and names the command. In another project nothing changes.
   4. The next day neither one asks for a new sign-in. Then `lonca account unpin claude`. It lists the lead and the lane that are still open; the
      pinned folder stays until they have ended.
   5. After that `lonca account list` says that the pinned sign-in is kept, because `~/.claude` has one too, and names the command that deletes it:
      `lonca account unpin claude --forget <seat>`. Run it. `~/.claude` stays signed in.
6. The hook. After updating `~/lonca`, run `/reload-plugins` in the open sessions; `/hooks` must list `StopFailure` with `limit-stop`. At a real limit, before `lonca account use`, `~/.local/state/lonca/limit-stops.json` must hold the session with `"by": "hook"` within seconds (`"scan"` means that only `lane-watch` found it). Then `use` another account: the session goes on by itself.
7. Leave `account_auto_switch` at its default (on), keep a lead and a lane at work, and wait for a real limit; press nothing. Within about 10
   seconds `~/.cache/ai-runs/setup/lane-watch.log` gets three lines: "main is at its usage limit until ...", "switched from main to work",
   "... was told to go on". Both sessions work again, `/status` shows the new account, and `lonca doctor` shows the limit and the last switch.
   After the reset time of the first account nothing moves back.
8. A sign-in that has ended; needs no limit. With `main` in use and `work` waiting, end the sessions of `work` on claude.ai (its account settings,
   "log out of all devices"). This also signs `work` out on your other devices, such as the Mac and the browser: sign in there again afterwards.
   Then `lonca account use claude work` and send a message in an open lead. If the message simply goes through, the access token of `work` is
   still valid: wait until it expires and send another one, or try again the next day. Otherwise it stops with "Login expired" or a
   similar line; press nothing. Within about 10 seconds the log says "work needs sign-in" and "switched from work to main", and the lead goes on.
   `lonca account list` shows "needs sign-in" for `work`, and the project's digest has one urgent item with the command. Run it,
   `lonca account add claude work`: the mark is gone. If the lead stays stopped, send the last lines of its screen: how Claude reports this
   in an open session was not measured.
9. Codex, with a second subscription. In a test project:
   1. `lonca account add codex work`, the address in a private window. `lonca account list` shows `main` in use and `work` waiting.
   2. `lonca account use codex work`, start a Codex lane. `hc attach <lane>`, then `/status`: the account is `work`. A Codex that was open before still
      shows `main`.
   3. `lane --pause <lane>`, `lonca account use codex main`, `lane --resume <lane>`: the same conversation, and `/status` shows `main`. This is the
      step that proves a session goes on under another account.
   4. `lonca account pin codex work`, then `lonca account run codex`: `/status` shows `work`. `lonca account unpin codex`.
   5. At a real limit press nothing. Within 10 minutes `~/.cache/ai-runs/setup/lane-watch.log` says "Codex account main is at its usage limit until ...",
      "switched Codex from main to work" and "... went on in the Codex account work". A Codex lead gets the command instead; run it.
   6. The next day neither account asks for a new sign-in.

## 9. Steps

| PR | Content | Useful alone |
|---|---|---|
| 1 | Claude on Linux: `add`, `list`, `use`, `remove`; the move with locks, journal and recovery; stepping back for Omarchy; `bin/lane` takes `.claude.json.lock` | Switching by hand; running sessions follow |
| 2 | macOS Keychain | The same on macOS |
| 3 | `StopFailure` hook, continuing stopped sessions, the two dialogs | No more "continue" by hand after `use` |
| 4 | Automatic switch (on by default, and `add` says so), limits and reset times, `lonca doctor` | The goal of the card |
| 5 | Pins for Claude: seats, sync, leads, lanes, resume, prompt hook | Projects tied to accounts |
| 6 | Codex: homes, `use`, pins, resume at the limit | The same for Codex lanes |

Live test steps 1 to 4 and 6 follow PR 3, step 5 follows PR 5, steps 7 and 8 follow PR 4, step 9 follows PR 6. Each PR updates the README.

## Where each part comes from

| Part | Source |
|---|---|
| Seat, moving the login, one shared history, Claude's locks, finishing a cut-off move, private window, separate Codex homes | [Omarchy](https://github.com/omacom/omarchy) 4.6, `omarchy-agent-account-*` |
| Which keys stay with the machine, Keychain names, the stdin limit, the dialog setting, one-way MCP sync | [claude-swap](https://github.com/realiti4/claude-swap) (MIT) |
| Storage places, one Keychain item per folder, `StopFailure`, Claude's own wait at a limit | [Claude Code docs](https://code.claude.com/docs/en/authentication) and its changelog |
| Codex keeps its account | [openai/codex](https://github.com/openai/codex), `codex-rs/login` |
| One seat per pin list, the journal, matching a stop to its account, the switch rule | New here |

Left out on purpose: switching at a percentage (needs polling of an undocumented endpoint, and is what makes tools go back and forth), proxies, setup tokens, copying logins between machines.

## Decisions (25 Dec)

1. **An account that is pinned and also used by other projects: may Lonca ask for one more sign-in for it?** Yes. "Move it here" stays as the other choice.
2. **Automatic switch: off or on by default?** On. It works as soon as a second account is added, and the output of `add` says so and how to turn it off.
3. **May Lonca press keys in two dialogs?** Yes, in these two only: `Esc` in the usage-limit menu, and "Continue, and don't ask again" in the account dialog, with the checks in section 3. Never Enter.
4. **May `add` turn Claude's account dialog off for the whole user** (`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG` in `~/.claude/settings.json`, so also in projects without Lonca)? Yes, and the output says so.
5. **A pinned project opened on the wrong account: stop the prompt, or only warn?** Stop the prompt.
6. **Omarchy already manages several Claude accounts: what does Lonca do?** It leaves `~/.claude` to Omarchy and switches nothing there. The automatic switch works only in Lonca's own seats.
