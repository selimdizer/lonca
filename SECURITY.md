# Security

Lonca runs coding agents with wide permissions on your machine and enforces only a few limits: `pkill`/`killall` are blocked, `lonca init/remove/migrate` and `questions answer/drop` are refused inside lanes,
containers a lane starts carry its label, and `Edit` of `~/.local/state/lonca/**` is denied. Everything else (merging, pushing to the default branch,
force-pushes, AI traces in PR text) is a written rule in `AGENTS.md` that agents follow, not a guard.
The lane check stops mistakes, not a determined agent: reparenting (`setsid`, `nohup … &`, a double fork) escapes it; deliberate tricks are out of scope.
A way around the enforced limits is a security bug.

**Report privately** with GitHub's [private vulnerability reporting](https://github.com/selimdizer/lonca/security/advisories/new)
(the *Security* tab → *Report a vulnerability*). Please don't open a public issue for it.

Include what you ran, what the agent could do that it should not, and the Lonca commit. You'll get an answer within a week.
Only the latest `main` is supported.
