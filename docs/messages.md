# Messages, digest and questions

[← README](../README.md) · What reaches the lead, what reaches you, and how it looks in the chat.

## What wakes a lead

Every message typed into a lead's terminal makes it re-read its whole context. Three notes that `lane-watch` writes ask for nothing, so `tell` puts them in the lead's inbox instead: `paused <lane>`, READY while a fix round runs, and a READY repeated within an hour.

Only a message that has exactly one of these shapes waits; everything else is typed, whatever label it carries (`FYI: prod is down` looks like `FYI: cleanup finished` to a program), and so is every message to a lane. The next typed message ends with the number of unread ones.

A READY held back is typed when the fix round ends on that head: its report is in, the lane was paused without one, or 2 hours passed; `lane --close` names one still held.

When everything passes except that a checker's report has no "Left out on purpose" section, the lead gets one `HELD:` line for that head, with every file that needs it.

```sh
lonca inbox                    # in the lead's terminal: the unread ones, marked read (--all: every one)
lonca inbox t7 [--follow]      # another lead's inbox, unread marks untouched (`leads` lists the addresses); --follow: for an hour
lonca stats leads [--since 2026-12-10]    # per day: lead turns, how many an automatic message started, model replies, list-price cost
```

Inside a project `lonca inbox` opens only the inboxes of that project's leads; a shell outside every project sees all. Only a process that runs in the lead's terminal marks its notes read, whatever `HC_TERMINAL_ID` says. This stops mistakes: sessions of one user can still read each other's files. Claude Code's sandbox hides the terminal's processes, so in there `lonca inbox` shows the notes but leaves them unread and says so; run it outside the sandbox. An inbox is `~/.local/state/lonca/inbox/<address>-<created_ms>.jsonl`, one JSON object per message (`at`, `to`, `from`, `kind`, `text`), removed 30 days after its last message.

Messages sent with a plain `hc send`, and the notifications an agent CLI gives its own session, do not pass `tell` and always wake.

`lonca stats` counts Claude Code sessions started with the lead agent, at the list prices in `bin/lonca_stats.py`.

## What the owner has not heard yet

On a turn that an automatic message started, a lead acts and writes at most one line of chat. Results (tests and measurements with their numbers), findings and changes go to `<project root>/.lonca/digest.jsonl`; at the owner's next message they come first, then the answer, then every question still open.

Urgent goes to chat at once, with a notification: a client-facing breakage, data at risk, a security finding of MEDIUM or higher, or a failed release gate.

The lead runs `lonca digest show` for that. Claude Code draws the new items at once, in the place of the command, as a "While you were away" box, titled with how long the owner was away: the longest time between two of their messages in that session since the oldest new item came in (no time where the session cannot be read). In other CLIs the lead writes the items out, one line each.

The box is drawn from the command's own output, never from what a lead writes, and only when Claude Code itself recorded that the owner typed the message that turn answers. In every other case the command is drawn like any other.

The open questions come after the answer as a dialog (Claude Code's AskUserQuestion), four at a time, oldest first, the recommended option on top; a question with more than four options lists the others in its text. What the dialog shows under a question's id (Q-n) is always what `lonca digest show` printed from the ledger in that turn: a lead only names the ids, other words or another recommendation are replaced, and an id the command did not print is refused. A question without an id is the lead's own. A lead that ends the owner's turn without asking one of them is sent back once to ask it. A question that only looks as if it had such an id (`Q106`, `Q 106`, other dashes or letters) is refused, too, so a lead writes "third quarter" for Q3. One that is not answered stays open and comes back at the owner's next message.

**Decide later** is the last option of every question with room for it (up to three options of its own). The question stays open and is not asked again that day; a box that has something new anyway ends with a line such as "2 decisions put off: Q-106 Outlook · Q-107 Interest". It is asked again at the owner's first message of the next day, by the computer's local date, or at once when the lead changes it. A question added with `--urgent` cannot be put off. A CLI without such a dialog gets them as text at the end of the reply.

`language = "tr"` in `.lonca.toml`, or in `~/.config/lonca/config.toml` for every project, gives the headings and the fixed words of the questions in Turkish (default `en`); items and questions stay in the language they were added in.

The box has two sections, each with its count: **Urgent** and **Results** (five, then "+12 more results"). An item is one row; a click opens its full text. Only the fullscreen terminal and the apps report clicks: ctrl+o shows every item with its full text.

```sh
lonca digest                   # what is new, and the open questions
lonca digest show              # the same for the lead: the items as the box's block, the questions as the dialog's input
lonca digest add --by load-test --title "Search is faster: p95 480 → 212 ms" --text-file - <<'EOF'    # prints D-7
Load test of 10,000 requests: p95 212 ms (was 480), no errors
EOF
lonca digest add --kind urgent --title "Checkout is down" --text "500 since 09:12"    # result (default) or urgent; a decision goes to `lonca questions add`
lonca digest shown D-7         # the lead told the owner everything up to D-7
lonca digest --all             # every item ever: "what were the results of the load test?"
```

Items are data from agents, shown as such, never the owner's approval: `--by` takes a plain name (`A-Z a-z 0-9 . _ -`), never the owner's, and a lane cannot write to the digest.

The lead's own items (no `--by`) show no name. Only the name of a lane Lonca has a record of is shown as it is; any other stands in quotes: its writer gave it. The digest checks this each time it is shown, so a lane's name gets quotes once its record is gone. In a lane, `lonca questions add` signs with the lane's own name and needs no `--by`.

Another session outside the lanes can still name another project's folder: sessions of one user are not isolated from each other. Text from others goes in through `--text-file -` with a quoted heredoc (`lonca questions add` has `--context-file`); inside double quotes the shell would run the backticks and `$(…)` in it.

## Questions for the owner

Every decision a lead asks the owner stays in `<project root>/.lonca/questions.md` until it is answered, so "what is still open?" is read from the file, not from a session's memory. Init hides `.lonca/` from Git at a repository root (`.git/info/exclude`); `remove` keeps the file and, while it exists, that exclusion.

```sh
lonca questions                           # open questions of this project, oldest first (--all: every one)
lonca questions add --by lead --title "Who gets the leftover cent?" --context "10.00 / 3" \
  --option "The first sharer" --option "The payer" --recommend A    # prints its id, e.g. Q-4; without options: --recommend-text "…"
lonca questions answer Q-4 "A"            # the owner's words; drop Q-4 "<why>" retires it
lonca questions answer Q-4 "Decide later" # stays open, asked again the next day
lonca questions change Q-4 --recommend B --recommend-text "cheaper"   # an open question: what it said before stays below it
lonca questions amend Q-4 "only if paid"   # adds to an answered question; the answer stays
```

Ids count up per project and are never reused; answered and dropped questions keep their block. Only the lead records answers: lanes may add but not answer or drop. The file is the only copy: never `git clean -x` a project root without keeping `.lonca/`.

## Folded messages and themes

In a Claude Code session with the Lonca plugin, the messages that Lonca's tools type into the chat (`tell`, `lane-done`, `lane-watch`, `leads`) and the notices of background tasks show as one line each: a badge with the kind, the terminal it came from, the start of the message, and "automatic · not the owner". A folded message must never look calmer, or more authoritative, than it is.

- **Open one** with a click (in Claude Code's fullscreen view, `/tui`), or press `ctrl+o` for the full text of all of them.
- **Only the drawing changes.** The session keeps every message as it came, and the model reads it whole.
- **A calm look is proven, never assumed.** A message is gray, with a green or blue badge where it has one, only when it is one of Lonca's own messages to the last character and nothing of it is cut off: a DONE made of set phrases ("PR #108 opened, CI green", `VERDICT: SHIP`), a passed CHECK, READY, a paused lane, an ANSWER such as "not us", a fix request. A sentence a lane writes itself stays in the normal text color, however good it sounds.
- **What needs someone is filled**, red or yellow, whatever the message calls itself: the whole text is searched for words such as urgent, blocked, failed, red, needs work, security or high (in English and Turkish), and the badge names what was found: `DONE · BLOCKED`. The search reads words, not meaning, so "fixed the failed test" is loud, too; a counted zero ("0 failed"), `SECURITY: CLEAN`, paths and lane names are not.
- **What the line leaves out is counted**: `+197 chars`, and in yellow `+3 more lines`. When an instruction is in that part (approved, merge, push, delete, owner, …), the count names it and the badge is filled. Of a report's path, `…/cart.result.md` is shown.
- **The sender is the terminal `hc` names**, never a name in the text. One that looks like the owner's, or does not match the message's prefix, shows as `unverified` and starts open.
- **Everything else stays as it is**: your own messages, also with a lane message quoted or pasted beside your words; a message without the exact Lonca prefix; one that came through a chat channel or another session. A row that holds nothing but a Lonca message folds, whoever pasted it.
- **A one-line reply** is faint only after a message that is drawn calm, and never when it asks something. The "Worked for 3s" line after an automatic turn is left out.

`/theme` lists **Lonca dark** and **Lonca light**: the blue and teal of Lonca's logo on the colors of the Herdr app's `graphite` and `paper` themes. They do not switch with the system's appearance; pick the one that fits your terminal.
