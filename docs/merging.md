# Merging

[← README](../README.md) · What `merge-pr` checks, how evidence is stored, and how to merge without waiting for the whole CI.

## Risk tiers

A script reads the diff and sets the risk tier (docs/tests = low, auth/payments/migrations/CI/dependencies = high, the rest medium). Low needs fewer checks, and you choose per project which tiers merge themselves (`auto_merge`: `off`, `low`, `medium` or `all`). Other PRs wait for your approval in chat; the lead runs `merge-pr` only after it.

## What merge-pr refuses

- `merge-pr` refuses a PR with a CHANGES_REQUESTED review decision or unresolved review threads (it lists them), and checks CI and evidence against the PR head.
- `--wait <seconds>` waits for the project's `required_checks` (all checks when none are set) on check-suite events (`gh event listen`) instead of polling the API, refuses if the PR is pushed meanwhile, and says "still waiting, nothing merged" (exit 75) if they do not finish.
- A high tier names the first files that made it high, and at high the security result must be `CLEAN` or `FINDINGS (n), highest: LOW` with at least n distinct tasks or cards in the result line's note (`SECURITY: FINDINGS (2), highest: LOW (lonca#12, lonca#13)`; those elsewhere in the text do not count). With `board = "files"` the tasks must exist in `.lonca/tasks/`, open or closed; for Kanzo cards only the form is checked.
- MEDIUM at high needs your approval.
- One merge at a time per GitHub repository, from whichever checkout: a second one waits up to 5 minutes and says which project and PR holds the lock and for how long. Merges in other repositories do not wait.

A repo without CI checks needs `wait_for_ci = false` in its project's `.lonca.toml` to merge at all.

You answer yes (in any language), and the lead runs `merge-pr` from the main checkout. It checks CI and the evidence for the PR head before merging.

A new push needs fresh evidence. After `gh pr update-branch`, evidence for the old PR head still counts if Git can reproduce the same tree by merging an ancestor of the current base into that head (`git merge-tree --write-tree`, Git 2.38+). The audit log records that check. For GitHub Enterprise, the command takes the host from the origin URL.

## Evidence

`merge-evidence <run-dir> <lane> verify|review|security [file|-]` stores a checker's result. Only a bare verdict block at the very start or end of its text counts, quoted, fenced or indented lines never; unknown or conflicting verdicts are refused. So is a report whose "Left out on purpose" section is missing or empty, here and at the merge ("none" is enough); evidence stored before this rule needs its checker's section added. The HEAD is checked against the PR's head only when a PR is given with `--pr` or derivable from the lane record, otherwise the output says it was not checked.

Read-only reviewer subagents return their review text to the lead, who passes it verbatim to `merge-evidence <run-dir> <lane> review -`. Verdict words are case-insensitive. `PERF: OK (1-2 ms)` and `SECURITY: CLEAN (scanned)` can include a parenthesized note free of verdict words. Each result still needs its `HEAD: <sha>` line.

## Pause merges

Run `merge-pr --hold "timing the test deployment"` in the main checkout to pause merges for that project, including other repositories under the same project marker. Merge attempts show the reason, and the merge log records both hold changes. Run `merge-pr --unhold` to resume.

## Merge without waiting for the whole CI

Set `wait_for_ci = false` and leads merge as soon as the evidence is ready: checks still running don't block, a failed one still refuses.

Name the fast checks that must be green anyway in `required_checks = ["build", "ci / migrations"]` (the job name, or `workflow / job` as GitHub lists it; only a successful check run counts, not a commit status or a skipped job; running or missing refuses).

A red required check also reports the matching check's state on the current base head.

Slow suites then run on the base branch after the merge; a red base gets a fix PR first.

`pre_merge_check = "<command>"` runs right before the merge, in a checkout of the base branch (so a PR can't change the script that gates it), with `LONCA_MERGED_TREE` pointing at a checkout of the PR merged onto that base, to read as data (also `LONCA_PR`, `LONCA_PR_HEAD`, `LONCA_BASE`, `LONCA_REPO`; the environment holds nothing else but `PATH` and `HOME`, and git hooks are off).

A conflict or a non-zero exit refuses; the full output is in `<run-dir>/<lane>.pre_merge.log`, the merge log gets one status line. The command must not run files from `LONCA_MERGED_TREE`.

Use it for what only the current base can tell, such as migration order.

## Merge method

Git config, per repo:

| Key | What it does |
|---|---|
| `lonca.mergeMethod merge\|squash\|rebase` (per repo) | how `merge-pr` merges; default: what the repo allows, in that order |

## Wait for comments and CI

`gh-wait-comments <repo> <number> [--user LOGIN] [--since TIME] [--timeout SECONDS]` waits for new comments on a pull request or issue: it sends `If-None-Match`, and a 304 does not count against the 5000/h limit; on a PR `gh event listen` wakes it the moment a review is submitted, reads walk further pages when one is full and warn if they hit the comment page cap, the state (per GitHub host) survives a re-arm, and the default timeout is 30 minutes.

CI is waited for with `gh pr checks <n> --watch` or `gh run watch --exit-status` (rule in `AGENTS.md`), never a `gh api` sleep loop, and `lonca status` shows the current core and graphql budget.
