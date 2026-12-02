import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

// What Lonca still enforces (the rest of ~/lonca/AGENTS.md is a written rule): no pkill/killall.
// shortcut: regex on the command text, not a shell parser.
const BLOCKED: Array<[RegExp, string]> = [
  [/\b(pkill|killall)\b/, "stop only processes you started, by PID"],
];

export function blockedReason(command: string): string | null {
  for (const [re, why] of BLOCKED) if (re.test(command)) return `lonca guard: blocked (${why}). Stop and report to the owner.`;
  return null;
}

export default function guard(pi: ExtensionAPI) {
  pi.on("tool_call", async (event) => {
    // bash commands, and eval (py/js) code that can shell out (subprocess, os.system, child_process)
    const input = event.input as { command?: unknown; code?: unknown };
    let text: string;
    if (event.toolName === "bash") text = String(input.command ?? "");
    else if (event.toolName === "eval") text = String(input.code ?? "");
    else return;
    const reason = blockedReason(text);
    if (reason) return { block: true, reason };
  });
}
