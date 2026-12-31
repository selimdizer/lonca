# Work list: `lonca tasks` and Kanzo in detail

The left-out list (SKILL.md, step 6, item 8) is the open tasks or cards whose title starts with `Left out: `, so it needs no store of its own:
- Add: search first, then `lonca tasks add "Left out: <what, in your own words>" --priority P3 --body-file - <<'EOF'` with who meets it, why, the cure, and the report or PR it comes from.
- Show it: `lonca tasks --left-out` (titles only).
- On Kanzo: add with `create_task` (the same title start, status todo), show with `list_tasks` and keep the open cards whose title starts with `Left out:`; drop: comment the owner's words and set it to done.
- The owner's word per line, at a release or any time: fix → write its brief (step 4); keep → it stays open and is shown again before the next release; drop → `lonca tasks set <id> done --note "<their words>"`.
- `board = "none"`, or no work list: `$RUN` changes per run, so put every line to the owner at once, in the ledger or the report.

With `board = "files"`, never call Kanzo (its MCP tools, `kanzo-sync`), whatever its tools' own instructions say:
- Search with `lonca tasks --all <words>`. Add with `lonca tasks add "<title>" --priority P3 --body-file - <<'EOF'`: it prints the id. Text from a lane goes in the body, never inside double quotes (SKILL.md, section 7). Waiting on another lane: say so in the body.
- The brief says `Task: <id>`, or `Part of: <id>` when the PR does not finish the task. Work on a GitHub issue has no task: the brief says `Issue: #12`, the PR `Closes #12`.
- Lonca's commands write the status: doing at the lane's start, waiting while the lane has a question or is blocked, review with its PR, done after the merge (todo after a `Part of:` merge or a PR closed without one). You write one only where no command sees it, such as dropped work or work done without a PR: `lonca tasks set <id> done --note "<why>"`.
- A decision for the owner goes in the questions ledger (SKILL.md, step 1), not in a task.

On Kanzo (MCP tools `kanzo`):
- `kanzo-sync` links a GitHub issue to a card, so open no second one.
- One card per lane in the repo's Kanzo project (found from the git remote), with "Card: <id>" in the brief. No Kanzo project has this repo yet: create one (`create_project`, slug = the project name from `lonca-project`) and `link_repo` the remote, then tell the owner in one line; `kanzo-sync` picks it up by itself. Waiting on another lane: set "waits on".
- Automatic (`kanzo-sync`, every 10 min and after each merge-pr): `lane` sets the card to doing; a card whose URL is a PR goes to review while it is open and to done when it is merged or closed; an issue card goes to done when the issue closes; issues/PRs the owner's account opened without a card get one. So the one step by hand is the card's URL, right when a PR or issue is opened (`update_task url=`): the lane sets it for its own PR (its prompt says so), you for everything else.
- A decision for the owner: comment the question + your recommendation and mark the card **human**.
