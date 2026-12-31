# Contributing

Thanks for helping. Lonca is small on purpose: shell and Python scripts, Markdown skills, no build step.

- **Bugs and ideas:** open an issue (the template asks what you ran and what happened).
- **PRs:** one change per PR, with what you tested. Keep scripts POSIX `sh` (or Python ≥ 3.9, standard library only).
- **Changelog:** add `changelog.d/<task or card number>.<added|changed|fixed|removed|security>.md` with Keep a Changelog bullets only (a second fragment of the same type: `843-2.fixed.md`); never edit
  `CHANGELOG.md` (CI refuses that outside `release/*` branches).
- **Before you push:** `sh -n` every shell script you touched, `python3 -m py_compile` every Python one, `sh shims/check.sh`,
  and, if you changed the installer, the install/uninstall round trip CI runs (`.github/workflows/check.yml`, last step:
  a throwaway `HOME` with stub `claude` and `gh`).
- **Skills and rules** (`AGENTS.md`, `skills/*/SKILL.md`) are read by agents: write short, plain, testable instructions.
  Vendored skills (`skills/VENDOR.md`) are changed upstream, not here. What a role loads at start has a budget
  (`python3 .github/context-size.py`): state a rule once, and put detail in a file that is read on demand.
- **No personal data** in examples: use `acme/shop`, `~/Work/<project>` and the like.

## Releasing

First go through what was left out on purpose: `lonca tasks "Left out:"` in the maintainer's checkout. Each line is fixed first, kept, or dropped.

On a `release/X.Y.Z` branch run `bin/changelog-build X.Y.Z` (optional date, default today). It adds a `## [X.Y.Z] - date`
section to `CHANGELOG.md` (Added, Changed, Fixed, Removed, Security) from `changelog.d/`, deletes the fragments and leaves
a one-line pointer under `## [Unreleased]`. `[Unreleased]` must be empty or just that pointer before a release, or the command refuses. Update the compare links at the bottom by hand, then open the release PR.

By contributing you agree that your work is released under the MIT licence (`LICENSE`).
