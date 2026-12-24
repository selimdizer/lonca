# Lonca dashboard and folded lane messages

A proposal, researched on 24 December 2026 against Herdr app source `3178841` (after release 0.1.21), hc 0.1.23, Herdr TUI 0.9.5 and Claude Code 2.1.355.

## Answer

- **Both wishes are possible with public extension points.** Neither needs a change in Herdr or Claude Code first.
- **The panel is a Herdr app mod**: a native, docked panel in the app on the Mac, fed by one read-only command on the machine that runs the lanes.
- **The folded messages are a Claude Code mod** inside the Lonca plugin: it redraws matching user messages as a chip and leaves the stored message alone.
- **`herdr-plugin.toml` cannot do the panel.** It belongs to the Herdr TUI, a different program from the desktop app.

## What Herdr allows

Two programs share the name:

| | Herdr TUI (`herdr`) | Herdr app (`herdr-app`) |
|---|---|---|
| Extension | `herdr-plugin.toml` ([docs][tui-plugins]) | layouts and mods in `~/.config/herdr-app` ([guide][app-guide]) |
| Placement | `overlay`, `popup`, `split`, `tab`, `zoomed`; no docked sidebar | docked `left`, `right`, `top` or `bottom`, any block of a layout, a pane, a tab, a dialog, a popup, a floating window |
| Drawing | terminal programs only; "native non-terminal plugin UI" is not in plugin v1 | native elements described in JavaScript; no HTML, CSS or web view |
| Colors | the terminal's | `theme()` tokens; own `themes/<name>.json`; per-layout colors and fonts |
| Refresh | the program redraws itself | redraws by itself when spaces, agents or terminals change; `cx.timer.every(ms)` for other data |
| Alerts | `herdr notification` | in-app `notify()`, Dock badge `setBadge()`; `systemNotify()` is in the source but not in the released API |

The rest of this section is about the app, which is what the owner uses.

- **Opening a lane:** `run("agent.focus", { terminal: "<machine>/t9" })` shows an agent's terminal, sub-agents included. `terminal.peek` shows it over the current tab.
- **Remote data:** `exec(cmd, args, { on: machine })` and `readTextFile(path, { on: machine })` reach the machine that runs the lanes over Herdr's own connection.
- **Live data at no cost:** `terminals()` carries every terminal's `hc` labels and status and is pushed. A label that Lonca sets with `hc label` reaches the panel without a poll.
- **No remote file watch:** `watchFolder` is local only ([#1283][i1283]).
- **Calls have a price:** each `exec`, and each remote file read, starts a local `hc` process. Since 0.1.18 that forks the whole app ([#1529][i1529], open), and one user links periodic macOS freezes to a mod that calls `exec` every 15 s ([#1768][i1768], open, cause not confirmed). The panel must make one call per refresh, at a slow pace, and none while the window is hidden.
- **Trust:** a mod is unsandboxed code with the user's access ([security][app-security]).

Community layouts already combine lanes, CI state and quota in one sidebar ([gallery][gallery]), so the form is proven.

## What Claude Code allows

A plugin can ship a *mod*: functions that run inside Claude Code and can redraw parts of it ([overview][cc-mods]).

| Question | Answer |
|---|---|
| Fold or restyle certain user messages? | Yes. A `ui.render` hook on `UserMessage` receives the row's text and origin and can return its own drawing. It "draws in the row alone: the stored message … stay[s]", so the lead still reads the full text ([render sites][cc-ref]). |
| Expand on click? | Yes, with a `Button`. Clicking in the terminal needs fullscreen rendering ([fullscreen][cc-full]). `ctrl+o` always shows the full text if the mod steps aside when `isExpanded` is true. |
| A panel beside the chat? | Yes. `$.ui.open` docks a pane beside the transcript in a wide fullscreen terminal and puts it above the prompt otherwise. A pane the user did not ask for needs 144 columns. |
| Terminal or desktop app? | `UserMessage`, `Pane` and `Button` draw in the terminal, the Claude Desktop Code tab and VS Code. In a Desktop SSH session, a mod installed only on the Mac does not run. |
| Settings hooks instead? | No. They cannot draw, and `MessageDisplay` covers assistant text only ([hooks][cc-hooks]). |

**Checked with a prototype** (27 lines, not in this PR). `claude plugin validate` accepts it and `claude plugin test` gives `7 pass, 0 fail`: `<hc from=…>`, `[LONCA lane … via tell: …]` and `[LONCA lane-watch: …]` fold; pressing expands; `isExpanded` shows the original; an owner message stays as it is, even when it quotes a lane prefix in the middle. The test harness stands in for the interface, so a live session is still to be tried.

### Delivering without a user turn

`tell` types into the lead's terminal, so Claude Code sees owner input. These are the alternatives:

| Route | Wakes an idle lead? | Fit |
|---|---|---|
| Mod reads an inbox and calls `$.prompt.submit` | Yes; `wait: false` enters a running turn | **Best later step.** The turn carries `origin: plugin`, and the model reads it as a plugin's message. Nothing is typed into a dialog or the owner's draft. |
| `$.session.append` (a named row) | No, it waits for the next turn | Good for FYI notices only |
| Settings hook with `additionalContext` | No, it rides on another event | FYI only |
| Settings hook with `asyncRewake` | Yes, once per hook run | Needs a watcher restarted after each message |
| Background task or monitor | Yes, as a task notification | The lead must keep a watcher running |
| Channel (MCP server push) | Yes | Research preview; our own channel needs `--dangerously-load-development-channels` ([channels][cc-channels]) |
| Tool result | No, the lead must ask | Not a push |

Folding alone solves what the owner sees. Changing delivery adds safer provenance, but it needs an acknowledgement and a fallback to `tell` for leads without the mod (Codex leads, older Claude Code).

## Data Lonca has

| Panel part | Source | Gap |
|---|---|---|
| Questions | `<project>/.lonca/questions.md`, `lonca questions` | no JSON output |
| Other items for the owner | Kanzo cards (human, escalated) | optional: the board is not required |
| Merge approvals | `ready_head` in the lane-watch state; `merge-pr --dry-run` | tier and "waits for approval" are not stored |
| MEDIUM findings | `SECURITY:` line in `<run>/<lane>.security.md` | parse with the `merge-evidence` rules |
| Leads | `leads --json`: project, address, agent, role, status, doing, where, folder | none |
| Lanes | `*.lane.json`: name, project, card, agent, `plan.effort`, lead, repo, branch, base, result, started; `lanes` joins it with `hc` | `lanes` has no JSON output; model sits inside the agent string |
| Lane state | `~/.local/state/lonca/activity/<id>/watch/*.json`: paused, closed, round_at, round_items, notified, notified_causes, pr_bad, ready_head | stuck reason is a sent message, not a field |
| PR and CI | GitHub through `gh`, found by branch | not cached; needs a cache to respect the API limit |
| Gates | `<lane>.verify.md`, `.review.md`, `.security.md` (verdict and `HEAD:` lines) | none |
| Claude quota | mod call `$.session.usage()`: window, percent used, reset time | must be written to a file by a running session |
| Codex quota | last `rate_limits` entry in the session rollout: `used_percent`, `window_minutes`, `resets_at` | as old as the last Codex turn |
| Limit reached | `~/.local/state/lonca/provider-limits.json`: at, message, lane | none |
| Machine health | `health.json` (open alerts), last block of `health.log`, `mem.log` (largest processes); `lonca_health.py` | text log, no JSON of the current values |
| Merges, releases | `merge.log`; git tags and GitHub releases | releases need a cache |
| Test results | verdict files and CI checks | no structured record of a run's counts |
| Lane messages | `~/.cache/ai-runs/setup/tell-queue` (undelivered only) | **no log of delivered messages**: the inbox needs one |

## Recommended architecture

```text
machine with the lanes                             Mac
┌─────────────────────────────────────┐            ┌─────────────────────────┐
│ records, watch state, verdicts, gh  │            │ Herdr app               │
│        │                            │  one exec  │  mod "lonca" (docked)   │
│        └─► lonca status --json ─────┼───────────►│   sections, inbox       │
│ hc labels and status ───────────────┼── pushed ─►│   click → agent.focus   │
│ tell ─► messages.jsonl              │            │  theme "lonca"          │
│   └───► lead's Claude Code          │            └─────────────────────────┘
│          plugin mod: fold, quota    │
└─────────────────────────────────────┘
```

- **Herdr app owns the overview.** It spans all projects and leads, stays docked, and opens terminals. A Claude Code pane sees one session and takes width from the chat.
- **Claude Code owns the chat.** Only a mod inside the session can fold a message. The same mod writes the quota reading to a state file.
- **Lonca owns the data.** `lonca status --json` is the one place that joins sources. The panel never parses Lonca's files, so their format can change freely. It is read-only, answers from local state, and caches GitHub data.
- **Live state comes from `hc`,** not from the poll: working, blocked and idle change at once; the rest refreshes every 60 s and when the panel is clicked.
- **Theme:** `themes/lonca.json` from the logo colors (`#2858D6`, `#13B5C0`, `#142952`, `#CBDDEB`, `#F1F8FC`). The mod uses `theme()` tokens only, so it also fits any other theme.
- **Shipping:** the app's files live on the Mac, so the mod folder is copied there. The app does not read `herdr-plugin.toml`; the existing manifest keeps serving TUI users.
- **The panel only shows and opens.** Merge approval stays in the conversation, as the rules require. Approval buttons would be a separate owner decision.

## First small version

Two independent steps, each useful alone.

1. **Fold lane messages.** Add the hooks module to the Lonca plugin. One chip per message: sender and first line. `QUESTION`, `STUCK`, `STALLED` and `CHECK` failures get a warning color, so folding never hides something urgent. Done when: in a live lead session a `DONE` folds, a click expands it, an owner message is unchanged, and the lead still acts on the message.
2. **Panel with three sections.** `lonca status --json` (open questions, PRs that wait for approval, leads and lanes) and a docked mod that shows *Waits for you*, *Lanes by project* and a one-line machine health footer. A click opens the terminal; a lane without one opens its report. The Dock badge shows the number of items that wait. Done when: it runs for a day on the Mac without a freeze and matches `lanes` and `leads`.

Then, in order: message log and inbox; quota; PR, CI and gates; releases and test results; delivery through `$.prompt.submit`.

## Upstream asks for Herdr

Nothing here blocks the first version. Items with a number exist already: add our case there.

| Ask | Why |
|---|---|
| `watchFolder(path, { on })` ([#1283][i1283]) | replaces the 60 s poll |
| A long-lived remote process channel for mods ([#1046][i1046]) | a push stream from `lonca status`, no process per refresh |
| Start mod processes without forking the app ([#1529][i1529], [#1768][i1768]) | makes frequent refresh safe |
| Release `systemNotify` ([#120][i120]) | native alert when something waits for the owner |
| Alert when a sub-agent is blocked ([#1789][i1789]) | a lane's `hc` parent is its lead, so its alert may stay silent; check first whether this also holds for a lane with its own tab |

## Questions for the owner

1. **Which step first?** Recommended: folding. It is the smaller change and stands alone.
2. **Which messages fold?** Recommended: all automatic ones, with a warning color for those that need action. The alternative keeps `QUESTION` and `STUCK` open.
3. **Panel position?** Recommended: docked right, so Herdr's own agents list stays on the left.

## Not verified

- The Herdr mod itself: the app is not on the machine used for this research, so nothing was run there. The app version on the Mac is unknown.
- Folding in a live session: clicking the chip, and messages that arrive while the lead is working.
- How a Claude Code version without mods treats a plugin that ships a hooks module.
- `$.prompt.submit` delivery: read in the type declarations, not tried.

[tui-plugins]: https://herdr.dev/tui/docs/plugins/
[app-guide]: https://github.com/herdrdev/herdr-app/blob/3178841720b12451d9a09e21ec2a09a6b5279776/defaults/AGENTS.md
[app-security]: https://github.com/herdrdev/herdr-app/blob/3178841720b12451d9a09e21ec2a09a6b5279776/docs/security.md
[gallery]: https://herdr.dev/gallery/
[i120]: https://github.com/herdrdev/herdr-app/issues/120
[i1046]: https://github.com/herdrdev/herdr-app/issues/1046
[i1283]: https://github.com/herdrdev/herdr-app/issues/1283
[i1529]: https://github.com/herdrdev/herdr-app/issues/1529
[i1768]: https://github.com/herdrdev/herdr-app/issues/1768
[i1789]: https://github.com/herdrdev/herdr-app/issues/1789
[cc-mods]: https://code.claude.com/docs/en/plugins/mods/overview
[cc-ref]: https://code.claude.com/docs/en/plugins/mods/reference#render-sites
[cc-full]: https://code.claude.com/docs/en/fullscreen
[cc-hooks]: https://code.claude.com/docs/en/hooks#messagedisplay
[cc-channels]: https://code.claude.com/docs/en/channels-reference
