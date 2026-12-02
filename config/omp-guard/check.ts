// Self-check: bun ~/lonca/config/omp-guard/check.ts
import { blockedReason } from "./index.ts";
const cases: Array<[string, boolean]> = [
  ["pkill -f node", true], ["killall node", true], ["git push --force origin x", false], ["git status", false],
  ["pgrep -f node", false],
];
let bad = 0;
for (const [cmd, want] of cases) { const got = blockedReason(cmd) !== null; if (got !== want) { bad++; console.log("FAIL", cmd, "want", want); } }
console.log(bad ? `${bad} failing` : `all ${cases.length} cases pass`); process.exit(bad ? 1 : 0);
