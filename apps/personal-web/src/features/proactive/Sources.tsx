import { useState } from 'react'
import { Form, act, split, useData } from '../../components/common'
import { SourceError, type Client } from '../../hermes-client/rest'
import { platform, type MediaItem } from '../../hermes-client/schemas'

export const names = { x: 'X', reddit: 'Reddit', bilibili: '哔哩哔哩', douyin: '抖音' }

export function Preview({ item }: { item: MediaItem }) {
  return (
    <article className="receipt">
      <div>
        <div className="row">
          <span className="source-badge">{names[item.platform]}</span>
          <small>{item.author}</small>
          {item.from_cache && <small>来自缓存</small>}
        </div>
        <h3>
          <a href={item.canonical_url} target="_blank" rel="noopener noreferrer">
            {item.title} ↗
          </a>
        </h3>
        <p>
          {item.text_or_transcript.slice(0, 600)}
          {item.text_or_transcript.length > 600 && '…'}
        </p>
        {item.top_comments.length > 0 && (
          <>
            <h3>热门评论</h3>
            {item.top_comments.slice(0, 3).map((text, index) => (
              <p key={index}>{text}</p>
            ))}
          </>
        )}
      </div>
    </article>
  )
}

export function Sources({ client, selected }: { client: Client; selected: keyof typeof names }) {
  const subscriptions = useData(client.sources)
  const cache = useData(client.mediaCache)
  const [item, preview] = useState<MediaItem>()
  const [error, warn] = useState('')
  const [result, announce] = useState('')
  return (
    <section className="sources" aria-label="信息源">
      <h3>{names[selected]} · 读取内容</h3>
      <Form
        onSave={async (read) => {
          warn('')
          preview(undefined)
          try {
            preview(await client.fetchMedia(read('url'), !!read('refresh')))
          } catch (e) {
            if (!(e instanceof SourceError)) throw e
            warn(e.message)
          }
        }}
      >
        <input name="url" aria-label="内容链接" placeholder="粘贴帖子或视频链接" required maxLength={4096} />
        <div className="row">
          <button className="primary">读取内容</button>
          <label>
            <input type="checkbox" name="refresh" /> 跳过缓存
          </label>
        </div>
      </Form>
      {error && <p role="alert">{error}</p>}
      {item && <Preview item={item} />}
      <div className="row">
        <strong>当前助理的订阅</strong>
        {!!subscriptions?.length && (
          <Form
            onSave={async () => {
              const report = await client.pollSources()
              announce(`检查 ${report.checked} 个，新增 ${report.new_items} 条，失败 ${report.errors.length} 个`)
            }}
          >
            <button>检查更新</button>
          </Form>
        )}
        <output>{result}</output>
      </div>
      {subscriptions?.map((s) => (
        <article key={s.id}>
          <div>
            <small>{names[s.platform]}</small>
            <strong>{s.label}</strong>
            <p>{[s.target === s.label ? '' : s.target, ...s.tags].filter(Boolean).join(' · ')}</p>
            {s.last_error_action && (
              <span className="source-badge" role="alert">
                {s.last_error_action}
              </span>
            )}
            {s.last_checked_at && <small>上次检查 {new Date(s.last_checked_at).toLocaleString()}</small>}
          </div>
          <button onClick={() => act(client.deleteSource(s.id))} aria-label={`删除订阅 ${s.label}`}>
            删除
          </button>
        </article>
      ))}
      <details>
        <summary>添加订阅</summary>
        <Form
          reset
          onSave={(read) =>
            client.addSource({
              platform: platform.parse(read('platform')),
              target: read('target'),
              label: read('label'),
              tags: split(read('tags'))
            })
          }
        >
          <label>
            平台
            <select name="platform" defaultValue={selected} required>
              {platform.options.map((id) => (
                <option key={id} value={id}>
                  {names[id]}
                </option>
              ))}
            </select>
          </label>
          <label>
            订阅目标
            <input name="target" required maxLength={512} />
          </label>
          <div className="fields">
            <label>
              名称
              <input name="label" maxLength={128} placeholder="选填" />
            </label>
            <label>
              标签
              <input name="tags" placeholder="用逗号分隔" />
            </label>
          </div>
          <button>保存订阅</button>
        </Form>
      </details>
      <details>
        <summary>近期缓存（{cache?.length ?? 0}）</summary>
        {cache?.map((c) => (
          <article key={c.canonical_url}>
            <div>
              <small>
                {names[c.platform]} · {new Date(c.fetched_at).toLocaleString()}
              </small>
              <p>{c.title}</p>
            </div>
            <button
              onClick={(e) => {
                warn('')
                preview(c)
                e.currentTarget.closest('section')?.scrollIntoView()
              }}
            >
              预览
            </button>
          </article>
        ))}
      </details>
    </section>
  )
}
