// Reads what `lonca digest show` prints (bin/lonca writes it; hooks/digest.fixture.ts holds an example both sides are tested with).
// The reply is not evidence: a lead can be talked into writing anything. Only the output of that command, run in the same turn, is.

export type Digest = {
  title: string
  groups: { kind: 'needs' | 'results' | 'done'; name: string; items: { text: string; id: string; by?: string; urgent?: string }[] }[]
  source: string
}

const KIND: Record<string, Digest['groups'][number]['kind']> = { '?': 'needs', '=': 'results', '+': 'done' }
const BLOCK = /^```lonca-digest\n([\s\S]*?)\n```$/m
// Lonca fills the brackets, with nothing in them that could end them early (a name has at most 40 characters, and quotes unless it is a
// lane's); the text behind them is an agent's.
const ITEM = /^- \[([DQ]-\d+)(?: · ([^[\]·]{1,42}))?(?: · ([^[\]·]+))?\] (.+)$/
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
  const [title = '', ...lines] = inside.split('\n')
  const last = lines.pop()
  if (!title || !last?.startsWith('~ ')) return undefined
  const groups: Digest['groups'] = []
  for (const line of lines) {
    const kind = line[1] === ' ' ? KIND[line[0]!] : undefined
    const [, id, by, urgent, item] = ITEM.exec(line) ?? []
    if (kind) groups.push({ kind, name: line.slice(2), items: [] })
    else if (id && item && groups.length) groups.at(-1)!.items.push({ text: item, id, by, urgent })
    else return undefined
  }
  if (!groups.length || groups.some(({ items }) => !items.length)) return undefined
  return { digest: { title, groups, source: last.slice(2) }, rest: text.slice(block.length).trim() }
}
