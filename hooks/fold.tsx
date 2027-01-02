import { atom, read, update } from 'claude-code'
import type { Color, EngineInterface, Register, RenderInput } from 'claude-code'

import { asPrinted, boxWords, type Digest, hasBlock, isDigestCall, isDone, type Item, openQuestions, type Question, questionId, readDigest, settledBy } from './digest'
import { fit, isAutomatic, isLikeLane, isLouder, type Message, type Part, readMessage, readTask, type Tone } from './messages'

const toggled = atom({ plugin: 'lonca', key: 'toggledMessages' } as const, [])

const filled = (color: Color) => ({ color: 'inverseText', backgroundColor: color })
const tinted = (color: Color) => ({ color, backgroundColor: 'userMessageBackground' })
const BADGE: Record<Tone, { color: Color; backgroundColor: Color }> = {
  alarm: filled('error'),
  urgent: filled('error'),
  action: filled('warning'),
  plain: tinted('text'),
  info: tinted('suggestion'),
  ok: tinted('success'),
  quiet: tinted('inactive'),
}

const GROUP: Record<Digest['groups'][number]['kind'], Color> = { urgent: 'fastMode', results: 'text' }
const RESULTS_SHOWN = 5   // an urgent item is never behind a count
const SEEN = 'The owner sees the block above as a box, drawn from this result: do not repeat its items.'
const ASK = 'Lonca fills in the questions itself, as printed above: in each AskUserQuestion call give only the ids, for each question '
  + '{"question": "Q-n", "header": "Q-n", "options": [{"label": "1", "description": ""}, {"label": "2", "description": ""}], "multiSelect": false}.'
const NOT_PRINTED = 'not among the questions `lonca digest show` printed in this turn, so the owner would read your words as the ledger\'s. '
  + 'Run `lonca digest show` as a command of its own, then ask again with the ids it prints. A question that is not in the ledger must not name a Q-id or anything that reads like one ("Q3": write "third quarter").'

/** Text without the marks of markdown a `Text` would show as typed. */
const unmarked = (text: string) => text.replace(/`([^`]+)`|\*\*([^*]+)\*\*/g, '$1$2')

/** The user row the turn answers, and its message when that is one of Lonca's. */
type Turn = {
  row?: string
  /** The text of that row. */
  asked?: string
  isAutomatic: boolean
  message?: Message
  /** The open questions `lonca digest show` printed in it. */
  open?: Question[]
  /** The ids of the questions the lead has put to the owner in it, or recorded as answered. */
  settled?: string[]
}
let turn: Turn = { isAutomatic: false }
/** What each reply answers, by row id. */
const answered = new Map<string, Turn>()
const userRows = new Set<string>()
/** Rows that came from elsewhere: a chat channel, another session. Their text can look like Lonca's. */
const foreignRows = new Set<string>()
/** Rows the owner is known to have typed; a row that is not here may be anyone's. */
const ownerRows = new Set<string>()
/** The turn of each `lonca digest show`, by the id of the call. */
const digestCalls = new Map<string, Turn>()
/** What a call settles once it is done: a refused dialog has asked nothing. */
const settling = new Map<string, { turn: Turn; tool: string; ids: string[] }>()
let lastRow: string | undefined
let reading: Promise<void> = Promise.resolve()

/** Reads the transcript rows added since the last call; one call at a time, so no row is read twice. */
function readRows($: EngineInterface): Promise<void> {
  reading = reading.catch(() => {}).then(async () => {
    let rows = await $.session.messages(lastRow === undefined ? { last: 4096 } : { after: lastRow })
    if ('deny' in rows) {   // the row read last is gone: a compaction or /clear
      rows = await $.session.messages({ last: 4096 })
      turn = { isAutomatic: false }   // what the first rows answer may be cut off
    }
    if ('deny' in rows) return
    for (const { role, text, toolResults, toolUses, uuid = '' } of rows) {
      lastRow = uuid || lastRow
      if (role === 'assistant') {
        answered.set(uuid, turn)
        for (const { tool, input, tool_use_id } of toolUses) {
          if (isDigestCall(tool, input)) digestCalls.set(tool_use_id, turn)
          const ids = settledBy(tool, input)
          if (ids.length) settling.set(tool_use_id, { turn, tool, ids })
        }
      } else userRows.add(uuid)
      for (const { tool_use_id, text: output, isError } of toolResults ?? []) {
        const asking = digestCalls.get(tool_use_id)
        if (asking && !isError) asking.open = openQuestions(output)
        const done = settling.get(tool_use_id)
        if (done && isDone(done.tool, output, isError)) done.turn.settled = [...done.turn.settled ?? [], ...done.ids]
        settling.delete(tool_use_id)
      }
      if (role === 'assistant' || (!text && toolResults?.length)) continue   // tool results do not start a turn
      const message = readMessage(text)
      turn = { row: uuid, asked: text, isAutomatic: message !== undefined || isAutomatic(text), message }
    }
  })
  return reading
}

/** One row of the terminal: what surrounds the summary, and how much of the message is left for it. */
function layout(message: Message, isOpen: boolean, { surface, viewport }: { surface: string; viewport?: { columns: number; isFullscreen?: boolean } }) {
  const columns = viewport?.columns ?? 100
  const source = message.isVerified ? message.source : `unverified: ${message.source}`
  const mark = `${message.unread ? `inbox: ${message.unread} · ` : ''}${columns < 110 ? '' : 'automatic · '}not the owner`
  // Only the fullscreen terminal reports clicks; elsewhere in a terminal ctrl+o is the way in.
  const handle = surface === 'terminal' && viewport?.isFullscreen !== true ? 'ctrl+o' : isOpen ? '▾' : '▸'
  const count = ({ hidden, lines, order }: Part) => {
    const parts = [hidden > 0 && `+${hidden} chars`, lines > 0 && `+${lines} more line${lines > 1 ? 's' : ''}`].filter(Boolean)
    return parts.length ? `${parts.join(', ')}${order ? `: ${order}` : ''} · ` : ''
  }
  // Around the summary: the badge's two spaces, " · ", a gap before each of the other three parts, three cells of margin.
  const room = columns - message.badge.length - source.length - mark.length - handle.length - 11
  let part = fit(message, room)
  for (let kept = 0; count(part).length > kept; ) {   // a longer count takes room from the words, which can make it longer again
    kept = count(part).length
    part = fit(message, Math.max(0, room - kept))
  }
  return { source, mark, handle, part, count: count(part), isCalm: message.isCalm && part.hidden === 0 && part.lines === 0 }
}

const toggle = ($: EngineInterface, id: string) => update($, toggled, ids => (ids.includes(id) ? ids.filter(one => one !== id) : [...ids, id]))

/** What the owner sees of a `lonca digest show` that answers their own message, and that message's row; without a digest when it printed
 * only questions, which come as a dialog. Undefined for every other call: that one is drawn as Claude Code does. */
async function ownersDigest($: EngineInterface, { tool_use_id = '', output, isErrored }: { tool_use_id?: string; output?: unknown; isErrored: boolean }) {
  const printed = (output as { stdout?: unknown } | undefined)?.stdout
  if (isErrored || typeof printed !== 'string') return undefined
  const digest = readDigest(printed)
  if (!digest && (hasBlock(printed) || !openQuestions(printed).length)) return undefined
  if (!digestCalls.has(tool_use_id)) await readRows($)
  const { row = '' } = digestCalls.get(tool_use_id) ?? {}
  return ownerRows.has(row) ? { digest, row } : undefined
}

/** The owner's "While you were away" box. `row` is the message it answers: with it an item stays open when the box is drawn again. */
async function digestBox($: EngineInterface, e: RenderInput, digest: Digest, row: string, isExpanded: boolean) {
  const { Box, Button, Text } = $.ui.resolve(e)
  const open = await read($, toggled)
  const words = boxWords(digest)
  const isClickable = e.surface !== 'terminal' || e.viewport?.isFullscreen === true   // elsewhere in a terminal nobody can open an item
  const line = ({ id, title, by, full = title }: Item) => {
    const key = `${row}:${id}`
    const isOpen = isExpanded ? full !== title : open.includes(key)
    return (
      <Box flexDirection="column">
        <Button key={key} plain label={[unmarked(title), by].filter(Boolean).join(', ')} onPress={() => toggle($, key)}>
          <Box flexDirection="row" gap={1}>
            <Box flexShrink={0}><Text color="inactive">{isOpen ? '▾' : '▸'}</Text></Box>
            <Box flexGrow={1} flexShrink={1}><Text color="text" wrap="truncate-end">{unmarked(title)}</Text></Box>
            {by && <Box flexShrink={0}><Text color={by.startsWith('“') ? 'inactive' : 'text'}>{by}</Text></Box>}
          </Box>
        </Button>
        {isOpen && <Box marginLeft={3} paddingX={1} borderStyle="round" borderColor="promptBorder"><Text color="text">{unmarked(full)}</Text></Box>}
      </Box>
    )
  }
  return (
    <Box flexDirection="column" marginTop={1} paddingX={1} borderStyle="round" borderColor="promptBorder" backgroundColor="userMessageBackground">
      <Text color="text" weight="bold">{digest.title}</Text>
      {digest.groups.map(({ kind, name, items }) => {
        const key = `${row}:${kind}`
        const shown = kind === 'results' && !isExpanded && !open.includes(key) ? items.slice(0, RESULTS_SHOWN) : items
        const hidden = items.length - shown.length
        return (
          <Box flexDirection="column" marginTop={1}>
            <Text color={GROUP[kind]} weight="bold">{`${kind === 'urgent' ? '● ' : ''}${name} (${items.length})`}</Text>
            {shown.map(line)}
            {hidden > 0 && (
              <Button key={key} plain label={words.more(hidden)} onPress={() => toggle($, key)}>
                <Box><Text color="inactive">▸ {words.more(hidden)}</Text></Box>
              </Button>
            )}
          </Box>
        )
      })}
      {digest.deferred && <Box marginTop={1}><Text color="text">{digest.deferred}</Text></Box>}
      {!isExpanded && <Box marginTop={1}><Text color="inactive">{isClickable ? `▸ ${words.click}` : words.key}</Text></Box>}
    </Box>
  )
}

export const register: Register = on => {
  // The digest is drawn from the command's own output: nobody has to write it again, and no reply can pass for it.
  on('tool.call', { tool: 'Bash' }, async ($, e, next) => {
    const ran = await next(e)
    if (e.agentId !== undefined || ran.deny !== undefined || ran.isError || !isDigestCall(e.tool, e)) return ran
    await readRows($)
    const notes = [
      ...readDigest(ran.result.stdout) && ownerRows.has(turn.row ?? '') ? [SEEN] : [],
      ...openQuestions(ran.result.stdout).length ? [ASK] : [],
    ]
    return notes.length ? { ...ran, context: [...ran.context ?? [], ...notes] } : ran
  })

  // A question under a Q-id reads as the ledger's: the owner sees the one Lonca printed, whatever the lead (or what it read) made of it.
  on('tool.call', { tool: 'AskUserQuestion' }, async ($, e, next) => {
    if (!e.questions.some(questionId)) return next(e)
    await readRows($)
    const { questions, missing } = asPrinted(e.questions, turn.open ?? [])
    return missing.length ? { deny: `${missing.join(', ')}: ${NOT_PRINTED}` } : next({ ...e, questions })
  }).catch((_, e, next) => (next.called || !e.questions.some(questionId) ? next(e) : { deny: 'Lonca could not check these questions. Ask again.' }))

  on('ui.render', { component: 'ToolUse' }, async ($, e, next) => {
    const found = await ownersDigest($, e.props)
    if (!found) return next(e)
    const { Box } = $.ui.resolve(e)
    return found.digest ? digestBox($, e, found.digest, found.row, e.props.isExpanded === true) : <Box />
  })

  on('ui.render', { component: 'ToolResult' }, async ($, e, next) => {
    const { Box } = $.ui.resolve(e)
    return await ownersDigest($, e.props) ? <Box /> : next(e)
  })

  // Claude Code folds commands that only read into one line with their count; the box stands below it.
  on('ui.render', { component: 'ToolGroup' }, async ($, e, next) => {
    if (e.props.isExpanded) return next(e)   // each call is a ToolUse row
    const found = (await Promise.all(e.props.calls.map(call => ownersDigest($, call)))).filter(one => one !== undefined)
    if (!found.length) return next(e)
    const { Box } = $.ui.resolve(e)
    const isAlone = found.length === e.props.calls.length && e.props.isCallsOnly === true
    return (
      <Box flexDirection="column">
        {!isAlone && await next(e)}
        {await Promise.all(found.map(({ digest, row }) => digest && digestBox($, e, digest, row, false)))}
      </Box>
    )
  })

  // A question the lead forgot would wait until the owner asks for it.
  on('classic.Stop', async ($, e, next) => {
    const ended = await next(e)
    if (e.stop_hook_active || ended.block !== undefined) return ended
    await readRows($)
    const { row = '', open = [], settled = [] } = turn
    const left = open.map(({ header }) => header).filter(id => !settled.includes(id))
    if (!ownerRows.has(row) || !left.length) return ended
    return { ...ended, block: `The owner has not been asked ${left.join(', ')}. Ask now with AskUserQuestion, up to four in a call. ${ASK}` }
  })

  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    // Faint is a color of the theme, not the terminal's dim, whose contrast nobody can check. Markdown takes no color,
    // so only a line that reads the same without its marks is drawn here.
    const text = unmarked(e.props.text.trim())
    if (/[\n?`*<>|\[\]]/.test(text) || text.length > (e.viewport?.columns ?? 80) - 6) return next(e)   // "?": a question is for the owner
    if (!answered.has(e.requestId)) await readRows($)
    const { row = '', message } = answered.get(e.requestId) ?? {}
    if (!message || foreignRows.has(row) || !layout(message, false, e).isCalm) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="row" paddingLeft={2}>
        {e.surface === 'terminal' && <Text color="inactive">{e.props.isFirstOfReply ? '● ' : '  '}</Text>}
        <Text color="inactive">{text}</Text>
      </Box>
    )
  })

  // "Worked for 3s" after every automatic turn would take more rows than the folded message. Its row names no turn, so it
  // is matched to the turn that has just ended; in a resumed session nothing has, and every such line stays.
  let hasTurnEnded = false
  const isDurationHidden = new Map<string, boolean>()
  on('turn.complete', ($, e, next) => {
    if (e.agentId === undefined) hasTurnEnded = true
    return next(e)
  })
  on('ui.render', { component: 'TurnDuration' }, async ($, e, next) => {
    if (e.props.isExpanded || e.props.waitingFor) return next(e)
    if (!isDurationHidden.has(e.requestId)) {
      const isLive = hasTurnEnded
      hasTurnEnded = false
      if (isLive) await readRows($)
      isDurationHidden.set(e.requestId, isLive && turn.isAutomatic)
    }
    if (!isDurationHidden.get(e.requestId)) return next(e)
    const { Box } = $.ui.resolve(e)
    return <Box />
  })

  on('ui.render', { component: 'UserMessage' }, async ($, e, next) => {
    const { text, origin, isExpanded, task } = e.props
    if ((origin.kind === 'composer' || origin.kind === 'bridge') && !isAutomatic(text) && !isLikeLane(text)) ownerRows.add(e.requestId)
    if (isExpanded) return next(e)   // ctrl+o shows the stored message
    // What hc types arrives as typed input; a chat channel, another session or a relay is never Lonca's.
    const message = origin.kind === 'composer' ? readMessage(text) : origin.kind === 'task-notification' ? readTask(text, task?.status) : undefined
    if (!message) foreignRows.add(e.requestId)
    const isOpen = message !== undefined && (await read($, toggled)).includes(e.requestId) === message.isVerified   // an unverified one starts open
    const line = message && layout(message, isOpen, e)
    if (!line?.isCalm && !userRows.has(e.requestId)) {
      await readRows($)
      // Queued while a turn runs: drawn, but no row of the session. What an automatic turn says from here on may answer it, so it is
      // no longer faint; a person's turn stays theirs, with its digest. A message just sent is drawn under a passing id first, when
      // its row may be there already: that row's turn stays.
      if (!userRows.has(e.requestId) && turn.isAutomatic && turn.asked !== text) turn = { isAutomatic: message !== undefined }
    }
    if (!message || !line) return next(e)

    const { Box, Button, Text } = $.ui.resolve(e)
    const { source, mark, handle, count, isCalm, part: { shown, hidden, lines, order } } = line
    const tone = order && isLouder('action', message.tone) ? 'action' : message.isCalm && !isCalm ? 'plain' : message.tone
    const color = tone === 'alarm' ? 'error' : isCalm ? 'inactive' : 'text'
    const isCountLoud = lines > 0 || order !== undefined
    return (
      <Box flexDirection="column" marginTop={1}>
        <Button
          key="chip"
          plain
          label={[message.badge, source, mark, message.summary].join(', ')}
          onPress={() => toggle($, e.requestId)}
        >
          <Box flexDirection="row" gap={1}>
            <Box flexShrink={0}><Text weight="bold" {...BADGE[tone]}>{` ${message.badge} `}</Text></Box>
            <Box flexGrow={1}>
              <Text color={color} weight={tone === 'alarm' ? 'bold' : undefined} wrap="truncate-end">
                <Text color="text">{source}</Text>
                {!isOpen && ` · ${shown}${hidden > 0 ? '…' : ''}`}
              </Text>
            </Box>
            <Box flexShrink={0}>
              <Text color="inactive">{!isOpen && <Text color={isCountLoud ? 'warning' : 'text'} weight={isCountLoud ? 'bold' : undefined}>{count}</Text>}{mark}</Text>
            </Box>
            <Box flexShrink={0}><Text color="inactive">{handle}</Text></Box>
          </Box>
        </Button>
        {isOpen && (
          <Box borderStyle="round" borderColor="promptBorder" paddingX={1}>
            <Text>{message.body}</Text>
          </Box>
        )}
      </Box>
    )
  })
}
