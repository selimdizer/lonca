// Lonca's panel: what waits for you, every project's lead and lanes, the task lists and the news. It reads and opens; the one thing it changes: it drops a question, after a reason and a confirmation.
import { View, div, image, svg } from "gpui-kit";
import { h_flex, v_flex, Input, InputState, TextView } from "gpui-base";
import { agents, checking, closeOverlay, exec, machines, nextCommand, openOverlay, props, readTextFile, run, setBadge, terminals, theme, window } from "herdr";
import { MISSING, READ, WORDS, age, day, dropArgs, overview, readEach, stamp } from "./model.js";

const EVERY = 60_000;   // one process per machine and refresh: Herdr starts one for each exec
const LIMIT = 45_000;   // one machine's answer; the app itself ends the command then, also when the machine hangs
const SHOWN = 4;        // items a list shows before "more"
const PROBLEMS = 3;     // the same for what could not be read

const tones = t => ({ blocked: t.blocked, working: t.working, done: t.done, warn: t.ansi3, quiet: t.muted });
const reachable = known => known.filter(m => m.name === null || m.layout === "ready").map(m => m.name);
const today = () => stamp(Date.now() / 1000).slice(0, 10);

export default class Lonca extends View {
  init(_props, cx) {
    const given = props();      // set when `go` opened this as the dialog of a report or a question
    this.sources = new Map();   // machine ("" for this computer) -> { machine, data, error, missing }
    this.busy = new Set();      // machines being read
    this.again = new Set();     // those whose read began before a question was dropped
    this.open = new Set();      // what the person unfolded
    this.report = given?.report ? { text: null, ...given } : null;
    this.question = given?.question ?? null;
    if (this.question) {
      this.step = "ask";        // then "reason", "confirm", "dropping", "dropped"
      this.error = null;
      this.reason = InputState.new({ placeholder: this.words().why });
      this.reason.on("change", (_e, cx) => cx.notify());
      this.reason.on("submit", (_e, cx) => this.confirm(cx));
      this.handle = cx.focus_handle();
      this.handle.focus();
      return;
    }
    if (checking()) return;
    if (this.report) {
      this.handle = cx.focus_handle();
      this.handle.focus();
      cx.spawn(async cx => {
        try { this.report.text = await readTextFile(given.report, { on: given.machine }) ?? this.words().noReport; }
        catch (error) { this.report.text = String(error?.message ?? error); }
        cx.notify();
      });
      return;
    }
    cx.timer.every(EVERY, cx => this.refresh(cx));
    this.refresh(cx, true);
    cx.spawn(async cx => {
      for (;;) {
        await nextCommand();   // "refresh", from the dialog that dropped a question
        for (const machine of this.busy) this.again.add(machine);
        this.refresh(cx, true);
      }
    });
  }

  words() {
    const languages = [props()?.language, ...[...(this.sources?.values() ?? [])].map(s => s.data?.language)];
    return WORDS[languages.find(l => WORDS[l])] ?? WORDS.en;
  }

  /** Reads every machine that is not being read, each on its own. A machine without Lonca is asked again only when the person clicks. */
  refresh(cx, all = false) {
    if (!all && window()?.visible === false) return;
    const known = machines(), here = reachable(known);
    const wanted = here.filter(name => all || !this.sources.get(name ?? "")?.missing);
    for (const [key, source] of this.sources) {
      if (!known.some(m => (m.name ?? "") === key)) this.sources.delete(key);
      else if (source.data && !here.includes(source.machine)) source.error = this.words().silent(source.machine);
    }
    this.at = Date.now();
    readEach(wanted, this.busy, machine => new Promise(over => cx.spawn(async cx => {
      await this.read(machine);
      this.busy.delete(machine);   // before the drawing, which says whether anything is still being read
      over();
      if (this.again.delete(machine)) this.refresh(cx, true);
      cx.notify();
    })));
    cx.notify();
  }

  async read(machine) {
    const where = machine ?? this.words().here;
    let next;
    try {
      const r = await exec("sh", ["-c", READ], { on: machine, timeout: LIMIT });
      if (r.code !== 0 && r.code !== MISSING) throw new Error(`${where}: ${r.stderr.trim().split("\n").at(-1) || `exit ${r.code}`}`);
      next = r.code === MISSING ? { machine, missing: true } : { machine, data: JSON.parse(r.stdout) };
    } catch (error) {   // what was read before stays on screen, with its age and the reason
      console.log(`lonca: ${where}: ${error?.message ?? error}`);
      next = { machine, data: this.sources.get(machine ?? "")?.data, error: error?.message?.startsWith(`${where}: `) ? error.message : this.words().silent(where) };
    }
    this.sources.set(machine ?? "", next);
  }

  toggle(key, cx) {
    if (!this.open.delete(key)) this.open.add(key);
    cx.notify();
  }

  go(target) {
    const { terminal } = target;
    // A lane can run without a tab; then Herdr shows its terminal over the current one.
    if (terminal) run(agents().some(a => a.address === terminal) ? "pane.focus" : "terminal.peek", { terminal });
    else openOverlay({ mod: "lonca", kind: "dialog", ...(target.question ? { width: 520, height: 280 } : { width: 760, height: 0.8 }), props: { ...target, language: this.language } });
  }

  /** The step after the reason; without one there is none. */
  confirm(cx) {
    if (!this.reason.value().trim()) return;
    this.step = "confirm";
    this.handle.focus();
    cx.notify();
  }

  drop(cx) {
    if (this.step !== "confirm") return;   // a second click
    this.step = "dropping";
    this.error = null;
    cx.notify();
    cx.spawn(async cx => {
      try {
        const r = await exec("sh", dropArgs(this.question, this.reason.value().trim()), { on: this.question.machine, timeout: LIMIT });
        if (r.code !== 0) throw new Error(r.stderr.trim().split("\n").at(-1) || `exit ${r.code}`);
        this.step = "dropped";
      } catch (error) {
        this.step = "confirm";
        this.error = String(error?.message ?? error);
      }
      cx.notify();
      run("lonca.refresh");
    });
  }

  link(el, target) {
    return target ? el.cursor_pointer().on_click(() => this.go(target)) : el;
  }

  dot(t, state) {
    const slot = h_flex().w(14).flex_none().justify_center();
    if (state === "working") return slot.child(svg("mods/workspace-chrome/spinner.svg").size(11).text_color(t.working).spin(900));
    const dot = div().size(7).rounded_full();
    return slot.child(state === "quiet" ? dot.border(1.5).border_color(t.idle) : dot.bg(tones(t)[state] ?? t.idle));
  }

  chip(t, { text, tone }) {
    const color = tones(t)[tone];
    return h_flex().flex_none().px(6).h(18).items_center().rounded(5).text_size(10.5).font_medium().text_color(color)
      .bg(t.surface).border(1).border_color(tone === "quiet" ? t.border : `${color.slice(0, 7)}66`).child(text);
  }

  heading(t, text, side) {
    return h_flex().h(28).px(8).gap(7).items_center().text_size(11.5).text_color(t.muted)
      .child(div().flex_1().font_medium().child(text)).when(Boolean(side), el => el.child(side));
  }

  count(t, n) {
    return h_flex().h(17).min_w(17).px(5).justify_center().items_center().rounded_full().bg(t.accent).text_color(t.accent_foreground).text_size(10.5).font_semibold().child(String(n));
  }

  /** The first items of a list, and a line that shows the rest. */
  list(t, w, key, items, draw, shown = SHOWN) {
    const all = this.open.has(key);
    const rows = (all ? items : items.slice(0, shown)).map(draw);
    if (items.length <= shown) return rows;
    return [...rows, div().id(`more-${key}`).px(8).py(4).rounded(7).text_size(11.5).text_color(t.muted).cursor_pointer().hover(s => s.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => this.toggle(key, cx)).child(all ? w.less : w.more(items.length - shown))];
  }

  wait(t, item) {
    return this.link(h_flex().id(`wait-${item.key}`).mb(6).rounded(8).overflow_hidden().bg(t.surface).items_stretch(), item.open)
      .when(Boolean(item.open), el => el.hover(s => s.bg(t.raised)))
      .child(div().w(3).flex_none().bg(item.kind === "question" ? t.accent : t.ansi3))
      .child(v_flex().flex_1().min_w(0).px(10).py(8).gap(2)
        .child(div().text_color(t.foreground).child(item.title))
        .child(div().text_size(11.5).text_color(t.muted).truncate().child(item.detail)));
  }

  /** One line for the questions of projects where nothing runs; a click shows them per project. */
  closed(t, w, closed) {
    const open = this.open.has("closed"), text = w.closed(closed.reduce((n, c) => n + c.questions.length, 0), closed.map(c => `${c.name} ${c.questions.length}`).join(", "));
    return v_flex()
      .child(h_flex().id("closed").h(28).px(8).gap(6).items_center().rounded(7).text_size(11.5).text_color(t.muted).cursor_pointer().tooltip(text)
        .hover(s => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.toggle("closed", cx))
        .child(div().flex_1().min_w(0).truncate().child(text))
        .child(this.chevron(t, open)))
      .children(open ? closed.map(c => v_flex().child(h_flex().h(26).px(8).items_center().child(this.name(t, c))).children(c.questions.map(q => this.wait(t, q)))) : []);
  }

  chevron(t, open) {
    return svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(12).flex_none().text_color(t.muted);
  }

  name(t, group) {
    return h_flex().flex_1().min_w(0).gap(6).items_center()
      .child(div().min_w(0).truncate().font_semibold().text_color(t.foreground).child(group.name))
      .when(Boolean(group.machine), el => el.child(div().flex_none().text_size(11).text_color(t.muted).child(group.machine)));
  }

  lanes(t, w, group) {
    const lead = l => h_flex().id(`lead-${l.address}`).h(20).px(4).gap(2).items_center().rounded(5).flex_none().cursor_pointer().hover(s => s.bg(t.hover).text_color(t.foreground))
      .on_click(() => this.go({ terminal: l.address })).tooltip([w[l.state] ?? l.state, l.doing].filter(Boolean).join(" · "))
      .child(this.dot(t, l.state in tones(t) ? l.state : "quiet")).child(`${w.lead} ${l.label}`);
    return v_flex().mb(8)
      .child(h_flex().h(26).px(8).gap(6).items_center().child(this.name(t, group))
        .child(h_flex().flex_none().gap(4).items_center().text_size(11).text_color(t.muted)
          .children(group.leads.length ? group.leads.map(lead) : [w.noLead])
          .when(group.lanes.length > 0, el => el.child(`· ${w.laneCount(group.lanes.length)}`))))
      .children(group.lanes.map(l => this.link(h_flex().id(`lane-${l.key}`).min_h(30).px(8).py(4).gap(7).items_center().rounded(7).hover(s => s.bg(t.hover)), l.open)
        .tooltip([l.name, l.title, l.model, l.chip.why].filter(Boolean).join(" · "))
        .child(this.dot(t, l.chip.tone))
        .child(v_flex().flex_1().min_w(0)
          .child(div().text_color(t.foreground).child(l.name))
          .child(div().text_size(11).text_color(t.muted).truncate().child([l.model, l.title].filter(Boolean).join(" · "))))
        .child(this.chip(t, l.chip))));
  }

  board(t, w, board) {
    const key = `tasks-${board.key}`, open = this.open.has(key), any = board.tasks.length > 0;
    const tone = { waiting: "warn", doing: "working", review: "done" };
    return v_flex()
      .child(h_flex().id(key).h(28).px(8).gap(6).items_center().rounded(7)
        .when(any, el => el.cursor_pointer().hover(s => s.bg(t.hover)).on_click((_e, cx) => this.toggle(key, cx)))
        .child(this.name(t, board))
        .child(div().flex_none().text_size(11).text_color(t.muted).child(board.counts))
        .when(any, el => el.child(this.chevron(t, open))))
      .children(open ? board.tasks.map(task => h_flex().id(`task-${board.key}-${task.id}`).h(28).px(8).gap(7).items_center().tooltip([task.id, task.title, task.note].filter(Boolean).join(" · "))
        .child(div().flex_none().text_size(11).text_color(t.muted).child(`#${task.id.split("#").at(-1)}`))
        .child(div().flex_1().min_w(0).truncate().text_color(t.foreground).child(task.title))
        .child(this.chip(t, { text: w[task.status] ?? task.status, tone: tone[task.status] ?? "quiet" }))) : []);
  }

  news(t, w, item) {
    const key = `news-${item.key}`, open = this.open.has(key);
    return h_flex().id(key).px(8).py(5).gap(8).items_start().rounded(7).cursor_pointer().hover(s => s.bg(t.hover)).on_click((_e, cx) => this.toggle(key, cx))
      .child(div().w(40).flex_none().pt(2).text_size(11).text_color(t.muted).child(day(item.at, today(), w)))
      .child(v_flex().flex_1().min_w(0)
        .child(h_flex().gap(6).items_center()
          .when(item.urgent, el => el.child(this.chip(t, { text: w.urgent, tone: "blocked" })))
          .child(div().flex_none().text_color(t.foreground).child(item.project))
          .child(div().flex_1().min_w(0).truncate().text_color(t.muted).child(open ? item.by : item.text)))
        .when(open, el => el.child(div().text_color(t.foreground).child(item.text))));
  }

  quota(t, w, q) {
    return v_flex().px(8).pb(6).gap(3)
      .child(h_flex().gap(8).items_center()
        .child(div().w(64).flex_none().truncate().child(q.machine ? `${q.name} · ${q.machine}` : q.name))
        .child(h_flex().flex_1().h(5).rounded_full().overflow_hidden().bg(t.surface).child(div().h_full().w(`${Math.min(100, q.pct)}%`).rounded_full().bg(q.low ? t.ansi3 : t.accent)))
        .child(div().w(36).flex_none().text_right().text_size(11.5).text_color(t.muted).child(w.percent(q.pct))))
      .child(div().text_size(11).text_color(t.muted).child(q.note));
  }

  foot(t, w, machine, cleanup, name) {
    const part = (label, value, low) => h_flex().gap(4).child(label).child(div().font_medium().text_color(low ? t.ansi3 : t.foreground).child(value));
    return h_flex().px(16).h(32).gap(12).items_center().text_size(11.5).text_color(t.muted)
      .when(Boolean(name), el => el.child(div().min_w(0).truncate().child(name)))
      .child(part(w.disk, `${machine.disk_free_gb} GB`, machine.disk_low)).child(part(w.load, String(machine.load), false))
      .when(machine.memory_pct !== null, el => el.child(part(w.memory, w.percent(machine.memory_pct), machine.memory_low)))
      .when(Boolean(cleanup), el => el.child(part(w.cleanup, stamp(cleanup).slice(11), false)));
  }

  render(cx) {
    const t = theme(), w = this.words();
    if (this.report) return this.document(t, w);
    if (this.question) return this.asked(t, w);
    const known = machines(), waiting = this.busy.size > 0 || known.some(m => m.layout === "loading");
    // The window came back after a pause without reads, or a machine has just connected.
    const due = Date.now() - this.at > EVERY + 5_000 || reachable(known).some(name => !this.sources.has(name ?? "") && !this.busy.has(name));
    if (this.at && due && window()?.visible) cx.timer.after(0, cx => this.refresh(cx));
    const sources = [...this.sources.values()].filter(s => !s.missing);
    const read = sources.filter(s => s.data);
    this.language = read[0]?.data.language;
    const { waits, closed, groups, boards, digest, problems, quotas } = overview(sources, terminals(), w);
    const badge = waits.length ? String(waits.length) : null;
    if (badge !== this.badge && !checking()) setBadge(this.badge = badge);
    const oldest = read.length ? Math.min(...read.map(s => s.data.at)) : null;
    const empty = text => div().px(8).pb(6).text_color(t.muted).child(text);
    return v_flex().id("lonca").size_full().bg(t.chrome).text_size(13).text_color(t.foreground)
      .child(h_flex().h(46).px(16).gap(8).flex_none().items_center()
        .child(image("mods/lonca/logo.svg").size(18).flex_none())
        .child(div().flex_1().text_size(13.5).font_semibold().child("Lonca"))
        .child(h_flex().id("refresh").h(24).px(6).mr(-6).items_center().rounded(6).text_size(11.5).text_color(t.muted).cursor_pointer().tooltip(w.refresh)
          .hover(s => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.refresh(cx, true))
          .child(oldest === null ? (waiting ? w.loading : w.refresh) : `${read[0].data.version} · ${age(Date.now() / 1000 - oldest, w)}`)))
      .child(v_flex().id("lonca-body").flex_1().min_h(0).px(8).pb(8).overflow_y_scrollbar()
        .when(!read.length && !waiting && !problems.length, el => el.child(v_flex().px(8).pt(8).gap(4).child(div().font_medium().child(w.none)).child(div().text_color(t.muted).child(w.noneDetail))))
        .when(read.length > 0, el => el
          .child(this.heading(t, w.waits, waits.length ? this.count(t, waits.length) : null))
          .children(waits.length ? this.list(t, w, "waits", waits, item => this.wait(t, item)) : [empty(w.noWaits)])
          .when(closed.length > 0, el => el.child(this.closed(t, w, closed)))
          .child(div().h(8))
          .child(this.heading(t, w.lanes))
          .children(groups.length ? groups.map(g => this.lanes(t, w, g)) : [empty(w.noLanes)])
          .when(boards.length > 0, el => el.child(this.heading(t, w.tasks)).children(boards.map(b => this.board(t, w, b))).child(div().h(8)))
          .when(digest.length > 0, el => el.child(this.heading(t, w.digest, w.fresh(digest.length))).children(this.list(t, w, "news", digest, d => this.news(t, w, d))).child(div().h(8)))
          .when(quotas.length > 0, el => el.child(this.heading(t, w.quotas)).children(quotas.map(q => this.quota(t, w, q))))))
      .child(v_flex().flex_none().border_t(1).border_color(t.border)
        .when(problems.length > 0, el => el.child(v_flex().id("problems").max_h(220).px(8).pt(4).overflow_y_scrollbar()
          .children(this.list(t, w, "problems", problems.map((text, i) => ({ text, i })), p => div().id(`problem-${p.i}`).px(8).pt(3).text_size(11.5).text_color(t.ansi3).child(p.text), PROBLEMS))))
        .children(read.filter(s => s.data.machine).map(s => this.foot(t, w, s.data.machine, s.data.cleanup, read.length > 1 ? s.machine ?? w.here : null))));
  }

  closer(t, w, close) {
    return h_flex().id("close").flex_none().h(24).items_center().px(8).rounded(6).text_size(11.5).text_color(t.muted).cursor_pointer()
      .hover(s => s.bg(t.hover).text_color(t.foreground)).on_click(close).child(w.close);
  }

  document(t, w) {
    const close = () => closeOverlay(props().overlay);
    return v_flex().id("lonca-report").size_full().bg(t.popover).text_size(13).text_color(t.foreground).track_focus(this.handle)
      .child(h_flex().h(46).px(16).flex_none().items_center().border_b(1).border_color(t.border)
        .child(div().flex_1().min_w(0).truncate().font_semibold().child(this.report.title))
        .child(this.closer(t, w, close)))
      .child(v_flex().id("lonca-report-text").flex_1().min_h(0).p(16).overflow_y_scrollbar()
        .child(this.report.text === null ? div().text_color(t.muted).child(w.loading) : TextView.markdown("report", this.report.text).raw_html(false).selectable(true)));
  }

  /** A question's dialog: go to its lead, or drop it. */
  asked(t, w) {
    const { step, question: q } = this, close = () => closeOverlay(props().overlay), reason = this.reason.value().trim();
    const button = (id, text, main, click) => h_flex().id(id).h(32).px(14).items_center().rounded(8).border(1).border_color(main ? t.solid : t.input).bg(main ? t.solid : t.raised)
      .text_color(main ? t.solid_foreground : t.foreground).text_size(12.5).font_medium()
      .when(Boolean(click), el => el.cursor_pointer().hover(s => s.opacity(0.88)).on_click(click)).when(!click, el => el.opacity(0.4)).child(text);
    const to = next => (_e, cx) => { this.step = next; this.error = null; if (next === "reason") this.reason.focus(); cx.notify(); };
    const buttons = {
      ask: () => [button("drop", w.drop, false, to("reason")), q.terminal && button("to-lead", w.toLead, true, () => { close(); this.go({ terminal: q.terminal }); })],
      reason: () => [button("back", w.back, false, to("ask")), button("next", w.next, true, reason ? (_e, cx) => this.confirm(cx) : null)],
      confirm: () => [button("back", w.back, false, to("reason")), button("confirm", w.drop, true, (e, cx) => { if (e.click_count < 2) this.drop(cx); })],   // a double-click on "next", in the same place, confirms nothing
      dropping: () => [button("confirm", w.dropping, true, null)],
      dropped: () => [],
    };
    return v_flex().id("lonca-question").size_full().p(18).gap(10).rounded(8).bg(t.popover).text_size(13).text_color(t.foreground).track_focus(this.handle)
      .child(v_flex().id("lonca-question-text").flex_1().min_h(0).gap(6).overflow_y_scrollbar()
        .child(h_flex().gap(8).items_start().child(div().flex_1().min_w(0).text_size(15).font_semibold().child(q.title)).child(this.closer(t, w, close)))
        .child(div().text_size(11.5).text_color(t.muted).child(q.detail))
        .when(step === "reason", el => el.child(div().pt(10).text_color(t.muted).child(w.why))
          .child(Input.new(this.reason).h(36).px(10).rounded(9).border(1).border_color(t.accent).bg(t.background).text_color(t.foreground)))
        .when(step === "confirm" || step === "dropping", el => el.child(div().pt(10).text_color(t.muted).child(w.sure(q.id))).child(div().child(reason)))
        .when(step === "dropped", el => el.child(div().pt(10).text_color(t.done).child(w.dropped(q.id))))
        .when(Boolean(this.error), el => el.child(div().text_color(t.blocked).child(this.error))))
      .child(h_flex().flex_none().gap(8).justify_end().children(buttons[step]().filter(Boolean)));
  }

  async close() {
    if (!this.report && !this.question) setBadge(null);
  }
}
