import type { SessionTile, SessionTileWorkspaceScope } from './session-states'
import { sameSessionOwner } from './session-tile-identity'

/** Maximum canonical Bot Chat tiles kept open at once (active + recent hot cache).
 *  Large enough for typical multi-agent rosters so rapid switching across agents stays
 *  instant without evicting active bots back to cold resume. */
export const MAX_CANONICAL_BOT_TILES = 12

let touchClock = 0
const touchOrder = new Map<string, number>()

export function isCanonicalBotChatTile(
  tile: Pick<SessionTile, 'workspaceMode' | 'workspaceTabTitle'>
): boolean {
  return tile.workspaceMode === 'bots' && Boolean(tile.workspaceTabTitle)
}

export function touchCanonicalBotTile(storedSessionId: string): void {
  if (!storedSessionId) {
    return
  }

  touchClock += 1
  touchOrder.set(storedSessionId, touchClock)
}

export function forgetCanonicalBotTile(storedSessionId: string): void {
  touchOrder.delete(storedSessionId)
}

export function resetCanonicalBotTileOrderForTests(): void {
  touchClock = 0
  touchOrder.clear()
}

export interface ExcessCanonicalBotTileOptions {
  hasDraft: (tile: SessionTile) => boolean
  isBusy: (tile: SessionTile) => boolean
  keepStoredSessionId: string
  limit?: number
}

/** Pick the least recently used idle canonical Bot Chat tiles above `limit` to discard.
 *  Never evicts the active target or a busy turn; prefers keeping tiles with unsent drafts
 *  (draft text is also persisted in `store/composer.ts` so even a pruned tile restores cleanly). */
export function selectExcessCanonicalBotTileIds(
  tiles: readonly SessionTile[],
  { hasDraft, isBusy, keepStoredSessionId, limit = MAX_CANONICAL_BOT_TILES }: ExcessCanonicalBotTileOptions
): string[] {
  const canonical = tiles.filter(isCanonicalBotChatTile)
  const excess = canonical.length - Math.max(1, limit)

  if (excess <= 0) {
    return []
  }

  const candidates = canonical
    .map((tile, index) => ({
      hasDraft: hasDraft(tile),
      index,
      tile,
      touchedAt: touchOrder.get(tile.storedSessionId) ?? 0
    }))
    .filter(entry => entry.tile.storedSessionId !== keepStoredSessionId && !isBusy(entry.tile))
    .sort((left, right) => {
      if (left.hasDraft !== right.hasDraft) {
        return left.hasDraft ? 1 : -1
      }

      if (left.touchedAt !== right.touchedAt) {
        return left.touchedAt - right.touchedAt
      }

      return left.index - right.index
    })

  return candidates.slice(0, excess).map(entry => entry.tile.storedSessionId)
}

/** Find a tile matching `aliases` AND the caller's workspace owner so colliding
 *  stored ids across different profiles or gateways never front the wrong chat. */
export function matchingSessionTile(
  tiles: readonly SessionTile[],
  aliases: readonly string[],
  workspaceScope: SessionTileWorkspaceScope
): SessionTile | undefined {
  return tiles.find(tile => {
    if (!aliases.includes(tile.storedSessionId)) {
      return false
    }

    if (workspaceScope.workspaceMode === 'bots' && workspaceScope.workspaceOwnerKey) {
      if (tile.workspaceMode !== 'bots' || tile.workspaceOwnerKey !== workspaceScope.workspaceOwnerKey) {
        return false
      }
    }

    if (workspaceScope.ownerRoute && tile.ownerRoute && !sameSessionOwner(tile.ownerRoute, workspaceScope.ownerRoute)) {
      return false
    }

    return true
  })
}
