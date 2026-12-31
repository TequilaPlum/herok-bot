import { useEffect, useState } from 'react'
import { api } from '../hermes-client/rest'
import type { Bot } from '../hermes-client/schemas'
import type { Client } from '../hermes-client/rest'

export type TeamEvent = Awaited<ReturnType<Client['feed']>>[number]

function targetsBot(e: TeamEvent, bot: Bot) {
  return (
    !e.revoked_at &&
    Date.parse(e.expires_at) > Date.now() &&
    Date.parse(e.created_at) <= Date.now() &&
    (e.target_bots.includes('*') ||
      e.target_bots.includes(bot.slug) ||
      e.target_tags.some((t) => bot.blueprint?.shared_memory_tags.includes(t)))
  )
}

// The shared feed has no read receipts. Suggestions expose the recipient's
// first unread event without consuming it or opening another chat socket.
export function useTeam(bots: Bot[] | undefined, feed: TeamEvent[] | undefined, bot?: Bot) {
  const [ids, setIds] = useState(new Map<string, string>())
  useEffect(() => {
    if (!feed || !bots) return
    let cancelled = false
    const targets = bots.filter((b) => feed.some((e) => targetsBot(e, b)))
    const read = async () => {
      const fresh = new Map<string, string>()
      for (const recipient of targets) {
        if (cancelled) return
        const items = await api(recipient.slug)
          .suggestions('', '')
          .catch(() => [])
        const event = items.find((s) => s.source === 'team_event')
        if (event) fresh.set(recipient.slug, event.id)
      }
      if (!cancelled) setIds(fresh)
    }
    void read()
    return () => {
      cancelled = true
    }
  }, [bots, feed])
  const events = bot ? feed?.filter((e) => targetsBot(e, bot)) : []
  const first = bot && ids.get(bot.slug)
  const event =
    events?.find((e) => first === 'team_event-' + e.id) ||
    events?.find((e) => Date.now() - Date.parse(e.created_at) < 86400000)
  return { event, unreadBots: ids.keys() }
}
