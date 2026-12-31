---
name: verify
description: Prove a lane is done by running the same checks its CI runs, or the project's own checks when it has no repo or CI. Use before reporting a lane as done or opening a PR. If the project has its own verify skill (project skills live in the project root, the folder with `.lonca.toml`, under `.claude/skills/`, e.g. `verify-shop`), use that one instead.
---

# Verify a lane (any repo)

Read `~/lonca/standards/engineering.md` when judging what counts as done.

## 1. Project skill first
If a `verify-<project>` skill matches this repo, follow it and stop here. For work with no repo or CI (docs, notes, a plain folder), use the checks the brief or project names; if none exist, say what you verified by hand.

Done when the recipe to follow is chosen.

## 2. Find what CI runs
Read `.github/workflows/*.yml` (jobs that trigger on the changed paths), then `Makefile` / `justfile` targets, `package.json` scripts, `pyproject.toml`, `go.mod`, `Move.toml`. Read the files; don't guess commands. No CI files: use the project's documented test, lint, typecheck and build commands.

Done when every check that applies to the change is listed with its exact command.

## 3. Run them on your own copy
Run the steps in your own copy of the head, same commands, same order: `lane --check <lane|pr> verifier` prints the path when `lane` is available; otherwise make a detached worktree (`git worktree add --detach <path> HEAD`) or use the lane's worktree; with no git repo, run in the folder the brief names. Run the focused tests for what changed; the project's required checks and CI cover the rest. A wider suite only when the brief or the risk calls for it, through `~/lonca/bin/test-slot -- <command>` (`--class short` for a suite of a few minutes), or directly when `~/lonca/bin/test-slot` is absent. A suite passed only if you can quote its own summary line (e.g. `42 passed`) and its exit status is 0: no such line, or a `NOT RUN` line, means not verified. A pipe (`| grep`, `| tail`) hides the exit status unless you `set -o pipefail`.

Done when each check has run, or is listed as not run with the reason.

## 4. Added files and leftovers
In a git worktree, `git status --porcelain --ignored` must show no new `!!` that the code needs (ignored files pass locally, fail in CI). Leave the worktree as you found it: run Python with `PYTHONDONTWRITEBYTECODE=1`; remove caches your runs created (`git status --porcelain` before and after). In a plain folder, check that no generated file or cache the change needs is left out of the project.

Done when the copy has no untracked build leftovers and no required ignored file.

## 5. Exercise the change for real
When the change is user-facing, drive it the way a user would: run the CLI, hit the endpoint, open the page. A unit test alone does not prove it.

Done when the changed behaviour was observed, or the report says why it could not be.

## 6. Move (Sui)
Use the Sui version the repo's CI pins (`SUI_VERSION` in `.github/workflows`); with Lonca's Sui extra (`install.sh --sui`) the `sui` on a lane's PATH already picks it. A newer toolchain rewrites `Move.lock` revs: unless the lane changed dependencies on purpose, `git diff --quiet -- '*Move.lock'` must hold after your runs; restore a rewritten lock with `git checkout -- <file>` and report a stale lock.

Done when any Move lock is unchanged or the stale lock is reported.

## 7. Report
Report per check: command → pass/fail with key output lines, then "Not verified", then "Left out on purpose" (a gap you saw and did not count as a failure: what, who meets it, why, cure; or "none"). Anything you could not run (missing service, credentials, platform) is FAIL / not verified, never OK.

Done when the report names every check with its result, every gap under Not verified, and Left out on purpose.
