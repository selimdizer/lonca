---
name: deploy
description: Rules for a deploy step (service, container or release) - write the rollback first, one service at a time, watch the logs after, second opinion on big steps. Use when a lane or the lead is about to deploy or promote a release.
---

# Deploy

A deploy is irreversible until proven otherwise. The owner approves it (AGENTS.md: prod decisions are theirs); this skill is how you run it once approved. Before a release is put to them for approval, the lead shows them the open left-out list (`orchestrate` skill, section 6, item 8).

## 1. Rollback first
Write the rollback command in the brief or report before the deploy, with the previous revision or version it returns to. No rollback command, no deploy.

Done when the rollback command and the revision it restores are written down.

## 2. Stage traffic
Live traffic stays on the latest working revision first: deploy the new revision with no traffic (or a tag/canary), check it, then move traffic.

Done when the new revision is checked before it takes live traffic.

## 3. One service at a time
Check each one (health, logs, the key user path) before the next. Watch the logs and error rate for a few minutes after traffic moves; roll back at the first sustained error, then report.

Done when each service is checked and either promoted or rolled back.

## 4. Second opinion and report
A big step (schema migration, several services, traffic shift for everyone) gets a second opinion from the other model family before it runs (`dispatch` skill; without `lane`, use a subagent from another family). Report what was deployed (revision/version), the rollback command, what you watched, and the result.

Done when the report names the deployed revision, rollback command, what was watched and the outcome.
