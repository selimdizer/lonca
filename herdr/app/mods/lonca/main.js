// Lonca's panel: what waits for you, every project's lead and lanes, the task lists and the news. It only reads and opens; it changes nothing.
import { View, div, image, svg } from "gpui-kit";
import { h_flex, v_flex, TextView } from "gpui-base";
import { agents, checking, closeOverlay, exec, machines, openOverlay, props, readTextFile, run, setBadge, terminals, theme, window } from "herdr";
import { WORDS, age, day, overview } from "./model.js";

const EVERY = 60_000;   // one process per machine and refresh: Herdr starts one for each exec
const SHOWN = 4;        // items a list shows before "more"
const MISSING = 44;     // our own exit code: this machine has no Lonca
// Commands on another machine run with its core's PATH, which can lack the folder install.sh links into.
const READ = `[ -x "$HOME/lonca/bin/lonca" ] || exit ${MISSING}; PATH="$PATH:$HOME/.local/bin" exec "$HOME/lonca/bin/lonca" status --json`;

const tones = t => ({ blocked: t.blocked, working: t.working, done: t.done, warn: t.ansi3, quiet: t.muted });
const reachable = known => known.filter(m => m.name === null || m.layout === "ready").map(m => m.name);
const pad = n => String(n).padStart(2, "0");
const today = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };

export default class Lonca extends View {
  init(_props, cx) {
    const given = props();      // set when `go` opened this as a report's dialog
    this.sources = new Map();   // machine ("" for this computer) -> { machine, data, error, missing }
    this.open = new Set();      // what the person unfolded
    this.report = given?.report ? { text: null, ...given } : null;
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
  }

  words() {
    const languages = [props()?.language, ...[...(this.sources?.values() ?? [])].map(s => s.data?.language)];
    return WORDS[languages.find(l => WORDS[l])] ?? WORDS.en;
  }

  /** Reads every machine once. A machine without Lonca is asked again only when the person clicks. */
  refresh(cx, all = false) {
    if (this.busy || (!all && window()?.visible === false)) return;
    const known = machines(), here = reachable(known);
    const wanted = here.filter(name => all || !this.sources.get(name ?? "")?.missing);
    for (const [key, source] of this.sources) {
      if (!known.some(m => (m.name ?? "") === key)) this.sources.delete(key);
      else if (source.data && !here.includes(source.machine)) source.error = this.words().silent(source.machine);
    }
    this.busy = true;
    this.at = Date.now();
    cx.notify();
    cx.spawn(async cx => {
      await Promise.all(wanted.map(async machine => {
        const before = this.sources.get(machine ?? "");
        const where = machine ?? this.words().here;
        try {
          const r = await exec("sh", ["-c", READ], { on: machine, timeout: 90_000 });
          if (r.code === MISSING) return this.sources.set(machine ?? "", { machine, missing: true });
          if (r.code !== 0) throw new Error(`${where}: ${r.stderr.trim().split("\n").at(-1) || `exit ${r.code}`}`);
          this.sources.set(machine ?? "", { machine, data: JSON.parse(r.stdout) });
        } catch (error) {   // what was read before stays on screen, with its age and the reason
          console.log(`lonca: ${where}: ${error?.message ?? error}`);
          this.sources.set(machine ?? "", { machine, data: before?.data, error: error?.message?.startsWith(`${where}: `) ? error.message : this.words().silent(where) });
        }
        cx.notify();
      }));
      this.busy = false;
      cx.notify();
    });
  }

  toggle(key, cx) {
    if (!this.open.delete(key)) this.open.add(key);
    cx.notify();
  }

  go(target) {
    const { terminal } = target;
    // A lane can run without a tab; then Herdr shows its terminal over the current one.
    if (terminal) run(agents().some(a => a.address === terminal) ? "pane.focus" : "terminal.peek", { terminal });
    else openOverlay({ mod: "lonca", kind: "dialog", width: 760, height: 0.8, props: { ...target, language: this.language } });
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
  list(t, w, key, items, draw) {
    const all = this.open.has(key);
    const rows = (all ? items : items.slice(0, SHOWN)).map(draw);
    if (items.length <= SHOWN) return rows;
    return [...rows, div().id(`more-${key}`).px(8).py(4).rounded(7).text_size(11.5).text_color(t.muted).cursor_pointer().hover(s => s.bg(t.hover).text_color(t.foreground))
      .on_click((_e, cx) => this.toggle(key, cx)).child(all ? w.less : w.more(items.length - SHOWN))];
  }

  wait(t, item) {
    return this.link(h_flex().id(`wait-${item.key}`).mb(6).rounded(8).overflow_hidden().bg(t.surface).items_stretch(), item.open)
      .when(Boolean(item.open), el => el.hover(s => s.bg(t.raised)))
      .child(div().w(3).flex_none().bg(item.kind === "question" ? t.accent : t.ansi3))
      .child(v_flex().flex_1().min_w(0).px(10).py(8).gap(2)
        .child(div().text_color(t.foreground).child(item.title))
        .child(div().text_size(11.5).text_color(t.muted).truncate().child(item.detail)));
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
      .children(group.lanes.map(l => this.link(h_flex().id(`lane-${l.key}`).h(30).px(8).gap(7).items_center().rounded(7).hover(s => s.bg(t.hover)), l.open)
        .tooltip([l.name, l.title, l.model, l.chip.why].filter(Boolean).join(" · "))
        .child(this.dot(t, l.chip.tone))
        .child(h_flex().flex_1().min_w(0).gap(6).items_center()
          .child(div().min_w(0).truncate().text_color(t.foreground).child(l.title ? `${l.name} · ${l.title}` : l.name))
          .child(div().flex_none().text_size(11).text_color(t.muted).child(l.model)))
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
        .when(any, el => el.child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(12).flex_none().text_color(t.muted))))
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

  foot(t, w, machine, name) {
    const part = (label, value, low) => h_flex().gap(4).child(label).child(div().font_medium().text_color(low ? t.ansi3 : t.foreground).child(value));
    return h_flex().px(16).h(32).gap(12).items_center().text_size(11.5).text_color(t.muted)
      .when(Boolean(name), el => el.child(div().min_w(0).truncate().child(name)))
      .child(part(w.disk, `${machine.disk_free_gb} GB`, machine.disk_low)).child(part(w.load, String(machine.load), false))
      .when(machine.memory_pct !== null, el => el.child(part(w.memory, `${machine.memory_pct}%`, machine.memory_low)));
  }

  render(cx) {
    const t = theme(), w = this.words();
    if (this.report) return this.document(t, w);
    const known = machines(), waiting = this.busy || known.some(m => m.layout === "loading");
    // The window came back after a pause without reads, or a machine has just connected.
    const due = Date.now() - this.at > EVERY + 5_000 || reachable(known).some(name => !this.sources.has(name ?? ""));
    if (this.at && due && !this.busy && window()?.visible) cx.timer.after(0, cx => this.refresh(cx));
    const sources = [...this.sources.values()].filter(s => !s.missing);
    const read = sources.filter(s => s.data);
    this.language = read[0]?.data.language;
    const { waits, groups, boards, digest, problems } = overview(sources, terminals(), w);
    const badge = waits.length ? String(waits.length) : null;
    if (badge !== this.badge && !checking()) setBadge(this.badge = badge);
    const oldest = read.length ? Math.min(...read.map(s => s.data.at)) : null;
    const empty = text => div().px(8).pb(6).text_color(t.muted).child(text);
    return v_flex().id("lonca").size_full().bg(t.chrome).text_size(13).text_color(t.foreground)
      .child(h_flex().h(46).px(16).gap(8).flex_none().items_center()
        .child(image("mods/lonca/tulip.svg").size(18).flex_none())
        .child(div().flex_1().text_size(13.5).font_semibold().child("Lonca"))
        .child(h_flex().id("refresh").h(24).px(6).mr(-6).items_center().rounded(6).text_size(11.5).text_color(t.muted).cursor_pointer().tooltip(w.refresh)
          .hover(s => s.bg(t.hover).text_color(t.foreground)).on_click((_e, cx) => this.refresh(cx, true))
          .child(oldest === null ? (waiting ? w.loading : w.refresh) : `${read[0].data.version} · ${age(Date.now() / 1000 - oldest, w)}`)))
      .child(v_flex().id("lonca-body").flex_1().min_h(0).px(8).pb(8).overflow_y_scrollbar()
        .when(!read.length && !waiting && !problems.length, el => el.child(v_flex().px(8).pt(8).gap(4).child(div().font_medium().child(w.none)).child(div().text_color(t.muted).child(w.noneDetail))))
        .when(read.length > 0, el => el
          .child(this.heading(t, w.waits, waits.length ? this.count(t, waits.length) : null))
          .children(waits.length ? this.list(t, w, "waits", waits, item => this.wait(t, item)) : [empty(w.noWaits)])
          .child(div().h(8))
          .child(this.heading(t, w.lanes))
          .children(groups.length ? groups.map(g => this.lanes(t, w, g)) : [empty(w.noLanes)])
          .when(boards.length > 0, el => el.child(this.heading(t, w.tasks)).children(boards.map(b => this.board(t, w, b))).child(div().h(8)))
          .when(digest.length > 0, el => el.child(this.heading(t, w.digest, w.fresh(digest.length))).children(this.list(t, w, "news", digest, d => this.news(t, w, d))))))
      .child(v_flex().flex_none().border_t(1).border_color(t.border)
        .children(problems.map((p, i) => div().id(`problem-${i}`).px(16).pt(7).text_size(11.5).text_color(t.ansi3).child(p)))
        .children(read.filter(s => s.data.machine).map(s => this.foot(t, w, s.data.machine, read.length > 1 ? s.machine ?? w.here : null))));
  }

  document(t, w) {
    const close = () => closeOverlay(props().overlay);
    return v_flex().id("lonca-report").size_full().bg(t.popover).text_size(13).text_color(t.foreground).track_focus(this.handle)
      .child(h_flex().h(46).px(16).flex_none().items_center().border_b(1).border_color(t.border)
        .child(div().flex_1().min_w(0).truncate().font_semibold().child(this.report.title))
        .child(h_flex().id("close").h(24).items_center().px(8).rounded(6).text_size(11.5).text_color(t.muted).cursor_pointer().hover(s => s.bg(t.hover).text_color(t.foreground)).on_click(close).child(w.close)))
      .child(v_flex().id("lonca-report-text").flex_1().min_h(0).p(16).overflow_y_scrollbar()
        .child(this.report.text === null ? div().text_color(t.muted).child(w.loading) : TextView.markdown("report", this.report.text).raw_html(false).selectable(true)));
  }

  async close() {
    if (!this.report) setBadge(null);
  }
}
