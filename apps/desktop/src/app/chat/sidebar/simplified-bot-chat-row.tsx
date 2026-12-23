import { useStore } from '@nanostores/react'
import { type ReactNode, useId, useState } from 'react'

import { $openSheet, closeOpenSheet } from '@/app/shell/shell-sheet'
import { AgentOrb } from '@/components/ui/agent-orb'
import { Codicon } from '@/components/ui/codicon'
import { RowButton } from '@/components/ui/row-button'
import { OverflowTip, Tip } from '@/components/ui/tooltip'
import { $pluginRecords } from '@/contrib/plugins-store'
import { useI18n } from '@/i18n'
import { useStoreSelector, useStoresSelector } from '@/lib/use-session-slice'
import { $openBotChat, $pendingBotOpen } from '@/plugins/hermes-bots/bot-state'
import { CANONICAL_CHAT_TITLE } from '@/plugins/hermes-bots/canonical-chat'
import { $lastRoster, botRosterKey } from '@/plugins/hermes-bots/data'
import { openRosterBot, type OpenRosterBotOptions } from '@/plugins/hermes-bots/roster-actions'
import { botWorkspaceOwnerKey } from '@/plugins/hermes-bots/routing'
import { rowAge } from '@/plugins/hermes-bots/row-age'
import { botChatPreview, hydrateRosterBot } from '@/plugins/hermes-bots/row-helpers'
import { ID as BOT_MODE_ID } from '@/plugins/hermes-bots/shared'
import { recordIaAction } from '@/store/ia-metrics'
import { $focusedStoredSessionId } from '@/store/session-focus'
import { $sessionTiles } from '@/store/session-states'

import { startSimplifiedAgentSession } from './simplified-new-session-model'
import type { SimplifiedAgent } from './use-simplified-agents'

/** Whether Bot Mode's code is running in this window: enabled and loaded. An enabled plugin that failed
 *  (or has not finished) loading has nothing to route into, so the sidebar treats it as off. */
export function useBotModeLoaded(): boolean {
  return useStoreSelector($pluginRecords, records => records[BOT_MODE_ID]?.status === 'loaded')
}

function botChatAriaProps(ariaLabel: string | undefined, nameId: string, subtitleId: string, hasSubtitle: boolean) {
  if (ariaLabel) {
    return { 'aria-label': ariaLabel }
  }

  return {
    'aria-describedby': hasSubtitle ? subtitleId : undefined,
    'aria-labelledby': nameId
  }
}

/** The card's second line at rest: the bare count where slim and rows ask for it (the whole line
 *  stays what a screen reader hears), else the roster's description or the fallback on a card. */
function restingSubtitle(
  appearance: 'card' | 'hidden',
  count: string | undefined,
  description: string | undefined,
  fallbackSummary: ReactNode
): ReactNode {
  if (count !== undefined) {
    return (
      <>
        <span aria-hidden>{count}</span>
        {fallbackSummary && <span className="sr-only">{fallbackSummary}</span>}
      </>
    )
  }

  return appearance === 'card' ? description || fallbackSummary : undefined
}

interface SimplifiedBotChatRowProps {
  agent: SimplifiedAgent
  inbox?: boolean
  sourceLabel?: string
  appearance?: 'card' | 'hidden'
  ariaLabel?: string
  summary?: ReactNode
  /** The card's second line when the roster has no description for the agent. */
  fallbackSummary?: ReactNode
  /** Slim and rows (store/portal-sidebar-style.ts): the bare chat count shown in place of the second
   *  line ('' when there are none); `fallbackSummary` stays what a screen reader hears. */
  count?: string
  onOpen?: () => void
}

export function SimplifiedBotChatRow({
  agent,
  inbox,
  sourceLabel,
  appearance = 'card',
  ariaLabel,
  summary,
  fallbackSummary,
  count,
  onOpen
}: SimplifiedBotChatRowProps) {
  const [failed, setFailed] = useState<{
    key: string
    reason: Parameters<NonNullable<OpenRosterBotOptions['onFailure']>>[0]
    openWindow?: () => void
  } | null>(null)
  const roster = useStore($lastRoster)
  // An agent's own ongoing chat is Bot Mode's. With the plugin off the agent is still a profile:
  // its name starts a new chat with it, as New chat does.
  const botMode = useBotModeLoaded()
  const nameId = useId()
  const subtitleId = useId()

  const bot = hydrateRosterBot(
    {
      name: agent.profile,
      connectionId: agent.connectionId ?? undefined,
      connectionKind: agent.connectionKind,
      connectionLabel: agent.gateway,
      targetProfile: agent.targetProfile || agent.profile,
      sourceScoped: Boolean(agent.connectionId)
    },
    roster
  )

  const key = botRosterKey(bot)
  const { locale, t } = useI18n()
  const failure = inbox && failed?.key === key ? failed : null
  const zh = locale.startsWith('zh')
  const problem = failure && {
    reach: zh ? '连接失败，点击重试' : 'Connection failed · Retry',
    open: zh ? '打开失败，点击重试' : 'Could not open · Retry',
    conflict: failure.openWindow
      ? (zh ? '会话冲突，点击在新窗口打开' : 'Chat conflict · Open in new window')
      : (zh ? '会话冲突，关闭旧聊天后重试' : 'Close the conflicting chat and retry')
  }[failure.reason]
  const preview = botMode && !summary && appearance === 'card' && count === undefined
    ? botChatPreview(bot, roster, zh ? '[公式]' : undefined)
    : ''
  const timestamp = preview && bot.canonical_session?.last_active
  const subtitle = problem || summary || preview || restingSubtitle(appearance, count, bot.description, fallbackSummary)
  const loading = useStoreSelector($pendingBotOpen, opening => opening?.key === key)

  // This row's own flag, not the focused id: opening any chat re-renders only the rows it lights.
  const selected = useStoresSelector([$focusedStoredSessionId, $sessionTiles, $openBotChat], () => {
    const focused = $focusedStoredSessionId.get()
    const opened = $openBotChat.get()
    const tile = $sessionTiles.get().find(item => item.storedSessionId === focused)

    return (
      Boolean(focused) &&
      ((tile?.workspaceMode === 'bots' &&
        tile.workspaceOwnerKey === botWorkspaceOwnerKey(bot) &&
        tile.workspaceTabTitle === CANONICAL_CHAT_TITLE) ||
        (opened?.key === key && (opened.openedSessionId === focused || opened.openedRegistryId === focused)))
    )
  })

  return (
    <Tip label={appearance === 'hidden' ? `${agent.label} · ${agent.gateway}` : undefined}>
      <RowButton
        {...botChatAriaProps(ariaLabel, nameId, subtitleId, Boolean(subtitle))}
        aria-busy={loading || undefined}
        aria-current={selected ? 'page' : undefined}
        className="portal-agent-chat"
        data-preview={preview ? true : undefined}
        data-appearance={appearance}
        disabled={loading}
        onClick={() => {
          recordIaAction('ia.session.opened_agent')

          if (onOpen) {
            onOpen()
          } else if (botMode) {
            // Keep recent Bot Chats in bounded canonical tabs so A→B→A switches front synchronously
            // with scroll position and drafts intact. The toast still names the agent as this row does.
            setFailed(null)
            if (failure?.openWindow) {
              failure.openWindow()
              return
            }
            const opening = openRosterBot(bot, {
              intent: 'tab',
              label: agent.label,
              ...(inbox && {
                onFailure: (reason, openWindow) => setFailed({ key, reason, openWindow })
              })
            })
            if (inbox && $openSheet.get() === 'sessions') {
              void opening.then(opened => {
                if (opened && $openSheet.get() === 'sessions') closeOpenSheet()
              })
            }
          } else {
            startSimplifiedAgentSession(agent)
          }
        }}
      >
        {appearance !== 'hidden' &&
          (loading ? (
            <span className="portal-agent-avatar">
              <Codicon className="animate-spin" name="loading" />
            </span>
          ) : (
            <AgentOrb className="portal-agent-avatar" connectionId={agent.connectionId} profile={agent.profile} />
          ))}
        <span className="portal-agent-text">
          <OverflowTip label={appearance === 'hidden' ? undefined : agent.label}>
            <span className="portal-agent-name" id={nameId}>
              {agent.label}{sourceLabel && <small> · {sourceLabel}</small>}
            </span>
          </OverflowTip>
          {subtitle && (
            <span className="portal-agent-subtitle" id={subtitleId}>
              {problem ? (
                <span className="bot-open-problem" role="status">{problem}</span>
              ) : preview ? (
                <>
                  <span dir="auto">{preview}</span>
                  {timestamp ? <time dateTime={new Date(timestamp * 1000).toISOString()}>{rowAge(timestamp * 1000, t.sidebar.row)}</time> : null}
                </>
              ) : subtitle}
            </span>
          )}
        </span>
      </RowButton>
    </Tip>
  )
}
