# Merging: evidence and merge-pr in detail

Read this when you store a checker's result or merge a PR. When you may merge: SKILL.md, "Merging".

## Store the evidence
Store each checker's own result with `merge-evidence <run-dir> <lane> <verify|review|security> [file|-] [--pr <n>]` (text from a file or stdin; for the PERF result of perf-check use `verify`). It keeps the text verbatim, finds the verdict, PERF and HEAD lines (the exact words merge-pr accepts; one value each) only as a bare block at the very start or the very end of the text (quoted, fenced or indented lines never count; two different bare verdicts refuse), appends them as the final lines into `<lane>.verify.md` / `.review.md` / `.security.md`, refuses an unknown word. It refuses a report without a "Left out on purpose" section (`merge-pr` does too): the checker adds it, never you. It also refuses a HEAD that is not the PR's head (the PR from `--pr` with the lane record or `-R <repo-dir>`, else from the lane record; with neither it says HEAD was not checked). A re-check appends; the last verdict counts for the HEAD right after it; a push after the checks means re-check.

At tier high a LOW result carries one distinct task or card per finding in its note, `SECURITY: FINDINGS (2), highest: LOW (lonca#12, lonca#13)` (flush left; with `board = "files"` each must be a task that exists: add it before you store the result; for Kanzo cards syntax only, so `lonca#12` and `lonca#012` differ; `FINDINGS (0)` is not a result, write `CLEAN`); MEDIUM at high needs the owner's approval.

## Merge
Then run `merge-pr <repo-dir> <pr> <run-dir> <lane>` (`--dry-run` first shows the tier and whether the project's `auto_merge` covers it; `--wait <seconds>` first waits for the project's `required_checks` (all checks when none are set) and, if they do not finish, prints "still waiting, nothing merged" and exits 75; give the shell call a timeout longer than the wait). It re-checks CI and the evidence, takes the risk tier from the diff (you may only raise it, with `$RUN/<lane>.tier`), and merges.
