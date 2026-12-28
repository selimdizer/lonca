// What the Herdr panel shows for a given `lonca status --json` and Herdr's live terminals. Run: node .github/herdr-panel.mjs
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";

const source = readFileSync(new URL("../herdr/app/mods/lonca/model.js", import.meta.url), "utf8");
const { MISSING, READ, WORDS, age, day, chip, laneState, overview, readEach, stamp } = await import(`data:text/javascript,${encodeURIComponent(source)}`);
const en = WORDS.en;
assert.deepEqual(Object.keys(WORDS.tr).sort(), Object.keys(en).sort());

const lane = fields => ({ name: "cart", address: "t9", state: "working", stuck: [], stuck_since: null, ci: null, ship: false, started: 0, model: "opus high", title: null, report: null, ...fields });
const live = (address, status, name = "cart") => ({ address, name, status, state: "live" });
const project = fields => ({ name: "shop", root: "/w/shop", questions: [], ready: [], leads: [], lanes: [], digest: [], tasks: [], todo: 0, ...fields });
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
const asked = { id: "Q-1", title: "Which currency first?", detail: "shop · Q-1 · asked by cart", root: "/w/shop", machine: "box", terminal: "box/t1" };
assert.deepEqual(all.waits.map(w => w.open), [{ question: asked }, { report: "/r/ready.result.md", machine: "box", title: "ready" }, { terminal: "box/t1" }]);
assert.deepEqual(all.digest.map(d => d.id), ["D-3", "D-9", "D-2"], "urgent first, then the newest");
assert.deepEqual(all.groups.map(g => g.name), ["shop"], "a project where nothing runs takes no room among the lanes");
assert.deepEqual(all.groups[0].leads, [{ address: "box/t1", label: "t1", state: "blocked", doing: "Release" }]);
assert.deepEqual(all.groups[0].lanes[0].open, { terminal: "box/t9" });
assert.deepEqual(all.boards.map(b => [b.name, b.tasks.map(t => t.id), b.counts]), [["shop", ["shop#1", "shop#2"], "1 waiting · 1 doing · 3 to do"]]);

// Only a project with a running lead or lane asks the owner now; the questions of the others are counted apart, and its ready PR still shows.
{
  const ask = (...ids) => ids.map(id => ({ id, title: `About ${id}`, asked: null, by: null }));
  const at = (name, fields) => project({ name, root: `/w/${name}`, ...fields });
  const projects = [
    at("led", { leads: shop.leads, questions: ask("Q-1") }), at("runs", { lanes: [lane()], questions: ask("Q-2") }),
    at("few", { questions: ask("Q-3"), ready: shop.ready, tasks: shop.tasks }), at("many", { questions: ask("Q-4", "Q-5") }), at("quiet")];
  const seen = overview([{ machine: null, data: data(projects) }], [], en);
  assert.deepEqual(seen.waits.map(w => [w.kind, w.detail]), [["question", "led · Q-1"], ["question", "runs · Q-2"], ["ready", "few · ready"]]);
  assert.deepEqual(seen.closed.map(c => [c.name, c.questions.map(q => q.title)]), [["many", ["About Q-4", "About Q-5"]], ["few", ["About Q-3"]]]);
  assert.equal(seen.closed[1].questions[0].open.question.terminal, null);
  projects[3] = { ...projects[3], leads: shop.leads };   // its lead starts
  const later = overview([{ machine: null, data: data(projects) }], [], en);
  assert.deepEqual([later.waits.filter(w => w.kind === "question").length, later.closed.map(c => c.name)], [4, ["few"]]);
}

// Projects with a live lane or an open question come first.
{
  const at = (name, fields) => project({ name, root: `/w/${name}`, ...fields });
  const { groups } = overview([{ machine: null, data: data([
    at("led", { leads: shop.leads }), at("asks", { leads: shop.leads, questions: shop.questions }), at("empty"), at("runs", { lanes: [lane()] })]) }], [], en);
  assert.deepEqual(groups.map(g => [g.name, g.lanes.length]), [["asks", 0], ["runs", 1], ["led", 0]]);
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

const spent = overview([{ machine: null, data: data([], { quotas: [{ name: "Codex", used_pct: 87, resets: NOW + 500, at: NOW - 7300 }, { name: "Later", used_pct: 5, resets: NOW + 3 * 86400, at: NOW - 60 }] }) }], [], en, NOW);
assert.deepEqual(spent.quotas.map(q => [q.name, q.pct, q.note, q.low]), [
  ["Codex", 87, `resets ${stamp(NOW + 500).slice(11)} · read 2h ago`, true], ["Later", 5, `resets Jan 5 ${stamp(NOW).slice(11)}`, false]]);

// An older Lonca on another machine sends none of the new fields.
const old = data([shop]);
delete old.quotas; delete old.cleanup;
assert.deepEqual(overview([{ machine: "box", data: old }], [], en, NOW).quotas, []);

assert.deepEqual([age(20, en), age(150, en), age(7300, en), age(200000, en)], ["now", "2m ago", "2h ago", "2d ago"]);
assert.equal(age(150, WORDS.tr), "2 dk önce");
assert.deepEqual([day("2026-12-25 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", en), day("2026-12-24 22:41", "2026-12-25", WORDS.tr)], ["22:41", "Dec 24", "24 Ara"]);
// The app gets this folder alone, so the logo in it is a copy.
const file = path => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
assert.equal(file("herdr/app/mods/lonca/logo.svg"), file("assets/logo.svg"), "cp assets/logo.svg herdr/app/mods/lonca/logo.svg");
assert.match(file("herdr/app/mods/lonca/main.js"), /image\("mods\/lonca\/logo\.svg"\)/);

// main.js itself, with stand-ins for the app's modules: an element keeps its children, id and click.
const shown = [];   // overlays that were opened
const ran = [], copies = [];
const app = { language: "tr", projects: [], drop: { code: 0, stdout: "Q-3\n", stderr: "" }, props: null };
globalThis.stand = {
  element() {
    const kids = [], el = new Proxy({ kids }, { get: (own, key) => key in own ? own[key] : (...args) => {
      if (key === "child") kids.push(args[0]);
      else if (key === "children") kids.push(...args[0]);
      else if (key === "when") { if (args[0]) args[1](el); }
      else if (key === "on_click") own.click = args[0];
      else if (key === "id") own.name = args[0];
      return el;
    } });
    return el;
  },
  input() {
    const heard = {};
    let text = "";
    return { value: () => text, on: (event, call) => { heard[event] = call; }, focus() {}, type(next) { text = next; heard.change?.({}, cx); }, enter: () => heard.submit?.({}, cx) };
  },
  herdr: {
    agents: () => [], checking: () => false, machines: () => [{ name: null, layout: "ready" }, { name: "box", layout: "ready" }], terminals: () => [], window: () => ({ visible: true }),
    theme: () => new Proxy({}, { get: () => "#000000ff" }), setBadge() {}, closeOverlay() {}, readTextFile: async () => null, props: () => app.props,
    openOverlay: spec => { shown.push(spec); }, run: (name, args) => { ran.push(args ? [name, args] : [name]); if (name === "lonca.refresh") copies.shift()?.("refresh"); },
    nextCommand: () => new Promise(done => copies.push(done)),
    exec: async (command, args, options) => {
      if (args[1] === READ) { app.reads = (app.reads ?? 0) + 1; return options.on ? { code: 0, stderr: "", stdout: JSON.stringify(data(app.projects, { language: app.language })) } : { code: MISSING, stdout: "", stderr: "" }; }
      app.dropped.push([command, args, options]);
      return app.drop;
    },
  },
};
const module = text => `data:text/javascript,${encodeURIComponent(text)}`;
const names = Object.keys(globalThis.stand.herdr);
const stands = {
  "gpui-kit": "export class View {} export const div = stand.element, image = stand.element, svg = stand.element;",
  "gpui-base": "export const h_flex = stand.element, v_flex = stand.element, TextView = { markdown: stand.element }, Input = { new: stand.element }, InputState = { new: stand.input };",
  herdr: names.map(name => `export const ${name} = stand.herdr.${name};`).join(" "),
  "./model.js": source,
};
const { default: Lonca } = await import(module(file("herdr/app/mods/lonca/main.js").replace(/ from "([^"]+)";/g, (_, name) => ` from "${module(stands[name])}";`)));
const cx = { notify() {}, spawn: call => { call(cx); }, timer: { every() {}, after() {} }, focus_handle: () => ({ focus() {} }) };
const settle = () => new Promise(done => setTimeout(done, 5));
const open = props => { app.props = props; const view = new Lonca(); view.init({}, cx); return view; };
const draw = (view, props = null) => { app.props = props; return view.render(cx); };
const words = el => (typeof el === "string" ? el : (el?.kids ?? []).map(words).filter(Boolean).join("|"));
const find = (el, name) => (el?.name === name ? el : (el?.kids ?? []).reduce((found, kid) => found ?? find(kid, name), undefined));
const click = (el, name, click_count = 1) => { const found = find(el, name); assert.ok(found?.click, `nothing to click: ${name}`); found.click({ click_count }, cx); };

{
  app.projects = [
    { ...shop, inbox: { unread: 4, last: [{ at: 50, from: "x", kind: "other", text: "for the lead only" }] } },
    project({ name: "dhl", root: "/w/d h l", questions: [{ id: "Q-3", title: "Which label?", asked: null, by: null }, { id: "Q-4", title: "Which box?", asked: null, by: null }] }),
    project({ name: "azure", root: "/w/azure", questions: [{ id: "Q-7", title: "Which region?", asked: null, by: null }] })];
  app.dropped = [];
  const panel = open(null);
  await settle();
  let tree = draw(panel);
  assert.match(words(tree), /Kapalı projelerde 3 soru \(dhl 2, azure 1\)/);
  assert.doesNotMatch(words(tree), /Which label|gelen kutusu|for the lead only/);
  click(tree, "closed");
  tree = draw(panel);
  assert.match(words(tree), /dhl.*Which label\?.*Which box\?.*azure.*Which region\?/s);

  // A question of a project with a lead: the way there, as before.
  click(tree, "wait-box:/w/shop:Q-1");
  let props = shown.at(-1).props, dialog = open(props);
  click(draw(dialog, props), "to-lead");
  assert.deepEqual(ran.at(-1), ["terminal.peek", { terminal: "box/t1" }]);

  click(tree, "wait-box:/w/d h l:Q-3");
  props = shown.at(-1).props;
  dialog = open(props);
  const step = name => { click(draw(dialog, props), name); return words(draw(dialog, props)); };
  assert.equal(find(draw(dialog, props), "to-lead"), undefined, "no lead runs there");
  step("drop");
  for (const empty of ["", "  \n "]) {
    dialog.reason.type(empty);
    dialog.reason.enter();
    if (find(draw(dialog, props), "next")?.click) step("next");
    assert.equal(find(draw(dialog, props), "confirm"), undefined, "no confirmation without a reason");
  }
  const reason = `--all "it's" $(touch /tmp/x) \`id\`;\nsecond line`;
  dialog.reason.type(reason);
  assert.ok(step("next").includes(reason), "the confirmation shows the reason");
  click(draw(dialog, props), "confirm", 2);   // the second half of a double-click on Continue, which was in the same place
  await settle();
  assert.deepEqual(app.dropped, [], "nothing runs before the confirmation");

  app.drop = { code: 2, stdout: "", stderr: "usage: …\nlonca questions drop: error: Q-3 is not open: answered\n" };
  step("confirm");
  await settle();
  assert.match(words(draw(dialog, props)), /Q-3 is not open: answered/);
  app.drop = { code: 0, stdout: "Q-3\n", stderr: "" };
  const reads = app.reads;
  const twice = draw(dialog, props);
  click(twice, "confirm");
  click(twice, "confirm");
  await settle();
  assert.match(words(draw(dialog, props)), /Q-3 iptal edildi/);
  assert.ok(app.reads > reads, "the panel reads again");
  assert.equal(app.dropped.length, 2);
  const [command, args, options] = app.dropped[1];
  assert.deepEqual([command, args.slice(2), options.on], ["sh", ["sh", "/w/d h l", "Q-3", "--", reason], "box"]);

  // The shell hands them on as they are.
  const home = mkdtempSync(`${tmpdir()}/panel-`);
  try {
    mkdirSync(`${home}/lonca/bin`, { recursive: true });
    writeFileSync(`${home}/lonca/bin/lonca`, "#!/bin/sh\nprintf '%s\\0' \"$@\"\n", { mode: 0o755 });
    assert.deepEqual(execFileSync(command, args, { env: { ...process.env, HOME: home }, encoding: "utf8" }).split("\0").slice(0, -1), ["questions", "drop", "/w/d h l", "Q-3", "--", reason]);
  } finally { rmSync(home, { recursive: true }); }
}

// A read that was under way when a question was dropped can still hold it, so that machine is read once more.
{
  app.props = null;
  open(null);
  const before = app.reads;
  copies.at(-1)("refresh");
  await settle();
  assert.equal(app.reads - before, 2);
}

console.log("herdr panel: ok");
