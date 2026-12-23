import { browserApi, type BrowserBootstrap, browserBootstrap, endpointUrl } from '@/lib/browser-transport'
import { hasBrowserHostBootstrap } from '@/lib/platform'

type PushStatus = 'unsupported' | 'denied' | 'off' | 'on'
const HUB_MESSAGE = 'hermes:personal-hub'
const WORKER = '/notification-worker.js'

// A warm click must also work after the user dismissed the hub without changing the hash.
if (typeof window !== 'undefined' && hasBrowserHostBootstrap() && navigator.serviceWorker) {
  navigator.serviceWorker.addEventListener('message', event => {
    if (event.data?.type !== HUB_MESSAGE) {
      return
    }

    const host = browserBootstrap()
    const source = event.source
    if (!host || !source || !('scriptURL' in source) || source.scriptURL !== endpointUrl(WORKER, host.basePath).href) {
      return
    }

    if (window.location.hash === '#personal-hub') {
      window.dispatchEvent(new CustomEvent(HUB_MESSAGE))
    } else {
      window.location.hash = 'personal-hub'
    }
    event.ports[0]?.postMessage(true)
  })
}

function pushHost(): BrowserBootstrap | null {
  if (
    typeof window === 'undefined' ||
    !window.isSecureContext ||
    !navigator.serviceWorker ||
    typeof Notification === 'undefined' ||
    typeof PushManager === 'undefined'
  ) {
    return null
  }

  // The serving Webapp owns the browser's subscription, never the selected remote gateway.
  return browserBootstrap()
}

function applicationKey(publicKey: string) {
  try {
    const binary = atob(publicKey.replace(/-/g, '+').replace(/_/g, '/'))
    return binary.length === 65 && binary.charCodeAt(0) === 4 ? Uint8Array.from(binary, c => c.charCodeAt(0)) : null
  } catch {
    return null
  }
}

function matchesKey(subscription: PushSubscription, key: Uint8Array): boolean {
  const current = subscription.options?.applicationServerKey
  if (!current) {
    return true // Older Push implementations don't expose the key.
  }

  const bytes = new Uint8Array(current)
  return bytes.length === key.length && bytes.every((byte, index) => byte === key[index])
}

async function currentSubscription(host: BrowserBootstrap): Promise<PushSubscription | null> {
  const scope = endpointUrl('/', host.basePath).href
  const registration = await navigator.serviceWorker.getRegistration(scope)
  // getRegistration can return another application's enclosing scope.
  return registration?.scope === scope ? registration.pushManager.getSubscription() : null
}

async function registerWorker(host: BrowserBootstrap): Promise<ServiceWorkerRegistration> {
  const scope = `${host.basePath}/`
  const registration = await navigator.serviceWorker.register(`${host.basePath}${WORKER}`, { scope })
  // Wait on this registration, not serviceWorker.ready (which may name a parent scope or never settle).
  const worker = registration.installing ?? registration.waiting ?? registration.active
  if (!worker) {
    throw new Error('通知服务未安装')
  }
  if (worker.state !== 'activated') {
    await new Promise<void>((resolve, reject) => {
      const finish = () => {
        clearTimeout(timer)
        worker.removeEventListener('statechange', changed)
        if (worker.state === 'activated') {
          resolve()
        } else {
          reject(new Error('通知服务未能启动，请重试'))
        }
      }
      const changed = () => {
        if (worker.state === 'activated' || worker.state === 'redundant') {
          finish()
        }
      }
      const timer = setTimeout(finish, 15000)
      worker.addEventListener('statechange', changed)
      changed()
    })
  }

  return registration
}

async function persisted(host: BrowserBootstrap, endpoint: string): Promise<boolean> {
  const result = await browserApi<{ subscribed: boolean }>(host, {
    body: { endpoint },
    method: 'POST',
    path: '/api/personal/subscribed'
  })
  return result?.subscribed === true
}

async function send(
  host: BrowserBootstrap,
  action: 'subscribe' | 'test' | 'unsubscribe',
  subscription: PushSubscription
) {
  const { endpoint } = subscription
  const keys = action === 'subscribe' ? subscription.toJSON().keys : undefined
  if (action === 'subscribe' && (!keys?.p256dh || !keys.auth)) {
    throw new Error('浏览器未提供订阅密钥')
  }

  const result = await browserApi<{ ok: boolean }>(host, {
    body: keys ? { endpoint, keys: { p256dh: keys.p256dh, auth: keys.auth } } : { endpoint },
    method: 'POST',
    path: `/api/personal/${action}`
  })
  if (result?.ok !== true) {
    throw new Error('服务器未确认推送请求')
  }
}

async function removeSubscription(host: BrowserBootstrap, subscription: PushSubscription): Promise<void> {
  // Even offline, stop delivery locally. Never unregister the shared worker used by chat alerts.
  try {
    await send(host, 'unsubscribe', subscription)
  } finally {
    await subscription.unsubscribe()
  }
}

export async function getPushStatus(publicKey: string): Promise<PushStatus> {
  const host = pushHost()
  const key = applicationKey(publicKey)
  if (!host || !key) {
    return 'unsupported'
  }
  if (Notification.permission !== 'granted') {
    return Notification.permission === 'denied' ? 'denied' : 'off'
  }

  const subscription = await currentSubscription(host)
  return subscription && matchesKey(subscription, key) && (await persisted(host, subscription.endpoint)) ? 'on' : 'off'
}

/** Call directly from the enable button. No async work before the permission prompt. */
export async function enablePush(publicKey: string): Promise<void> {
  const host = pushHost()
  const key = applicationKey(publicKey)
  if (!host || !key) {
    throw new Error('当前环境不支持推送')
  }
  const permission =
    Notification.permission === 'default' ? await Notification.requestPermission() : Notification.permission
  if (permission !== 'granted') {
    throw new Error('未获得通知权限')
  }

  const { pushManager } = await registerWorker(host)
  let current = await pushManager.getSubscription()
  if (current && !matchesKey(current, key)) {
    await removeSubscription(host, current)
    current = null
  }
  const subscription = current ?? (await pushManager.subscribe({ applicationServerKey: key, userVisibleOnly: true }))
  try {
    await send(host, 'subscribe', subscription)
    if (!(await persisted(host, subscription.endpoint))) {
      throw new Error('服务器未保存订阅，请重试')
    }
  } catch (error) {
    // Roll back only a newly created endpoint, not a previously working subscription on a failed refresh.
    if (!current) {
      await Promise.allSettled([send(host, 'unsubscribe', subscription), subscription.unsubscribe()])
    }
    throw error
  }
}

export async function disablePush(): Promise<void> {
  const host = pushHost()
  if (host) {
    const subscription = await currentSubscription(host)
    if (subscription) {
      await removeSubscription(host, subscription)
    }
  }
}

export async function testPush(): Promise<void> {
  const host = pushHost()
  const subscription = host && (await currentSubscription(host))
  if (!host || !subscription || Notification.permission !== 'granted') {
    throw new Error('请先开启推送')
  }
  await send(host, 'test', subscription)
}
