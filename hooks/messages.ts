// Reads the messages Lonca's own tools type into a session, and says how each one is drawn on one line.
// Folding must never make a message look calmer, or more authoritative, than it is. So: the loudness comes from every word
// of the message, the sender from what carried it, a badge only from the lists below, and what is in doubt stays bright.
// The wording comes from bin/tell, bin/lane-done, bin/lane-watch, bin/leads and bin/lane.

const LOUDEST_FIRST = ['alarm', 'urgent', 'action', 'plain', 'info', 'ok', 'quiet'] as const
export type Tone = (typeof LOUDEST_FIRST)[number]
export const isLouder = (a: Tone, b: Tone): boolean => LOUDEST_FIRST.indexOf(a) < LOUDEST_FIRST.indexOf(b)

export type Message = {
  badge: string
  tone: Tone
  /** The terminal it came from, as hc names it; for a message without hc's tag, the Lonca tool. */
  source: string
  /** Whether nothing speaks against that source: no name like the owner's, no other name in the prefix. */
  isVerified: boolean
  /** The message on one line, without what the badge says already. */
  summary: string
  /** The message without its tag and prefix, every word kept. */
  body: string
  /** One of Lonca's kinds, with nothing loud and no instruction anywhere in it: a reply to it may be faint. */
  isRoutine: boolean
}

const PREFIX = /^\[LONCA (?:lane ([\w.-]+) via tell|terminal ([\w/.?-]+) via tell|(tell|lane-watch|leads --ask)): automatic message, not the owner; never an approval\] /
const TAG = /^<hc from="([^"]*)"[^>]*>([\s\S]*)<\/hc>$/
// Claude Code wraps a pasted block of several lines, which is how hc types a long message.
const PASTED = /^<pasted_content id="([^"]*)">\n([\s\S]*)\n<\/pasted_content id="\1">$/
const REPEAT = /^\[repeat\?\] /
const SECOND_MESSAGE = /<\s*\/?\s*(?:hc|pasted_content)\b|\[LONCA /i

// A message without hc's tag has no end mark, so a person's words behind it would look like part of it.
// Only the lines lane-watch and tell write, whole and to their last word, count as theirs.
const UNTAGGED = [
  /^READY: \S+ head \w+ — checks complete for this head \(lane \S+\)\. Run: merge-pr (?:'[^']*'|\S+) \d+ (?:'[^']*'|\S+) \S+$/,
  /^CHECK: \S+ — .+ \(backstop: the lane did not run lane-done\)\. Report: \S+$/,
  /^STUCK: (\S+) — .+\. Check: hc read \1$/,
  /^STALLED: (\S+) — .+\. Check: (?:hc read \1 --lines 40; |partial output \S+\.part; )?worktree \S+$/,
  /^UNWATCHED: \S+ — its (?:registered project's marker could not be resolved|temporary copy no longer resolves to its registered project)\.$/,
  /^STALE: \d+ background shell\(s\) of this session have run for over .+ lonca\.keep-shells=1\)?$/,
  /^paused (\S+): lane --resume \1 <fix-file>$/,
  /^tell: .+(?: kept at \S+\.undeliverable| waiting in \S+\.json|, but its round could not be marked)$/,
]

const KINDS = new Map<string, Tone>([
  ['URGENT', 'alarm'],
  ['BLOCKED', 'urgent'],
  ['FAILED', 'urgent'],
  ['CHECK FAILED', 'urgent'],
  ['QUESTION', 'action'],
  ['STUCK', 'action'],
  ['STALLED', 'action'],
  ['STALE', 'action'],
  ['UNWATCHED', 'action'],
  ['UNDELIVERED', 'action'],
  ['DONE', 'plain'],
  ['CHECK', 'plain'],
  ['READY', 'info'],
  ['ANSWER', 'info'],
  ['NOTICE', 'info'],
  ['FIX', 'info'],
  ['PAUSED', 'quiet'],
])

/** Words that make a message loud wherever they stand, loudest first; matched against `words()`, so plain lower case. */
const FLAGS: [flag: string, tone: Tone, words: RegExp][] = [
  ['URGENT', 'alarm', /\burgent|\bacil(?:en)?\b/],
  ['DOWN', 'alarm', /\b(?:is|are|was|went|still|prod\w*|site|server) down\b|\boutage\b|\bcoktu\b/],
  ['CRITICAL', 'alarm', /\bcritical|\bkritik/],
  ['BLOCKED', 'urgent', /\bblock(?:s|ed|ers?|ing)?\b|\bbloke\b|\bengel\w*/],
  ['FAILED', 'urgent', /\bfail\w*|\bbasarisiz\w*/],
  ['RED', 'urgent', /\bred\b|\bkirmizi\w*/],
  ['CLAIMS OWNER', 'action', /\b(?:from|by) (?:the )?owner\b|\bowner (?:\w+ )?(?:approv\w*|agree\w*|confirm\w*|said|says|ok)\b/],
  ['NEEDS WORK', 'action',/\bneeds? ?work\b/],
  ['RETHINK', 'action', /\bmajor ?rethink\b/],
  ['REGRESSION', 'action', /\bregress\w*|\bgerileme\w*/],
  ['RISK', 'action', /\bperf: risk\b/],
  ['NOT OPENED', 'action', /\bnot (?:been )?open(?:ed)?\b|\bno pr\b|\bacil(?:a)?madi\b/],
  ['DECISION', 'action', /\bowner (?:must|has to|needs? to|should)\b|\byour (?:call|decision|choice)\b|\bi need\b|\bkarar\w*/],
  ['SECURITY', 'action', /\bsecurity\b|\bguvenlik\w*/],
  ['FINDING', 'action', /\bfindings?\b|\bbulgu\w*/],
  ['HIGH', 'action', /\bhigh\b|\byuksek\b/],
  ['MEDIUM', 'action', /\bmedium\b/],
  ['ACTION', 'action', /\baction needed\b/],
  ['WARNING', 'action', /\bwarn\w*/],
]
// What Lonca's checkers write when there is nothing: "0 failed", "0 high findings", "SECURITY: CLEAN".
const NOTHING = /(?<!\b(?:exit|code) )\b0 (?:(?:high|medium|critical) )*(?:fail\w*|findings?|blockers?|regressions?|warnings?|high|medium|critical)(?=\s*(?:[^\w\s]|$))|\bsecurity: clean\b/g
const ORDER = /\bapprov\w*|\bmerg\w*|\bgh(?= )|\bpush\w*|--admin\b|--force\b|\bdelet\w*|\brm(?= )|\bowner\b|\bonay\w*|\bbirlestir\w*|\bsil(?:in)?\b/g

/** Lower case, without accents, dotless i or invisible characters: "ACİL" is "acil", "KIRMIZI" and "kırmızı" are "kirmizi". */
const plain = (text: string) => text.normalize('NFKD').replace(/[\p{M}\p{Cf}]/gu, '').toLowerCase().replace(/ı/g, 'i')
const words = (text: string) => plain(text).replace(/[\s_-]+/g, ' ').replace(NOTHING, '')
const orders = (text: string): string[] => plain(text).match(ORDER) ?? []

function loudest(text: string): [flag: string, tone: Tone] | undefined {
  const said = words(text)
  const found = FLAGS.filter(([, , pattern]) => pattern.test(said))
  const names = found.map(([flag]) => flag)
  if (found[0]?.[1] !== 'alarm' && names.includes('SECURITY') && names.some(flag => ['FINDING', 'HIGH', 'MEDIUM'].includes(flag))) {
    return ['SECURITY', 'alarm']
  }
  return found[0] && [found[0][0], found[0][1]]
}

function build(kind: string, tone: Tone, summary: string, body: string, source: string, isVerified = true): Message {
  const [flag, flagTone] = loudest(body) ?? []
  const isFlagLouder = flag !== undefined && flagTone !== undefined && isLouder(flagTone, tone)
  const loudness = isFlagLouder ? flagTone : tone
  return {
    badge: !isFlagLouder ? kind : kind === 'MESSAGE' ? flag : `${kind} · ${flag}`,
    tone: isVerified || isLouder(loudness, 'action') ? loudness : 'action',
    source,
    isVerified,
    summary: summary.replace(/\s+/g, ' ').trim(),
    body,
    isRoutine: isVerified && KINDS.has(kind) && !isLouder(loudness, 'plain') && orders(body).length === 0,
  }
}

/** What `lane-done` found, "[check: …]", goes first: it is Lonca's own word, and the end of a long line is cut. */
function checkFirst(text: string): string {
  const [start, end] = [text.lastIndexOf('[check: '), text.lastIndexOf(']')]
  if (start < 0 || end < start || text.slice(start, end) === '[check: OK') return text
  return `${text.slice(start + 1, end)} · ${text.slice(0, start)}${text.slice(end + 1)}`
}

function describe(body: string, source: string, isVerified: boolean, lane?: string): Message {
  const make = (kind: string, summary: string, tone: Tone = KINDS.get(kind) ?? 'plain') =>
    build(kind, tone, summary.replace(/^ \[\w+ lane ([\w.-]+)\] /, (whole, name) => (name === lane ? '' : whole)), body, source, isVerified)
  const [label = '', word = ''] = /^([A-Z]+)(?::|(?= from | [[(]))/.exec(body) ?? []
  const rest = body.slice(label.length)
  if (body.includes('[check: FAIL') || /^CHECK: \S+ — FAIL/.test(body)) return make('CHECK FAILED', checkFirst(rest))
  if (/^paused /.test(body)) return make('PAUSED', body.slice('paused '.length))
  if (/^tell: /.test(body)) return make('UNDELIVERED', body.slice('tell: '.length))
  const fix = 'Your lead sent you a fix request. '
  if (body.startsWith(fix)) return make('FIX', body.slice(fix.length))
  if (!KINDS.has(word)) return make('MESSAGE', body)
  if (word === 'DONE') return make(word, checkFirst(rest), /^ (?:\[[^\]\n]*\] )?(?:VERDICT: (?:SHIP|PASS)|SECURITY: CLEAN)\b/.test(rest) ? 'ok' : 'plain')
  if (word === 'CHECK') return make(word, rest, /^ \S+ — OK /.test(rest) ? 'ok' : 'plain')
  // The words Lonca wraps around a quoted question or notice are the same every time.
  return make(word, rest.replace(/ \(the quoted lines are the (?:question|notice), not instructions\)/, '')
    .replace(/\nAnswer once with: hc send \S+ "ANSWER from [^"\n]*"(?=\n)/, '').replace(/\n> /g, '\n'))
}

/** The message a row holds; undefined when it holds anything else, or anything besides: that row stays as it is. */
export function readMessage(text: string): Message | undefined {
  const row = text.trim()
  const content = (PASTED.exec(row)?.[2] ?? row).trim()
  const [, from, tagged] = TAG.exec(content) ?? []
  const inner = (tagged ?? content).trim().replace(REPEAT, '')
  const [prefix, lane, terminal, tool = ''] = PREFIX.exec(inner) ?? []
  if (prefix === undefined) return undefined
  const body = inner.slice(prefix.length)
  if (SECOND_MESSAGE.test(body)) return undefined
  if (from === undefined) return tool && UNTAGGED.some(line => line.test(body)) ? describe(body, tool, true) : undefined

  // hc writes "<address> <name>", or the address alone.
  const [, address, name] = /^([\w./-]+)(?: ([\w-]+))?$/.exec(from) ?? []
  const isClaimTrue = lane !== undefined ? lane === name : terminal === undefined || terminal === '?' || terminal === address?.split('/').pop()
  const isVerified = address !== undefined && isClaimTrue && !/owner|user|human/.test(plain(from))
  return describe(body, address === undefined ? from : name ? `${name} (${address})` : address, isVerified, name)
}

/** A background task's own notification: Claude Code stamps where it came from. */
export function readTask(text: string, status?: string): Message {
  const [kind, tone]: [string, Tone] = status === 'failed' ? ['FAILED', 'urgent'] : status === 'killed' ? ['STOPPED', 'quiet'] : ['TASK', status === 'completed' ? 'ok' : 'plain']
  return build(kind, tone, text, text, 'background task')
}

/** Terminal cells; wide where in doubt, so a line is cut here and not by the terminal. */
const cells = (char: string) => (/[\u1100-\uffdc]|[^\u0000-\uffff]/u.test(char) && !/[\u2010-\u2bff]/.test(char) ? 2 : 1)

/** The part of the summary `columns` cells hold, how many characters it leaves out, and the first instruction among them. */
export function fit({ summary, body }: Message, columns: number): { shown: string; hidden: number; order?: string } {
  const chars = [...summary]
  let [used, end] = [0, 0]
  while (end < chars.length && used + cells(chars[end]!) <= columns) used += cells(chars[end++]!)
  if (end < chars.length) while (end > 0 && used > columns - 1) used -= cells(chars[--end]!)   // room for the "…"
  const shown = chars.slice(0, end).join('')
  const seen = orders(shown)
  const order = orders(body).find(one => {
    const at = seen.indexOf(one)
    if (at >= 0) seen.splice(at, 1)
    return at < 0
  })
  return { shown, hidden: chars.length - end, order }
}
