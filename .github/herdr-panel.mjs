// What the Herdr panel shows for a given `lonca status --json` and Herdr's live terminals. Run: node .github/herdr-panel.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const source = readFileSync(new URL("../herdr/app/mods/lonca/model.js", import.meta.url), "utf8");
const { READ, WORDS, age, day, chip, laneState, overview, readEach, stamp } = await import(`data:text/javascript,${encodeURIComponent(source)}`);
const en = WORDS.en;
assert.deepEqual(Object.keys(WORDS.tr).sort(), Object.keys(en).sort());

const lane = fields => ({ name: "cart", address: "t9", state: "working", stuck: [], stuck_since: null, ci: null, ship: false, started: 0, model: "opus high", title: null, report: null, ...fields });
const live = (address, status, name = "cart") => ({ address, name, status, state: "live" });
const project = fields => ({ name: "shop", root: "/w/shop", questions: [], ready: [], leads: [], lanes: [], digest: [], tasks: [], todo: 0, inbox: { unread: 0, last: [] }, ...fields });
const data = (projects, fields) => ({ version: "1.0.0", at: 1000, language: "en", machine: null, cleanup: null, quotas: [], problems: [], projects, ...fields });

// Herdr pushes a lane's state at once; the read of a minute ago gives the rest.
assert.equal(laneState(lane(), "box", [live("box/t9", "blocked")]), "blocked");
assert.equal(laneState(lane(), "box", [live("box/t9", "idle")]), "idle");
assert.equal(laneState(lane({ state: "idle" }), null, [live("t9", "working")]), "working");
assert.equal(laneState(lane(), "box", [live("t9", "blocked"), live("other/t9", "blocked")]), "working", "the same address on another machine is another terminal");
assert.equal(laneState(lane(), "box", [live("box/t9", "blocked", "stranger")]), "working", "an address can be used again by another terminal");
assert.equal(laneState(lane({ state: "paused", address: null }), "box", []), "paused");
assert.equal(laneState(lane({ state: "report" }), "box", [live("box/t9", "idle")]), "report", "a report is in: idle says less");

const NOW = 100_000;
const say = (state, fields, ready = false, w = en) => { const c = chip(w, state, lane({ state, ...fields }), ready, NOW); return [c.text, c.tone]; };
assert.deepEqual(say("blocked"), ["needs you", "blocked"]);
assert.deepEqual(say("blocked", { stuck_since: NOW - 130 }), ["needs you 2m", "blocked"]);
assert.deepEqual(say("working", { stuck: ["pr"], stuck_since: 1, ci: "failed" }), ["working", "working"], "it is working on it");
assert.deepEqual(say("report", { ship: true }, true), ["ready", "done"]);
assert.deepEqual(say("idle", { stuck: ["limit", "pr"], stuck_since: NOW - 720 }, false, WORDS.tr), ["takıldı 12 dk", "warn"]);
assert.deepEqual(say("idle", { stuck: ["nw"] }), ["stuck", "warn"], "an older lane-watch kept no time");
assert.equal(chip(en, "idle", lane({ stuck: ["limit", "pr"] }), false, NOW).why, "usage limit, its PR cannot go on");
assert.deepEqual(say("report", { ci: "running" }), ["CI", "working"]);
assert.deepEqual(say("report", { ci: "failed", ship: true }), ["CI failed", "blocked"], "a review does not hide a red CI");
assert.deepEqual(say("report", { ci: "passed", ship: true }), ["SHIP", "done"]);
assert.deepEqual(say("report", { ci: "passed" }), ["CI passed", "done"]);
assert.deepEqual(say("paused", { stuck: ["pr"], ci: "failed" }), ["paused", "quiet"]);
assert.deepEqual(say("gone", { stuck: ["limit"], stuck_since: 1, ci: "passed" }), ["stopped", "warn"], "its agent is gone, whatever held it up before");
assert.deepEqual([say("finished", {}, false, WORDS.tr), say("gone", {}, true)], [["durdu", "warn"], ["ready", "done"]]);
assert.equal(say("something-new")[0], "something-new", "a state this version does not know is shown as it is");

// The panel is the owner's own view, so it asks for every project.
assert.match(READ, / status --json --all$/);

// One machine that hangs holds up only itself, and is not asked twice at once.
{
  const asked = [], busy = new Set();
  const read = name => { asked.push(name); return name === "hung" ? new Promise(() => {}) : name === "down" ? Promise.reject(new Error("down")) : Promise.resolve(); };
  const settle = () => new Promise(done => setTimeout(done));
  readEach([null, "hung", "down"], busy, read);
  await settle();
  assert.deepEqual([asked, [...busy]], [[null, "hung", "down"], ["hung"]]);
  readEach([null, "hung", "down"], busy, read);
  await settle();
  assert.deepEqual([asked.slice(3), [...busy]], [[null, "down"], ["hung"]]);
}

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

// Closed lanes are one number with a list behind it. Projects with a live lane or an open question come first.
{
  const closed = Array.from({ length: 50 }, (_, i) => ({ name: `cart-check-security-auditor-${i}`, model: "security-auditor" }));
  const at = (name, fields) => project({ name, root: `/w/${name}`, ...fields });
  const { groups } = overview([{ machine: null, data: data([
    at("dormant", { closed }), at("led", { leads: shop.leads, closed: closed.slice(0, 1) }), at("asks", { leads: shop.leads, questions: shop.questions }), at("empty"), at("runs", { lanes: [lane()], closed })]) }], [], en);
  assert.deepEqual(groups.map(g => [g.name, g.lanes.length, g.closed.length]), [["asks", 0, 0], ["runs", 1, 50], ["dormant", 0, 50], ["led", 0, 1]]);
  assert.deepEqual(groups[1].closed[0], closed[0]);
  assert.deepEqual([en.closed(1), WORDS.tr.closed(58)], ["1 closed", "58 kapandı"]);
}

// A lane without a terminal opens its report; without either, nothing pretends to be a link.
const rows = overview([{ machine: null, data: data([project({ lanes: [
  lane({ name: "a", state: "report", address: null, report: "/r/a.md" }), lane({ name: "b", state: "gone", address: null })] })]) }], [], en).groups[0].lanes;
assert.deepEqual(rows.map(r => r.open), [{ report: "/r/a.md", machine: null, title: "a" }, null]);

// Two machines: each project says where it runs, and what failed is said, never hidden.
const two = overview([{ machine: null, data: data([shop], { problems: ["kanzo: no answer in 30 s"] }) }, { machine: "box", data: data([shop]), error: "box did not answer" }], [], en);
assert.deepEqual(two.groups.map(g => g.machine), [en.here, "box"]);
assert.deepEqual(two.problems, ["kanzo: no answer in 30 s", "box did not answer"]);
assert.equal(overview([{ machine: "box", data: data([project({ name: null, leads: shop.leads })]) }], [], en).groups[0].name, en.outside);

// The leads' inboxes as one list, the newest first; Lonca's own notes in the owner's words, any other text as it is.
const note = (at, from, kind, text) => ({ at, from, kind, text });
const mail = overview([{ machine: null, data: data([
  project({ leads: shop.leads, inbox: { unread: 4, last: [note(50, "lane-watch", "ready-in-fix-round", "READY (fix round running): shop#108 head abcdef1 — checks complete for this head (lane x). Run: merge-pr"), note(20, "x", "other", "said")] } }),
  project({ name: "garden", root: "/w/g", inbox: { unread: 1, last: [note(60, "lane-watch", "paused", "paused beds: lane --resume beds <fix-file>"), note(40, "lane-watch", "duplicate", "READY: garden#7 head abcdef1 — checks")] } })],
  { quotas: [{ name: "Codex", used_pct: 87, resets: NOW + 500, at: NOW - 7300 }, { name: "Later", used_pct: 5, resets: NOW + 3 * 86400, at: NOW - 60 }], cleanup: NOW + 60 }) }], [], en, NOW);
assert.equal(mail.unread, 5);
assert.deepEqual(mail.inbox.map(m => [m.project, m.text]), [["garden", "beds is paused"], ["shop", "PR #108 is ready (fix round running)"], ["garden", "PR #7 is ready"]], "three rows");
assert.deepEqual(mail.inbox.map(m => m.open), [null, { terminal: "t1" }, null]);
assert.deepEqual(mail.quotas.map(q => [q.name, q.pct, q.note, q.low]), [
  ["Codex", 87, `resets ${stamp(NOW + 500).slice(11)} · read 2h ago`, true], ["Later", 5, `resets Jan 5 ${stamp(NOW).slice(11)}`, false]]);

// An older Lonca on another machine sends none of the new fields.
const old = data([{ ...shop, inbox: undefined }]);   // nor `closed`
delete old.quotas; delete old.cleanup;
assert.deepEqual((({ inbox, quotas, unread }) => [inbox, quotas, unread])(overview([{ machine: "box", data: old }], [], en, NOW)), [[], [], 0]);

assert.deepEqual([age(20, en), age(150, en), age(7300, en), age(200000, en)], ["now", "2m ago", "2h ago", "2d ago"]);
assert.equal(age(150, WORDS.tr), "2 dk önce");
assert.deepEqual([day("2026-12-25 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", WORDS.tr)], ["22:41", "Dec 24", "24 Ara"]);
// The app gets this folder alone, so the logo in it is a copy.
const file = path => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
assert.equal(file("herdr/app/mods/lonca/logo.svg"), file("assets/logo.svg"), "cp assets/logo.svg herdr/app/mods/lonca/logo.svg");
assert.match(file("herdr/app/mods/lonca/main.js"), /image\("mods\/lonca\/logo\.svg"\)/);

console.log("herdr panel: ok");
