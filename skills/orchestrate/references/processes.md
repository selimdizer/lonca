# Processes and wait loops

- A `pgrep -f` pattern also matches the command line of the shell that runs it, so `until ! pgrep -f x` can wait forever. In lanes (the shims sit first in `PATH` there; lead and owner sessions have no shim) the guard's `pgrep` leaves out the shim's process, its ancestors (including your shell) and its direct children. Wait on a PID you kept (`kill -0 <pid>`) with a limit instead.
- On Linux, `lane-watch` tells a session once when its background shells have run for over 24 h (nothing on macOS). For a server you started on purpose: `hc label $HC_TERMINAL_ID lonca.keep-shells=1` (a lane asks its lead to do it).
