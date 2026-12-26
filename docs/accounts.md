# Several Claude accounts

[← README](../README.md) · `lonca account`: sign in once per subscription, then switch.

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
- After `use`, leads and lanes in Herdr terminals that stopped at a usage limit go on by themselves: Lonca types "The usage limit stop is over.
  Continue what you were doing." into each. It does that at most twice per stop, then tells the lane's lead; `lane-watch` looks again
  every 10 minutes and logs what it did in `~/.cache/ai-runs/setup/lane-watch.log`. Paused lanes and sessions that wait on a permission prompt get
  nothing. In a terminal outside Herdr type "continue" yourself; if it shows a menu, press `Esc` first.
- Lonca presses a key in one dialog: `Esc` in the usage-limit menu, never Enter or a number. In Claude's "This session belongs to another
  account" dialog it presses nothing yet and tells you: choose "Continue, and don't ask again" there.
- Sessions with an API key, `CLAUDE_CODE_OAUTH_TOKEN` or their own `CLAUDE_CONFIG_DIR` keep the account they have.
  A [headless API lane](lanes.md#headless-api-lanes) uses no account's quota or login; only its sessions are kept in the active account's config folder.
- `add` turns Claude's "This session belongs to another account" dialog off for all your projects (`CLAUDE_CODE_DISABLE_ACCOUNT_DIALOG`
  in `~/.claude/settings.json`). Restart open leads once for it to count; lanes get it at every start.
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
