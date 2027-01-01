import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { Download, Eye, FileText, Image as ImageIcon, LoaderCircle, ZoomIn } from 'lucide-react'
import { mediaUrl, previewImage } from '../../hermes-client/rest'
import { report } from '../../components/common'
import { Modal } from '../../components/controls'
import { openPreview } from '../../state/preview'

export const media = /MEDIA:(?:"[^"\n]+"|[^\s`]+)/g
const previewableDoc =
  /\.(md|markdown|mdx|pdf|html?|txt|log|json|jsonl|ya?ml|toml|csv|tsv|py|tsx?|jsx?|mjs|cjs|css|scss|sql|sh|bash|zsh|rs|go|c|h|cpp|java|kt|swift|xml|svg|ini|cfg)$/i

interface ImageProps {
  name: string
  url: string
  fullUrl?: string
  caption?: string
  lazy?: boolean
  download?: () => Promise<void>
  onError?: () => void
}

export function InlineImage({ name, url, fullUrl, caption, lazy, download, onError }: ImageProps) {
  const [open, show] = useState(false)
  const label = caption || name
  const original = fullUrl || url
  const save = download ? (
    <button className="plain" onClick={() => void download().catch(report)}>
      <Download size={15} />
      下载
    </button>
  ) : (
    <a href={original} download={name}>
      <Download size={15} />
      下载
    </a>
  )
  return (
    <span className={caption === undefined ? 'inline-image' : 'doc-figure'}>
      <button className="image-open" aria-label={'放大 ' + label} onClick={() => show(true)}>
        <img src={url} alt={label} loading={lazy ? 'lazy' : undefined} decoding={lazy ? 'async' : undefined} onError={onError} />
        {caption !== undefined && <ZoomIn className="figure-zoom" size={18} />}
      </button>
      {caption === undefined ? (
        <span className="image-caption">
          <span title={name}>{name}</span>
          {save}
        </span>
      ) : (
        <>
          <a className="figure-download" href={original} download={name} aria-label={'下载 ' + label}>
            <Download size={17} />
          </a>
          {caption && <span className="figure-caption">{caption}</span>}
        </>
      )}
      {open &&
        createPortal(
          <Modal title={label} variant="lightbox" close={() => show(false)} extra={save}>
            <img src={original} alt={label} />
          </Modal>,
          document.body
        )}
    </span>
  )
}

interface FileProps {
  profile: string
  token: string
  inline?: boolean
}

export function FileCard({ profile, token, inline }: FileProps) {
  const path = token.slice(6).replace(/^"|"$/g, '')
  return <MediaFile key={JSON.stringify([profile, path])} profile={profile} path={path} inline={inline} />
}

function MediaFile({ profile, path, inline }: Omit<FileProps, 'token'> & { path: string }) {
  const name = path.split('/').pop() || 'file'
  const image = /\.(png|jpe?g|gif|webp|avif)$/i.test(path)
  const audio = /\.(mp3|m4a|ogg|opus|flac|wav)$/i.test(path)
  const video = /\.(mp4|webm|mkv|avi|mov)$/i.test(path)
  const doc = previewableDoc.test(path)
  const [preview, set] = useState('')
  const [failed, fail] = useState(false)
  useEffect(() => {
    if (!image || !inline) return
    const controller = new AbortController()
    const { signal } = controller
    previewImage(profile, path, signal).then(
      (url) => {
        if (!signal.aborted) set(url)
      },
      () => {
        if (!signal.aborted) fail(true)
      }
    )
    return () => controller.abort()
  }, [image, inline, path, profile])
  async function toggle() {
    if (preview) {
      set('')
      return
    }
    set(await (image ? previewImage(profile, path) : mediaUrl(profile, path, 'stream')))
  }
  async function download() {
    const a = document.createElement('a')
    a.href = await mediaUrl(profile, path, 'download')
    a.download = name
    a.click()
  }
  if (inline && image && !failed) {
    return preview ? (
      <InlineImage url={preview} name={name} download={download} onError={() => fail(true)} />
    ) : (
      <span className="image-loading" role="status">
        <LoaderCircle className="uploading" size={18} />
        正在加载图片
      </span>
    )
  }
  return (
    <span className="file">
      {image ? <ImageIcon size={17} /> : <FileText size={17} />}
      {doc ? (
        <button className="filename filename-btn" title={'预览 ' + name} onClick={() => openPreview(profile, path)}>
          {name}
        </button>
      ) : (
        <span className="filename">{name}</span>
      )}
      {doc && (
        <button onClick={() => openPreview(profile, path)}>
          <Eye size={15} />
          预览
        </button>
      )}
      {((image && !inline) || audio || video) && (
        <button onClick={() => void toggle().catch(report)}>{preview ? '收起' : '预览'}</button>
      )}
      <button onClick={() => void download().catch(report)}>
        <Download size={15} />
        下载
      </button>
      {preview && image && !inline && <img src={preview} alt="文件预览" />}
      {preview && audio && <audio controls src={preview} />}
      {preview && video && <video playsInline controls src={preview} />}
    </span>
  )
}
