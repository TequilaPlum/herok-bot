// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import * as api from '@/api/sessions'
import { BrowserApiError } from '@/lib/browser-transport'
import { clearSessionDraft, stashSessionDraft } from '@/store/composer'
import { $connection, $gatewayState } from '@/store/session'
import { $sessionTiles, sessionOwnerOpenable, type SessionTile } from '@/store/session-states'
import { $shellChoice } from '@/store/shell-variant'
import type { SessionInfo } from '@/types/hermes'

import { recoverStaleBotTile } from './recover-stale-bot-tile'

const id = 'same-id'
const owner = { connectionId: 'local', profile: 'nas-audit' }
const old = { connectionId: 'local', profile: 'default' }
const tile: SessionTile = {
  storedSessionId: id,
  workspaceMode: 'bots',
  workspaceOwnerKey: 'bot:local::default',
  workspaceTabTitle: 'Bot Chat',
  ownerRoute: old
}
const detail = (profile: string) => ({ id, title: 'Bot Chat', profile }) as SessionInfo
const recover = () => recoverStaleBotTile(id, owner, () => true)

beforeEach(() => {
  document.documentElement.dataset.hermesDesktopHost = 'browser'
  $shellChoice.set(true)
  $connection.set({ connectionId: 'local', mode: 'remote' } as never)
  $gatewayState.set('open')
  $sessionTiles.set([tile])
})
afterEach(() => {
  $sessionTiles.set([])
  $connection.set(null)
  $shellChoice.set(null)
  $gatewayState.set('idle')
  clearSessionDraft(id)
  delete document.documentElement.dataset.hermesDesktopHost
  vi.restoreAllMocks()
})

it('releases only an absent old Bot tab after the new owner verifies the exact chat', async () => {
  const read = vi
    .spyOn(api, 'getSession')
    .mockRejectedValueOnce(new BrowserApiError(404, '{"detail":"Session not found"}'))
    .mockResolvedValueOnce(detail(owner.profile))
  expect(sessionOwnerOpenable(id, owner)).toBe(false)
  await recover()
  expect(read.mock.calls).toEqual([
    [id, old],
    [id, owner]
  ])
  expect($sessionTiles.get()).toEqual([])
  expect(sessionOwnerOpenable(id, owner)).toBe(true)
})

it('keeps real collisions, uncertain owners and drafts made during lookup', async () => {
  const read = vi
    .spyOn(api, 'getSession')
    .mockResolvedValueOnce(detail(old.profile))
    .mockResolvedValueOnce(detail(owner.profile))
    .mockRejectedValueOnce(new BrowserApiError(404, 'Profile not found'))
    .mockResolvedValueOnce(detail(owner.profile))
    .mockRejectedValueOnce(new BrowserApiError(404, 'Session not found'))
    .mockResolvedValueOnce(detail(old.profile))
    .mockRejectedValueOnce(new BrowserApiError(404, 'Session not found'))
    .mockResolvedValueOnce(detail(owner.profile))
  await recover()
  await recover()
  await recover()
  const pending = recover()
  stashSessionDraft(id, 'unsent', [])
  await pending
  expect(read).toHaveBeenCalledTimes(8)
  expect($sessionTiles.get()).toEqual([tile])
  expect(sessionOwnerOpenable(id, owner)).toBe(false)
})
