import { atom, read, update } from 'claude-code'
import type { Color, EngineInterface, Register } from 'claude-code'

import { type Digest, digestBlock, isDigestCall, readDigest } from './digest'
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

const GROUP: Record<Digest['groups'][number]['kind'], Color> = { needs: 'warning', results: 'suggestion', done: 'success' }

/** Text without the marks of markdown a `Text` would show as typed. */
const unmarked = (text: string) => text.replace(/`([^`]+)`|\*\*([^*]+)\*\*/g, '$1$2')

/** The user row the turn answers, and its message when that is one of Lonca's. */
type Turn = {
  row?: string
  isAutomatic: boolean
  message?: Message
  /** The first row with text the lead wrote in it. */
  firstText?: string
  /** The block `lonca digest show` printed in it. */
  digest?: string
}
let turn: Turn = { isAutomatic: false }
/** What each reply answers, by row id. */
const answered = new Map<string, Turn>()
const userRows = new Set<string>()
/** Rows that came from elsewhere: a chat channel, another session. Their text can look like Lonca's. */
const foreignRows = new Set<string>()
/** Rows the owner is known to have typed; a row that is not here may be anyone's. */
const ownerRows = new Set<string>()
/** The turns whose `lonca digest show` has not answered yet, by the id of the call. */
const digestCalls = new Map<string, Turn>()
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
        if (text) turn.firstText ??= uuid
        for (const { tool, input, tool_use_id } of toolUses) if (isDigestCall(tool, input)) digestCalls.set(tool_use_id, turn)
      } else userRows.add(uuid)
      for (const { tool_use_id, text: output, isError } of toolResults ?? []) {
        const asking = digestCalls.get(tool_use_id)
        if (asking && !isError) asking.digest = digestBlock(output)
      }
      if (role === 'assistant' || (!text && toolResults?.length)) continue   // tool results do not start a turn
      const message = readMessage(text)
      turn = { row: uuid, isAutomatic: message !== undefined || isAutomatic(text), message }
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

export const register: Register = on => {
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    if (e.props.text.trimStart().startsWith('```lonca-digest\n')) {
      if (!answered.has(e.requestId)) await readRows($)
      const { row = '', firstText, digest: block } = answered.get(e.requestId) ?? {}
      const found = ownerRows.has(row) && firstText === e.requestId && block !== undefined && readDigest(e.props.text, block)
      if (!found) return next(e)   // whatever is not proven to be the owner's turn and the command's output stays a code block
      const { digest, rest } = found
      const { Box, Text } = $.ui.resolve(e)
      return (
        <Box flexDirection="column">
          <Box flexDirection="column" marginTop={1} paddingX={1} borderStyle="round" borderColor="claude" backgroundColor="bashMessageBackgroundColor">
            <Text color="claude" weight="bold">{digest.title}</Text>
            {digest.groups.map(({ kind, name, items }) => (
              <Box flexDirection="column" marginTop={1}>
                <Text color={GROUP[kind]} weight="bold">{name}</Text>
                {items.map(({ text, id, by, urgent }) => (
                  <Box flexDirection="row" gap={1}>
                    <Box flexShrink={0}><Text color="inactive">•</Text></Box>
                    {urgent && <Box flexShrink={0}><Text weight="bold" {...filled('error')}>{` ${urgent} `}</Text></Box>}
                    <Box flexGrow={1} flexShrink={1}><Text color="text">{unmarked(text)}<Text color="inactive"> · {by ? `${id} · ${by}` : id}</Text></Text></Box>
                  </Box>
                ))}
              </Box>
            ))}
            <Box marginTop={1}><Text color="inactive">{digest.source}</Text></Box>
          </Box>
          {rest && await next({ ...e, props: { ...e.props, text: rest } })}
        </Box>
      )
    }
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
      // Queued while a turn runs: drawn, but no row of the session.
      if (!userRows.has(e.requestId)) turn = { isAutomatic: message !== undefined && turn.isAutomatic }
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
          onPress={() => update($, toggled, ids => (ids.includes(e.requestId) ? ids.filter(id => id !== e.requestId) : [...ids, e.requestId]))}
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
