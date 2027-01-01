import { memo, useEffect, useState } from 'react'
import { Copy, Download, FileText, ListTree, LoaderCircle, Maximize2, Minimize2, X } from 'lucide-react'
import { api, fileRawUrl, mediaUrl } from '../../hermes-client/rest'
import type { FilePreviewData } from '../../hermes-client/schemas'
import { report } from '../../components/common'
import { closePreview, usePreview, type PreviewTarget } from '../../state/preview'
import { renderTokens } from '../chat/Markdown'
import { lexToChunks, type ParsedDocument, type WorkerResponse } from './markdownWorker'
import { useOutline } from './useOutline'

let workerInstance: Worker | null | undefined
let workerSeq = 0
const pendingJobs = new Map<number, (doc?: ParsedDocument) => void>()

function getMarkdownWorker(): Worker | null {
  if (workerInstance !== undefined) return workerInstance
  if (typeof Worker === 'undefined') {
    workerInstance = null
    return null
  }
  try {
    const w = new Worker(new URL('./markdownWorker.ts', import.meta.url), { type: 'module' })
    w.onmessage = (event: MessageEvent<WorkerResponse>) => {
      const resolve = pendingJobs.get(event.data.id)
      if (resolve) {
        pendingJobs.delete(event.data.id)
        resolve(event.data)
      }
    }
    w.onerror = () => {
      workerInstance = null
      for (const resolve of pendingJobs.values()) resolve()
      pendingJobs.clear()
    }
    workerInstance = w
  } catch {
    workerInstance = null
  }
  return workerInstance
}

function parseMarkdownAsync(text: string): Promise<ParsedDocument> {
  const worker = getMarkdownWorker()
  if (!worker) return Promise.resolve(lexToChunks(text))
  return new Promise((resolve) => {
    const id = ++workerSeq
    pendingJobs.set(id, (doc) => resolve(doc ?? lexToChunks(text)))
    worker.postMessage({ id, text })
  })
}

function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MiB`
}

const MarkdownChunk = memo(function MarkdownChunk({
  chunk,
  profile,
  basePath
}: {
  chunk: ParsedDocument['chunks'][number]
  profile: string
  basePath: string
}) {
  return <section className="doc-chunk">{renderTokens(chunk, profile, { basePath })}</section>
})

export function FilePreview() {
  const target = usePreview()
  return target && <PreviewPane key={JSON.stringify([target.profile, target.path])} target={target} />
}

function PreviewPane({ target }: { target: PreviewTarget }) {
  const [data, setData] = useState<FilePreviewData | null>(null)
  const [{ chunks, toc }, setDocument] = useState<ParsedDocument>({ chunks: [], toc: [] })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [desktop, setDesktop] = useState(() => matchMedia('(width >= 960px)').matches)
  const [sidebarHidden, setSidebarHidden] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [width, setWidth] = useState(560)
  const [copied, setCopied] = useState(false)
  const sidebar = expanded && desktop
  const tocOpen = sidebar ? !sidebarHidden : drawerOpen
  const { active, tocRef, bodyRef, jump } = useOutline(toc, tocOpen)

  useEffect(() => {
    const query = matchMedia('(width >= 960px)')
    const update = () => {
      setDesktop(query.matches)
      setDrawerOpen(false)
    }
    query.addEventListener('change', update)
    return () => query.removeEventListener('change', update)
  }, [])

  useEffect(() => {
    let cancelled = false
    api(target.profile)
      .filePreview(target.path)
      .then(async (payload) => {
        if (cancelled) return
        setData(payload)
        if (payload.kind === 'markdown') {
          const parsed = await parseMarkdownAsync(payload.content)
          if (!cancelled) setDocument(parsed)
        }
        if (!cancelled) setLoading(false)
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : '无法加载文件预览')
          setLoading(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [target])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || document.querySelector('dialog[open]')) return
      if (drawerOpen) setDrawerOpen(false)
      else closePreview()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [drawerOpen])

  const fileName = data?.name || target.path.split('/').pop() || '文件预览'
  const rawUrl = fileRawUrl(target.profile, data?.path || target.path)

  function startResize(e: React.PointerEvent<HTMLDivElement>) {
    e.preventDefault()
    const startX = e.clientX
    const startWidth = width
    const move = (ev: PointerEvent) => {
      const next = Math.max(360, Math.min(window.innerWidth * 0.78, startWidth + (startX - ev.clientX)))
      setWidth(next)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }

  async function download() {
    const a = document.createElement('a')
    a.href = await mediaUrl(target.profile, data?.path || target.path, 'download').catch(() => rawUrl)
    a.download = fileName
    a.click()
  }

  async function copyContent() {
    if (!data?.content) return
    try {
      await navigator.clipboard.writeText(data.content)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1600)
    } catch {
      report('复制失败，请手动选中复制')
    }
  }

  return (
    <aside
      className={'file-preview' + (expanded ? ' expanded' : '')}
      style={expanded ? undefined : ({ '--preview-width': `${width}px` } as React.CSSProperties)}
      aria-label="文件预览"
      data-testid="file-preview"
    >
      {!expanded && <div className="preview-resizer" onPointerDown={startResize} aria-hidden="true" />}
      <header className="preview-header">
        <div className="preview-title">
          <FileText size={16} />
          <div className="preview-title-text">
            <strong title={fileName}>{fileName}</strong>
            {data && (
              <small>
                {formatSize(data.size)}
                {data.language ? ` · ${data.language}` : ''}
                {data.truncated ? ' · 已截断显示' : ''}
              </small>
            )}
          </div>
        </div>
        <div className="preview-actions">
          {toc.length > 0 && (
            <button
              className="circle"
              aria-label="文档目录"
              aria-pressed={tocOpen}
              title="文档目录"
              onClick={() => sidebar ? setSidebarHidden(!sidebarHidden) : setDrawerOpen(!drawerOpen)}
            >
              <ListTree size={16} />
            </button>
          )}
          {data && (data.kind === 'markdown' || data.kind === 'code' || data.kind === 'html') && (
            <button className="circle" aria-label="复制内容" title={copied ? '已复制' : '复制内容'} onClick={() => void copyContent()}>
              <Copy size={15} />
            </button>
          )}
          <button
            className="circle preview-expand"
            aria-label={expanded ? '恢复分屏' : '全屏预览'}
            title={expanded ? '恢复分屏' : '全屏预览'}
            onClick={() => {
              setDrawerOpen(false)
              setSidebarHidden(false)
              setExpanded(!expanded)
            }}
          >
            {expanded ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
          </button>
          <button className="circle" aria-label="下载文件" title="下载" onClick={() => void download().catch(report)}>
            <Download size={15} />
          </button>
          <button className="circle" aria-label="关闭文件预览" title="关闭 (Esc)" onClick={closePreview}>
            <X size={16} />
          </button>
        </div>
      </header>

      {tocOpen && toc.length > 0 && (
        <nav ref={tocRef} className="preview-toc" aria-label="文档目录">
          <strong>文档目录</strong>
          {toc.map((item) => (
            <button
              key={item.index}
              className="toc-item"
              aria-current={active === item.index ? 'location' : undefined}
              title={item.text}
              style={{ paddingLeft: `${10 + (item.depth - 1) * 12}px` }}
              onClick={() => {
                setDrawerOpen(false)
                jump(item.index)
              }}
            >
              {item.text}
            </button>
          ))}
        </nav>
      )}

      <div className="preview-body" ref={bodyRef}>
        {loading && (
          <div className="preview-state" role="status">
            <LoaderCircle className="uploading" size={20} />
            <span>正在加载预览…</span>
          </div>
        )}
        {!loading && error && (
          <div className="preview-state preview-error" role="alert">
            <p>{error}</p>
            <button onClick={() => void download().catch(report)}>下载查看</button>
          </div>
        )}
        {!loading && data && data.kind === 'markdown' && (
          <article className="preview-doc" data-testid="preview-markdown">
            {chunks.map((chunk, idx) => (
              <MarkdownChunk key={idx} chunk={chunk} profile={target.profile} basePath={data.path} />
            ))}
          </article>
        )}
        {!loading && data && data.kind === 'code' && (
          <pre className="preview-code" data-testid="preview-code">
            <code>{data.content}</code>
          </pre>
        )}
        {!loading && data && data.kind === 'html' && (
          <iframe
            className="preview-frame"
            sandbox="allow-scripts"
            srcDoc={data.content}
            title={fileName}
            data-testid="preview-html"
          />
        )}
        {!loading && data && data.kind === 'pdf' && (
          <iframe className="preview-frame" src={rawUrl} title={fileName} data-testid="preview-pdf" />
        )}
        {!loading && data && data.kind === 'image' && (
          <div className="preview-media">
            <img src={rawUrl} alt={fileName} />
          </div>
        )}
        {!loading && data && data.kind === 'audio' && (
          <div className="preview-media">
            <audio controls src={rawUrl} />
          </div>
        )}
        {!loading && data && data.kind === 'video' && (
          <div className="preview-media">
            <video controls playsInline src={rawUrl} />
          </div>
        )}
        {!loading && data && data.kind === 'binary' && (
          <div className="preview-state">
            <p>该文件类型暂不支持在线预览（{data.mime}）</p>
            <button className="primary" onClick={() => void download().catch(report)}>
              <Download size={15} /> 下载文件
            </button>
          </div>
        )}
      </div>
    </aside>
  )
}
