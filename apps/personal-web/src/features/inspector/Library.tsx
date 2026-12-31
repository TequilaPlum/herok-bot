import { useEffect, useState, useSyncExternalStore } from 'react'
import { FilePlay } from 'lucide-react'
import { useData, type ViewProps } from '../../components/common'
import { SearchBox, useGateway } from '../../components/controls'
import { displayText } from '../../state/displayText'
import { chatFor } from '../../state/chatSnapshots'
import { FileCard, media } from '../chat/Files'
import { Preview } from '../proactive/Sources'

export function Library({ bot, client }: ViewProps) {
  const gateway = useGateway(bot.slug)
  const chat = chatFor(bot.slug)
  const { conversation, messages, busy } = useSyncExternalStore(chat.subscribe, chat.read)
  const [files, setFiles] = useState<string[]>([])
  const [query, search] = useState('')
  const [failed, warn] = useState(false)
  const cache = useData(client.mediaCache)
  useEffect(() => {
    if (!gateway || !conversation || busy) return
    let cancelled = false
    async function scan() {
      if (!gateway) return
      const found = new Set<string>()
      let cursor: string | undefined
      do {
        const page = await gateway.transcript(conversation, 250, cursor)
        if (cancelled) return
        if (page.reset) found.clear()
        for (const row of page.rows) {
          const text = displayText(row)
          for (const token of text.match(media) || []) found.add(token)
        }
        cursor = page.next_cursor ?? undefined
      } while (cursor)
      setFiles([...found])
    }
    warn(false)
    void scan().catch(() => {
      if (!cancelled) warn(true)
    })
    return () => {
      cancelled = true
    }
  }, [gateway, conversation, busy])
  const matches = (s: string) => s.toLowerCase().includes(query.trim().toLowerCase())
  const tokens = Array.from(new Set([...files, ...messages.flatMap((m) => m.text.match(media) || [])]))
    .reverse()
    .filter(matches)
  const items = cache?.filter((c) => matches(c.title + ' ' + c.author + ' ' + c.platform))
  return (
    <div className="library">
      <SearchBox value={query} change={search} />
      {failed && <p className="hint">较早的文件暂时无法加载</p>}
      {!!tokens.length && (
        <>
          <h3>对话文件</h3>
          <div className="grouped">
            {tokens.map((token) => (
              <FileCard key={token} token={token} profile={bot.slug} />
            ))}
          </div>
        </>
      )}
      {!!items?.length && (
        <>
          <h3>信息源缓存</h3>
          <div className="grouped">
            {items.map((c) => (
              <details key={c.canonical_url}>
                <summary>
                  <FilePlay size={17} />
                  <span className="stack">
                    <strong>{c.title || c.author}</strong>
                    <small>
                      {c.author} · {c.platform}
                    </small>
                  </span>
                </summary>
                <Preview item={c} />
              </details>
            ))}
          </div>
        </>
      )}
      {!tokens.length && items?.length === 0 && <p className="hint">{query ? '没有匹配的结果' : '暂无文件和缓存'}</p>}
    </div>
  )
}
