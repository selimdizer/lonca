"""kanzo_mcp: a small stdio MCP client for `kanzo mcp`, standard library only.

Used by kanzo-sync (board writes) and monthly-card (one card, with no headless agent).
"""
import json
import subprocess
import threading


class Kanzo:
    def __init__(self, name="kanzo-sync"):
        self.p = subprocess.Popen(["kanzo", "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.i = 0
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": name, "version": "1"}})
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def send(self, m):
        self.p.stdin.write(json.dumps(m) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.i += 1
        self.send({"jsonrpc": "2.0", "id": self.i, "method": method, "params": params})
        while True:
            # a silent kanzo would block the oneshot unit forever: killing it ends the read with an empty line
            timer = threading.Timer(120, self.p.kill)
            timer.start()
            try:
                line = self.p.stdout.readline()
            finally:
                timer.cancel()
            if not line:
                raise RuntimeError(f"{method}: kanzo mcp did not answer")
            r = json.loads(line)
            if r.get("id") == self.i:
                if "error" in r or r.get("result", {}).get("isError"):
                    raise RuntimeError(f"{method} {params}: {r}")
                return r["result"]

    def call(self, tool, **args):
        res = self.rpc("tools/call", {"name": tool, "arguments": args})
        return "".join(c.get("text", "") for c in res.get("content", []))
