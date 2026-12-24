import { atom, read, update } from 'claude-code'
import type { Color, EngineInterface, Register } from 'claude-code'

import { fit, isLouder, readMessage, readTask, type Tone } from './messages'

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

/** What the turn answers: only `routine` messages (its short replies are faint), other `automatic` ones, or more than those. */
let turn: 'routine' | 'automatic' | 'other' = 'other'
/** Whether a reply may be faint, by row id. */
const isFaint = new Map<string, boolean>()
const userRows = new Set<string>()
let lastRow: string | undefined
let reading: Promise<void> = Promise.resolve()

/** Reads the transcript rows added since the last call; one call at a time, so no row is read twice. */
function readRows($: EngineInterface): Promise<void> {
  reading = reading.catch(() => {}).then(async () => {
    let rows = await $.session.messages(lastRow === undefined ? { last: 4096 } : { after: lastRow })
    if ('deny' in rows) rows = await $.session.messages({ last: 4096 })   // the row read last is gone: a compaction or /clear
    if ('deny' in rows) return
    for (const { role, text, uuid = '' } of rows) {
      lastRow = uuid || lastRow
      if (role === 'assistant') isFaint.set(uuid, turn === 'routine')
      else userRows.add(uuid)
      if (role === 'assistant' || !text) continue   // a user row without text holds tool results
      const message = readMessage(text)
      turn = message?.isRoutine ? 'routine' : message || text.startsWith('<task-notification>') ? 'automatic' : 'other'
    }
  })
  return reading
}

export const register: Register = on => {
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    // Faint is a color of the theme, not the terminal's dim, whose contrast nobody can check. Markdown takes no color,
    // so only a line that reads the same without its marks is drawn here.
    const text = e.props.text.trim().replace(/`([^`]+)`|\*\*([^*]+)\*\*/g, '$1$2')
    if (/[\n?`*<>|\[\]]/.test(text) || text.length > (e.viewport?.columns ?? 80) - 6) return next(e)   // "?": a question is for the owner
    if (!isFaint.has(e.requestId)) await readRows($)
    if (!isFaint.get(e.requestId)) return next(e)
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
      isDurationHidden.set(e.requestId, isLive && turn !== 'other')
    }
    if (!isDurationHidden.get(e.requestId)) return next(e)
    const { Box } = $.ui.resolve(e)
    return <Box />
  })

  on('ui.render', { component: 'UserMessage' }, async ($, e, next) => {
    const { text, origin, isExpanded, task } = e.props
    if (isExpanded) return next(e)   // ctrl+o shows the stored message
    // What hc types arrives as typed input; a chat channel, another session or a relay is never Lonca's.
    const message = origin.kind === 'composer' ? readMessage(text) : origin.kind === 'task-notification' ? readTask(text, task?.status) : undefined
    if (!message?.isRoutine && !userRows.has(e.requestId)) {
      await readRows($)
      // Queued while a turn runs: drawn, but no row of the session.
      if (!userRows.has(e.requestId)) turn = message && turn !== 'other' ? 'automatic' : 'other'
    }
    if (!message) return next(e)

    const { Box, Button, Text } = $.ui.resolve(e)
    const isTerminal = e.surface === 'terminal'
    const columns = e.viewport?.columns ?? 100
    const isOpen = (await read($, toggled)).includes(e.requestId) === message.isVerified   // an unverified one starts open
    const source = message.isVerified ? message.source : `unverified: ${message.source}`
    const mark = columns < 110 ? 'not the owner' : 'automatic · not the owner'
    // Only the fullscreen terminal reports clicks; elsewhere in a terminal ctrl+o is the way in.
    const handle = isTerminal && e.viewport?.isFullscreen !== true ? 'ctrl+o' : isOpen ? '▾' : '▸'
    const left = ({ hidden, order }: { hidden: number; order?: string }) => (hidden > 0 ? `+${hidden} chars${order ? `: ${order}` : ''} · ` : '')
    // Around the summary: the badge's two spaces, " · ", a gap before each of the other three parts, three cells of margin.
    const room = columns - message.badge.length - source.length - mark.length - handle.length - 11
    let part = fit(message, room)
    for (let kept = 0; left(part).length > kept; ) {   // a longer count takes room from the words, which can make it longer again
      kept = left(part).length
      part = fit(message, Math.max(0, room - kept))
    }
    const { shown, hidden, order } = part
    const tone = order && isLouder('action', message.tone) ? 'action' : message.tone
    const color = tone === 'alarm' ? 'error' : message.isRoutine ? 'inactive' : 'text'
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
              <Text color="inactive">{!isOpen && <Text color={order ? 'text' : 'inactive'}>{left(part)}</Text>}{mark}</Text>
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
