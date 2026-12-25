# Migrate an existing installation

[← README](../README.md) · For an installation from before Lonca was set up per project.

From the owner's shell, preview the changes, then run the same command without `--dry-run`:

```sh
lonca migrate --dry-run
lonca migrate
```

Migration includes registered roots, marked folders under `~/Work`, the marked `~/lonca` checkout, and markers found in previous Lonca scope records. Pass additional roots as arguments to both commands.

It moves the old Move marketplace to `~/lonca`, initializes the projects, and then removes identified global entries.

Each migration writes the removed settings, import lines and link targets to a private `changes.jsonl` under `~/.local/state/lonca/migration-backups/`. Personal MCP credentials stay in their original files. Migration and the optional cleanup timer prune migration backups after 30 days. A successful uninstall prunes them immediately.

Migration keeps skill and agent links into `~/lonca-local`. Full uninstall removes those links and keeps their targets. Known installer hook commands are removed even from a repeated installation.

Migration removes each exact match for a shipped deny rule from the user settings, including duplicates and matches present in an older backup. The receipt records each removed rule. Custom rules keep their order. Migration also removes the rules earlier releases shipped and the current list no longer has.

Migration and uninstall also clear the old installer’s exact attribution settings and its optional `env.TMPDIR` value. A distinct prior value in the backup is restored. `autoMemoryDirectory` stays in `~/.claude/settings.json`: Claude reads it only from user settings.

If a command stops, correct the reported problem and repeat it. Before it writes anything, `lonca migrate` checks every project and legacy file. A failure during the real writes (a harness CLI that fails to remove an MCP entry, a file that changed after the check) stops the run where it is and rolls nothing back: steps already done stay done (backups pruned, projects initialised, entries removed), and the entry that could not be removed stays listed in `~/.local/state/lonca/mcp-added`.

The legacy cleanup steps write their receipts to `changes.jsonl` under `~/.local/state/lonca/migration-backups/` (pruned backups have none); project initialisation keeps its own receipts in the project's registry record and `.backups`, not there. Repeating `lonca migrate` continues from there; nothing done twice.

Both interactive and read-only omp lanes load Kanzo and deja through the lane extension. Deja receives the project's policy. Migration also removes the user-level Kanzo and deja entries the legacy installer recorded for OpenCode, Copilot, Antigravity, Grok and pi: these CLIs get them per project now (see [Per-project setup](configuration.md#per-project-setup)). Opt them in with `lonca init --agents` before you migrate.

`lonca doctor` reports global Lonca rules links and user-level Kanzo or deja commands it finds. Review any unrecorded entries in the named configuration files by hand. On Python 3.9 and 3.10 it recognizes the plain MCP tables older installers wrote for Codex and Grok. Use Python 3.11 or newer for full TOML inspection and migration.

Migration checks the project and recorded global configuration files before writing changes. Resolve invalid or unreadable files reported by the preview before applying it.
