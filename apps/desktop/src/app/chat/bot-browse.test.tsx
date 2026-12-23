// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, renderHook, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { prefetchBotPage } from '@/api/bot-page'
import * as sessions from '@/api/sessions'
import { I18nProvider } from '@/i18n/context'
import { toChatMessages } from '@/lib/chat-messages'
import { createClientSessionState } from '@/lib/chat-runtime'
import * as gateway from '@/store/gateway'
import { BotPageCache, botPageKey, botPages, refreshBrowsingBot } from '@/store/bot-browse'
import { $gatewayState } from '@/store/session'
import { $sessionStates, $sessionTiles, type SessionTile, setSessionTileDelegate } from '@/store/session-states'
import type { SessionMessagesResponse } from '@/types/hermes'

import { joinBotChat, useBotBrowse } from './bot-browse'
import { SessionTilePane } from './session-tile'

function tile(profile: string): SessionTile {
  return {
    ownerRoute: { connectionId: 'local', profile },
    storedSessionId: 'saved',
    workspaceMode: 'bots',
    workspaceOwnerKey: profile,
    workspaceTabTitle: 'Bot Chat'
  }
}

const originalAnimate = Element.prototype.animate
const a = tile('alpha')
const b = tile('beta')
const resume = vi.fn(async () => 'live')
const page = (profile: string, content: string): SessionMessagesResponse => ({
  messages: [{ role: 'user', timestamp: 1700000000, content }],
  profile,
  session_id: 'saved'
})

beforeEach(() => {
  Element.prototype.animate = vi.fn()
  document.documentElement.dataset.hermesDesktopHost = 'browser'
  $sessionTiles.set([a])
  $gatewayState.set('open')
  setSessionTileDelegate({
    archiveSession: vi.fn(),
    branchSession: vi.fn(),
    branchSessionAtMessage: vi.fn(),
    deleteSession: vi.fn(),
    executeSlash: vi.fn(),
    interruptSession: vi.fn(),
    submitToSession: vi.fn(),
    resumeTile: resume,
    updateSession: (id, update) => {
      const state = update($sessionStates.get()[id] ?? createClientSessionState('saved'))
      $sessionStates.set({ ...$sessionStates.get(), [id]: state })
      return state
    }
  })
})

afterEach(() => {
  cleanup()
  Element.prototype.animate = originalAnimate
  delete document.documentElement.dataset.hermesDesktopHost
  $sessionTiles.set([])
  $sessionStates.set({})
  $gatewayState.set('idle')
  botPages.clear()
  resume.mockClear()
  vi.restoreAllMocks()
})

it('renders the actual composer before history resolves, without attaching on open or refresh', async () => {
  const pending = Promise.withResolvers<SessionMessagesResponse>()
  const read = vi.spyOn(sessions, 'getLatestSessionMessages').mockReturnValue(pending.promise)
  const result = render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider configClient={null} initialLocale="en">
          <SessionTilePane storedSessionId="saved" />
        </I18nProvider>
      </QueryClientProvider>
    </MemoryRouter>
  )
  const editor = result.container.querySelector('[data-slot="composer-rich-input"]')
  expect(editor?.getAttribute('contenteditable')).toBe('true')
  expect(read).toHaveBeenCalledWith('saved', a.ownerRoute, expect.objectContaining({ browse: true }))
  await act(async () => pending.resolve(page('alpha', 'history from disk')))
  await waitFor(() => expect(result.container.textContent).toContain('history from disk'))
  read.mockResolvedValue(page('alpha', 'new from another device'))
  await act(async () => {
    refreshBrowsingBot(a)
  })
  await waitFor(() => expect(result.container.textContent).toContain('new from another device'))
  expect(resume).not.toHaveBeenCalled()
})

it('keeps the painted transcript stable across an unchanged wake and still picks up edits', async () => {
  const read = vi.spyOn(sessions, 'getLatestSessionMessages').mockImplementation(async () => page('alpha', 'original'))
  const { result } = renderHook(() => useBotBrowse(a, true, 1))
  await waitFor(() => expect(result.current?.status.get()).toBe('ready'))
  const first = result.current!.messages.get()
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
  expect(read).toHaveBeenCalledTimes(2)
  expect(result.current!.messages.get()).toBe(first)
  read.mockResolvedValue(page('alpha', 'modified'))
  await act(async () => { refreshBrowsingBot(a) })
  expect(result.current!.messages.get()).not.toBe(first)
})

it('runs the real submit pipeline once against the newly attached owner, not the primary chat', async () => {
  const rpc = vi
    .spyOn(gateway, 'requestGatewayForAgent')
    .mockImplementation(async (_connection, _profile, method, params) =>
      method === 'prompt.submit' ? { admission_id: params?.submission_id, status: 'started' } : {}
    )
  vi.spyOn(sessions, 'getLatestSessionMessages').mockResolvedValue(page('alpha', 'stored words'))
  const result = render(
    <MemoryRouter>
      <QueryClientProvider client={new QueryClient()}>
        <I18nProvider configClient={null} initialLocale="en">
          <SessionTilePane storedSessionId="saved" />
        </I18nProvider>
      </QueryClientProvider>
    </MemoryRouter>
  )
  await waitFor(() => expect(result.container.textContent).toContain('stored words'))
  const editor = result.container.querySelector('[data-slot="composer-rich-input"]') as HTMLElement
  editor.focus()
  editor.textContent = 'hello alpha'
  fireEvent.input(editor, { inputType: 'insertText', data: 'hello alpha' })
  expect(resume).not.toHaveBeenCalled()
  fireEvent.keyDown(editor, { key: 'Enter', code: 'Enter' })
  await waitFor(() => expect(resume).toHaveBeenCalledTimes(1))
  await waitFor(() => expect(rpc.mock.calls.filter(c => c[2] === 'prompt.submit')).toHaveLength(1))
  expect(rpc.mock.calls.find(c => c[2] === 'prompt.submit')?.slice(0, 4)).toMatchObject([
    'local',
    'alpha',
    'prompt.submit',
    { session_id: 'live', text: 'hello alpha' }
  ])
})

it('adopts a click prefetch once only if the registry verified its profile and tip', async () => {
  const read = vi.spyOn(sessions, 'getLatestSessionMessages').mockResolvedValue(page('alpha', 'clicked'))
  prefetchBotPage('saved', a.ownerRoute!)
  const { result } = renderHook(() => useBotBrowse(a, true, 1))
  await waitFor(() => expect(result.current?.status.get()).toBe('ready'))
  expect(read).toHaveBeenCalledTimes(1)
  prefetchBotPage('saved', b.ownerRoute!)
  await act(async () => {
    refreshBrowsingBot(a)
  })
  expect(read).toHaveBeenCalledTimes(3)
  expect(read.mock.calls.at(-1)?.[1]).toEqual(a.ownerRoute)
})

it('never paints late data from a different owner, and reuses only a matching cached page', async () => {
  const pending = Promise.withResolvers<SessionMessagesResponse>()
  vi.spyOn(sessions, 'getLatestSessionMessages')
    .mockReturnValueOnce(pending.promise)
    .mockResolvedValue(page('beta', 'new'))
  const { result, rerender } = renderHook(t => useBotBrowse(t, true, 1), { initialProps: a })
  $sessionTiles.set([b])
  rerender(b)
  await waitFor(() => expect(result.current?.status.get()).toBe('ready'))
  const latest = result.current!.messages.get()
  await act(async () => pending.resolve(page('alpha', 'stale')))
  expect(result.current?.messages.get()).toBe(latest)
  expect(botPages.get(botPageKey(a)!)).toBeUndefined()
  expect(botPages.get(botPageKey(b)!)).toBe(latest)
  expect(resume).not.toHaveBeenCalled()
})

it('shares first send and live attach, rejecting a rebind to a different profile', async () => {
  const key = botPageKey(a)!
  const first = joinBotChat('saved', key)
  expect(joinBotChat('saved', key)).toBe(first)
  $sessionTiles.set([b])
  await expect(first).rejects.toThrow('changed')
  expect($sessionTiles.get()[0].runtimeId).toBeUndefined()
  expect(resume).toHaveBeenCalledTimes(1)
  await joinBotChat('saved', botPageKey(b)!)
  expect($sessionTiles.get()[0].runtimeId).toBe('live')
})

it('can read 100 idle Bot Chats, then joins only the matching live turn', async () => {
  const read = vi.spyOn(sessions, 'getLatestSessionMessages').mockImplementation(async (_id, scope) => {
    const profile = (scope as { profile: string }).profile
    return page(profile, `history of ${profile}`)
  })
  const { result, rerender } = renderHook(t => useBotBrowse(t, true, 1), { initialProps: a })
  for (let i = 1; i < 100; i++) {
    const next = tile(`bot-${i}`)
    $sessionTiles.set([next])
    await act(async () => rerender(next))
    expect(result.current?.status.get()).toBe('ready')
  }
  expect(read).toHaveBeenCalledTimes(100)
  expect(botPages.get(botPageKey(a)!)).toBeUndefined()
  expect(resume).not.toHaveBeenCalled()
  await act(async () => $sessionStates.set({ live: { ...createClientSessionState('saved'), busy: true } }))
  expect(resume).toHaveBeenCalledTimes(1)
  expect($sessionTiles.get()[0].runtimeId).toBe('live')
})

it('bounds inactive transcripts and skips oversized pages and unrelated surfaces', () => {
  const cache = new BotPageCache(2, 10000)
  const small = toChatMessages(page('alpha', 'short').messages)
  cache.set('a', small)
  cache.set('b', small)
  expect(cache.get('a')).toBe(small)
  cache.set('c', small)
  expect(cache.get('b')).toBeUndefined()
  cache.set('a', toChatMessages(page('alpha', 'x'.repeat(2000)).messages))
  expect(cache.get('a')).toBeUndefined()
  expect(botPageKey({ ...a, workspaceTabTitle: undefined })).toBeNull()
  expect(botPageKey({ ...a, ownerRoute: undefined })).toBeNull()
  delete document.documentElement.dataset.hermesDesktopHost
  expect(botPageKey(a)).toBeNull()
})
