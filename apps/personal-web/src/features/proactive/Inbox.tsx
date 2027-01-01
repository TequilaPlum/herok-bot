import { useState } from 'react'
import { act, Form, localTime, name, useData, type ViewProps } from '../../components/common'
import { BotAvatar } from '../../components/BotAvatar'
import { Markdown } from '../chat/Markdown'
import { type Client } from '../../hermes-client/rest'

const labels = {
  connectors: '信息源',
  cron: '定时任务',
  inbox: '收件箱',
  push: '推送',
  review: '复查',
  event_bus: '团队动态',
  distiller: '自动提炼',
  studio: '工作室'
}
export function Health({ client, detailed = false }: { client: Client; detailed?: boolean }) {
  const lamps = useData(client.lamps, 15000)
  return (
    <div className={detailed ? 'lamps grouped' : 'row lamps'}>
      {lamps &&
        Object.entries(lamps).map(([key, lamp]) => (
          <span key={key} data-lamp={key} data-status={lamp.status} title={lamp.message}>
            {labels[key as keyof typeof labels]}
            {detailed && <small>{lamp.message}</small>}
          </span>
        ))}
    </div>
  )
}
export function QuietHours({ client }: { client: Client }) {
  const prefs = useData(client.preferences)
  return (
    <>
      <section>
        <h2>免打扰</h2>
        {prefs && (
          <Form
            key={JSON.stringify(prefs)}
            onSave={(r) =>
              client.configure({
                start_hour: Number(r('start')),
                end_hour: Number(r('end')),
                timezone: r('timezone'),
                snooze_until: r('until') ? new Date(r('until')).toISOString() : null
              })
            }
          >
            <div className="fields">
              <label>
                开始小时
                <input type="number" name="start" min={0} max={23} required defaultValue={prefs.start_hour} />
              </label>
              <label>
                结束小时
                <input type="number" name="end" min={0} max={23} required defaultValue={prefs.end_hour} />
              </label>
              <label>
                时区
                <input name="timezone" required defaultValue={prefs.timezone} />
              </label>
              <label>
                暂停至本地时间
                <input name="until" type="datetime-local" defaultValue={localTime(prefs.snooze_until)} />
              </label>
            </div>
            <button>保存偏好</button>
          </Form>
        )}
      </section>
    </>
  )
}
function vapidKeyBytes(base64Url: string) {
  const padded = base64Url.replaceAll('-', '+').replaceAll('_', '/') + '='.repeat((4 - (base64Url.length % 4)) % 4)
  return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0))
}
export function Push({ client }: { client: Client }) {
  const status = useData(client.push)
  const [result, set] = useState('')
  async function register(enable: boolean) {
    if (!('serviceWorker' in navigator && 'PushManager' in window))
      throw Error('浏览器不支持推送，请检查 HTTPS 或安装到主屏幕')
    if (enable && (await Notification.requestPermission()) !== 'granted') throw Error('请在浏览器设置中允许通知')
    const { pushManager } = await navigator.serviceWorker.ready
    const current = await pushManager.getSubscription()
    if (enable && status) {
      const subscription =
        current ||
        (await pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: vapidKeyBytes(status.public_key)
        }))
      await client.subscribe(subscription)
      set('当前设备已订阅')
    } else if (current) {
      await client.unsubscribe(current.endpoint)
      await current.unsubscribe()
      set('当前设备已取消订阅')
    } else set('此设备没有订阅')
  }
  async function test() {
    const response = await client.testPush()
    set(
      response.status === 'no_subscriptions'
        ? '没有可用订阅，请先订阅推送'
        : `推送服务已接受 ${response.delivered} 条，失败 ${response.failed} 条`
    )
  }
  return (
    <section>
      <h2>浏览器推送</h2>
      {status && (
        <p>
          VAPID {status.configured ? '已配置' : '未配置'}，共 {status.subscriptions} 个订阅
        </p>
      )}
      <div className="row">
        <button disabled={!status?.configured} onClick={() => act(register(true))}>
          订阅推送
        </button>
        <button onClick={() => act(register(false))}>取消订阅</button>
        <button onClick={() => act(test())}>测试推送</button>
      </div>
      <output>{result}</output>
    </section>
  )
}
export function Inbox({ client, bots }: ViewProps) {
  const inbox = useData(client.inbox, 15000)
  const [unread, filter] = useState(false)
  const items = inbox?.filter((i) => !unread || !i.read_at)
  const [route, set] = useState('')
  const botName = (slug: string) => {
    const found = bots.find((b) => b.slug === slug)
    return found ? name(found) : slug
  }
  return (
    <div className="page">
      <Health client={client} />
      <div className="row">
        <button aria-pressed={!unread} onClick={() => filter(false)}>
          全部
        </button>
        <button aria-pressed={unread} onClick={() => filter(true)}>
          未读
        </button>
      </div>
      {items?.length === 0 && <p>暂无通知</p>}
      {items?.map((i) => (
        <article key={i.id} className="inbox-card" data-route={i.route}>
          <div className="inbox-head">
            <small className="inbox-meta">
              <BotAvatar slug={i.bot} size={18} />
              <span>{i.route === 'urgent' ? '紧急' : '收件箱'}</span>
              <span>{botName(i.bot)}</span>
              <span>{new Date(i.created_at).toLocaleString()}</span>
            </small>
            <div className="inbox-actions">
              {!i.read_at ? (
                <button onClick={() => act(client.mark(i.id, 'read'))}>标为已读</button>
              ) : (
                <small>已读</small>
              )}
              <button onClick={() => act(client.mark(i.id, 'dismiss'))}>忽略</button>
            </div>
          </div>
          <strong className="inbox-title">{i.title}</strong>
          <div className="inbox-body">
            <Markdown text={i.body} profile={i.bot} />
          </div>
        </article>
      ))}
      <details>
        <summary>测试消息分流</summary>
        <Form
          onSave={async (r) => {
            const d = await client.evaluate(r('title'), r('body'))
            set(
              { urgent: '紧急', inbox: '进入收件箱', suppressed: '已静默' }[d.route] +
                (d.reason === 'imminent_event' ? '，关联近期日程' : '')
            )
          }}
        >
          <input name="title" placeholder="信号标题" required />
          <input name="body" placeholder="信号内容" required />
          <div className="row">
            <button>执行分流</button>
            <output>{route}</output>
          </div>
        </Form>
      </details>
    </div>
  )
}
