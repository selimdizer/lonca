// What the Herdr panel shows for a given `lonca status --json` and Herdr's live terminals. Run: node .github/herdr-panel.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const source = readFileSync(new URL("../herdr/app/mods/lonca/model.js", import.meta.url), "utf8");
const { WORDS, age, day, chip, laneState, overview } = await import(`data:text/javascript,${encodeURIComponent(source)}`);
const en = WORDS.en;
assert.deepEqual(Object.keys(WORDS.tr).sort(), Object.keys(en).sort());

const lane = fields => ({ name: "cart", address: "t9", state: "working", stuck: [], started: 0, model: "opus high", title: null, report: null, ...fields });
const live = (address, status, name = "cart") => ({ address, name, status, state: "live" });
const project = fields => ({ name: "shop", root: "/w/shop", questions: [], ready: [], leads: [], lanes: [], digest: [], tasks: [], todo: 0, ...fields });
const data = (projects, fields) => ({ version: "1.0.0", at: 1000, language: "en", machine: null, problems: [], projects, ...fields });

// Herdr pushes a lane's state at once; the read of a minute ago gives the rest.
assert.equal(laneState(lane(), "box", [live("box/t9", "blocked")]), "blocked");
assert.equal(laneState(lane(), "box", [live("box/t9", "idle")]), "idle");
assert.equal(laneState(lane({ state: "idle" }), null, [live("t9", "working")]), "working");
assert.equal(laneState(lane(), "box", [live("t9", "blocked"), live("other/t9", "blocked")]), "working", "the same address on another machine is another terminal");
assert.equal(laneState(lane(), "box", [live("box/t9", "blocked", "stranger")]), "working", "an address can be used again by another terminal");
assert.equal(laneState(lane({ state: "paused", address: null }), "box", []), "paused");
assert.equal(laneState(lane({ state: "report" }), "box", [live("box/t9", "idle")]), "report", "a report is in: idle says less");

assert.deepEqual(chip(en, "blocked", [], false), { text: "needs you", tone: "blocked" });
assert.deepEqual(chip(en, "idle", ["limit", "pr"], false), { text: "stuck", tone: "warn", why: "usage limit, its PR cannot go on" });
assert.equal(chip(en, "working", ["pr"], false).text, "working", "it is working on it");
assert.deepEqual(chip(en, "report", [], true), { text: "ready", tone: "done" });
assert.equal(chip(en, "something-new", [], false).text, "something-new", "a state this version does not know is shown as it is");

const shop = project({
  questions: [{ id: "Q-1", title: "Which currency first?", asked: "2026-12-25 09:00", by: "cart" }],
  ready: [{ pr: 118, lane: "ready", report: "/r/ready.result.md" }],
  leads: [{ address: "t1", agent: "claude-code", status: "working", doing: "Release" }],
  lanes: [lane()],
  digest: [{ id: "D-2", at: "2026-12-25 08:00", by: "lead", kind: "result", text: "fine", urgent: false },
           { id: "D-3", at: "2026-12-25 07:00", by: "lead", kind: "finding", text: "Checkout is down", urgent: true }],
  tasks: [{ id: "shop#1", title: "Import orders", status: "waiting", priority: null, url: null, note: "keep them?" },
          { id: "shop#2", title: "Round prices", status: "doing", priority: "P1", url: null, note: null }],
  todo: 3,
});
const garden = project({ name: "garden", digest: [{ id: "D-9", at: "2026-12-25 09:30", by: "beds", kind: "result", text: "ok", urgent: false }] });
const all = overview([{ machine: "box", data: data([garden, shop]) }], [live("box/t1", "blocked", null)], en);
assert.deepEqual(all.waits.map(w => [w.kind, w.title, w.detail]), [
  ["question", "Which currency first?", "shop · Q-1 · asked by cart"],
  ["ready", "PR #118 is ready to merge", "shop · ready"],
  ["task", "Import orders", "shop#1 · keep them?"]]);
assert.deepEqual(all.waits.map(w => w.open), [{ terminal: "box/t1" }, { report: "/r/ready.result.md", machine: "box", title: "ready" }, { terminal: "box/t1" }]);
assert.deepEqual(all.digest.map(d => d.id), ["D-3", "D-9", "D-2"], "urgent first, then the newest");
assert.deepEqual(all.groups.map(g => g.name), ["shop"], "a project where nothing runs takes no room among the lanes");
assert.deepEqual(all.groups[0].leads, [{ address: "box/t1", label: "t1", state: "blocked", doing: "Release" }]);
assert.deepEqual(all.groups[0].lanes[0].open, { terminal: "box/t9" });
assert.deepEqual(all.boards.map(b => [b.name, b.tasks.map(t => t.id), b.counts]), [["shop", ["shop#1", "shop#2"], "1 waiting · 1 doing · 3 to do"]]);

// A lane without a terminal opens its report; without either, nothing pretends to be a link.
const rows = overview([{ machine: null, data: data([project({ lanes: [
  lane({ name: "a", state: "report", address: null, report: "/r/a.md" }), lane({ name: "b", state: "gone", address: null })] })]) }], [], en).groups[0].lanes;
assert.deepEqual(rows.map(r => r.open), [{ report: "/r/a.md", machine: null, title: "a" }, null]);

// Two machines: each project says where it runs, and what failed is said, never hidden.
const two = overview([{ machine: null, data: data([shop], { problems: ["kanzo: no answer in 30 s"] }) }, { machine: "box", data: data([shop]), error: "box did not answer" }], [], en);
assert.deepEqual(two.groups.map(g => g.machine), [en.here, "box"]);
assert.deepEqual(two.problems, ["kanzo: no answer in 30 s", "box did not answer"]);
assert.equal(overview([{ machine: "box", data: data([project({ name: null, leads: shop.leads })]) }], [], en).groups[0].name, en.outside);

assert.deepEqual([age(20, en), age(150, en), age(7300, en), age(200000, en)], ["now", "2m ago", "2h ago", "2d ago"]);
assert.equal(age(150, WORDS.tr), "2 dk önce");
assert.deepEqual([day("2026-12-25 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", WORDS.tr)], ["22:41", "Dec 24", "24 Ara"]);
console.log("herdr panel: ok");
