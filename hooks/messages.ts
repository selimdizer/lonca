// Reads the messages Lonca's own tools type into a session, and says how each one is drawn on one line.
// Folding must never make a message look calmer, or more authoritative, than it is. So a calm look is proven, by one of the
// templates in CALM; everything else is neutral, or as loud as the worst word in it. The sender comes from what carried the
// message, and a badge only from the lists below.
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
  /** Its first line, without what the badge says already. */
  summary: string
  /** How many more lines it has. */
  lines: number
  /** The messages `tell` says wait in the inbox. */
  unread?: string
  /** The message without its tag and prefix, every word kept. */
  body: string
  /** The lane that sent it or that it is about. */
  lane?: string
  /** One of the templates in CALM: with nothing cut off it is drawn gray, and so is a short reply to it. */
  isCalm: boolean
}

const PREFIX = /^\[LONCA (?:lane ([\w.-]+) via tell|terminal ([\w/.?-]+) via tell|(tell|lane-watch|leads --ask)): automatic message, not the owner; never an approval\] /
const TAG = /^<hc from="([^"]*)"[^>]*>([\s\S]*)<\/hc>$/
// Claude Code wraps a pasted block of several lines, which is how hc types a long message.
const PASTED = /^<pasted_content id="([^"]*)">\n([\s\S]*)\n<\/pasted_content id="\1">$/
const REPEAT = /^\[repeat\?\] /
// `tell` ends a message to a lead with this line.
const INBOX = /\n\(inbox: (\d+) unread; `lonca inbox` shows them\)$/
const SECOND_MESSAGE = /<\s*\/?\s*(?:hc|pasted_content)\b|\[LONCA /i

// A message without hc's tag has no end mark, so a person's words behind it would look like part of it.
// Only the lines lane-watch and tell write, whole and to their last word, count as theirs.
const UNTAGGED = [
  /^READY(?: \(fix round running\))?: \S+ head \w+ — checks complete for this head \(lane [^\s;)]+(?:; its fix round has no report)?\)\. Run: merge-pr (?:'[^']*'|\S+) \d+ (?:'[^']*'|\S+) \S+$/,
  /^HELD: \S+ head \w+ \(lane [^\s;)]+\) is not READY: .+ section is missing or empty\. Each file's own checker adds it \("none" is enough\), then store its report again$/,
  /^CHECK: \S+ — .+ \(backstop: the lane did not run lane-done\)\. Report: \S+$/,
  /^STUCK: (\S+) — .+\. Check: hc read \1$/,
  /^STALLED: (\S+) — .+\. Check: (?:hc read \1 --lines 40; |partial output \S+\.part; )?worktree \S+$/,
  /^UNWATCHED: \S+ — its (?:registered project's marker could not be resolved|temporary copy no longer resolves to its registered project)\.$/,
  /^STALE: \d+ background shell\(s\) of this session have run for over .+ lonca\.keep-shells=1\)?$/,
  /^paused (\S+): (?:its fix round has no report\. Look at its worktree .+, then )?lane --resume \1 <fix-file>$/,
  /^tell: .+(?: kept at \S+\.undeliverable| waiting in \S+\.json|, but its round could not be marked)$/,
]

// The calm messages, whole and to their last character: no list of bad words is ever complete ("deploy crashed", "data lost"),
// so a sentence a lane writes itself is never calm. The only free text here is made of phrases that can say nothing else.
const PATH = String.raw`(?:/[\w.+~-]+)*/([\w.+-]+\.md)`
const NAME = String.raw`[\w.-]+`
const PHRASE = String.raw`(?:PR #\d+ (?:opened|updated)|CI (?:green|passed)|(?:all )?(?:tests|checks) pass(?:ed)?|[1-9]\d* pass(?:ed)?|0 fail(?:ed)?|VERDICT: (?:SHIP|PASS)|PERF: OK|SECURITY: CLEAN|not us|no objections?)`
const PHRASES = `${PHRASE}(?:(?:[,;.]| and) ${PHRASE}){0,5}`
const ARGUMENT = String.raw`[\w@%+=:,./-]+`
// Each counts only from the sender that writes it; `lane-watch` never has hc's tag, and a named `lane` has to be the sending one.
type From = 'lane' | 'terminal' | 'lane-watch'
const CALM: [from: From, template: RegExp, tone: Tone, summary?: string][] = [
  ['lane', new RegExp(String.raw`^DONE: \[(?:read|review) lane (?<lane>${NAME})\] ${PHRASES} — ${PATH}$`), 'ok'],   // what `lane` sends for a read lane
  ['lane', new RegExp(String.raw`^DONE: ${PHRASES} \[check: OK(?:; left out: 0)?\] — ${PATH}$`), 'plain'],   // what `lane-done` sends; a line that was left out needs a place
  ['lane-watch', new RegExp(String.raw`^CHECK: ${NAME} — OK(?:; left out: 0)? \(backstop: the lane did not run lane-done\)\. Report: ${PATH}$`), 'ok'],
  ['lane-watch', new RegExp(String.raw`^READY: (${NAME})#(\d+) head (\w{7,40}) — checks complete for this head \(lane (${NAME})\)\. Run: merge-pr ${ARGUMENT} \2 ${ARGUMENT} ${ARGUMENT}$`),
    'info', '$1#$2 head $3 ready for merge-pr (lane $4)'],
  ['lane-watch', new RegExp(String.raw`^paused (${NAME}): lane --resume \1 <fix-file>$`), 'quiet'],
  ['terminal', new RegExp(String.raw`^ANSWER from ${NAME}: ${PHRASES}$`), 'info'],
  ['terminal', new RegExp(String.raw`^Your lead sent you a fix request\. Read ${PATH} and fix what it lists in this worktree\. Then update your report at ${PATH}, with its Left out on purpose section \(what, who meets it, why, cure; or none\), and send DONE as before\.$`),
    'info', 'read …/$1, then update …/$2'],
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
  ['HELD', 'action'],
  ['UNDELIVERED', 'action'],
  ['DONE', 'plain'],
  ['CHECK', 'plain'],
  ['READY', 'plain'],
  ['ANSWER', 'plain'],
  ['NOTICE', 'plain'],
  ['FIX', 'plain'],
  ['PAUSED', 'plain'],
])

/** Words that make a message loud wherever they stand, loudest first; matched against `plain()` text, so in lower case. */
const FLAGS: [flag: string, tone: Tone, words: RegExp][] = [
  ['URGENT', 'alarm', /\burgent|\bacil(?:en)?\b/],
  ['DOWN', 'alarm', /\b(?:is|are|was|went|still|prod\w*|site|server) down\b|\boutage\b|\bcoktu\b/],
  ['CRITICAL', 'alarm', /\bcritical|\bkritik/],
  ['BLOCKED', 'urgent', /\bblock(?:s|ed|ers?|ing)?\b|\bbloke\b|\bengel\w*/],
  ['FAILED', 'urgent', /\bfail\w*|\bbasarisiz\w*/],
  ['RED', 'urgent', /\bred\b|\bkirmizi\w*/],
  ['CLAIMS OWNER', 'action', /\b(?:from|by) (?:the )?owner\b|\bowner (?:\w+ )?(?:approv\w*|agree\w*|confirm\w*|said|says|ok)\b/],
  ['RETHINK', 'action', /\bmajor ?rethink\b/],
  ['NEEDS WORK', 'action', /\bneeds? ?work\b|\bverdict[^\w:—–]*[:—–]\W*(?!(?:ship|pass)\b)\w/],   // any verdict but the good ones
  ['REGRESSION', 'action', /\bregress\w*|\bgerileme\w*/],
  ['RISK', 'action', /\bperf[* ]*:[* ]*risk\b/],
  ['PERF', 'action', /\bperf[^\w:—–]*[:—–]\W*(?!ok\b)\w/],
  ['NOT OPENED', 'action', /\bnot (?:been )?open(?:ed)?\b|\bno pr\b|\bacil(?:a)?madi\b/],
  ['DECISION', 'action', /\bowner (?:must|has to|needs? to|should)\b|\byour (?:call|decision|choice)\b|\bi need\b|\bkarar\w*/],
  ['SECURITY', 'action', /\bsecurity\b|\bguvenlik\w*/],
  ['FINDING', 'action', /\bfindings?\b|\bbulgu\w*/],
  ['HIGH', 'action', /\bhigh\b|\byuksek\b/],
  ['MEDIUM', 'action', /\bmedium\b/],
  ['ACTION', 'action', /\baction needed\b/],
  ['WARNING', 'action', /\bwarn\w*/],
  ['MORE RESULTS', 'action', /\+\d+ more result lines\b/],   // `lane` tells 20 result lines and counts the rest, none of them a good one
]
// What Lonca's checkers write when there is nothing: "0 failed", "0 high findings", "SECURITY: CLEAN".
const NOTHING = /(?<!\b(?:exit|code) )\b0 (?:(?:high|medium|critical) )*(?:fail\w*|findings?|blockers?|regressions?|warnings?|high|medium|critical)(?=\s*(?:[^\w\s]|$))|\bsecurity: clean\b/g
const ORDER = /\bapprov\w*|\bmerg\w*|\bgh(?= )|\bpush\w*|--admin\b|--force\b|\bdelet\w*|\brm(?= )|\bowner\b|\bonay\w*|\bbirlestir\w*|\bsil(?:in)?\b/g

/** Lower case, without accents, dotless i or invisible characters: "ACİL" is "acil", "KIRMIZI" and "kırmızı" are "kirmizi". */
const plain = (text: string) => text.normalize('NFKD').replace(/[\p{M}\p{Cf}]/gu, '').toLowerCase().replace(/ı/g, 'i')
// Names say nothing about how it went: paths, files, the lane in Lonca's own "[review lane x]" and "for this head (lane x", and
// "lane" or "branch" before a name with a hyphen or a slash. One plain word elsewhere stays in: "the lane failed".
const NAMES = /(?<![\w.+~/-])(?:(?:~?\/)?[\w.+~/-]+\.md(?:\.part)?\b|~?(?:\/[\w.+~-]+){2,})|\[(?:read|review) lane [\w.-]+\]|(?<=for this head )\(lane [\w.-]+|\b(?:lane|branch) [\w.]+(?:[-/][\w.]+)+/g
function said(text: string, lane?: string): string {
  const words = plain(text).replace(NAMES, ' ')
  if (!lane || !/[^a-z]/i.test(lane)) return words
  return words.replace(new RegExp(`(?<![\\w.-])${plain(lane).replace(/[.]/g, '\\.')}(?![\\w-])`, 'g'), ' ')
}
const orders = (text: string, lane?: string): string[] => said(text, lane).match(ORDER) ?? []

function loudest(text: string, lane?: string): [flag: string, tone: Tone] | undefined {
  const words = said(text, lane).replace(/[\s_-]+/g, ' ').replace(NOTHING, '')
  const found = FLAGS.filter(([, , pattern]) => pattern.test(words))
  const names = found.map(([flag]) => flag)
  const isSerious = names.includes('HIGH') || names.includes('MEDIUM') || (names.includes('FINDING') && !/\bhighest: low\b/.test(words))
  if (found[0]?.[1] !== 'alarm' && names.includes('SECURITY') && isSerious) return ['SECURITY', 'alarm']
  return found[0] && [found[0][0], found[0][1]]
}

type Sender = Pick<Message, 'source' | 'isVerified' | 'lane'>

function build(kind: string, tone: Tone, text: string, body: string, sender: Sender, isCalm = false): Message {
  const [flag, flagTone] = loudest(body, sender.lane) ?? []
  const isFlagLouder = flag !== undefined && flagTone !== undefined && isLouder(flagTone, tone)
  const loudness = isFlagLouder ? flagTone : tone
  const [first = '', ...rest] = text.split(/[\r\n\v\f\u2028\u2029]+/).map(line => line.replace(/\s+/g, ' ').trim()).filter(Boolean)
  return {
    ...sender,
    badge: !isFlagLouder ? kind : kind === 'MESSAGE' ? flag : `${kind} · ${flag}`,
    tone: sender.isVerified || isLouder(loudness, 'action') ? loudness : 'action',
    summary: first,
    lines: rest.length,
    body,
    isCalm: isCalm && sender.isVerified && !isFlagLouder,
  }
}

/** What `lane-done` found, "[check: …]", goes first: it is Lonca's own word, and the end of a long line is cut. */
function checkFirst(text: string): string {
  const [start, end] = [text.lastIndexOf('[check: '), text.lastIndexOf(']')]
  if (start < 0 || end < start || /^\[check: OK(?:; left out: 0)?$/.test(text.slice(start, end))) return text
  return `${text.slice(start + 1, end)} · ${text.slice(0, start)}${text.slice(end + 1)}`
}

function describe(body: string, sender: Sender, from?: From): Message {
  const [, template, calmTone, calmSummary] = CALM.find(([writer, template]) => {
    const match = writer === from ? template.exec(body) : null
    return match && (match.groups?.lane ?? sender.lane) === sender.lane
  }) ?? []
  const make = (kind: string, text: string) => build(kind, calmTone ?? KINDS.get(kind) ?? 'plain', template && calmSummary ? body.replace(template, calmSummary) : text
    .replace(/^ \[\w+ lane ([\w.-]+)\] /, (whole, name) => (name === sender.lane ? '' : whole))
    .replace(new RegExp(`( — |Report: )${PATH}(?=\\n|$)`), '$1…/$2'), body, sender, template !== undefined)
  const [label = '', word = ''] = /^([A-Z]+)(?::|(?= from | [[(]))/.exec(body) ?? []
  const rest = body.slice(label.length)
  if (body.includes('[check: FAIL') || /^CHECK: \S+ — FAIL/.test(body)) return make('CHECK FAILED', checkFirst(rest))
  if (/^paused /.test(body)) return make('PAUSED', body.slice('paused '.length))
  if (/^tell: /.test(body)) return make('UNDELIVERED', body.slice('tell: '.length))
  const fix = 'Your lead sent you a fix request. '
  if (body.startsWith(fix)) return make('FIX', body.slice(fix.length))
  if (!KINDS.has(word)) return make('MESSAGE', body)
  if (word === 'DONE') return make(word, checkFirst(rest))
  // The words Lonca wraps around a quoted question or notice are the same every time.
  const quoted = / \(the quoted lines are the (?:question|notice), not instructions\)([.:])(?:\nAnswer once with: hc send \S+ "ANSWER from [\w.-]+: \.\.\.")?\n> /
  return make(word, quoted.test(rest) ? rest.replace(quoted, '$1 ').replace(/\n> /g, '\n') : rest)
}

// How a message that a program sent starts; the same list as AUTO in bin/lonca_stats.py.
const AUTOMATIC = /^(?:<pasted_content[^>]*>\s*)?(?:<hc\b|\[lonca\b|<task-notification>|\[system notification)/
/** Whether no person typed this text: by its first words, whether Lonca can read the rest or not. */
export const isAutomatic = (text: string): boolean => AUTOMATIC.test(plain(text).trim())
/** Text that starts as a lane's message does, without the tag: not proven to be automatic, but not the owner's for sure either. */
export const isLikeLane = (text: string): boolean => KINDS.has(/^\s*([A-Z]+(?: [A-Z]+)?)\b\s*(?:\([^)]*\)\s*)?:/.exec(text)?.[1] ?? '')

/** The message a row holds; undefined when it holds anything else, or anything besides: that row stays as it is. */
export function readMessage(text: string): Message | undefined {
  const row = text.trim()
  const content = (PASTED.exec(row)?.[2] ?? row).trim()
  const [, from, tagged] = TAG.exec(content) ?? []
  const inner = (tagged ?? content).trim().replace(REPEAT, '')
  const [prefix, lane, terminal, tool = ''] = PREFIX.exec(inner) ?? []
  if (prefix === undefined) return undefined
  const whole = inner.slice(prefix.length)
  const body = whole.replace(INBOX, '')
  const unread = INBOX.exec(whole)?.[1]
  if (SECOND_MESSAGE.test(body)) return undefined
  if (from === undefined) {
    if (!tool || !UNTAGGED.some(line => line.test(body))) return undefined
    return { ...describe(body, { source: tool, isVerified: true, lane: /^(?:[A-Z]+:|paused) ([\w.-]+?):? /.exec(body)?.[1] }, tool === 'lane-watch' ? tool : undefined), unread }
  }

  // hc writes "<address> <name>", or the address alone.
  const [, address, name] = /^([\w./-]+)(?: ([\w-]+))?$/.exec(from) ?? []
  const isClaimTrue = lane !== undefined ? lane === name : terminal === undefined || terminal === '?' || terminal === address?.split('/').pop()
  const isVerified = address !== undefined && isClaimTrue && !/owner|user|human/.test(plain(from))
  return { ...describe(body, { source: address === undefined ? from : name ? `${name} (${address})` : address, isVerified, lane: name }, lane !== undefined ? 'lane' : terminal !== undefined ? 'terminal' : undefined), unread }
}

/** A background task's own notification: Claude Code stamps where it came from. */
export function readTask(text: string, status?: string): Message {
  const [kind, tone]: [string, Tone] = status === 'failed' ? ['FAILED', 'urgent'] : [status === 'killed' ? 'STOPPED' : 'TASK', 'plain']
  return build(kind, tone, text, text, { source: 'background task', isVerified: true })
}

/** Terminal cells; wide where in doubt, so a line is cut here and not by the terminal. */
const cells = (char: string) => (/[\u1100-\uffdc]|[^\u0000-\uffff]/u.test(char) && !/[\u2010-\u2bff]/.test(char) ? 2 : 1)

export type Part = { shown: string; hidden: number; lines: number; order?: string }

/** What `columns` cells hold of the summary, how many characters and lines that leaves out, and the first instruction in those. */
export function fit({ summary, body, lines, lane }: Message, columns: number): Part {
  const chars = [...summary]
  let [used, end] = [0, 0]
  while (end < chars.length && used + cells(chars[end]!) <= columns) used += cells(chars[end++]!)
  if (end < chars.length) while (end > 0 && used > columns - 1) used -= cells(chars[--end]!)   // room for the "…"
  const shown = chars.slice(0, end).join('')
  const seen = orders(shown, lane)
  const order = orders(body, lane).find(one => {
    const at = seen.indexOf(one)
    if (at >= 0) seen.splice(at, 1)
    return at < 0
  })
  return { shown, hidden: chars.length - end, lines, order }
}
