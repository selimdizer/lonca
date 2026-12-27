# Several Claude and Codex accounts

[← README](../README.md) · `lonca account`: sign in once per subscription; at a usage limit work moves to the next one.

Sign in to each of your Claude subscriptions once. When the account in use reaches its usage limit, Lonca puts the next one into use and
the stopped sessions go on; open sessions follow on their next message, without a restart. It works on Linux and [macOS](#on-macos).
Codex has the same commands and works differently: [Codex](#codex). The rest of this page is about Claude.

```text
lonca account add claude <name>       sign in once more; the login already in ~/.claude becomes "main"
lonca account list                    the accounts, which one is in use, and which are at their limit until when
lonca account use claude <name>       switch by hand
lonca account remove claude <name>    forget the login on this machine, without logging out; one in use is switched away from first
lonca account forget <name>           drop an account that can no longer sign in, and its waiting login
lonca account pin claude <name>       this folder's project always runs on this account; <name>,<name>: it may use only these
lonca account unpin claude            the project uses the accounts of ~/.claude again
lonca account unpin claude --forget <seat>   delete a sign-in that was kept from an earlier pin; `list` shows them
lonca account run claude [arguments]  start Claude by hand on the account of this folder's project
```

- `add` prints a sign-in address. Open it in a private window, because your normal browser would reuse the account it is signed in to.
  With the name of an account you have, it signs in to that account again, for example after the sign-in expired.
- One person in two organisations has two accounts. One account has one name.
- **The automatic switch** is on once you have a second account; `account_auto_switch = false` in `~/.config/lonca/config.toml` turns it
  off. It starts within seconds of a session's usage-limit stop, or at the next `lane-watch` run (every 10 minutes) if that was missed, and
  takes the first account in `list` that is signed in and not at its limit. An overload of Claude's servers is no reason to switch.
- An account at its limit stays out until its reset time. Lonca does not go back to it by itself then: it stays where it is until that account
  reaches its limit too. A limit without a reset time, such as a spend limit, keeps the account out until you `use` it.
- An account whose sign-in has ended is passed over. If a sign-in fails only once it is in use, Lonca moves on to the next account in the same
  way. `list` and `lonca doctor` show "needs sign-in", and you get one urgent digest item with the command, `lonca account add claude <name>`.
- When every account is out, you get one urgent item in the digest of a project whose session stopped. Work goes on at the earliest reset,
  within 10 minutes.
- `lonca doctor` shows each account, its limit and the last switch; `~/.cache/ai-runs/setup/lane-watch.log` has each stop, switch and continue.
- After a switch, leads and lanes in Herdr terminals that stopped at a usage limit go on by themselves: Lonca types "The usage limit stop is over.
  Continue what you were doing." into each. It does that at most twice per stop, then tells the lane's lead; `lane-watch` looks again
  every 10 minutes. Paused lanes and sessions that wait on a permission prompt get
  nothing. In a terminal outside Herdr type "continue" yourself; if it shows a menu, press `Esc` first.
- Lonca presses a key in one dialog: `Esc` in the usage-limit menu, never Enter or a number. In Claude's "This session belongs to another
  account" dialog it presses nothing yet and tells you: choose "Continue, and don't ask again" there.
- Sessions with an API key, `CLAUDE_CODE_OAUTH_TOKEN` or their own `CLAUDE_CONFIG_DIR` keep the account they have.
- `add` turns Claude's "This session belongs to another account" dialog off for all your projects (`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`
  in `~/.claude/settings.json`). Restart open leads once for it to count; lanes get it at every start.
- With the second account, `add` also writes `account_auto_switch = true` to `~/.config/lonca/config.toml`, so you find the setting there.
- Waiting logins are in `~/.local/state/lonca/accounts/`, readable only by you, on macOS in the Keychain. A login is moved, never copied, because Claude's refresh
  tokens work once. MCP and plugin sign-ins stay where they are. A switch that a crash cut off is finished by the next command or by
  `lane-watch`; if it cannot tell whose login is left, it deletes nothing, switches nothing and asks you to sign in again to both accounts.
- `forget` is for that case when one of the two can no longer sign in: the other one then settles it. It asks first; `--yes`
  skips the question. `~/.claude` keeps its login, with one exception: if the switch is unsure and the other account has signed in again,
  forgetting `<name>` puts the other account into use and drops `<name>`'s login in `~/.claude`, which can be its last working one.
- A `/login` by hand in Claude is fine. Its login is kept and gets a name at the next switch: "main" if that is free, else one from its email.
- When Omarchy manages more than one Claude account, `~/.claude` is Omarchy's: `add` keeps the new login in a folder of its own, `use` is refused,
  and nothing is switched automatically, except in pinned projects.
- Using several subscriptions of your own to get past a limit is a grey area in Anthropic's terms. That decision is yours.

## Codex

A running Codex keeps the account it started on. So each account has a home of its own, and a switch counts for new and resumed lanes only.

```text
lonca account add codex <name>       sign in once more; the login already in ~/.codex becomes "main"
lonca account use codex <name>       new and resumed lanes start on this account; --project: inside this project's pin
lonca account remove codex <name>    forget the account on this machine, without logging out
lonca account pin codex <name>       this folder's project runs on this account; <name>,<name>: it may use only these
lonca account unpin codex            it uses the account of the other projects again
lonca account run codex [arguments]  start Codex by hand on the account of this folder's project
```

- The first account stays in `~/.codex` and cannot be removed. Each further one gets a folder in `~/.local/state/lonca/accounts/codex/`, readable
  only by you. It holds the login and Codex's databases; sessions, history, settings, rules, prompts, skills and plugins are links to `~/.codex`.
- `add` runs `codex login`. Open its address in a private window. On a Mac, Codex may open your normal browser by itself: close that page.
  When the account's folder is signed in to another account and Codex may be running there, `add` refuses: quit that Codex first.
- `remove` names the files that only this account has (logs, memories, databases) and asks before it deletes them; `--yes` skips the question.
  It refuses while Codex may run on the account, also when a Codex does not show which account it uses, and names the process to close.
- **Lonca never deletes a sign-in by itself.** If its list of accounts is lost, the next Codex command takes the accounts back by the sign-ins in
  their folders. A folder it cannot place stays, and `lonca account list` and `lonca doctor` show it with the command that deletes it.
- **At a usage limit** Lonca pauses the lane and resumes the same session on the next account, within 10 minutes (`lane-watch`). The lane has to be
  idle and must not run a job of its own; otherwise its lead is told once, with the commands. `account_auto_switch = false` turns this off:
  then `lonca account use codex <name>` moves the stopped lanes.
- **A Codex you started yourself is never restarted**, a lead neither. It gets one message with the command to run after you close it:
  `lonca account run codex resume <id>`. If two of them are open in one folder, Lonca cannot tell them apart and does nothing.
- When every account is out, you get one urgent digest item. Work goes on after the reset.
- A pin needs no second sign-in, and running lanes take it at their next pause and resume. Plain `codex` typed in a pinned project is not
  stopped: use `lonca lead` or `lonca account run codex`. With `CODEX_API_KEY` or `CODEX_ACCESS_TOKEN` set, `run` refuses there.
- MCP servers that need a sign-in ask for it once per account. Codex's own session list may show only the sessions of the account you are on;
  `resume <id>` finds the others.
- An account whose sign-in is gone is passed over, and `lonca account list` and `lonca doctor` show "needs sign-in". Unlike with Claude, a sign-in
  that OpenAI ended is noticed only by the lane that fails on it.
- Lonca needs Codex's default, the login in `auth.json`. With `cli_auth_credentials_store` set to anything else in `config.toml`, `add` refuses.
- Omarchy's Codex accounts stay as they are. Once you have added an account here, Lonca's lanes and leads use Lonca's choice.
- Codex has a check, off by default in 0.179, that refuses to resume a session under another account. If a later version turns it on, a lane that
  moves starts a new session with its brief instead, and a session of your own has to wait for the reset.

## On macOS

- Every login is an item in your login Keychain, one per config folder: `Claude Code-credentials` for `~/.claude`, the same name with `-` and
  eight letters or digits for each other one. Lonca never writes a login to a file, and reads and writes the items with `/usr/bin/security`, as Claude does,
  so no permission window appears.
- **A locked Keychain** stops the command, and nothing goes to a file instead. Over SSH it is usually locked: `security unlock-keychain` asks for
  your Mac password, then run the command again.
- Open sessions follow after up to 35 seconds, because Claude keeps what it read from the Keychain for a while. Lonca waits that long before it
  continues a stopped session.
- Claude saves its login in `~/.claude/.credentials.json` when the Keychain is locked, and that file can stay. The next switch removes the old
  login from it and keeps the MCP sign-ins in it.
- MCP sign-ins are in the same item as the login. If they make it larger than about 4000 bytes, the switch is refused before anything
  moves: `security` takes more only on its command line, where other users of the Mac could read it. Update Claude Code and start it once, as
  newer versions keep large ones elsewhere, or sign out of MCP servers you do not need with `/mcp`.
- `lonca account list` and `lonca doctor` tell when the Keychain is locked, an item is missing or too large, or an old login is left in the file.
- A `CLAUDE_CONFIG_DIR` you set yourself has a login of its own, also when it names `~/.claude`: such a session does not follow a switch.

## A project pinned to an account

Run `lonca account pin claude work` in the project's folder. Its leads, lanes and checkers then run on `work` only, in a config folder of
their own; everything else stays in `~/.claude`. Two sign-ins of one account do not disturb each other, like a laptop and a desktop.

- When other projects use the account too, `pin` asks: **sign in once more** (`--sign-in`), or **move the sign-in here** (`--move`), after which
  the other projects no longer use it. Nothing is pinned until every sign-in has worked.
- The automatic switch stays inside the pin. With `pin claude work,private` it goes to the first of the two that is not at its limit; with one
  account it never switches. When the pin is at its limit, you get one urgent digest item, and the work goes on after the reset.
  `lonca account use claude private --project` switches by hand, only within the pin. A usage limit counts for the account everywhere.
- Projects pinned to the same accounts share the config folder and its sign-ins. The order of the last `pin` counts.
- Start a lead with `lonca lead` or from Herdr, and plain Claude with `lonca account run claude`. A prompt in a pinned project on another
  account, after a `/login` to another account, or with an API key set, is stopped with the command that continues the conversation in the
  right place. Other projects are never stopped. Claude started by an editor extension or the desktop app uses `~/.claude`, so its prompts
  in a pinned project are stopped too where Lonca's hooks run.
- History, settings, rules, skills, agents, commands, hooks and plugins are shared with `~/.claude` through links. MCP servers, folder trust and
  MCP approvals are copied from `~/.claude.json` at each start, one way. An MCP server you add in the pinned folder stays there, and
  `lonca account list` names it. MCP servers that need a sign-in ask for it once more, and `unpin` drops that sign-in.
- Changing a pin does not touch running sessions: `pin` and `unpin` list them, and their next prompt is stopped. Lanes take the new
  account at their next pause and resume.
- `unpin` moves a sign-in back to `~/.claude`'s accounts if they have none for that account, or one that is known to have ended. It waits until
  the leads and lanes that run in the pinned folder have ended; `lane-watch` then does it within 10 minutes.
- Lonca never deletes a pinned sign-in by itself. After "sign in once more" both places have one, so `unpin` keeps the pinned one and says so;
  `lonca account list` and `lonca doctor` show it too, with the reason. The same `pin` uses it again without a sign-in.
  `lonca account unpin claude --forget <seat>` deletes it; the message has the whole command. Until then the account cannot be removed.
- `lonca account list` and `lonca doctor` show each pin, its projects and what is missing. A pinned account that needs a new sign-in gets it
  with the same `pin` command.
- Pins are in `~/.config/lonca/accounts.json`, by project folder and never in the repo; sign-ins are in
  `~/.local/state/lonca/accounts/pins/`, on macOS in the Keychain.
- When Omarchy manages your accounts, `~/.claude` stays Omarchy's and Lonca does not know the accounts in it. Run
  `lonca account add claude <name>` first, also for an account Omarchy has: that is the one more sign-in. `pin` then takes it without a question.
