// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'

import { clearWebappSession, seedWebappSession } from '@/test/webapp-session'

const scope = `${window.location.origin}/hermes/`
const endpoint = 'https://push.example/device'
const keys = { auth: 'auth', p256dh: 'public' }
const key = new Uint8Array(65).fill(255)
key[0] = 4
const publicKey = btoa(String.fromCharCode(...key))
  .replaceAll('/', '_')
  .replace(/=+$/, '')

async function setup(permission: NotificationPermission = 'granted') {
  vi.stubGlobal('__HERMES_BASE_PATH__', '/hermes/')
  vi.stubGlobal('isSecureContext', true)
  vi.stubGlobal('PushManager', class {})
  seedWebappSession('launch-grant')
  const notification = { permission, requestPermission: vi.fn(async () => (notification.permission = 'granted')) }
  vi.stubGlobal('Notification', notification)
  const subscription = {
    endpoint,
    options: { applicationServerKey: key.buffer },
    toJSON: () => ({ endpoint, expirationTime: null, keys }),
    unsubscribe: vi.fn(async () => true)
  }
  const pushManager = {
    getSubscription: vi.fn<() => Promise<typeof subscription | null>>().mockResolvedValue(subscription),
    subscribe: vi.fn(async () => subscription)
  }
  const registration = { active: { state: 'activated' }, pushManager, scope, unregister: vi.fn() }
  const serviceWorker = Object.assign(new EventTarget(), {
    getRegistration: vi.fn(async () => registration),
    register: vi.fn(async () => registration)
  })
  Object.defineProperty(navigator, 'serviceWorker', { configurable: true, value: serviceWorker })
  const fetch = vi.fn(async (url: URL, _options: RequestInit) =>
    Response.json(url.pathname.endsWith('/subscribed') ? { subscribed: true } : { ok: true })
  )
  vi.stubGlobal('fetch', fetch)
  vi.resetModules()
  const push = await import('./push')
  return { fetch, notification, push, pushManager, registration, serviceWorker, subscription }
}

afterEach(() => {
  clearWebappSession()
  Reflect.deleteProperty(navigator, 'serviceWorker')
  window.history.replaceState({}, '', '/')
  vi.unstubAllGlobals()
})

describe('personal push', () => {
  it('never prompts on status reads and refuses unavailable, denied or out-of-scope subscriptions', async () => {
    const { fetch, notification, push, registration } = await setup('default')
    expect(await push.getPushStatus('')).toBe('unsupported')
    expect(await push.getPushStatus(publicKey)).toBe('off')
    notification.permission = 'denied'
    expect(await push.getPushStatus(publicKey)).toBe('denied')
    await expect(push.enablePush(publicKey)).rejects.toThrow()
    notification.permission = 'granted'
    registration.scope = `${window.location.origin}/`
    expect(await push.getPushStatus(publicKey)).toBe('off')
    vi.stubGlobal('isSecureContext', false)
    expect(await push.getPushStatus(publicKey)).toBe('unsupported')
    expect(notification.requestPermission).not.toHaveBeenCalled()
    expect(fetch).not.toHaveBeenCalled()
  })

  it('prompts synchronously and verifies the new subscription via the authenticated Webapp, not a remote', async () => {
    const { fetch, notification, push, pushManager, serviceWorker } = await setup('default')
    pushManager.getSubscription.mockResolvedValueOnce(null)
    const enabling = push.enablePush(publicKey)
    expect(notification.requestPermission).toHaveBeenCalledOnce()
    expect(serviceWorker.register).not.toHaveBeenCalled()
    await enabling
    expect(serviceWorker.register).toHaveBeenCalledWith('/hermes/notification-worker.js', { scope: '/hermes/' })
    expect(pushManager.subscribe).toHaveBeenCalledWith({ applicationServerKey: key, userVisibleOnly: true })
    expect(fetch.mock.calls.map(([url, options]) => [url.href, JSON.parse(String(options.body))])).toEqual([
      [`${scope}api/personal/subscribe`, { endpoint, keys }],
      [`${scope}api/personal/subscribed`, { endpoint }]
    ])
    for (const [, options] of fetch.mock.calls) {
      expect(options).toMatchObject({ credentials: 'same-origin', method: 'POST' })
      expect(new Headers(options.headers).get('X-Hermes-Session-Token')).toBe('launch-grant')
    }
  })

  it('waits for an installing worker update before sending anything, and fails if it becomes redundant', async () => {
    const { fetch, push, registration } = await setup()
    const update = Object.assign(new EventTarget(), { state: 'installing' })
    Object.assign(registration, { installing: update })
    const enabling = push.enablePush(publicKey)
    await Promise.resolve()
    expect(fetch).not.toHaveBeenCalled()
    update.state = 'redundant'
    update.dispatchEvent(new Event('statechange'))
    await expect(enabling).rejects.toThrow('通知服务')
    expect(fetch).not.toHaveBeenCalled()
    update.state = 'activating'
    const retry = push.enablePush(publicKey)
    await Promise.resolve()
    update.state = 'activated'
    update.dispatchEvent(new Event('statechange'))
    await retry
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('checks server state and rolls back an unconfirmed new subscription, not the shared worker', async () => {
    const { fetch, push, pushManager, registration, subscription } = await setup()
    fetch.mockResolvedValueOnce(Response.json({ subscribed: false }))
    expect(await push.getPushStatus(publicKey)).toBe('off')
    expect(await push.getPushStatus(publicKey)).toBe('on')
    pushManager.getSubscription.mockResolvedValueOnce(null)
    fetch.mockResolvedValueOnce(Response.json({ ok: true })).mockResolvedValueOnce(Response.json({ subscribed: false }))
    await expect(push.enablePush(publicKey)).rejects.toThrow()
    expect(fetch.mock.calls.at(-1)?.[0].href).toBe(`${scope}api/personal/unsubscribe`)
    expect(subscription.unsubscribe).toHaveBeenCalledOnce()
    expect(registration.unregister).not.toHaveBeenCalled()
  })

  it('preserves an existing subscription on refresh errors and replaces it only when the key changes', async () => {
    const { fetch, push, pushManager, subscription } = await setup()
    fetch.mockResolvedValueOnce(Response.json({ ok: false }))
    await expect(push.enablePush(publicKey)).rejects.toThrow()
    expect(subscription.unsubscribe).not.toHaveBeenCalled()
    expect(pushManager.subscribe).not.toHaveBeenCalled()
    subscription.options.applicationServerKey = new ArrayBuffer(65)
    expect(await push.getPushStatus(publicKey)).toBe('off')
    await push.enablePush(publicKey)
    expect(subscription.unsubscribe).toHaveBeenCalledBefore(pushManager.subscribe)
  })

  it('targets this endpoint for tests and revokes local delivery even if server cleanup fails', async () => {
    const { fetch, push, pushManager, subscription } = await setup()
    await push.testPush()
    fetch.mockResolvedValueOnce(new Response('', { status: 503 }))
    await expect(push.disablePush()).rejects.toThrow()
    expect(subscription.unsubscribe).toHaveBeenCalledOnce()
    pushManager.getSubscription.mockResolvedValue(null)
    await push.disablePush()
    await expect(push.testPush()).rejects.toThrow()
    expect(fetch.mock.calls.map(([url, options]) => [url.href, JSON.parse(String(options.body))])).toEqual([
      [`${scope}api/personal/test`, { endpoint }],
      [`${scope}api/personal/unsubscribe`, { endpoint }]
    ])
  })
})

async function loadWorker() {
  const listeners = new Map<string, (event: unknown) => void>()
  const showNotification = vi.fn(async (_title: string, _options: NotificationOptions) => undefined)
  const clients = { matchAll: vi.fn<() => Promise<unknown[]>>().mockResolvedValue([]), openWindow: vi.fn() }
  vi.stubGlobal('self', {
    addEventListener: (name: string, listener: (event: unknown) => void) => listeners.set(name, listener),
    clients,
    registration: { scope, showNotification }
  })
  const worker = '../../../public/notification-worker.js'
  await import(/* @vite-ignore */ worker)
  async function dispatch(name: string, event: object) {
    const pending: Promise<unknown>[] = []
    listeners.get(name)?.({ ...event, waitUntil: (task: Promise<unknown>) => pending.push(task) })
    await Promise.all(pending)
  }
  return { clients, dispatch, showNotification }
}

it('keeps personal details off the lock screen and opens only the scoped hub on a cold click', async () => {
  vi.resetModules()
  const { clients, dispatch, showNotification } = await loadWorker()
  const payload = {
    body: 'private',
    id: 'secret',
    priority: 'high',
    title: 'secret',
    type: 'personal',
    url: 'https://other.example'
  }
  await dispatch('push', { data: { json: () => payload } })
  const [title, options] = showNotification.mock.calls[0]!
  expect(title).toMatch(/提醒/)
  expect(options.body).toMatch(/查看/)
  expect(JSON.stringify(options)).not.toMatch(/private|secret|other\.example/)
  clients.matchAll.mockResolvedValue([{ url: `${scope}?win=secondary&connectionId=remote` }, { url: `${scope}login` }])
  await dispatch('notificationclick', { notification: { close: vi.fn(), data: options.data } })
  expect(clients.openWindow).toHaveBeenCalledWith(`${scope}#personal-hub`)
})

it('focuses a warm Webapp without reloading it and reopens the hub on repeat clicks', async () => {
  const { serviceWorker } = await setup()
  const { clients, dispatch } = await loadWorker()
  const tab = {
    focus: vi.fn(),
    postMessage(data: unknown, ports: MessagePort[]) {
      const message = Object.assign(new Event('message'), {
        data,
        ports,
        source: { scriptURL: `${scope}notification-worker.js` }
      })
      serviceWorker.dispatchEvent(message)
    },
    url: scope
  }
  clients.matchAll.mockResolvedValue([tab])
  const click = { notification: { close: vi.fn(), data: { type: 'personal' } } }
  await dispatch('notificationclick', click)
  expect(window.location.hash).toBe('#personal-hub')
  const reopen = vi.fn()
  window.addEventListener('hermes:personal-hub', reopen, { once: true })
  await dispatch('notificationclick', click)
  expect(reopen).toHaveBeenCalledOnce()
  expect(tab.focus).toHaveBeenCalledTimes(2)
  expect(clients.openWindow).not.toHaveBeenCalled()
})
