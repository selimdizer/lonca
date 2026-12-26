# Skills-only use: a Lonca command is not on PATH

- No `lane`: dispatch each worker as a subagent in its own git worktree and branch, with the same brief, and read its result; checkers get their own copy of the head.
- No `merge-pr`: never merge a PR yourself; report it ready and ask the owner to merge.
- No `~/lonca/bin/test-slot`: run the command directly.
- No `lonca` ledger, `deja`, `merge-evidence`, `merge-tier` or work list (`lonca tasks`, Kanzo): read memory and the project's decision files, keep checker results in `$RUN` and derive the tier by the path rules in `~/lonca/bin/merge-tier` and its docstring (docs/tests low; auth, payments, migrations, CI, dependencies and rules files high; the rest medium), and put open questions in the report.
- No `gh-wait-comments`: wait with `gh pr checks <n> --watch` or `gh run watch --exit-status`, and check comments once before reporting.
- Non-code work (writing, research, notes): no git worktree, branch, PR or CI is needed unless the owner asks; the same rules apply without them.
