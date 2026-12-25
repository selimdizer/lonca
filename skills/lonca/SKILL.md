---
name: lonca
description: Set up a folder for Lonca, add a project, inspect its active settings, or enable lanes and merge-pr when the user wants them outside a project.
---

## Status and setup
Run `lonca status <folder>` and report the project root, enabled agents and any guard warnings. For a status question, stop there.
What the project is doing (questions, ready PRs, lanes, tasks) is in `lonca status --json`, run in its folder: that project only. Another project's state is asked of its own lead.

If `lonca` is not on PATH, this skill needs the Lonca runtime: say it is not installed, give `git clone https://github.com/selimdizer/lonca ~/lonca && ~/lonca/install.sh`, and suggest the standalone skills (`README.md`, "Use only the skills") for work that needs no runtime. Do not set up the folder by hand.

In a lane, send the setup request and folder to your lead and wait. Leads and owner sessions can run init.

For setup, ask which agents to enable if the user hasn't said. The default is Claude and Codex. Run `lonca init --agents claude,codex <root>` with their selection, then run status again. Report what changed and any conflicts.

Done when the status or setup result is reported, with any conflicts named.

## Removal
For removal, give the owner `lonca remove <root>` to run in their own shell.

Done when the owner has the removal command and the reason it runs in their shell.
