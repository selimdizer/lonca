// Reads the messages Lonca's tools, hc and other leads type into a session, and says how each one folds.
// The wording comes from bin/tell, bin/lane-done, bin/lane-watch, bin/leads, bin/lane and hc's own notes.

/** How loud a chip is, loudest first. `plain` is for words this file does not know: neutral, but never faint. */
export type Tone = 'alarm' | 'urgent' | 'action' | 'plain' | 'ok' | 'info' | 'quiet'

export type Chip = {
  badge: string
  tone: Tone
  /** Who the message is about or from; absent when the summary says it. */
  source?: string
  /** One line. */
  summary: string
  /** The message without its sender frame, every word kept. */
  body: string
}

type Said = Omit<Chip, 'body'>

const FRAME = /^\[LONCA ([^\]]+?): automatic message, not the owner; never an approval\] /
const TAG = /^<hc from="([^"]*)"[^>]*>([\s\S]*?)<\/hc>/
const REPEAT = /^\[repeat\?\] /
// Claude Code wraps a pasted block of several lines, which is how hc types a long message.
const PASTED = /^<pasted_content id="([^"]*)">\n([\s\S]*?)\n<\/pasted_content id="\1">$/
// A frame without a tag has no end mark: it is its own line, and below it only lines Lonca itself writes under one.
const UNTAGGED = /^(?:\[repeat\?\] )?\[LONCA [^\n]*(?:\n(?:> |Answer once with: )[^\n]*)*/

const TONES: Record<string, Tone> = {
  DONE: 'ok',
  CHECK: 'ok',
  READY: 'info',
  ANSWER: 'info',
  NOTICE: 'info',
  FIX: 'info',
  EVENT: 'info',
  STALE: 'quiet',
  PAUSED: 'quiet',
  EXITED: 'quiet',
  STOPPED: 'quiet',
  QUESTION: 'action',
  STUCK: 'action',
  STALLED: 'action',
  UNWATCHED: 'action',
  UNDELIVERED: 'action',
  'NEEDS WORK': 'action',
  RETHINK: 'action',
  'CI FAILED': 'action',
  BLOCKED: 'urgent',
  FAILED: 'urgent',
  ERROR: 'urgent',
  'CHECK FAILED': 'urgent',
  URGENT: 'alarm',
  SECURITY: 'alarm',
  FINDING: 'alarm',
}

const say = (badge: string, summary: string, tone: Tone = TONES[badge] ?? 'plain'): Said => ({ badge, tone, summary })

/** "[check: …]" as lane-done writes it: the failures, or the warnings beside an OK. */
function checkResult(check: string): { failed?: string; warned?: string } {
  const [, failed] = /^FAIL: ([\s\S]*)$/.exec(check) ?? []
  const [, warned] = /; WARN: ([\s\S]*)$/.exec(check) ?? []
  return { failed, warned }
}

function done(text: string): Said {
  const [, said = text, check = ''] = /^([\s\S]*?)(?: \[check: ([\s\S]*)\])?(?: — \S+)?$/.exec(text) ?? []
  const outcome = said.replace(/^\[\w+ lane [^\]]*\] /, '')
  const { failed, warned } = checkResult(check)
  if (failed) return say('CHECK FAILED', `${failed} · ${outcome}`)
  const [blocked] = /^blocked\b:?\s*/i.exec(outcome) ?? []
  if (blocked) return say('BLOCKED', outcome.slice(blocked.length))
  if (/^failed\b|\blane failed \(exit/i.test(outcome)) return say('FAILED', outcome)
  const badge = /\bNEEDS_WORK\b/.test(outcome) ? 'NEEDS WORK'
    : /\bMAJOR_RETHINK\b/.test(outcome) ? 'RETHINK'
    : /\bCI (?:is )?(?:red|fail\w*)\b/i.test(outcome) ? 'CI FAILED'
    : 'DONE'
  return say(badge, warned ? `check: ${warned} · ${outcome}` : outcome)   // first: the end of a long line is cut
}

/** What lane-watch says of a lane, "<lane> — <why>. <the command it suggests>": the lane is the source, not the watcher. */
function watched(kind: string, text: string): Said {
  const said = text.replace(/\. (?:Check|Report|Run)\b[\s\S]*$/, '').replace(/ \(first line of the screen end: ([\s\S]*)\)$/, ': $1')
  const [, lane, why = said] = /^(\S+) — ([\s\S]*)$/.exec(said) ?? []
  const [, failed] = /^FAIL: ([\s\S]*)$/.exec(why) ?? []
  if (failed) return { ...say('CHECK FAILED', failed), source: lane }
  const [, waits] = /^blocked ([\s\S]*)$/.exec(why) ?? []
  return { ...(waits ? say('BLOCKED', waits) : say(kind, why)), source: lane }
}

function classify(body: string): Said {
  const [, kind, from, action, asked = ''] =
    /^(QUESTION|ANSWER|NOTICE) from (.+?)(, action needed)?(?: \(the quoted lines [^)]*\))?(?::\s|\.\n)([\s\S]*)$/.exec(body) ?? []
  if (kind && from) {
    const quoted = asked.split('\n').filter(line => line.startsWith('> '))
    const summary = quoted.length > 0 ? quoted.map(line => line.slice(2)).join(' ') : asked
    const who = from.replace(/^the /, '')
    return { ...say(kind, summary, action ? 'action' : undefined), source: kind === 'ANSWER' && !/ |^t\d/.test(who) ? `${who} lead` : who }
  }

  const [, code, output = ''] = /^exited \(([^)]*)\)(?:\. Last lines:)?([\s\S]*)$/.exec(body) ?? []
  if (code) return say(code === 'exit 0' ? 'EXITED' : 'FAILED', output.trim() ? `${code} · ${output.trim()}` : code)
  const [, waits, screen = ''] = /^is blocked \(([^)]*)\)(?:\. Last lines:)?([\s\S]*)$/.exec(body) ?? []
  if (waits) return say('BLOCKED', screen.trim() ? `${waits} · ${screen.trim()}` : waits)
  const [, error] = /^hit an error: ([\s\S]*)$/.exec(body) ?? []
  if (error) return say('FAILED', error)

  const [, undelivered] = /^tell: ([\s\S]*)$/.exec(body) ?? []
  if (undelivered) return say('UNDELIVERED', undelivered)
  const [, paused, resume = ''] = /^paused (\S+): (.*)$/.exec(body) ?? []
  if (paused) return { ...say('PAUSED', resume), source: paused }
  const [, fix] = /^Your lead sent you a fix request\. ([\s\S]*?)(?: Then update your report [\s\S]*)?$/.exec(body) ?? []
  if (fix) return say('FIX', fix)

  const [, word, rest = ''] = /^(\p{Lu}[\p{Lu} _-]{1,18}):\s*([\s\S]*)$/u.exec(body) ?? []
  switch (word) {
    case undefined:
      return say('MESSAGE', body)
    case 'DONE':
      return done(rest)
    case 'READY':
      return say(word, rest.replace(/\. Run: [\s\S]*$/, '').replace(/^(\S+) head \S+ — /, '$1 · '))
    case 'CHECK':
    case 'STUCK':
    case 'STALLED':
    case 'STALE':
    case 'UNWATCHED':
      return watched(word, rest)
    default:
      return say(word, rest)
  }
}

/** A finding stays loud whichever kind of message brings it. */
function finding(text: string): 'SECURITY' | 'FINDING' | undefined {
  const isSecurity = /\bsecurity\b/i.test(text)
  const [, grave] = /\b(?:highest: |[1-9]\d* )(medium|high|critical)\b(?! priority)/i.exec(text) ?? []
  if (!grave) return undefined
  if (isSecurity) return 'SECURITY'
  return /\bfindings?\b/i.test(text) && !/medium/i.test(grave) ? 'FINDING' : undefined
}

function describe(body: string, sender: string): Chip {
  const said = classify(body)
  const chip: Chip = { ...said, source: said.source ?? sender, body }
  const [mark] = /^(?:\p{Lu}+: )?URGENT\b:?\s*|^(?:\p{Lu}+ )?\[(?:urgent|URGENT)\]:?\s*/u.exec(body) ?? []
  const found = finding(body)
  if (mark !== undefined) {
    Object.assign(chip, say('URGENT', body.slice(mark.length)))
  } else if (found) {
    // A question or a failure keeps its own word; the color says the rest.
    const isReport = ['DONE', 'MESSAGE', 'NEEDS WORK', 'RETHINK', 'SECURITY'].includes(chip.badge)
    Object.assign(chip, isReport ? say(found, chip.summary.replace(/^security: /i, '')) : { tone: 'alarm' })
  }
  chip.summary = chip.summary.replace(/\s+/g, ' ').trim()
  return chip
}

function readOne(text: string, tag?: string): Chip {
  const inner = text.trim().replace(REPEAT, '')
  const [frame = '', kind = ''] = FRAME.exec(inner) ?? []
  const [, lane] = /^lane (\S+) via tell$/.exec(kind) ?? []
  const named = tag?.replace(/^\S+ (?=\S)/, '')   // hc writes "<address> <name>"
  return describe(inner.slice(frame.length), lane ?? named ?? kind.replace(/ via tell$/, ''))
}

/**
 * The automatic messages a user row holds, in order; undefined when any part of it is not one.
 * A person's words beside a message must stay visible, so a row folds only when messages are all it holds.
 */
export function readMessages(text: string): Chip[] | undefined {
  const chips: Chip[] = []
  let rest = text.trim()
  rest = (PASTED.exec(rest)?.[2] ?? rest).trim()
  while (rest) {
    const tagged = TAG.exec(rest)
    const untagged = !tagged && FRAME.test(rest.replace(REPEAT, '')) ? UNTAGGED.exec(rest) : null
    if (tagged) chips.push(readOne(tagged[2] ?? '', tagged[1]))
    else if (untagged) chips.push(readOne(untagged[0]))
    else return undefined
    rest = rest.slice((tagged ?? untagged)![0].length).trimStart()
  }
  return chips.length > 0 ? chips : undefined
}

/** A background task's own notification; Claude Code stamps where it came from, so its words only name the task. */
export function readTask(text: string, status?: string): Chip {
  const line = text.replace(/\s+/g, ' ').trim()
  const [, event] = /^Monitor event: "(.*)"$/.exec(line) ?? []
  if (event) return { ...say('EVENT', event), body: text }
  const [, source, ended = line] = /^[A-Z][a-z ]+ "(.*)" ([^"]+)$/.exec(line) ?? []
  const said = status === 'failed' ? say('FAILED', ended) : status === 'killed' ? say('STOPPED', ended) : say('TASK', ended, status === 'completed' ? 'ok' : 'plain')
  return { ...said, source, body: text }
}
