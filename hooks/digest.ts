// Reads what `lonca digest show` prints (bin/lonca writes it; hooks/digest.fixture.ts holds an example both sides are tested with).
// Only the output of that command is evidence, never a reply: a lead can be talked into writing anything.

export type Item = {
  id: string
  title: string
  by?: string
  /** The full text, when it says more than the title. */
  full?: string
}
export type Digest = {
  title: string
  groups: { kind: 'urgent' | 'results'; name: string; items: Item[] }[]
}

const KIND: Record<string, Digest['groups'][number]['kind']> = { '!': 'urgent', '=': 'results' }
const BLOCK = /^```lonca-digest\n([\s\S]*?)\n```$/m
// Lonca fills the brackets, with nothing in them that could end them early (a name has at most 40 characters, and quotes unless it is a
// lane's); the text behind them is an agent's.
const ITEM = /^- \[(D-\d+)(?: · ([^[\]·]{1,42}))?\] (.+)$/
const FULL = /^ {2}\|(?: (.*))?$/
// The bare command: with a folder, a pipe or a second command the output could be anyone's.
const COMMAND = /^\s*(?:~\/lonca\/bin\/)?lonca digest show\s*$/

export const isDigestCall = (tool: string, input: unknown): boolean =>
  tool === 'Bash' && COMMAND.test(String((input as { command?: unknown }).command))

export const hasBlock = (output: string): boolean => BLOCK.test(output)

/** The items the command printed; undefined when it printed none or the block is not one of Lonca's. */
export function readDigest(output: string): Digest | undefined {
  const inside = BLOCK.exec(output)?.[1]
  if (!inside || /[^\P{C}\n]/u.test(inside)) return undefined   // Lonca prints no invisible or reversing characters
  const [title, ...lines] = inside.split('\n')
  if (!title) return undefined
  const groups: Digest['groups'] = []
  for (const line of lines) {
    const group = groups.at(-1)
    const last = group?.items.at(-1)
    const kind = line[1] === ' ' ? KIND[line[0]!] : undefined
    const [, id, by, words] = ITEM.exec(line) ?? []
    const full = FULL.exec(line)
    if (kind) groups.push({ kind, name: line.slice(2), items: [] })
    else if (id && words && group) group.items.push({ id, by, title: words })
    else if (full && last) last.full = last.full === undefined ? full[1] ?? '' : `${last.full}\n${full[1] ?? ''}`
    else return undefined
  }
  return groups.length && groups.every(({ items }) => items.length) ? { title, groups } : undefined
}

const all = (text: string, pattern: RegExp): string[] => [...text.matchAll(pattern)].map(([, id]) => id!)

/** The ids of the open questions the command printed: one input of the question tool per line. A quote inside one is escaped. */
export const openQuestions = (output: string): string[] =>
  output.split('\n').flatMap(line => (line.startsWith('{"questions": ') ? all(line, /"question": "(Q-\d+)/g) : []))

/** The ids of the questions a call puts to the owner, or takes off the ledger because the owner's message answered them. */
export const settledBy = (tool: string, input: Record<string, unknown>): string[] =>
  tool === 'AskUserQuestion' ? all(JSON.stringify(input.questions ?? []), /"question":"(Q-\d+)/g)
    : tool === 'Bash' ? all(String(input.command), /\bquestions\s+(?:answer|drop)\s+(?:\S+\s+)?(Q-\d+)/g)
      : []

/** What only the drawn box says, in the language of the block. */
export const boxWords = ({ title }: Digest) =>
  title.startsWith('SEN YOKKEN')
    ? { more: (n: number) => `+${n} sonuç daha`, click: 'tıkla: tam metin', key: 'ctrl+o: tam metin' }
    : { more: (n: number) => `+${n} more result${n > 1 ? 's' : ''}`, click: 'click: full text', key: 'ctrl+o: full text' }
