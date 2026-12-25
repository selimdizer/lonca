// Reads what `lonca digest show` prints (bin/lonca writes it; hooks/digest.fixture.ts holds an example both sides are tested with).
// The reply is not evidence: a lead can be talked into writing anything. Only the output of that command, run in the same turn, is.

export type Item = {
  id: string
  title: string
  by?: string
  /** A decision's: the label as printed ("I recommend:") and the words. */
  recommendation?: { label: string; text: string }
  /** The full text, when it says more than the title. */
  full?: string
}
export type Digest = {
  title: string
  groups: { kind: 'urgent' | 'decide' | 'results'; name: string; items: Item[] }[]
}

const KIND: Record<string, Digest['groups'][number]['kind']> = { '!': 'urgent', '?': 'decide', '=': 'results' }
const BLOCK = /^```lonca-digest\n([\s\S]*?)\n```$/m
// Lonca fills the brackets, with nothing in them that could end them early (a name has at most 40 characters, and quotes unless it is a
// lane's); the text behind them is an agent's.
const ITEM = /^- \[([DQ]-\d+)(?: · ([^[\]·]{1,42}))?\] (.+)$/
const RECOMMENDATION = /^ {2}> ([^:]+:) (.+)$/
const FULL = /^ {2}\|(?: (.*))?$/
// The bare command: with a folder, a pipe or a second command the output could be anyone's.
const COMMAND = /^\s*(?:~\/lonca\/bin\/)?lonca digest show\s*$/

export const isDigestCall = (tool: string, input: Record<string, unknown>): boolean =>
  tool === 'Bash' && typeof input.command === 'string' && COMMAND.test(input.command)

/** The block in the command's output, with its fences. */
export const digestBlock = (output: string): string | undefined => BLOCK.exec(output)?.[0]

/** The digest a reply starts with, and the text below it; `block` is what the command printed in this turn. */
export function readDigest(reply: string, block: string): { digest: Digest; rest: string } | undefined {
  const text = reply.trim()
  if (text !== block && !text.startsWith(`${block}\n`)) return undefined
  const inside = BLOCK.exec(block)?.[1]
  if (inside === undefined || /[^\P{C}\n]/u.test(inside)) return undefined   // the command prints no control or invisible characters
  const [title, ...lines] = inside.split('\n')
  if (!title) return undefined
  const groups: Digest['groups'] = []
  for (const line of lines) {
    const group = groups.at(-1)
    const last = group?.items.at(-1)
    const kind = line[1] === ' ' ? KIND[line[0]!] : undefined
    const [, id, by, words] = ITEM.exec(line) ?? []
    const [, label, text] = RECOMMENDATION.exec(line) ?? []
    const full = FULL.exec(line)
    if (kind) groups.push({ kind, name: line.slice(2), items: [] })
    else if (id && words && group) group.items.push({ id, by, title: words })
    else if (label && text && last && group?.kind === 'decide' && !last.recommendation && last.full === undefined) last.recommendation = { label, text }
    else if (full && last) last.full = last.full === undefined ? full[1] ?? '' : `${last.full}\n${full[1] ?? ''}`
    else return undefined
  }
  if (!groups.length || groups.some(({ kind, items }) => !items.length || (kind === 'decide' && items.some(item => !item.recommendation)))) return undefined
  return { digest: { title, groups }, rest: text.slice(block.length).trim() }
}

/** What only the drawn box says, in the language of the block. */
export const boxWords = ({ title }: Digest) =>
  title.startsWith('SEN YOKKEN')
    ? { more: (n: number) => `+${n} sonuç daha`, click: 'tıkla: tam metin', key: 'ctrl+o: tam metin' }
    : { more: (n: number) => `+${n} more result${n > 1 ? 's' : ''}`, click: 'click: full text', key: 'ctrl+o: full text' }

/** A reply that is not drawn as the box keeps its block as plain code: without the language Claude Code would write above it. */
export const asPlainCode = (text: string): string => text.replace(/^```lonca-digest$/gm, '```')
