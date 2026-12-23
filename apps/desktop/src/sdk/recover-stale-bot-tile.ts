import { getSession } from '@/api/sessions'
import { BrowserApiError } from '@/lib/browser-transport'
import { botPageKey, botPages } from '@/store/bot-browse'
import { stashedDraftScopes } from '@/store/composer'
import { $activeGatewayProfile, $gatewaySwapTarget } from '@/store/profile'
import { $connection, $gatewayState, $selectedStoredSessionId } from '@/store/session'
import { $focusedStoredSessionId } from '@/store/session-focus'
import type { SessionOwnerRoute } from '@/store/session-request-router'
import { $sessionStates, $sessionTiles, discardSessionTile } from '@/store/session-states'
import { sameSessionOwner } from '@/store/session-tile-identity'

// Restored, titled tiles skip the ordinary missing-session sweep. A bare id
// alone cannot tell a stale owner from a real collision. Require both stores
// to answer, and never release a live, visible, drafted or cross-gateway tab.
export async function recoverStaleBotTile(id: string, owner: SessionOwnerRoute, current: () => boolean) {
  const tile = $sessionTiles.get().find(candidate => candidate.storedSessionId === id)
  const old = tile?.ownerRoute
  const key = botPageKey(tile)
  if (!tile || !old || !key || old.connectionId !== owner.connectionId || sameSessionOwner(old, owner)) return

  const connection = $connection.get()
  const profile = $activeGatewayProfile.get()
  const safe = () =>
    current() &&
    $connection.get() === connection &&
    connection?.connectionId === owner.connectionId &&
    $activeGatewayProfile.get() === profile &&
    !$gatewaySwapTarget.get() &&
    $gatewayState.get() === 'open' &&
    $sessionTiles.get().find(candidate => candidate.storedSessionId === id) === tile &&
    !tile.runtimeId &&
    $selectedStoredSessionId.get() !== id &&
    $focusedStoredSessionId.get() !== id &&
    !stashedDraftScopes().includes(id) &&
    !Object.values($sessionStates.get()).some(state => state.storedSessionId === id)

  if (!safe()) return
  const read = (route: SessionOwnerRoute) =>
    getSession(id, { connectionId: route.connectionId, profile: route.targetProfile || route.profile })
  const [prior, target] = await Promise.allSettled([read(old), read(owner)])
  if (
    prior.status !== 'rejected' ||
    !(prior.reason instanceof BrowserApiError) ||
    prior.reason.status !== 404 ||
    !/session not found/i.test(prior.reason.body) ||
    target.status !== 'fulfilled' ||
    target.value?.id !== id ||
    target.value.profile !== (owner.targetProfile || owner.profile) ||
    target.value.title !== 'Bot Chat' ||
    !safe()
  )
    return

  botPages.forget(key)
  discardSessionTile(id)
}
