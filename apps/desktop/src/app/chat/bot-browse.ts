import { replaceEqualDeep } from '@tanstack/react-query'
import { atom } from 'nanostores'
import { useEffect, useMemo } from 'react'

import { readBotPage } from '@/api/bot-page'
import { usePaneVisible } from '@/components/pane-shell/pane-visibility'
import { type ChatMessage, toChatMessages } from '@/lib/chat-messages'
import { useStoreSelector } from '@/lib/use-session-slice'
import { $refreshBotPage, botPageKey, botPages } from '@/store/bot-browse'
import { $focusedStoredSessionId } from '@/store/session-focus'
import {
  $sessionStates,
  $sessionTiles,
  patchSessionTile,
  runtimeSessionOwner,
  sessionTileDelegate,
  type SessionTile
} from '@/store/session-states'
import { sameSessionOwner } from '@/store/session-tile-identity'

import { graftRefreshedTailOntoBackfill } from './transcript-backfill'

const joining = new Map<string, Promise<string>>()

/** Both a live-turn notification and the first send may want the same attach. Never bind
 * a late result to a replacement tile, even if the replacement has the same stored id. */
export function joinBotChat(storedSessionId: string, key: string): Promise<string> {
  const current = () =>
    $sessionTiles.get().find(tile => tile.storedSessionId === storedSessionId && botPageKey(tile) === key)
  const tile = current()
  const delegate = sessionTileDelegate()
  if (!tile || !delegate) {
    return Promise.reject(new Error('Chat is no longer available'))
  }
  if (tile.runtimeId) {
    return Promise.resolve(tile.runtimeId)
  }
  const existing = joining.get(key)
  if (existing) {
    return existing
  }
  const flight = delegate
    .resumeTile(storedSessionId)
    .then(runtimeId => {
      const target = current()
      if (!target || !runtimeId || (target.runtimeId && target.runtimeId !== runtimeId)) {
        throw new Error('Chat changed while connecting')
      }
      botPages.forget(key)
      patchSessionTile(storedSessionId, { runtimeId, error: undefined })
      return runtimeId
    })
    .finally(() => joining.delete(key))
  joining.set(key, flight)
  return flight
}

export function useBotBrowse(tile: SessionTile | undefined, gatewayOpen: boolean, delegateRevision: number) {
  const key = botPageKey(tile)
  const id = tile?.storedSessionId
  const owner = tile?.ownerRoute
  const visible = usePaneVisible()
  const profile = owner?.targetProfile || owner?.profile
  const browsing = Boolean(key && !tile?.runtimeId && !tile?.error)
  const focused = useStoreSelector($focusedStoredSessionId, selected => !selected || selected === id)
  const page = useMemo(
    () =>
      key
        ? {
            key,
            messages: atom<ChatMessage[]>(botPages.get(key) ?? []),
            status: atom<'loading' | 'ready' | 'error'>('loading')
          }
        : null,
    [key]
  )

  // Reuse the app's active_list projection. No new timer or WebSocket per contact.
  const live = useStoreSelector(
    $sessionStates,
    states =>
      browsing &&
      focused &&
      Object.entries(states).some(([runtime, state]) => {
        if (state.storedSessionId !== id || !(state.busy || state.needsInput || state.awaitingResponse)) {
          return false
        }
        const source = runtimeSessionOwner(runtime)
        return !source || (typeof source === 'string' ? source === profile : sameSessionOwner(source, owner))
      })
  )

  useEffect(() => {
    if (page && browsing && id && live && gatewayOpen && sessionTileDelegate()) {
      void joinBotChat(id, page.key).catch(() => page.status.set('error'))
    }
  }, [browsing, delegateRevision, gatewayOpen, id, live, page])

  useEffect(() => {
    if (!page || !browsing || !visible || !id || !owner || !profile) {
      return
    }
    let generation = 0
    const refresh = async () => {
      const request = ++generation
      if (!page.messages.get().length) page.status.set('loading')
      try {
        const { result, tail } = await readBotPage(id, owner)
        if (request !== generation || !browsingTile(id, page.key)) {
          return
        }
        if (result.profile && result.profile !== profile) {
          throw new Error('Unexpected transcript owner')
        }
        const messages = toChatMessages(result.messages)
        const previous = page.messages.get()
        // Returning to a warm tab still checks the server. Identical rows must
        // not make assistant-ui rebuild the transcript and remeasure every table.
        const merged = previous.length
          ? replaceEqualDeep(previous, graftRefreshedTailOntoBackfill(messages, previous))
          : messages
        tail.commit(previous, merged)
        if (merged !== previous || !botPages.get(page.key)) botPages.set(page.key, messages)
        page.messages.set(merged)
        page.status.set('ready')
      } catch {
        if (request === generation) {
          page.status.set('error')
        }
      }
    }
    void refresh()
    const onReturn = () => {
      if (document.visibilityState === 'visible') {
        void refresh()
      }
    }
    document.addEventListener('visibilitychange', onReturn)
    const stop = $refreshBotPage.listen(target => {
      if (target === page.key) {
        void refresh()
      }
    })
    return () => {
      generation++
      document.removeEventListener('visibilitychange', onReturn)
      stop()
    }
  }, [browsing, gatewayOpen, id, owner, page, profile, visible])
  return page
}

function browsingTile(id: string, key: string) {
  return $sessionTiles.get().some(tile => tile.storedSessionId === id && !tile.runtimeId && botPageKey(tile) === key)
}
