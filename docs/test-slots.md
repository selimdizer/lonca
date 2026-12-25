# Test slots and shared resources

[← README](../README.md) · `test-slot`: heavy suites take turns, and shared resources get a lock.

Heavy suites wait for a free slot and enough CPU and memory headroom. Shared resources such as a test deployment can use a named lock. Waiters see the queue position, load, available memory and who holds the lock.

Containers started in a new or resumed lane carry its run ID for cleanup. Checkers start commands that end on their own and report after they finish.

## Limits

Run heavy suites with `~/lonca/bin/test-slot -- <command>`. The default is two concurrent suites (`test_slots` or `-n`).

The 1-minute load must be at most `test_slot_max_load_per_core` (default `1.5` per logical CPU, allowing bursts while deferring work during sustained saturation). Available memory must be at least `test_slot_min_available_mib` (default `1024`, leaving 1 GiB for other system activity). Set either threshold to `0` to disable it.

Linux uses `/proc/loadavg` and `MemAvailable` in `/proc/meminfo`. macOS uses `sysctl vm.loadavg` and estimates available memory from free and speculative pages in `vm_stat`. This conservative estimate leaves inactive pages out because reclaiming them can require work under pressure. An unreadable measurement holds a heavy suite in the queue while its limit is enabled.

## Short and long suites

Two classes share the machine. `--class long` (the default) takes one of the `test_slots`. `--class short` takes the one short slot beside them, so a short suite never queues behind a long one. Use short for a suite that ends in a few minutes (a unit-test run, lint, typecheck, one package's tests) and long for full integration or end-to-end suites.

A short suite waits for the short slot; when that is busy and no long suite waits, it may take a free long slot. The class is self-declared and does not apply to `--resource` locks. The load and memory limits apply to both.

While another project waits for a long slot, one project holds at most `test_slots` - 1 long slots (the short slot is extra), so no project fills the machine (with `test_slots = 1` there is nothing to share).

The share limit uses the caller's `-n`, so callers should agree on it. A slot whose holder is not registered yet, or whose registration cannot be read, is charged to the caller's own project, so a free slot can sit idle for a moment (availability over fairness). `lonca status` lists the registered holders; a short suite on a long slot shows as `short-on-long`.

A waiter that stops refreshing its queue entry (stopped or hung) stops counting after 15 seconds. The wait message shows the class, the queue position, this rule and the holders; `lonca status` lists the held slots per class.

## Shared resources

Use `~/lonca/bin/test-slot --resource <name> -- <command>` for exclusive use of a shared resource. Each name has its own lock across projects running under the same account on the machine. Named locks operate independently of heavy slots and their pressure limits. Both modes use `--max-wait` or `test_slot_max_wait` (default 1800 seconds).

If admission times out, the command never starts, stdout contains a `NOT RUN` line and the exit code is 75. The wait message includes each holder's project, lane, command and UTC start time. Pass credentials over stdin so they stay out of the displayed command.

A nested call for the same resource reuses its live lock.

Declare the command prefixes a project uses for a resource in its `.lonca.toml`:

```toml
[resources.example-test-deploy]
commands = ["gh workflow run deploy-test.yml"]
```

Use letters, digits, dashes or underscores for the resource name, and start it with a letter or digit. Each command string starts with an executable name or path. Quotes can group arguments with spaces. New lanes install PATH shims by executable basename. The shims match leading positional arguments after skipping options and their known values. For `gh workflow run` those include repo, ref and field options. An unknown option makes the shim require the lock if the declared words appear in order. The shim checks configured `gh` aliases too. Shell aliases and other opaque expansions require the locks declared for `gh`. Leads should name the resource and include its wrapper in the brief.

These shims are guardrails for lane commands resolved through PATH. Calling the real executable directly by absolute path, using another binary or calling the API directly falls outside their coverage. Unsetting `LONCA_LANE` does not remove a resource shim already on PATH. A reset PATH (`bash -lc`, `env -i`) also bypasses the shims. Where declared prefixes overlap (`gh workflow run` and `gh workflow run deploy.yml`), the longest match decides which lock a call needs.

For a deploy, keep the lock through dispatch, the exact workflow run and any checks against its deployment. For example, put the dispatch below, tracking that run to completion and exercising the deployment, in `./scripts/deploy-and-check`. Then run the script under the resource lock:

```sh
# In scripts/deploy-and-check
gh workflow run deploy-test.yml --ref "$1"

# In the lane
~/lonca/bin/test-slot --resource example-test-deploy -- ./scripts/deploy-and-check fix/example
```

Use the run URL when `gh workflow run` returns one, or correlate the run using a unique input such as a request ID, then wait with `gh run watch --exit-status <run-id>`. [GitHub CLI workflow dispatch](https://cli.github.com/manual/gh_workflow_run)
