import { atom, read, update } from 'claude-code'
import type { Color, EngineInterface, Register } from 'claude-code'

import { type Chip, readMessages, readTask, type Tone } from './messages'

const open = atom({ plugin: 'lonca', key: 'openMessages' } as const, [])

type Look = { badge: { color: Color; backgroundColor: Color }; summary: { color: Color; weight?: 'bold' } }
const filled = (color: Color) => ({ color: 'inverseText', backgroundColor: color })
const tinted = (color: Color) => ({ color, backgroundColor: 'userMessageBackground' })
const LOOK: Record<Tone, Look> = {
  alarm: { badge: filled('error'), summary: { color: 'error', weight: 'bold' } },
  urgent: { badge: filled('error'), summary: { color: 'text' } },
  action: { badge: filled('warning'), summary: { color: 'text' } },
  plain: { badge: tinted('text'), summary: { color: 'text' } },
  ok: { badge: tinted('success'), summary: { color: 'inactive' } },
  info: { badge: tinted('suggestion'), summary: { color: 'inactive' } },
  quiet: { badge: tinted('inactive'), summary: { color: 'inactive' } },
}

/** Whether a reply may be faint, by row id: an automatic message started its turn, and none of them was an alarm. */
const isRoutine = new Map<string, boolean>()
let lastRow: string | undefined
let isRoutineTurn = false

/** Reads the transcript rows added since the last call. */
async function readRows($: EngineInterface): Promise<void> {
  let rows = await $.session.messages(lastRow === undefined ? { last: 4096 } : { after: lastRow })
  if ('deny' in rows) rows = await $.session.messages({ last: 4096 })   // the row read last is gone: a compaction or /clear
  if ('deny' in rows) return
  for (const { role, text, uuid } of rows) {
    if (role === 'assistant') isRoutine.set(uuid ?? '', isRoutineTurn)
    else if (text) isRoutineTurn = text.startsWith('<task-notification>') || readMessages(text)?.every(chip => chip.tone !== 'alarm') === true
    lastRow = uuid ?? lastRow
  }
}

export const register: Register = on => {
  on('ui.render', { component: 'AssistantMessage' }, async ($, e, next) => {
    const { text, isFirstOfReply } = e.props
    const isShort = !text.trim().includes('\n') && text.length < (e.viewport?.columns ?? 80)
    if (!isShort || text.includes('?')) return next(e)   // a question is for the owner
    if (!isRoutine.has(e.requestId)) await readRows($)
    if (!isRoutine.get(e.requestId)) return next(e)
    const { Box, Markdown, Text } = $.ui.resolve(e)
    return (
      <Box flexDirection="row" paddingLeft={2}>
        {e.surface === 'terminal' && <Text dimColor>{isFirstOfReply ? '● ' : '  '}</Text>}
        <Markdown dimColor text={text} />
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
      isDurationHidden.set(e.requestId, isLive && isRoutineTurn)
    }
    if (!isDurationHidden.get(e.requestId)) return next(e)
    const { Box } = $.ui.resolve(e)
    return <Box />
  })

  on('ui.render', { component: 'UserMessage' }, async ($, e, next) => {
    const { text, origin, isExpanded, task } = e.props
    if (isExpanded) return next(e)   // ctrl+o shows the stored message
    const chips = origin.kind === 'task-notification' ? [readTask(text, task?.status)] : readMessages(text)
    if (!chips) return next(e)

    const { Box, Button, Text } = $.ui.resolve(e)
    const opened = await read($, open)
    // Only the fullscreen terminal reports clicks; elsewhere in a terminal ctrl+o is the way in.
    const isPressable = e.surface !== 'terminal' || e.viewport?.isFullscreen === true

    const row = (chip: Chip, index: number) => {
      const id = `${e.requestId}:${index}`
      const isOpen = opened.includes(id)
      const { badge, summary } = LOOK[chip.tone]
      return (
        <Box flexDirection="column">
          <Button
            key={`chip-${index}`}
            plain
            label={[chip.badge, chip.source, chip.summary].filter(Boolean).join(' ')}
            onPress={() => update($, open, ids => (ids.includes(id) ? ids.filter(one => one !== id) : [...ids, id]))}
          >
            <Box flexDirection="row" gap={1}>
              <Box flexShrink={0}><Text weight="bold" {...badge}>{` ${chip.badge} `}</Text></Box>
              <Text {...summary} wrap="truncate-end">
                <Text color="text">{chip.source}</Text>
                {!isOpen && `${chip.source ? ' · ' : ''}${chip.summary}`}
              </Text>
              <Box flexShrink={0}><Text color="inactive">{!isPressable ? 'ctrl+o' : isOpen ? '▾' : '▸'}</Text></Box>
            </Box>
          </Button>
          {isOpen && (
            <Box borderStyle="round" borderColor="promptBorder" borderDimColor paddingX={1}>
              <Text>{chip.body}</Text>
            </Box>
          )}
        </Box>
      )
    }
    return <Box flexDirection="column" marginTop={1}>{chips.map(row)}</Box>
  })
}
