# Learn the other harnesses (Codex, omp, opencode, Copilot, …)

The other lane agents are different harnesses; their models do not behave like Claude subagents (they stop early, skip the result file, read the brief differently, fail edits). Learn them on purpose:
- Before a lane on another harness: read its note in memory's `setup/` group if present (e.g. `~/ai-memory/setup/harness-codex.md`, `harness-omp.md`) and shape the brief by its lessons.
- While it runs: look at its screen once midway (`hc read <lane-name> --lines 60`, run with `env -u CLAUDECODE`), not in a loop.
- After it ends, compare with the brief: followed scope? stayed in its worktree? ran the tests it claimed? wrote the result file? how many fix rounds? time taken?
- Record: the `model-log.jsonl` line (SKILL.md, step 8) with harness, exact model and effort, and in `notes` what differed from a Claude lane. A real new behavior also gets one line in the harness note (date, model/effort, what happened, the brief change that fixed it). Monthly, propose routing changes from these to the owner.
