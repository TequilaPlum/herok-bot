import { useState } from 'react'
import { act, Form, localTime, name, split, useData, type ViewProps } from '../../components/common'
import { category } from '../../hermes-client/schemas'
import type { Client } from '../../hermes-client/rest'

type Core = Awaited<ReturnType<Client['core']>>
const categories = {
  identity: '身份',
  schedule: '时间安排',
  health: '健康',
  goal: '目标',
  preference: '偏好',
  constraint: '限制'
}
function Shared({ client }: { client: Client }) {
  const core = useData(client.core)
  const [fact, edit] = useState<Core['facts'][number]>()
  const [event, select] = useState<Core['events'][number]>()
  return (
    <>
      <section>
        <h2>共享核心 · 事实</h2>
        {core?.facts.map((f) => (
          <article key={f.id}>
            <div>
              <strong>{f.title}</strong>{' '}
              <small>
                {categories[f.category]}　{f.allowed_bots.join('、') || '全体'}
              </small>
              <p>{f.content}</p>
            </div>
            <button onClick={() => edit(f)}>编辑</button>
            <button onClick={() => act(client.remove('facts', f.id))}>撤销</button>
          </article>
        ))}
        <Form
          key={'fact' + fact?.id}
          reset
          onSave={async (r) => {
            await client.saveFact({
              id: fact?.id,
              category: r('category'),
              title: r('title'),
              content: r('content'),
              tags: fact?.tags || [],
              allowed_bots: split(r('scope'))
            })
            edit(undefined)
          }}
        >
          <div className="fields">
            <select aria-label="类别" name="category" defaultValue={fact?.category || 'goal'}>
              {category.options.map((c) => (
                <option key={c} value={c}>
                  {categories[c]}
                </option>
              ))}
            </select>
            <input name="title" required placeholder="事实标题" defaultValue={fact?.title} />
            <input name="scope" placeholder="助理标识，留空共享给全体" defaultValue={fact?.allowed_bots.join(', ')} />
          </div>
          <input name="content" required placeholder="事实内容" defaultValue={fact?.content} />
          <div className="row">
            <button>{fact ? '保存事实' : '添加事实'}</button>
            {fact && (
              <button type="button" onClick={() => edit(undefined)}>
                取消
              </button>
            )}
          </div>
        </Form>
      </section>
      <section>
        <h2>重要日程</h2>
        {core?.events.map((e) => (
          <article key={e.id}>
            <div>
              <time>{new Date(e.event_time).toLocaleString()}</time>
              <strong>{e.title}</strong>
              <p>{e.summary}</p>
            </div>
            <button onClick={() => select(e)}>编辑</button>
            <button onClick={() => act(client.remove('events', e.id))}>撤销</button>
          </article>
        ))}
        <Form
          key={'event' + event?.id}
          reset
          onSave={async (r) => {
            await client.saveEvent({
              id: event?.id,
              title: r('title'),
              event_time: new Date(r('time')).toISOString(),
              summary: r('summary'),
              tags: event?.tags || [],
              importance: event?.importance || 'normal'
            })
            select(undefined)
          }}
        >
          <div className="fields">
            <input name="title" placeholder="日程名称" required defaultValue={event?.title} />
            <input
              name="time"
              type="datetime-local"
              required
              aria-label="日程时间"
              defaultValue={localTime(event?.event_time)}
            />
          </div>
          <input name="summary" placeholder="日程备注" defaultValue={event?.summary} />
          <div className="row">
            <button>{event ? '保存日程' : '添加日程'}</button>
            {event && (
              <button type="button" onClick={() => select(undefined)}>
                取消
              </button>
            )}
          </div>
        </Form>
      </section>
    </>
  )
}
function Team({ client, bots }: ViewProps) {
  const feed = useData(client.feed, 15000)
  return (
    <section>
      <h2>团队动态</h2>
      <Form
        reset
        onSave={(r) => client.publish({ topic: r('topic'), summary: r('summary'), target_bots: [r('target')] })}
      >
        <div className="fields">
          <input name="topic" placeholder="动态主题" required />
          <select aria-label="同步给" name="target">
            <option value="*">全部助理</option>
            {bots.map((b) => (
              <option key={b.slug} value={b.slug}>
                {name(b)}
              </option>
            ))}
          </select>
        </div>
        <input name="summary" required placeholder="同步摘要" />
        <button>发布动态</button>
      </Form>
      {feed?.map((e) => (
        <article key={e.id} data-testid="team-event">
          <div>
            <strong>{e.topic}</strong>{' '}
            <small>
              {e.source_bot} → {[...e.target_bots, ...e.target_tags].join('、')}
            </small>
            <p>{e.summary}</p>
          </div>
          {e.revoked_at ? <small>已撤回</small> : <button onClick={() => act(client.revoke(e.id))}>撤回</button>}
        </article>
      ))}
    </section>
  )
}
function Private({ client, bot }: ViewProps) {
  const data = useData(client.privateData)
  const [temporary, set] = useState(false)
  return (
    <section data-testid="private">
      <h2>{name(bot)}的私有记忆</h2>
      {data?.facts.length === 0 && <p>暂无私有记忆</p>}
      {data?.facts.map((f) => (
        <article key={f.id}>
          <div>
            <strong>{f.topic_key}</strong>{' '}
            <small>
              {f.tier} {localTime(f.expires_at)}
            </small>
            <p>{f.content}</p>
          </div>
          <button
            onClick={() => {
              if (confirm('遗忘后无法通过历史版本恢复，确认遗忘？')) act(client.forget(f.id))
            }}
          >
            遗忘
          </button>
        </article>
      ))}
      <Form
        reset
        onSave={async (r) => {
          await client.remember({
            topic_key: r('topic'),
            content: r('content'),
            tier: temporary ? 'P2' : 'P1',
            expires_at: temporary ? new Date(r('expiry')).toISOString() : null
          })
          set(false)
        }}
      >
        <div className="fields">
          <input name="topic" required placeholder="记忆主题" />
          <select aria-label="保留期限" value={temporary ? 'P2' : 'P1'} onChange={(e) => set(e.target.value === 'P2')}>
            <option value="P1">P1 长期</option>
            <option value="P2">P2 临时</option>
          </select>
          {temporary && <input type="datetime-local" aria-label="到期时间" required name="expiry" />}
        </div>
        <input name="content" required placeholder="记忆内容" />
        <button>添加记忆</button>
      </Form>
      {!!data?.versions.length && (
        <Form onSave={(r) => client.rollback(Number(r('version')))}>
          <div className="row">
            <select aria-label="历史版本" name="version">
              {data.versions.map((v) => (
                <option key={v.version} value={v.version}>
                  版本 {v.version}　{new Date(v.created_at).toLocaleString()}
                </option>
              ))}
            </select>
            <button>回滚版本</button>
          </div>
        </Form>
      )}
    </section>
  )
}
function DistillBar({ client, bot }: ViewProps) {
  const data = useData(client.distillStatus, 30000)
  const result = data?.find((entry) => entry.bot_slug === bot.slug)
  const [busy, setBusy] = useState(false)
  const state = result?.last_status
  const label = state ? { ok: '已完成', skipped: '无新增', error: '失败，稍后重试' }[state] : '尚未运行'
  const time = localTime(result?.last_run_at).slice(5).replace('T', ' ')
  function run() {
    if (busy) return
    setBusy(true)
    act(client.distill().finally(() => setBusy(false)))
  }
  return (
    <div className="distill">
      <span role="status" data-status={state} title={result?.last_summary}>
        自动提炼 · {busy ? '提炼中…' : data ? label + ' ' + time : '读取中…'}
      </span>
      <button disabled={busy} onClick={run}>立即提炼</button>
    </div>
  )
}

export function Memory(props: ViewProps) {
  return (
    <div className="page memory">
      <DistillBar key={props.bot.slug} {...props} />
      <Shared client={props.client} />
      <Team {...props} />
      <Private {...props} />
    </div>
  )
}
