// What the panel shows, from `lonca status --json --all` and Herdr's live terminals. No drawing here: .github/herdr-panel.mjs tests it in Node.

export const MISSING = 44;   // our own exit code: this machine has no Lonca
// The owner's view, so every project. Commands on another machine run with its core's PATH, which can lack the folder install.sh links into.
export const READ = `[ -x "$HOME/lonca/bin/lonca" ] || exit ${MISSING}; PATH="$PATH:$HOME/.local/bin" exec "$HOME/lonca/bin/lonca" status --json --all`;
const DROP = `PATH="$PATH:$HOME/.local/bin" exec "$HOME/lonca/bin/lonca" questions drop "$@"`;

/** `sh`'s arguments that drop a question. Its folder and the reason are arguments of their own, never part of the script; `--` because a reason can start with a dash. */
export const dropArgs = ({ root, id }, reason) => ["-c", DROP, "sh", root, id, "--", reason];

/** Starts `read` for every machine that has none running, each on its own: one that hangs holds up only itself. */
export function readEach(machines, busy, read) {
  for (const machine of machines) {
    if (busy.has(machine)) continue;
    busy.add(machine);
    const over = () => busy.delete(machine);
    read(machine).then(over, over);
  }
}

export const WORDS = {
  en: {
    waits: "Waits for you", noWaits: "Nothing waits for you", lanes: "Lanes", noLanes: "No lead or lane is open", tasks: "Tasks", digest: "New for you",
    lead: "lead", noLead: "no lead", laneCount: n => `${n} ${n === 1 ? "lane" : "lanes"}`, fresh: n => `${n} new`, more: n => `${n} more`, less: "Show fewer",
    askedBy: by => `asked by ${by}`, readyPr: n => `PR #${n} is ready to merge`, urgent: "Urgent", outside: "Outside a project", here: "this computer",
    closed: (n, projects) => `${n} ${n === 1 ? "question" : "questions"} in closed projects (${projects})`,
    toLead: "Go to lead", drop: "Drop", why: "Why is it dropped?", next: "Continue", back: "Back",
    sure: id => `Drop ${id} for this reason?`, dropping: "Dropping…", dropped: id => `${id} is dropped`,
    quotas: "Quotas", percent: n => `${n}%`, resets: at => `resets ${at}`, readAt: ago => `read ${ago}`, cleanup: "Cleanup",
    ci: "CI", ciFailed: "CI failed", ciPassed: "CI passed", ship: "SHIP",
    blocked: "needs you", working: "working", stuck: "stuck", ready: "ready", report: "report in", idle: "idle", done: "idle", paused: "paused", gone: "gone", finished: "gone", live: "open",
    limit: "usage limit", pr: "its PR cannot go on", nw: "three reviews asked for changes",
    waiting: "waiting", doing: "doing", review: "review", todo: "to do",
    disk: "Disk", load: "Load", memory: "Memory", refresh: "Refresh", loading: "Reading…", now: "now", ago: span => `${span} ago`, minutes: n => `${n}m`, hours: n => `${n}h`, days: n => `${n}d`,
    date: (month, d) => `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][month - 1]} ${d}`,
    none: "Lonca was not found", noneDetail: "The panel reads ~/lonca on this computer and on each machine in Herdr.", noReport: "This report is no longer there.", close: "Close",
    silent: where => `${where} did not answer`,
  },
  tr: {
    waits: "Seni bekleyen", noWaits: "Seni bekleyen bir şey yok", lanes: "Lane'ler", noLanes: "Açık lead veya lane yok", tasks: "Görevler", digest: "Senin için yeni",
    lead: "lead", noLead: "lead kapalı", laneCount: n => `${n} lane`, fresh: n => `${n} yeni`, more: n => `${n} tane daha`, less: "Daha az göster",
    askedBy: by => `soran: ${by}`, readyPr: n => `PR #${n} birleştirmeye hazır`, urgent: "Acil", outside: "Proje dışında", here: "bu bilgisayar",
    closed: (n, projects) => `Kapalı projelerde ${n} soru (${projects})`,
    toLead: "Lead'e git", drop: "İptal et", why: "Neden iptal ediliyor?", next: "Devam", back: "Geri",
    sure: id => `${id} bu nedenle iptal edilsin mi?`, dropping: "İptal ediliyor…", dropped: id => `${id} iptal edildi`,
    quotas: "Kotalar", percent: n => `%${n}`, resets: at => `sıfırlanma: ${at}`, readAt: ago => `${ago} okundu`, cleanup: "Temizlik",
    ci: "CI", ciFailed: "CI başarısız", ciPassed: "CI geçti", ship: "SHIP",
    blocked: "seni bekliyor", working: "çalışıyor", stuck: "takıldı", ready: "hazır", report: "rapor geldi", idle: "boşta", done: "boşta", paused: "duraklatıldı", gone: "kapandı", finished: "kapandı", live: "açık",
    limit: "kullanım sınırı", pr: "PR'ı ilerleyemiyor", nw: "üç inceleme düzeltme istedi",
    waiting: "bekliyor", doing: "sürüyor", review: "incelemede", todo: "sırada",
    disk: "Disk", load: "Yük", memory: "Bellek", refresh: "Yenile", loading: "Okunuyor…", now: "şimdi", ago: span => `${span} önce`, minutes: n => `${n} dk`, hours: n => `${n} sa`, days: n => `${n} gün`,
    date: (month, d) => `${d} ${["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"][month - 1]}`,
    none: "Lonca bulunamadı", noneDetail: "Panel bu bilgisayarda ve Herdr'daki her makinede ~/lonca klasörünü okur.", noReport: "Bu rapor artık yok.", close: "Kapat",
    silent: where => `${where} yanıt vermedi`,
  },
};

function span(seconds, w) {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return w.minutes(minutes);
  return minutes < 48 * 60 ? w.hours(Math.floor(minutes / 60)) : w.days(Math.floor(minutes / 1440));
}

export const age = (seconds, w) => (seconds < 60 ? w.now : w.ago(span(seconds, w)));

const pad = n => String(n).padStart(2, "0");

/** Seconds since 1970 as "2026-12-25 22:41", in this computer's time. */
export function stamp(seconds) {
  const d = new Date(seconds * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** "2026-12-25 22:41" as the time, or as the day when it is not today's. */
export function day(at, today, w) {
  const found = /^\d{4}-(\d\d)-(\d\d) (\d\d:\d\d)/.exec(at);
  if (!found) return at;
  return at.startsWith(today) ? found[3] : w.date(Number(found[1]), Number(found[2]));
}

const place = (machine, address) => (machine ? `${machine}/${address}` : address);

/** A lane's state now. Herdr's word wins for what changes by the second; a report that is in, or a pause, stays. */
export function laneState(lane, machine, terminals) {
  const terminal = lane.address && terminals.find(t => t.address === place(machine, lane.address) && t.name === lane.name);
  if (!terminal || lane.state === "paused") return lane.state;
  if (terminal.status === "blocked" || terminal.status === "working") return terminal.status;
  return lane.state === "working" || lane.state === "blocked" ? terminal.status ?? lane.state : lane.state;
}

export function chip(w, state, lane, ready, now) {
  const since = lane.stuck_since && now - lane.stuck_since >= 60 ? ` ${span(now - lane.stuck_since, w)}` : "";
  if (state === "working") return { text: w.working, tone: state };
  if (state === "blocked") return { text: w.blocked + since, tone: state };
  if (ready) return { text: w.ready, tone: "done" };
  if (state !== "paused") {
    if (lane.stuck.length) return { text: w.stuck + since, tone: "warn", why: lane.stuck.map(k => w[k] ?? k).join(", ") };
    if (lane.ci === "failed") return { text: w.ciFailed, tone: "blocked" };
    if (lane.ship) return { text: w.ship, tone: "done" };
    if (lane.ci === "running") return { text: w.ci, tone: "working" };
    if (lane.ci === "passed") return { text: w.ciPassed, tone: "done" };
  }
  return { text: w[state] ?? state, tone: state === "report" ? "done" : "quiet" };
}

/** Everything the panel draws. `sources`: one { machine, data, error } per machine that has Lonca; `machine` is null for this computer. */
export function overview(sources, terminals, w, now = Date.now() / 1000) {
  const waits = [], groups = [], boards = [], digest = [], problems = [], quotas = [];
  const closed = [];   // the open questions of projects where nothing runs
  const read = sources.filter(s => s.data);
  for (const { machine, data } of read) {
    for (const p of data.projects) {
      const name = p.name ?? w.outside;
      const where = read.length > 1 ? machine ?? w.here : null;
      const key = `${machine ?? ""}:${p.root ?? ""}`;
      const leads = p.leads.map(l => ({
        address: place(machine, l.address), label: l.address, doing: l.doing === "-" ? null : l.doing,
        state: terminals.find(t => t.address === place(machine, l.address))?.status ?? l.status,
      }));
      const lead = leads[0] ? { terminal: leads[0].address } : null;   // the owner answers there
      const report = (path, title) => (path ? { report: path, machine, title } : null);
      const active = leads.length > 0 || p.lanes.length > 0;
      const questions = p.questions.map(({ id, title, by }) => {
        const detail = [name, id, by && w.askedBy(by)].filter(Boolean).join(" · ");
        return { kind: "question", key: `${key}:${id}`, title, detail, open: { question: { id, title, detail, root: p.root, machine, terminal: lead?.terminal ?? null } } };
      });
      if (active) waits.push(...questions);
      else if (questions.length) closed.push({ key, name, machine: where, questions });
      for (const r of p.ready) waits.push({ kind: "ready", key: `${key}:pr${r.pr}`, title: w.readyPr(r.pr), detail: `${name} · ${r.lane}`, open: report(r.report, r.lane) });
      for (const t of p.tasks) if (active && t.status === "waiting") waits.push({ kind: "task", key: `${key}:${t.id}`, title: t.title, detail: [t.id, t.note].filter(Boolean).join(" · "), open: lead });
      if (active) groups.push({
        key, name, machine: where, leads, first: p.lanes.length > 0 || p.questions.length > 0,
        lanes: p.lanes.map(l => ({
          key: `${key}:${l.name}`, name: l.name, title: l.title, model: l.model,
          chip: chip(w, laneState(l, machine, terminals), l, p.ready.some(r => r.lane === l.name), now),
          open: l.address ? { terminal: place(machine, l.address) } : report(l.report, l.name),
        })),
      });
      if (p.tasks.length || p.todo) {
        const count = status => p.tasks.filter(t => t.status === status).length;
        boards.push({
          key, name, machine: where, tasks: p.tasks,
          counts: [["waiting", count("waiting")], ["doing", count("doing")], ["review", count("review")], ["todo", p.todo]].filter(([, n]) => n).map(([s, n]) => `${n} ${w[s]}`).join(" · "),
        });
      }
      for (const d of p.digest) digest.push({ ...d, key: `${key}:${d.id}`, project: name });
    }
    for (const q of data.quotas ?? []) {
      const at = stamp(q.resets), today = stamp(now).slice(0, 10), time = at.slice(11);
      quotas.push({
        key: `${machine ?? ""}:${q.name}`, name: q.name, machine: read.length > 1 ? machine ?? w.here : null, pct: q.used_pct, low: q.used_pct >= 80,
        note: [w.resets(at.startsWith(today) ? time : `${day(at, today, w)} ${time}`), now - q.at >= 3600 && w.readAt(age(now - q.at, w))].filter(Boolean).join(" · "),
      });
    }
    problems.push(...data.problems);
  }
  problems.push(...sources.map(s => s.error).filter(Boolean));
  groups.sort((a, b) => b.first - a.first);
  const order = ["question", "ready", "task"];
  waits.sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
  digest.sort((a, b) => b.urgent - a.urgent || (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
  closed.sort((a, b) => b.questions.length - a.questions.length);
  return { waits, closed, groups, boards, digest, problems, quotas };
}
