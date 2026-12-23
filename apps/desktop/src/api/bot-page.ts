import { isBrowserHostedDesktop } from '@/lib/platform'
import { botPageIdentity } from '@/store/bot-browse'
import type { SessionOwnerRoute } from '@/store/session-request-router'
import { createTranscriptTailRefresh } from '@/store/transcript-tail'

import { getLatestSessionMessages } from './sessions'

// A single click handoff, never an alternative registry. Do not publish the speculative
// cursor or messages until the title lookup has independently resolved the exact owner + tip.
let click: { key: string; read: ReturnType<typeof fetchPage> } | undefined

function fetchPage(id: string, owner: SessionOwnerRoute) {
  const tail = createTranscriptTailRefresh()
  const scope = { connectionId: owner.connectionId, profile: owner.targetProfile || owner.profile }
  return getLatestSessionMessages(id, scope, { browse: true, tailCapture: tail.sink }).then(result => ({
    result,
    tail
  }))
}

export function prefetchBotPage(id: string, owner: SessionOwnerRoute) {
  if (!isBrowserHostedDesktop() || !id || !owner.connectionId || !owner.profile) {
    return
  }
  const request = { key: botPageIdentity(id, owner), read: fetchPage(id, owner) }
  click = request
  const expire = () => {
    if (click === request) {
      click = undefined
    }
  }
  void request.read.then(() => window.setTimeout(expire, 2000), expire)
}

export function readBotPage(id: string, owner: SessionOwnerRoute) {
  if (click?.key === botPageIdentity(id, owner)) {
    const { read } = click
    click = undefined
    return read
  }
  return fetchPage(id, owner)
}
