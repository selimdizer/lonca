#!/usr/bin/env python3
"""Wait on `gh event listen` without trusting it to block: one guard shared by merge-checks and gh-wait-comments.

A listener that returns at once (a wrapper, an error mapped to 8, a future change) or fails must not turn a wait
into a storm of API reads. `Waiter.listen` runs the listener and classifies the return by code and elapsed time;
`Waiter.pause` says how long to sleep before the next read and, after three instant returns or one failure,
prints one line and stops using the listener.
"""
import subprocess
import sys
import time

INSTANT_SECONDS = 0.5   # a return sooner than this cannot be an event that we waited for
STRIKES = 3             # instant returns before the listener is given up


class Waiter:
    def __init__(self, step, name, stderr=None):
        self.step = step                    # the polling interval used between reads
        self.name = name                    # printed before a message, e.g. "merge-checks"
        self.stderr = stderr if stderr is not None else sys.stderr
        self.live = True
        self.strikes = 0

    def listen(self, args, seconds):
        """Run a listener for up to `seconds` and classify it: "event", "timeout", "instant" or "broken"."""
        started = time.monotonic()
        try:
            p = subprocess.run([*args, "--timeout", f"{max(seconds, 0.1):.1f}s"], capture_output=True,
                               timeout=seconds + 60)
        except (OSError, subprocess.TimeoutExpired):
            return "broken", None
        if p.returncode not in (0, 8):
            return "broken", p.returncode
        if time.monotonic() - started < INSTANT_SECONDS:
            return "instant", p.returncode
        return ("event" if p.returncode == 0 else "timeout"), p.returncode

    def pause(self, outcome, code, seconds):
        """Seconds to sleep before the next read: 0 after an event or a real timeout."""
        if outcome in ("event", "timeout"):
            self.strikes = 0
            return 0
        if outcome == "broken":
            if self.live:
                print(f"{self.name}: `gh event listen` exited {code if code is not None else 'with an error'}; "
                      f"polling every {self.step:g}s instead", file=self.stderr)
            self.live = False
            return min(self.step, seconds)
        self.strikes += 1
        if self.strikes >= STRIKES and self.live:
            print(f"{self.name}: `gh event listen` returns without waiting; polling every {self.step:g}s instead",
                  file=self.stderr)
            self.live = False
        return min(self.step, seconds)
