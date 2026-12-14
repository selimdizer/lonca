---
name: deploy
description: Rules for a deploy step (service, container or release) - write the rollback first, one service at a time, watch the logs after, second opinion on big steps. Use when a lane or the lead is about to deploy or promote a release.
---

# Deploy

A deploy is irreversible until proven otherwise. The owner approves it (AGENTS.md: prod decisions are theirs); this skill is how you run it once approved.

1. Write the rollback command in the brief or report before the deploy, with the previous revision or version it returns to. No rollback command, no deploy.
2. Live traffic stays on the latest working revision first: deploy the new revision with no traffic (or a tag/canary), check it, then move traffic.
3. One service at a time. Check each one (health, logs, the key user path) before the next.
4. Watch the logs and error rate for a few minutes after traffic moves; roll back at the first sustained error, then report.
5. A big step (schema migration, several services, traffic shift for everyone) gets a second opinion from the other model family before it runs (`dispatch` skill).
6. Report: what was deployed (revision/version), the rollback command, what you watched, and the result.
