import type { Root } from 'hast'
import { type ComponentProps, createContext, useContext, useEffect, useRef, useState } from 'react'
import { visitParents } from 'unist-util-visit-parents'

import { useSeenOnce } from '@/hooks/use-seen-once'
import { useI18n } from '@/i18n'
import { desktopFsRequestRouteKey, type DesktopFsSessionScope, readDesktopFileDataUrl } from '@/lib/desktop-fs'
import { isLocalFilesystemImageTarget } from '@/lib/media'
import { noteDirectory } from '@/lib/preview-markdown-links'

interface PreviewNote {
  filePath?: string
  scope?: DesktopFsSessionScope
}

export const PreviewNoteContext = createContext<PreviewNote>({})

const IMAGE_CLASS = 'my-3 max-h-96 w-auto max-w-full rounded-lg border border-border object-contain shadow-sm'
const LOCAL_IMAGE = '/#preview-image/'

// Streamdown drops bare paths and resolves ./ paths against the web origin.
// Preserve Markdown image destinations before that pass, including reference-style images.
export function rehypePreviewImages() {
  return (tree: Root) => {
    visitParents(tree, 'element', node => {
      if (node.tagName !== 'img' || typeof node.properties.src !== 'string') {
        return
      }

      const path = relativeImage(node.properties.src)

      if (path) {
        node.properties.src = LOCAL_IMAGE + encodeURIComponent(path)
      }
    })
  }
}

// Validate again at the read boundary: an authored URL can also contain the marker.
function relativeImage(src: string): string | null {
  let path: string

  try {
    path = decodeURIComponent(src.split(/[?#]/, 1)[0] ?? '')
  } catch {
    return null
  }

  if (!/\.(?:png|jpe?g|webp|gif|bmp|avif|svg)$/i.test(path) || /[:\\\p{Cc}]/u.test(path)) {
    return null
  }

  const parts = path.split('/')

  if (parts.some(part => !part || part === '..' || part === '~' || part !== part.trim())) {
    return null
  }

  return parts.filter(part => part !== '.').join('/')
}

interface NoteImageProps {
  alt: string
  path: string
  scope?: DesktopFsSessionScope
  title?: string
}

function NoteImage({ alt, path, scope, title }: NoteImageProps) {
  const { t } = useI18n()
  const ref = useRef<HTMLSpanElement>(null)
  const seen = useSeenOnce(ref, true, { rootMargin: '400px' })
  const [src, setSrc] = useState<string | null>(null)

  useEffect(() => {
    if (!seen) {
      return
    }

    let active = true
    void readDesktopFileDataUrl(path, scope).then(
      url => {
        if (active) {
          setSrc(/^data:image\//i.test(url) ? url : '')
        }
      },
      () => {
        if (active) {
          setSrc('')
        }
      }
    )

    return () => {
      active = false
    }
  }, [path, scope, seen])

  if (src === null) {
    return <span aria-busy="true" className="my-3 block aspect-video max-h-96 rounded-lg bg-muted" ref={ref} />
  }

  if (!src) {
    return (
      <span className="text-muted-foreground">
        {alt} ({t.desktop.imagePreviewFailed})
      </span>
    )
  }

  return <img alt={alt} className={IMAGE_CLASS} decoding="async" onError={() => setSrc('')} src={src} title={title} />
}

export function MarkdownImage({ alt = '', src, title, ...rest }: ComponentProps<'img'>) {
  const { filePath, scope } = useContext(PreviewNoteContext)

  if (!src?.startsWith(LOCAL_IMAGE)) {
    return <img alt={alt} className={IMAGE_CLASS} src={src} title={title} {...rest} />
  }

  const directory = noteDirectory(filePath)
  const relative = relativeImage(src.slice(LOCAL_IMAGE.length))

  if (!relative || !directory || !filePath || !isLocalFilesystemImageTarget(filePath)) {
    return <span>{alt}</span>
  }

  const path = directory.replace(/[\\/]$/, '') + '/' + relative
  const key = JSON.stringify([desktopFsRequestRouteKey({ sessionScope: scope }), scope?.sessionId, path])

  return <NoteImage alt={alt} key={key} path={path} scope={scope} title={title} />
}
