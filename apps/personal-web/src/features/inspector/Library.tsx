import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { ChevronLeft, FilePlay, FileText, Folder, Image as ImageIcon } from 'lucide-react'
import { useData, type ViewProps } from '../../components/common'
import { SearchBox, useGateway } from '../../components/controls'
import { displayText } from '../../state/displayText'
import { chatFor } from '../../state/chatSnapshots'
import { openPreview } from '../../state/preview'
import { FileCard, media } from '../chat/Files'
import { Preview } from '../proactive/Sources'

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`
}

export function Library({ bot, client }: ViewProps) {
  const gateway = useGateway(bot.slug)
  const chat = chatFor(bot.slug)
  const { conversation, messages, busy } = useSyncExternalStore(chat.subscribe, chat.read)
  const [files, setFiles] = useState<string[]>([])
  const [query, search] = useState('')
  const [dir, setDir] = useState('')
  const [failed, warn] = useState(false)
  const cache = useData(client.mediaCache)
  const tree = useData(
    useCallback(() => client.fileTree(dir, query.trim()), [client, dir, query])
  )

  useEffect(() => {
    setDir('')
  }, [bot.slug])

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
  const entries = tree?.entries || []

  return (
    <div className="library">
      <SearchBox value={query} change={search} placeholder="搜索文件与工作区" />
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
      {(entries.length > 0 || dir) && (
        <>
          <h3>工作区文件</h3>
          <div className="grouped workspace-files" data-testid="workspace-files">
            {dir && !query.trim() && (
              <div className="workspace-crumb">
                <button className="plain" onClick={() => setDir(tree?.parent || '')}>
                  <ChevronLeft size={14} /> 返回上级
                </button>
                <span title={dir}>{dir}</span>
              </div>
            )}
            {entries.map((entry) => (
              <button
                key={entry.path}
                className="workspace-row"
                onClick={() => (entry.kind === 'dir' ? setDir(entry.rel_path) : openPreview(bot.slug, entry.path))}
              >
                {entry.kind === 'dir' ? (
                  <Folder size={16} />
                ) : entry.preview_kind === 'image' ? (
                  <ImageIcon size={16} />
                ) : (
                  <FileText size={16} />
                )}
                <span className="stack">
                  <strong>{entry.name}</strong>
                  <small>{entry.kind === 'dir' ? '目录' : `${entry.rel_path} · ${formatSize(entry.size)}`}</small>
                </span>
              </button>
            ))}
            {!entries.length && <p className="hint">此目录暂无文件</p>}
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
      {!tokens.length && !entries.length && !dir && items?.length === 0 && (
        <p className="hint">{query ? '没有匹配的结果' : '暂无文件和缓存'}</p>
      )}
    </div>
  )
}
