import { useEffect, useState } from 'react'
import { ArrowUpRight, Music2, TvMinimalPlay } from 'lucide-react'
import { useData, type ViewProps } from '../../components/common'
import { Modal, SearchBox, useGateway } from '../../components/controls'
import { BotAvatar } from '../../components/BotAvatar'
import type { Connector } from '../../hermes-client/schemas'
import { names, Sources } from './Sources'

type Platform = keyof typeof names
function SourceIcon({ id }: { id: Platform }) {
  const icons = {
    x: (
      <svg width="21" height="21" viewBox="0 0 24 24" fill="currentColor">
        <path d="M2 2h6.3l5.1 7.2L19.6 2h2.1l-7.4 8.5L22 22h-6.2l-5.6-8.1L3.3 22H1.2l8-9.4L2 2Zm3 1.6 11.7 16.8h2.4L7.4 3.6Z" />
      </svg>
    ),
    bilibili: <TvMinimalPlay size={23} />,
    douyin: <Music2 size={23} />,
    reddit: (
      <svg width="26" height="26" viewBox="0 0 28 28" fill="currentColor">
        <path d="M14 12l2-8 6 1" stroke="currentColor" strokeWidth="1.6" fill="none" />
        <circle cx="23" cy="5" r="2.3" />
        <circle cx="4" cy="14" r="3" />
        <circle cx="24" cy="14" r="3" />
        <ellipse cx="14" cy="17" rx="11" ry="8" />
        <g fill="#ff4500">
          <circle cx="10" cy="16" r="1.7" />
          <circle cx="18" cy="16" r="1.7" />
        </g>
        <path d="M10 20Q14 23 18 20" stroke="#ff4500" strokeWidth="1.5" fill="none" />
      </svg>
    )
  }
  return (
    <span className={'app-icon ' + id} aria-hidden="true">
      {icons[id]}
    </span>
  )
}
interface ConnectProps extends ViewProps {
  close: () => void
  studio: () => void
}
export function ConnectApps({ bot, client, close, studio }: ConnectProps) {
  const gateway = useGateway(bot.slug)
  const platforms = useData(client.platforms)
  const [query, search] = useState('')
  const [category, filter] = useState('全部')
  const [selected, select] = useState<Platform>()
  const [catalog, setCatalog] = useState<Connector[]>()
  const [connected, setConnected] = useState<Set<string>>()
  const [hint, warn] = useState('')
  const [pending, start] = useState('')
  const [link, setLink] = useState('')
  useEffect(() => {
    if (!gateway) {
      setConnected(undefined)
      setCatalog(undefined)
      return
    }
    let cancelled = false
    gateway.catalog().then(
      (result) => {
        if (!cancelled) setCatalog(result.connectors)
      },
      () => {
        if (!cancelled) setCatalog([])
      }
    )
    const load = () =>
      gateway.accounts().then(
        (result) => {
          if (cancelled) return
          const ids = result.accounts
            .filter((a) => a.active && !a.disabled && a.status === 'active')
            .map((a) => a.connector)
          setConnected(new Set(ids))
        },
        () => {
          if (!cancelled) setConnected(undefined)
        }
      )
    void load()
    window.addEventListener('focus', load)
    return () => {
      cancelled = true
      window.removeEventListener('focus', load)
    }
  }, [gateway])
  async function connect(slug: string) {
    if (!gateway || pending) return
    start(slug)
    warn('')
    setLink('')
    try {
      const result = await gateway.connect(slug)
      const target = result.targets.find((t) => t.name === slug && t.kind === 'connector')
      if (target?.connect_url) {
        setLink(target.connect_url)
        window.open(target.connect_url, '_blank', 'noopener,noreferrer')
      } else if (target?.state === 'connected') {
        setConnected((old) => new Set(old).add(slug))
      } else warn(target?.detail || '授权链接暂未就绪，请稍后重试。')
    } catch {
      warn('无法发起授权，请检查网关的官方连接器配置。')
    } finally {
      start('')
    }
  }
  const matches = (text: string) => text.toLowerCase().includes(query.toLowerCase().trim())
  const apps = catalog?.filter((c) => matches([c.name, c.slug, c.description].join(' ')))
  const sources = platforms?.filter((p) => matches(p.description + ' ' + p.platform))
  return (
    <Modal
      title="连接应用"
      variant="apps"
      close={close}
      extra={<span className="count">{connected ? '已连接 ' + connected.size + ' 个' : '连接状态不可用'}</span>}
    >
      <div className="page">
        <div className="search-row">
          <SearchBox
            value={query}
            change={(v) => {
              search(v)
              select(undefined)
            }}
            placeholder="在应用和信息源中搜索"
          />
          <button onClick={studio}>
            <BotAvatar slug="default" size={18} />
            Bot 模板
            <ArrowUpRight size={15} />
          </button>
        </div>
        <div className="row filters">
          {['全部', '官方连接器', '自媒体信息源'].map((c) => (
            <button key={c} aria-pressed={category === c} onClick={() => filter(c)}>
              {c}
            </button>
          ))}
        </div>
        {category !== '自媒体信息源' && (
          <section aria-label="官方连接器">
            <h3>官方连接器</h3>
            {!catalog ? (
              <p>{gateway ? '正在载入应用…' : '正在连接网关…'}</p>
            ) : !catalog.length ? (
              <p>当前环境暂无可用的官方连接器。</p>
            ) : !apps?.length ? (
              <p>没有匹配的应用</p>
            ) : (
              <div className="app-grid">
                {apps.map((c) => {
                  const active = connected?.has(c.slug)
                  return (
                    <div key={c.slug} className="app-row">
                      <span className="app-icon">
                        {c.logo_url?.startsWith('https://') ? (
                          <img src={c.logo_url} alt="" referrerPolicy="no-referrer" />
                        ) : (
                          c.name.slice(0, 1)
                        )}
                      </span>
                      <span className="stack">
                        <strong>{c.name}</strong>
                        <small title={c.description}>{c.description}</small>
                      </span>
                      <button disabled={!!active || !!pending || !connected} onClick={() => void connect(c.slug)}>
                        {active ? '已连接' : pending === c.slug ? '连接中…' : '连接'}
                      </button>
                    </div>
                  )
                })}
              </div>
            )}
            {hint && <p role="status">{hint}</p>}
            {link && (
              <a className="oauth" href={link} target="_blank" rel="noopener noreferrer">
                继续在新窗口授权 ↗
              </a>
            )}
          </section>
        )}
        {category !== '官方连接器' && (
          <section aria-label="自媒体信息源">
            <h3>自媒体信息源</h3>
            <div className="app-grid">
              {sources?.map(({ platform: id, description }) => (
                <div key={id} className="app-row" data-platform={id}>
                  <SourceIcon id={id} />
                  <span className="stack">
                    <strong>{names[id]}</strong>
                    <small title={description}>{description.split(' · ').at(-1)}</small>
                  </span>
                  <button
                    aria-label={'管理 ' + names[id]}
                    aria-expanded={selected === id}
                    onClick={() => select(selected === id ? undefined : id)}
                  >
                    {selected === id ? '收起' : '管理'}
                  </button>
                </div>
              ))}
            </div>
            {sources?.length === 0 && <p>没有匹配的信息源</p>}
            {selected && <Sources key={selected} client={client} selected={selected} />}
          </section>
        )}
      </div>
    </Modal>
  )
}
