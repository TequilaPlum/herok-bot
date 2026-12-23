import { useStore } from '@nanostores/react'
import { useMemo, useState } from 'react'

import { $widthClass } from '@/app/redesign/breakpoints'
import { PROFILES_ROUTE, SETTINGS_ROUTE } from '@/app/routes'
import { closeOpenSheet, openShellSheet } from '@/app/shell/shell-sheet'
import { useStableNavigate } from '@/app/stable-navigate'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import type { SessionInfo } from '@/hermes'
import { useI18n } from '@/i18n'
import { ChevronRight, MoreHorizontal, Search, X } from '@/lib/icons'
import { $lastRoster, botRosterKey } from '@/plugins/hermes-bots/data'
import { $hiddenSidebarAgents } from '@/store/agent-sidebar-preferences'

import { useHiddenAgentCopy } from '../hidden-agent-copy'
import { moveRowFocus } from '../row-focus'
import { BotCreateButton, useAgentScroll } from '../simplified-agent-list'
import { SimplifiedBotChatRow } from '../simplified-bot-chat-row'
import { useAgentSidebarAttention } from '../use-agent-sidebar-attention'
import { useFleetRoster } from '../use-fleet-roster'
import { agentKey, agentRowKey, type useSimplifiedAgents } from '../use-simplified-agents'

import { WINDOW_ROWS_AT, WindowedRows } from '../windowed-rows'

import { PortalGroupChats, PortalNewGroupChatAction, useGroupChatMatches } from './portal-group-chats'
import { PortalHiddenAgents } from './portal-hidden-agents'

interface InboxProps {
  agents: ReturnType<typeof useSimplifiedAgents>
  all: SessionInfo[]
  onHistory: () => void
  onResume: (id: string, row?: SessionInfo) => void
}

/** One roster. The separate session history is still reachable, but never nested in a contact. */
export function BotInbox({ agents, all, onHistory, onResume }: InboxProps) {
  const { locale, t } = useI18n()
  const zh = locale.startsWith('zh')
  const compact = useStore($widthClass) === 'compact'
  const navigate = useStableNavigate()
  const [query, setQuery] = useState('')
  const needle = query.trim().toLowerCase()
  const groups = useGroupChatMatches(needle)
  const hasGroups = groups.names.length + groups.rooms.length > 0
  const hidden = new Set(useStore($hiddenSidebarAgents))
  const hiddenRows = agents.agents.filter(a => hidden.has(agentKey(a)))
  const attention = useAgentSidebarAttention(agents.agents, all)
  const copy = useHiddenAgentCopy()
  useFleetRoster(true)
  // Use the same source and chat as the preview. Side sessions and cron activity
  // must not reorder the inbox. Stable ties retain the user's contact order.
  const roster = useStore($lastRoster)
  const ordered = useMemo(() => {
    const activity = new Map<string, number>()
    const local = new Map<string, number>()
    for (const bot of roster) {
      const time = bot.canonical_session?.last_active
      const timestamp = time && Number.isFinite(time) ? time : 0
      activity.set(botRosterKey(bot), timestamp)
      if ((!bot.connectionId || bot.connectionId === 'local') && !bot.remoteSource) {
        local.set(bot.name, timestamp)
      }
    }
    const lastPost = (agent: (typeof agents.agents)[number]) => {
      const key = botRosterKey({ connectionId: agent.connectionId ?? undefined, name: agent.profile })
      const isLocal = !agent.connectionId || agent.connectionId === 'local'
      return activity.get(key) ?? (isLocal ? local.get(agent.profile) : undefined) ?? 0
    }
    return [...agents.agents].sort((a, b) => lastPost(b) - lastPost(a))
  }, [agents.agents, roster])
  const rows = ordered.filter(
    a => !hidden.has(agentKey(a)) && [a.label, a.profile, a.gateway].some(value => value.toLowerCase().includes(needle))
  )
  const scroll = useAgentScroll({ agents, allSessions: all })
  const sources = new Set(agents.agents.map(a => a.connectionId ?? 'local'))
  const contact = (agent: (typeof rows)[number]) => {
    const status = attention.get(agent.id)
    return (
      <div className="bot-contact" key={agentRowKey(agent)}>
        <SimplifiedBotChatRow agent={agent} inbox sourceLabel={sources.size > 1 ? agent.gateway : undefined} />
        {status && (
          <span
            className="bot-contact-signal"
            role="img"
            data-kind={status.kind}
            aria-label={copy[status.kind]}
            title={copy[status.kind]}
          />
        )}
      </div>
    )
  }
  const title = zh ? '消息' : 'Chats'
  const search = zh ? '搜索 Bot 或群聊' : 'Search bots or groups'
  const go = (route: string) => {
    closeOpenSheet()
    void navigate(route)
  }

  return (
    <div className="bot-inbox">
      <div className="bot-inbox-head">
        <h1>{title}</h1>
        {!hasGroups && !needle && <PortalNewGroupChatAction variant="chat-plus" />}
        <BotCreateButton agents={agents} />
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" aria-label={zh ? '更多操作' : 'More actions'}>
              <MoreHorizontal />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={onHistory}>
              {zh ? '其他会话与历史' : 'Other chats and history'}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => go(PROFILES_ROUTE)}>{zh ? '管理 Bot' : 'Manage bots'}</DropdownMenuItem>
            {compact && (
              <DropdownMenuItem onSelect={() => openShellSheet('nav')}>
                {zh ? '全部功能与个人中心' : 'All tools and account'}
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onSelect={() => go(SETTINGS_ROUTE)}>{zh ? '设置' : 'Settings'}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <button
          className="bot-inbox-close"
          type="button"
          onClick={closeOpenSheet}
          aria-label={zh ? '返回当前聊天' : 'Return to chat'}
        >
          <ChevronRight />
        </button>
      </div>
      <div className="bot-inbox-search">
        <Search aria-hidden />
        <input
          aria-label={search}
          placeholder={search}
          value={query}
          onChange={event => setQuery(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Escape' && query) {
              event.stopPropagation()
              setQuery('')
            }
          }}
        />
        {query && (
          <button type="button" onClick={() => setQuery('')} aria-label={zh ? '清空搜索' : 'Clear search'}>
            <X />
          </button>
        )}
      </div>
      <div ref={scroll} className="bot-inbox-list" onKeyDown={moveRowFocus} role="navigation" aria-label={title}>
        {hasGroups && <PortalGroupChats matches={groups} />}
        {rows.length > WINDOW_ROWS_AT ? (
          <WindowedRows keys={rows.map(agentRowKey)} renderRow={index => contact(rows[index])} />
        ) : (
          rows.map(contact)
        )}
        {needle && !hasGroups && !rows.length && (
          <p className="portal-sidebar-empty" role="status">
            {t.sidebar.noMatch(query)}
          </p>
        )}
        {!needle && hiddenRows.length > 0 && (
          <PortalHiddenAgents
            agents={hiddenRows}
            allAgents={agents.agents}
            allSessions={all}
            onResumeSession={onResume}
          />
        )}
      </div>
    </div>
  )
}
