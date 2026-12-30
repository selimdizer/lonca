---
name: security-check
description: Security pass for every finished lane - local scanners on the diff, then a risk-based review; deep differential review when the change touches auth, access control, queries, secrets, money, file/URL handling, crypto, external calls or LLM prompts/tools. Use after a lane passes verification, before the PR is reported.
---

# Security check (every lane)

Read-only. Never print secret values (name file:line only). Reports go to `$RUN/<lane>.security.md`, never into the repo. `<base>` below is the brief's `Base:` line, else the lane record's `base` (`<result>.lane.json`), else the remote's default branch. At tier low the lead may ask for the scanners only: do steps 1 and 4, with `risk level: not classified (tier low)`. With no git repo or diff, review the files the brief names as the change: use `HEAD: none`, run the scanners on those files (step 1), and put `differential-review` under Not verified.

## 1. Scanners
Run on your own copy of the head: `lane --check <lane|pr> security-auditor` prints it when `lane` is available; otherwise make a detached worktree (`git worktree add --detach <path> HEAD`) or use the lane's worktree. Scanners are optional tools: one that is not installed or fails to run is skipped and listed under "Not verified"; the review in step 3 still runs.
- Secrets: `mise exec gitleaks@8.30.1 -- gitleaks git --no-banner --log-opts="origin/<base>..HEAD"` (only the lane's commits; plain `gitleaks` if installed; keep the pin when you bump it, so a new release cannot change what a check sees). Without git: `mise exec gitleaks@8.30.1 -- gitleaks dir --no-banner <path>` for each file or folder the brief names.
- Code patterns: `uvx --python 3.13 'semgrep==1.189.0' scan --config p/default --metrics off --quiet $(git diff --name-only origin/<base>...HEAD)` (metrics off keeps code local; plain `semgrep` if installed; pinned for the same reason). Without git: the same command with the named paths.
- Go dependencies/stdlib: `govulncheck ./...` in each changed Go module.
- New or upgraded dependencies (go.mod, package.json, lockfiles, pyproject, Move.toml): use the `supply-chain-risk-auditor` skill on just those packages; `npm audit --omit=dev` for changed Node apps.
Say which scanner ran and which failed to run.

Done when each scanner either ran or is listed under Not verified with the reason.

## 2. Risk classification
HIGH if the diff touches any of: authn/authz, tenant or row checks, SQL/queries, secrets/config, money or billing, file paths/uploads/URL fetching, crypto, deserialization, shell/exec, external calls, LLM prompts or tool definitions, CI/workflows, smart contracts (Move). Otherwise LOW. A refactor of HIGH code is HIGH.

Done when the change has a risk level and the paths that set it are named.

## 3. Review
- LOW: read the diff once for the list in step 2 and for unsafe defaults (debug on, CORS `*`, verbose errors to users).
- HIGH: run the `differential-review` skill on `origin/<base>...HEAD`, writing its report to `$RUN/<lane>.security.md`. For Move contracts also check capability/ownership checks, object transfer rules and arithmetic overflow paths.
- Every finding through the `fp-check` skill before it is reported; drop the false positives, say how many were dropped.

Done when every candidate finding is confirmed or dropped with its reason.

## 4. Output (at most 30 lines)
one line, either `SECURITY: CLEAN` or `SECURITY: FINDINGS (<n>), highest: <LOW, MEDIUM or HIGH>`, e.g. `SECURITY: FINDINGS (2), highest: MEDIUM` (the worst finding's severity, not the diff's risk class; never `FINDINGS (0)`, that is `CLEAN`). At tier high a LOW result carries one distinct task or card per finding in its note, `SECURITY: FINDINGS (2), highest: LOW (lonca#12, lonca#13)` (flush left, no list marker, no verdict words in the note; with `board = "files"` each must be a task that exists, for Kanzo cards syntax only, so `lonca#12` and `lonca#012` differ; `FINDINGS (0)` is not a result, write `CLEAN`); MEDIUM at high needs the owner's approval. Then `HEAD: <git rev-parse HEAD you checked>` (without git, `HEAD: none`) and the risk level, then each finding: `file:line — issue (CWE) — exploit scenario — smallest fix — confidence`. Then "Not verified" (without git, name `differential-review` as not run), then "Left out on purpose" (a risk you accepted: what, who meets it, why, cure; or "none"). Findings that do not fit in 30 lines get one line each and go past it; never drop one. A HIGH finding blocks the PR report until fixed or the owner accepts it.
Without `lane` or a PR, write the same lines to `$RUN/<lane>.security.md` and report them back to the lead.

Done when the verdict line, head, findings, Not verified and Left out on purpose are in the report.
