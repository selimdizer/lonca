// Reads the block `lonca digest show` prints, which the lead copies to the start of its reply (bin/lonca writes it).
// Only that exact shape counts: anything else is prose, and Claude Code draws it.

const GROUPS = ['Needs you', 'Results', 'Done'] as const

export type Digest = {
  title: string
  groups: { name: (typeof GROUPS)[number]; items: { text: string; source?: string }[] }[]
  /** The reply below the block. */
  rest: string
}

const BLOCK = /^```lonca-digest\n([\s\S]*?)\n```(?:\n|$)/
const TITLE = /^While you were away(?: · \d+ (?:minute|hour|day)s?)?$/
const ITEM = /^- (.+?)(?: · (D-\d+ by .+))?$/

export function readDigest(text: string): Digest | undefined {
  const reply = text.trim()
  const [block, inside = ''] = BLOCK.exec(reply) ?? []
  const [title = '', ...lines] = inside.split('\n')
  if (block === undefined || !TITLE.test(title)) return undefined
  const groups: Digest['groups'] = []
  for (const line of lines) {
    const name = GROUPS.find(group => group === line)
    const [, item, source] = ITEM.exec(line) ?? []
    if (name) groups.push({ name, items: [] })
    else if (item && groups.length) groups.at(-1)!.items.push({ text: item, source })
    else return undefined
  }
  if (!groups.length || groups.some(({ items }) => !items.length)) return undefined
  return { title, groups, rest: reply.slice(block.length).trim() }
}
