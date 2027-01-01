import { useEffect, useState, useSyncExternalStore } from 'react'
import { Bell, Plus, Search, UserRound, X } from 'lucide-react'
import {
  bootstrapChats,
  lastActivityFor,
  previewFor,
  previewVersion,
  subscribePreviews
} from '../state/chatSnapshots'
import type { Bot } from '../hermes-client/schemas'
import { name } from './common'
import { BotAvatar } from './BotAvatar'

interface RosterProps {
  bots: Bot[]
  current: string
  unread: Set<string>
  count: number
  jump: (slug: string) => void
  open: (view: 'studio' | 'settings' | 'inbox' | 'apps') => void
}
function BotRow({
  bot,
  active,
  unread,
  jump
}: {
  bot: Bot
  active: boolean
  unread: boolean
  jump: RosterProps['jump']
}) {
  const preview = useSyncExternalStore(subscribePreviews, () => previewFor(bot.slug))
  return (
    <button className="bot-row" data-bot={bot.slug} aria-pressed={active} onClick={() => jump(bot.slug)}>
      <BotAvatar slug={bot.slug} />
      <span className="stack">
        <strong>{name(bot)}</strong>
        <small>{preview || bot.blueprint?.role_summary || '开始对话'}</small>
      </span>
      {unread && <i className="unread" aria-label="未读" />}
    </button>
  )
}
export function Roster({ bots, current, unread, count, jump, open }: RosterProps) {
  const [search, set] = useState<string>()
  useSyncExternalStore(subscribePreviews, previewVersion)
  useEffect(() => {
    const slugs = bots.map((b) => b.slug)
    let cancel = bootstrapChats(slugs)
    const sync = () => {
      if (document.hidden) return
      cancel()
      cancel = bootstrapChats(slugs, true)
    }
    const timer = window.setInterval(sync, 30000)
    document.addEventListener('visibilitychange', sync)
    return () => {
      cancel()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', sync)
    }
  }, [bots])
  const query = search?.trim().toLowerCase() || ''
  const rows = bots
    .filter((b) => (name(b) + ' ' + b.slug).toLowerCase().includes(query))
    .sort((a, b) => lastActivityFor(b.slug) - lastActivityFor(a.slug))
  return (
    <aside className="roster" aria-label="助理列表">
      <header>
        {search === undefined ? (
          <h1>Hermes</h1>
        ) : (
          <input
            autoFocus
            type="search"
            placeholder="搜索助理"
            aria-label="搜索助理"
            value={search}
            onChange={(e) => set(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') set(undefined)
            }}
          />
        )}
        <button
          className="circle"
          aria-label={search === undefined ? '搜索' : '关闭搜索'}
          onClick={() => set(search === undefined ? '' : undefined)}
        >
          {search === undefined ? <Search /> : <X />}
        </button>
        <button className="circle" aria-label="新建助理" onClick={() => open('studio')}>
          <Plus />
        </button>
      </header>
      <div className="bots">
        {rows.map((b) => (
          <BotRow key={b.slug} bot={b} active={b.slug === current} unread={unread.has(b.slug)} jump={jump} />
        ))}
        {search && !rows.length && <p className="hint">没有匹配的助理</p>}
      </div>
      <footer>
        <button className="circle" aria-label="设置" onClick={() => open('settings')}>
          <UserRound />
        </button>
        <button className="connect-pill" onClick={() => open('apps')}>
          连接应用
          <span className="dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
        </button>
        <button className="circle" aria-label="收件箱" onClick={() => open('inbox')}>
          <Bell />
          {count > 0 && <span className="badge">{count > 99 ? '99+' : count}</span>}
        </button>
      </footer>
    </aside>
  )
}
