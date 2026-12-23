import { atom } from 'nanostores'

import type { ChatMessage } from '@/lib/chat-messages'
import { isBrowserHostedDesktop } from '@/lib/platform'

import type { SessionOwnerRoute } from './session-request-router'
import type { SessionTile } from './session-states'

export function botPageIdentity(id: string, owner: SessionOwnerRoute) {
  return JSON.stringify([owner.connectionId, owner.profile, owner.targetProfile || owner.profile, id, botPages.epoch])
}

/** A presentation key only. Never a session id, routing authority or substitute for the title registry. */
export function botPageKey(tile?: SessionTile): string | null {
  const owner = tile?.ownerRoute
  if (
    !owner?.connectionId ||
    !owner.profile ||
    tile?.workspaceMode !== 'bots' ||
    tile.workspaceTabTitle !== 'Bot Chat' ||
    !tile.workspaceOwnerKey ||
    !isBrowserHostedDesktop()
  ) {
    return null
  }

  return botPageIdentity(tile.storedSessionId, owner)
}

// Bound both count and serialized volume. In particular, a transcript with inline media
// must not turn a page-count cap into an unbounded media cache.
export class BotPageCache {
  private pages = new Map<string, { messages: ChatMessage[]; size: number }>()
  private size = 0
  epoch = 0

  constructor(
    private maxPages = 64,
    private maxBytes = 8 * 1024 * 1024
  ) {}

  get(key: string) {
    const entry = this.pages.get(key)
    if (entry) {
      this.pages.delete(key)
      this.pages.set(key, entry)
    }
    return entry?.messages
  }

  forget(key: string) {
    this.size -= this.pages.get(key)?.size ?? 0
    this.pages.delete(key)
  }

  set(key: string, messages: ChatMessage[]) {
    this.forget(key)
    const size = JSON.stringify(messages).length * 2
    if (size > this.maxBytes / 4) {
      return
    }
    this.pages.set(key, { messages, size })
    this.size += size
    while (this.pages.size > this.maxPages || this.size > this.maxBytes) {
      this.forget(this.pages.keys().next().value!)
    }
  }

  clear() {
    this.epoch++
    this.pages.clear()
    this.size = 0
  }
}

export const botPages = new BotPageCache()
export const $refreshBotPage = atom<string | null>(null)

/** Background wakes are invalidations, not a request to start a runtime. */
export function refreshBrowsingBot(tile?: SessionTile) {
  const key = botPageKey(tile)
  if (!key || tile?.runtimeId) {
    return false
  }
  botPages.forget(key)
  $refreshBotPage.set(key)
  $refreshBotPage.set(null)
  return true
}
