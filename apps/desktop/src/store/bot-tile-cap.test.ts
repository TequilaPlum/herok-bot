import { beforeEach, describe, expect, it } from 'vitest'

import {
  MAX_CANONICAL_BOT_TILES,
  matchingSessionTile,
  resetCanonicalBotTileOrderForTests,
  selectExcessCanonicalBotTileIds,
  touchCanonicalBotTile
} from './bot-tile-cap'
import type { SessionTile } from './session-states'

const botTile = (id: string, ownerKey = `local::${id}`, extra: Partial<SessionTile> = {}): SessionTile => ({
  dir: 'center',
  ownerRoute: { connectionId: 'local', mode: 'local', profile: id },
  storedSessionId: id,
  workspaceMode: 'bots',
  workspaceOwnerKey: ownerKey,
  workspaceTabTitle: 'Bot Chat',
  ...extra
})

beforeEach(() => {
  resetCanonicalBotTileOrderForTests()
})

describe('canonical Bot Chat tile cap', () => {
  it('evicts the least recently used idle canonical bot tiles past the cap while keeping non-canonical tabs', () => {
    const tiles: SessionTile[] = [
      botTile('bot-a'),
      botTile('bot-b'),
      { dir: 'center', storedSessionId: 'side-thread', workspaceMode: 'bots', workspaceOwnerKey: 'local::bot-a' },
      { dir: 'center', storedSessionId: 'plain-session', workspaceMode: 'sessions' },
      botTile('bot-c'),
      botTile('bot-d'),
      botTile('bot-e')
    ]

    // Touch order: a -> b -> c -> d -> a (hot return to A) -> e (newest)
    touchCanonicalBotTile('bot-a')
    touchCanonicalBotTile('bot-b')
    touchCanonicalBotTile('bot-c')
    touchCanonicalBotTile('bot-d')
    touchCanonicalBotTile('bot-a')
    touchCanonicalBotTile('bot-e')

    const evicted = selectExcessCanonicalBotTileIds(tiles, {
      hasDraft: () => false,
      isBusy: () => false,
      keepStoredSessionId: 'bot-e',
      limit: 4
    })

    // 5 canonical bot tiles, cap 4 -> evict 1: bot-b is oldest since bot-a was revisited.
    expect(evicted).toEqual(['bot-b'])
    expect(MAX_CANONICAL_BOT_TILES).toBeGreaterThanOrEqual(4)
  })

  it('never evicts the active tile or a busy turn, and prefers keeping tiles with unsent drafts', () => {
    const tiles: SessionTile[] = [
      botTile('bot-busy', 'local::busy', { runtimeId: 'rt-busy' }),
      botTile('bot-draft'),
      botTile('bot-idle-1'),
      botTile('bot-idle-2'),
      botTile('bot-new')
    ]

    touchCanonicalBotTile('bot-busy')
    touchCanonicalBotTile('bot-draft')
    touchCanonicalBotTile('bot-idle-1')
    touchCanonicalBotTile('bot-idle-2')
    touchCanonicalBotTile('bot-new')

    const evicted = selectExcessCanonicalBotTileIds(tiles, {
      hasDraft: tile => tile.storedSessionId === 'bot-draft',
      isBusy: tile => tile.storedSessionId === 'bot-busy',
      keepStoredSessionId: 'bot-new',
      limit: 3
    })

    // 5 canonical tiles, cap 3 -> need to evict 2.
    // bot-busy (busy) and bot-new (active) are protected; bot-draft is preserved over idle tiles.
    expect(evicted).toEqual(['bot-idle-1', 'bot-idle-2'])
  })
})

describe('matchingSessionTile owner isolation', () => {
  it('never fronts another bot owner tile when stored session ids collide', () => {
    const tiles: SessionTile[] = [
      botTile('shared-id', 'conn-a::alpha', {
        ownerRoute: { connectionId: 'conn-a', mode: 'remote', profile: 'alpha' }
      }),
      botTile('shared-id', 'conn-b::beta', {
        ownerRoute: { connectionId: 'conn-b', mode: 'remote', profile: 'beta' }
      })
    ]

    const matchB = matchingSessionTile(tiles, ['shared-id'], {
      ownerRoute: { connectionId: 'conn-b', mode: 'remote', profile: 'beta' },
      workspaceMode: 'bots',
      workspaceOwnerKey: 'conn-b::beta'
    })
    expect(matchB?.workspaceOwnerKey).toBe('conn-b::beta')

    const missingC = matchingSessionTile(tiles, ['shared-id'], {
      ownerRoute: { connectionId: 'conn-c', mode: 'remote', profile: 'gamma' },
      workspaceMode: 'bots',
      workspaceOwnerKey: 'conn-c::gamma'
    })
    expect(missingC).toBeUndefined()
  })
})
