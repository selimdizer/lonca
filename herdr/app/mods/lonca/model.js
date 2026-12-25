// What the panel shows, from `lonca status --json` and Herdr's live terminals. No drawing here: .github/herdr-panel.mjs tests it in Node.

export const WORDS = {
  en: {
    waits: "Waits for you", noWaits: "Nothing waits for you", lanes: "Lanes", noLanes: "No lead or lane is open", tasks: "Tasks", digest: "New for you",
    lead: "lead", noLead: "no lead", laneCount: n => `${n} ${n === 1 ? "lane" : "lanes"}`, fresh: n => `${n} new`, more: n => `${n} more`, less: "Show fewer",
    askedBy: by => `asked by ${by}`, readyPr: n => `PR #${n} is ready to merge`, urgent: "Urgent", outside: "Outside a project", here: "this computer",
    blocked: "needs you", working: "working", stuck: "stuck", ready: "ready", report: "report in", idle: "idle", done: "idle", paused: "paused", gone: "gone", finished: "gone", live: "open",
    limit: "usage limit", pr: "its PR cannot go on", nw: "three reviews asked for changes",
    waiting: "waiting", doing: "doing", review: "review", todo: "to do",
    disk: "Disk", load: "Load", memory: "Memory", refresh: "Refresh", loading: "Reading…", now: "now", minutes: n => `${n}m ago`, hours: n => `${n}h ago`, days: n => `${n}d ago`,
    date: (month, d) => `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][month - 1]} ${d}`,
    none: "Lonca was not found", noneDetail: "The panel reads ~/lonca on this computer and on each machine in Herdr.", noReport: "This report is no longer there.", close: "Close",
    silent: where => `${where} did not answer`,
  },
  tr: {
    waits: "Seni bekleyen", noWaits: "Seni bekleyen bir şey yok", lanes: "Lane'ler", noLanes: "Açık lead veya lane yok", tasks: "Görevler", digest: "Senin için yeni",
    lead: "lead", noLead: "lead kapalı", laneCount: n => `${n} lane`, fresh: n => `${n} yeni`, more: n => `${n} tane daha`, less: "Daha az göster",
    askedBy: by => `soran: ${by}`, readyPr: n => `PR #${n} birleştirmeye hazır`, urgent: "Acil", outside: "Proje dışında", here: "bu bilgisayar",
    blocked: "seni bekliyor", working: "çalışıyor", stuck: "takıldı", ready: "hazır", report: "rapor geldi", idle: "boşta", done: "boşta", paused: "duraklatıldı", gone: "kapandı", finished: "kapandı", live: "açık",
    limit: "kullanım sınırı", pr: "PR'ı ilerleyemiyor", nw: "üç inceleme düzeltme istedi",
    waiting: "bekliyor", doing: "sürüyor", review: "incelemede", todo: "sırada",
    disk: "Disk", load: "Yük", memory: "Bellek", refresh: "Yenile", loading: "Okunuyor…", now: "şimdi", minutes: n => `${n} dk önce`, hours: n => `${n} sa önce`, days: n => `${n} gün önce`,
    date: (month, d) => `${d} ${["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"][month - 1]}`,
    none: "Lonca bulunamadı", noneDetail: "Panel bu bilgisayarda ve Herdr'daki her makinede ~/lonca klasörünü okur.", noReport: "Bu rapor artık yok.", close: "Kapat",
    silent: where => `${where} yanıt vermedi`,
  },
};

export function age(seconds, w) {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return w.now;
  if (minutes < 60) return w.minutes(minutes);
  return minutes < 48 * 60 ? w.hours(Math.floor(minutes / 60)) : w.days(Math.floor(minutes / 1440));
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

export function chip(w, state, stuck, ready) {
  if (state === "blocked" || state === "working") return { text: w[state], tone: state };
  if (ready) return { text: w.ready, tone: "done" };
  if (stuck.length && state !== "paused") return { text: w.stuck, tone: "warn", why: stuck.map(k => w[k] ?? k).join(", ") };
  return { text: w[state] ?? state, tone: state === "report" ? "done" : "quiet" };
}

/** Everything the panel draws. `sources`: one { machine, data, error } per machine that has Lonca; `machine` is null for this computer. */
export function overview(sources, terminals, w) {
  const waits = [], groups = [], boards = [], digest = [], problems = [];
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
      for (const q of p.questions) waits.push({ kind: "question", key: `${key}:${q.id}`, title: q.title, detail: [name, q.id, q.by && w.askedBy(q.by)].filter(Boolean).join(" · "), open: lead });
      for (const r of p.ready) waits.push({ kind: "ready", key: `${key}:pr${r.pr}`, title: w.readyPr(r.pr), detail: `${name} · ${r.lane}`, open: report(r.report, r.lane) });
      for (const t of p.tasks) if (t.status === "waiting") waits.push({ kind: "task", key: `${key}:${t.id}`, title: t.title, detail: [t.id, t.note].filter(Boolean).join(" · "), open: lead });
      if (leads.length || p.lanes.length) groups.push({
        key, name, machine: where, leads,
        lanes: p.lanes.map(l => ({
          key: `${key}:${l.name}`, name: l.name, title: l.title, model: l.model,
          chip: chip(w, laneState(l, machine, terminals), l.stuck, p.ready.some(r => r.lane === l.name)),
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
    problems.push(...data.problems);
  }
  problems.push(...sources.map(s => s.error).filter(Boolean));
  const order = ["question", "ready", "task"];
  waits.sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind));
  digest.sort((a, b) => b.urgent - a.urgent || (a.at < b.at ? 1 : a.at > b.at ? -1 : 0));
  return { waits, groups, boards, digest, problems };
}
