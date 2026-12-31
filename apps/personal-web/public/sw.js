self.addEventListener('push', event => {
  let data = {}
  try {
    data = event.data?.json() || {}
  } catch {
    data = { body: event.data?.text() || '' }
  }
  event.waitUntil(
    self.registration.showNotification(data.title || 'Hermes', {
      body: data.body || '有新消息',
      icon: '/icon.svg',
      tag: data.id ? 'item-' + data.id : undefined
    })
  )
})
self.addEventListener('notificationclick', event => {
  event.notification.close()
  event.waitUntil(
    (async () => {
      const url = new URL('/#inbox', self.location.origin)
      const tabs = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      const tab = tabs.find(client => new URL(client.url).pathname === '/')
      if (!tab) return self.clients.openWindow(url.href)
      tab.postMessage('inbox')
      return tab.focus()
    })()
  )
})
