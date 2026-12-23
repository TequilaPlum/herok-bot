// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { HashRouter, useLocation } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { HermesApiRequest, HermesConnection } from '@/global'
import { $connection } from '@/store/session'
import { stubMenuDomApis, stubResizeObserver } from '@/test/jsdom'

import { disablePush, enablePush, getPushStatus, testPush } from './push'

import { PersonalHub } from './index'

vi.mock('./push', () => ({
  getPushStatus: vi.fn(),
  enablePush: vi.fn(),
  disablePush: vi.fn(),
  testPush: vi.fn()
}))

const snapshot = {
  profiles: ['default', 'study'],
  unread: 1,
  items: [
    {
      id: 'm1',
      profile: 'study',
      title: '作业即将截止',
      body: '请提交报告',
      priority: 'high',
      read: false,
      created_at: 1716000000,
      count: 3,
      snoozed_until: null
    }
  ],
  quiet: { enabled: false, start: '22:00', end: '07:00', timezone: 'Asia/Shanghai' },
  public_key: 'test-public-key'
}
const record = {
  id: 'r1',
  title: '选课清单',
  kind: 'note',
  body: '物理',
  author: 'study',
  fields: { 进度: 1 },
  updated_at: 1716000000
}
const api = vi.fn(async (request: HermesApiRequest): Promise<unknown> => {
  if (request.method === 'POST') {
    return { ok: true }
  }
  if (request.path === '/api/personal/badge') {
    return { unread: snapshot.unread }
  }
  if (request.path === '/api/personal') {
    return snapshot
  }
  return { records: request.path.includes('profile=study') ? [record] : [] }
})

function connect(connectionId: string) {
  $connection.set({ connectionId, mode: 'remote' } as HermesConnection)
}

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="current-route">{location.pathname + location.search}</output>
}

function mount(hash = '#/chat-1?profile=study') {
  window.history.replaceState(null, '', hash)
  render(
    <QueryClientProvider client={new QueryClient()}>
      <HashRouter useTransitions={false}>
        <LocationProbe />
        <PersonalHub collapsed />
      </HashRouter>
    </QueryClientProvider>
  )
}

const button = (name: string | RegExp) => screen.getByRole('button', { name })
const click = (name: string | RegExp) => fireEvent.click(button(name))
const post = (action: string, body: object) =>
  waitFor(() =>
    expect(api).toHaveBeenCalledWith({
      connectionId: 'local',
      method: 'POST',
      path: `/api/personal/${action}`,
      body
    })
  )

beforeEach(() => {
  vi.clearAllMocks()
  vi.stubGlobal('hermesDesktop', { api })
  vi.stubGlobal('__HERMES_UI_SURFACE__', 'webapp')
  window.document.documentElement.dataset.hermesDesktopHost = 'browser'
  stubMenuDomApis()
  stubResizeObserver()
  connect('local')
})

afterEach(() => {
  cleanup()
  $connection.set(null)
  delete window.document.documentElement.dataset.hermesDesktopHost
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

it('never mounts or requests hub data on Electron or a saved gateway', () => {
  window.document.documentElement.dataset.hermesDesktopHost = 'electron'
  mount()
  expect(screen.queryByRole('button')).toBeNull()
  cleanup()
  window.document.documentElement.dataset.hermesDesktopHost = 'browser'
  connect('saved')
  mount('#personal-hub')
  expect(screen.queryByRole('button')).toBeNull()
  expect(api).not.toHaveBeenCalled()
})

it('preserves the chat and its owner when opening the bell or a warm notification', async () => {
  mount()
  const bell = await screen.findByRole('button', { name: '个人中心，1 条未读' })
  expect(api.mock.calls.every(([request]) => request.path === '/api/personal/badge')).toBe(true)
  fireEvent.click(bell)
  await screen.findByText('作业即将截止')
  expect(screen.getByText('高优先级')).toBeTruthy()
  expect(screen.getByText('合并 3 次')).toBeTruthy()
  expect(window.location.hash).toBe('#/chat-1?profile=study')
  fireEvent.keyDown(window.document, { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  act(() => {
    window.location.hash = 'personal-hub'
  })
  await screen.findByRole('dialog', { name: '个人中心' })
  expect(window.location.hash).toBe('#/chat-1?profile=study')
  act(() => connect('remote'))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(api.mock.calls.every(([request]) => request.connectionId === 'local')).toBe(true)
})

it('opens a cold notification, sends epoch seconds and refreshes after marking one or all read', async () => {
  mount('#personal-hub')
  await screen.findByText('作业即将截止')
  expect(screen.getByTestId('current-route').textContent).toBe('/')
  fireEvent.keyDown(button('稍后提醒'), { key: 'Enter' })
  const now = Math.floor(Date.now() / 1000)
  fireEvent.click(await screen.findByText('15 分钟后'))
  await post('snooze', { id: 'm1', until: expect.any(Number) })
  const snooze = api.mock.calls.find(([request]) => request.path.endsWith('/snooze'))![0]
  expect(Math.abs((snooze.body as { until: number }).until - now - 900)).toBeLessThan(3)
  await waitFor(() => expect((button('标为已读') as HTMLButtonElement).disabled).toBe(false))
  const before = api.mock.calls.length
  click('标为已读')
  await post('read', { id: 'm1' })
  await waitFor(() => expect(api.mock.calls.slice(before + 1).some(([req]) => req.path === '/api/personal')).toBe(true))
  await waitFor(() => expect((button('全部标为已读') as HTMLButtonElement).disabled).toBe(false))
  click('全部标为已读')
  await screen.findByText('全部标为已读？')
  click('全部标为已读')
  await post('read', { id: '*' })
})

it('keeps notification permission opt-in, rechecks push state and submits quiet hours without a timezone override', async () => {
  let subscribed = false
  vi.mocked(getPushStatus).mockImplementation(async () => (subscribed ? 'on' : 'off'))
  vi.mocked(enablePush).mockImplementation(async () => {
    subscribed = true
  })
  vi.mocked(disablePush).mockImplementation(async () => {
    subscribed = false
  })
  mount('#personal-hub')
  fireEvent.click(await screen.findByRole('button', { name: '通知' }))
  await screen.findByText('开启推送')
  expect(enablePush).not.toHaveBeenCalled()
  click('开启推送')
  expect(enablePush).toHaveBeenCalledWith(snapshot.public_key)
  fireEvent.click(await screen.findByRole('button', { name: '发送测试通知' }))
  await screen.findByText('已提交测试，请检查系统通知。')
  expect(testPush).toHaveBeenCalledOnce()
  click('关闭本机推送')
  await screen.findByText('开启推送')
  expect(disablePush).toHaveBeenCalledOnce()
  fireEvent.click(screen.getByRole('switch', { name: '启用免打扰' }))
  fireEvent.change(screen.getByLabelText('开始时间'), { target: { value: '21:30' } })
  click('保存免打扰设置')
  await post('quiet', { enabled: true, start: '21:30', end: '07:00' })
})

it('validates JSON and asks for explicit consent before creating shared memory', async () => {
  mount('#personal-hub')
  fireEvent.click(await screen.findByRole('button', { name: '共享记忆' }))
  click('新建共享记忆')
  fireEvent.change(screen.getByLabelText('标题'), { target: { value: '饮食偏好' } })
  const fields = screen.getByLabelText('结构化字段（JSON 对象）')
  fireEvent.change(fields, { target: { value: '[]' } })
  click('保存并共享')
  expect(screen.getByRole('alert').textContent).toContain('必须是 JSON 对象')
  fireEvent.change(fields, { target: { value: '{"食物":"素食"}' } })
  click('保存并共享')
  expect(api.mock.calls.some(([req]) => req.method === 'POST')).toBe(false)
  click('确认共享')
  await post('records', {
    profile: 'default',
    shared: true,
    kind: 'memory',
    title: '饮食偏好',
    body: '',
    fields: { 食物: '素食' }
  })
})

it('scopes private reads, edits and confirmed deletes to the selected owner', async () => {
  mount('#personal-hub')
  fireEvent.click(await screen.findByRole('button', { name: '业务记录' }))
  await screen.findByText('暂无业务记录')
  fireEvent.keyDown(screen.getByRole('combobox', { name: '所属助手' }), { key: 'Enter' })
  fireEvent.click(await screen.findByRole('option', { name: 'study' }))
  await screen.findByText('选课清单')
  expect(api).toHaveBeenCalledWith({
    connectionId: 'local',
    path: '/api/personal/records?profile=study&shared=false&q='
  })
  click('编辑')
  fireEvent.change(screen.getByLabelText('内容'), { target: { value: '物理、数学' } })
  click('保存私有记录')
  await post('records', {
    profile: 'study',
    shared: false,
    kind: 'note',
    title: '选课清单',
    id: 'r1',
    body: '物理、数学',
    fields: { 进度: 1 }
  })
  fireEvent.click(await screen.findByRole('button', { name: '删除' }))
  expect(api.mock.calls.some(([req]) => req.path.endsWith('/delete-record'))).toBe(false)
  click('确认删除')
  await post('delete-record', { profile: 'study', shared: false, id: 'r1' })
})
