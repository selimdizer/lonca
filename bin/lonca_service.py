"""Read the service directives shared by the timer installer and doctor."""
import shlex


def directives(path):
    values = {}
    with open(path) as source:
        for line in source:
            if "=" in line and not line.startswith(("#", "[")):
                key, value = line.rstrip("\n").split("=", 1)
                values.setdefault(key, value)
    return values


def launchd_path(service, home):
    exports = dict(word.split("=", 1) for word in shlex.split(service.get("Environment", "")) if "=" in word)
    raw = exports.get("PATH", "%h/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
    # Retain the macOS admin utilities for services that don't need them on Linux.
    return ":".join(dict.fromkeys([*raw.replace("%h", home).split(":"), "/usr/sbin", "/sbin"]))
