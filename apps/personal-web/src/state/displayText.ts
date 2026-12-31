import type { Session } from '../hermes-client/schemas'

// Match the SDK projection in personal_plugin/bot_chat.py, including legacy rows without display_kind.
const prefixes = [
  '[Cronjob "',
  '[IMPORTANT: Background process ',
  'Background Process Finished:',
  '[CONTEXT COMPACTION',
  '[CONTEXT SUMMARY]:'
]
const triggerPatterns = [
  /^【[^】]{1,24}(?:日报|巡检|异常|告警)】/,
  /^以下是(?:最新|今日|[^\n：:]{1,20}最新).{0,24}(?:简报|观测数据|报告)/
]
const endSummary = '--- END OF CONTEXT SUMMARY — respond to the message below, not the summary above ---'

export function displayText(row: Session['messages'][number]) {
  if (row.display_kind === 'hidden' || !['assistant', 'user'].includes(row.role)) return ''
  const text =
    typeof row.display_content === 'string'
      ? row.display_content
      : (row.text ?? (typeof row.content === 'string' ? row.content : ''))
  if (row.role === 'assistant') return text
  if (row.display_kind && row.display_kind !== 'user') return ''
  let value = text.trimStart()
  const marker = value.indexOf(endSummary)
  const summary = value.startsWith('[CONTEXT COMPACTION') || value.startsWith('[CONTEXT SUMMARY]:')
  if (summary && marker >= 0) value = value.slice(marker + endSummary.length).trimStart()
  if (
    prefixes.some((prefix) => value.startsWith(prefix)) ||
    (value.startsWith('[Cronjob ') && value.includes('scheduled job, not the user')) ||
    triggerPatterns.some((pattern) => pattern.test(value))
  )
    return ''
  return summary ? value : text
}
