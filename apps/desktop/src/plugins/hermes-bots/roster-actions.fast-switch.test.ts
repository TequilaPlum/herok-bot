import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { RosterRow } from './types'

const { focusOpenWorkspaceSessionMock, hostMock, openBotCanonicalChatMock, prepareBotSourceMock } = vi.hoisted(() => {
  let focused = ''

  return {
    focusOpenWorkspaceSessionMock: vi.fn<(...args: unknown[]) => null | string>(() => null),
    hostMock: {
      focusOpenWorkspaceSession: (...args: unknown[]) => focusOpenWorkspaceSessionMock(...args),
      notify: vi.fn(),
      prepareUserOpen: vi.fn(async () => undefined),
      request: vi.fn(),
      setFocused: (id: string) => {
        focused = id
      },
      state: {
        busy: { get: () => false },
        connectionId: { get: () => 'local' },
        focusedSessionOwner: { get: () => null },
        focusedStoredSessionId: { get: () => focused },
        profile: { get: () => 'default' }
      }
    },
    openBotCanonicalChatMock: vi.fn(async (bot: RosterRow) => ({
      openedId: bot.canonical_session?.resolved_id || bot.canonical_session?.id || `${bot.name}-chat`,
      registryId: bot.canonical_session?.id || `${bot.name}-chat`
    })),
    prepareBotSourceMock: vi.fn(async () => undefined)
  }
})

vi.mock('@hermes/plugin-sdk', async () => {
  const { atom } = await import('nanostores')

  return {
    ackStoredSessionId: vi.fn(),
    atom,
    haptic: vi.fn(),
    host: hostMock,
    markSessionUnreadFinished: vi.fn(),
    queryClient: { invalidateQueries: vi.fn() },
    useQuery: vi.fn(),
    useValue: vi.fn()
  }
})

let generation = 0
vi.mock('./shared', async () => {
  const { atom } = await import('nanostores')

  return {
    $pendingBotOpen: atom(null),
    bumpBotOpenGeneration: () => ++generation,
    getBotOpenGeneration: () => generation,
    getPluginCtx: () => ({ storage: { get: vi.fn(), set: vi.fn() } }),
    ID: 'hermes-bots'
  }
})

vi.mock('./canonical-chat', () => ({
  CANONICAL_CHAT_TITLE: 'Bot Chat',
  isStaleBotChatTile: () => () => false,
  notifyBotOpenFailure: vi.fn(),
  openBotCanonicalChat: openBotCanonicalChatMock,
  prepareBotSource: prepareBotSourceMock
}))

vi.mock('./group-chat', async () => {
  const { atom } = await import('nanostores')

  return { $groupChats: atom({}), $groupChatWorkspace: atom<null | string>(null) }
})
vi.mock('./group-chat-view', () => ({ openGroupChat: vi.fn() }))
vi.mock('./group-membership', () => ({ liveGroupChatNames: () => [] }))
vi.mock('./group-panes', () => ({ closeGroupChatMainTab: vi.fn() }))

function makeHydratedBot(name: string, lastActive: number): RosterRow {
  // Fresh object identity every call — mirrors SimplifiedBotChatRow's hydrateRosterBot()
  return {
    canonical_session: { id: `${name}-chat`, last_active: lastActive, preview: `last from ${name}` },
    connectionId: 'local',
    name,
    sourceScoped: true,
    targetProfile: name
  } as RosterRow
}

beforeEach(() => {
  vi.clearAllMocks()
  generation = 0
  hostMock.setFocused('')
  focusOpenWorkspaceSessionMock.mockReturnValue(null)
})

describe('openRosterBot fast A-B-A switching', () => {
  it('skips redundant background resumes on rapid A-B-A switches across fresh RosterRow objects, and refreshes when last_active advances', async () => {
    vi.resetModules()
    const { openRosterBot } = await import('./roster-actions')

    // Cold open A and B
    await openRosterBot(makeHydratedBot('study', 100), { intent: 'tab', label: 'Study' })
    await openRosterBot(makeHydratedBot('work', 200), { intent: 'tab', label: 'Work' })
    expect(openBotCanonicalChatMock).toHaveBeenCalledTimes(2)

    openBotCanonicalChatMock.mockClear()

    // Hot A-B-A return with brand-new hydrated objects and unchanged last_active
    focusOpenWorkspaceSessionMock.mockImplementation(() => {
      hostMock.setFocused('study-chat')

      return 'study-chat'
    })
    const okReturnA = await openRosterBot(makeHydratedBot('study', 100), { intent: 'tab', label: 'Study' })
    expect(okReturnA).toBe(true)
    // No network round-trip on unchanged hot tab within TTL!
    expect(openBotCanonicalChatMock).not.toHaveBeenCalled()

    // When new activity lands on A (last_active moves from 100 -> 150), fronting triggers background sync immediately.
    await openRosterBot(makeHydratedBot('study', 150), { intent: 'tab', label: 'Study' })
    expect(openBotCanonicalChatMock).toHaveBeenCalledTimes(1)
    expect(openBotCanonicalChatMock).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'study' }),
      expect.objectContaining({ background: true })
    )
  })
})
