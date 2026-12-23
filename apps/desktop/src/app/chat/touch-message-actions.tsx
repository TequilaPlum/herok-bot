import { useEffect, useRef, useState } from 'react'

import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { useImageDownload } from '@/hooks/use-image-download'
import { useI18n } from '@/i18n'
import { copyImageFromUrl } from '@/lib/browser-image-copy'
import { writeClipboardText } from '@/lib/clipboard'
import { Copy, Download, FileText, MessageSquareText, ZoomIn } from '@/lib/icons'
import { LIGHTBOX_SRC_ATTR } from '@/lib/lightbox-gallery'
import { notifyError } from '@/store/notifications'
import { openTranscriptLightbox } from '@/store/transcript-lightbox'

import type { ComposerTarget } from './composer/focus'

interface PressedMessage {
  surface: HTMLElement
  anchor: string | undefined
  text: string
  image?: string
}

const prose = '[data-slot="aui_user-message-text"], [data-slot="aui_assistant-message-content"] .aui-md'

function messageAt(element: Element): PressedMessage | null {
  const surface = element.closest<HTMLElement>('[data-chat-surface][data-composer-target]')
  if (!surface || surface.closest('[data-pane-hidden="true"]')) {
    return null
  }

  const anchor = surface.dataset.sessionAnchor
  const image = element.closest('img')?.closest(`[${LIGHTBOX_SRC_ATTR}]`)?.getAttribute(LIGHTBOX_SRC_ATTR)
  if (image) {
    return { surface, anchor, image, text: '' }
  }
  if (
    element.closest('button, a, [role="button"], input, textarea, [contenteditable], [data-slot="preview-attachment"]')
  ) {
    return null
  }

  const body = element.closest<HTMLElement>(prose)
  if (!body) {
    return null
  }

  const math = element.closest('.katex')?.querySelector('annotation[encoding="application/x-tex"]')
  const code = element.closest('pre')?.querySelector('code')
  const text = (math?.textContent ?? code?.textContent ?? body.innerText).trim()
  return text ? { surface, anchor, text } : null
}

/** One listener per window (the selection overlay owns it), not per streamed message. */
export function useTouchMessage(enabled: boolean) {
  const [message, setMessage] = useState<PressedMessage | null>(null)

  useEffect(() => {
    if (!enabled) {
      return
    }

    let timer: number | undefined
    let start: PointerEvent | null = null
    const cancel = () => {
      window.clearTimeout(timer)
      start = null
    }
    const down = (event: PointerEvent) => {
      cancel()
      if (event.pointerType !== 'touch' || !event.isPrimary || !window.getSelection()?.isCollapsed) {
        return
      }
      const element = event.target
      if (!(element instanceof Element) || !element.closest(`${prose}, [${LIGHTBOX_SRC_ATTR}]`)) {
        return
      }

      start = event
      timer = window.setTimeout(() => {
        if (!element.isConnected || !window.getSelection()?.isCollapsed) {
          return
        }
        const hit = messageAt(element)
        if (hit) {
          setMessage(hit)
        }
      }, 420)
    }
    const move = (event: PointerEvent) => {
      if (start && Math.hypot(event.clientX - start.clientX, event.clientY - start.clientY) > 10) {
        cancel()
      }
    }
    const context = (event: MouseEvent) => {
      if (start && event.target instanceof Element && messageAt(event.target)) {
        event.preventDefault()
      }
    }

    const controller = new AbortController()
    const passiveOptions = { capture: true, passive: true, signal: controller.signal }
    const activeOptions = { capture: true, signal: controller.signal }
    document.addEventListener('pointerdown', down, passiveOptions)
    document.addEventListener('pointermove', move, passiveOptions)
    document.addEventListener('contextmenu', context, activeOptions)
    for (const name of ['pointerup', 'pointercancel', 'scroll', 'visibilitychange']) {
      document.addEventListener(name, cancel, passiveOptions)
    }
    window.addEventListener('blur', cancel, passiveOptions)
    return () => {
      controller.abort()
      cancel()
    }
  }, [enabled])

  return { message: enabled ? message : null, dismiss: () => setMessage(null) }
}

interface TouchMessageActionsProps {
  message: PressedMessage
  dismiss: () => void
  quote: (selection: { target: ComposerTarget; text: string }) => void
}

export function TouchMessageActions({ message, dismiss, quote }: TouchMessageActionsProps) {
  const { t, locale } = useI18n()
  const zh = locale.startsWith('zh')
  const selectLabel = zh ? '选择文字' : 'Select text'
  const { surface, anchor, image, text } = message
  const { download, saving } = useImageDownload(image)
  const [selecting, setSelecting] = useState(false)
  const [selection, setSelection] = useState('')
  const excerpt = useRef<HTMLTextAreaElement>(null)

  useEffect(() => {
    const area = excerpt.current
    if (!area || !selecting) {
      return
    }
    const sync = () => setSelection(area.value.slice(area.selectionStart, area.selectionEnd))
    area.addEventListener('select', sync)
    area.addEventListener('selectionchange', sync)
    return () => {
      area.removeEventListener('select', sync)
      area.removeEventListener('selectionchange', sync)
    }
  }, [selecting])

  const value = selection || text
  const copy = async () => {
    try {
      await writeClipboardText(value)
      dismiss()
    } catch (error) {
      notifyError(error, t.common.copyFailed)
    }
  }

  return (
    <Sheet onOpenChange={open => !open && dismiss()} open>
      <SheetContent
        aria-describedby={undefined}
        className="max-h-[80dvh] gap-1 overflow-y-auto rounded-t-3xl px-4 pt-3 pb-[calc(12px+env(safe-area-inset-bottom))]"
        data-selection-quote-ui="true"
        onCloseAutoFocus={event => event.preventDefault()}
        showCloseButton={false}
        side="bottom"
      >
        <SheetTitle className="mx-auto mb-2 max-w-full truncate text-sm text-muted-foreground">
          {image ? t.desktop.openImage : selecting ? selectLabel : text.slice(0, 80)}
        </SheetTitle>
        {image ? (
          <>
            <button
              className="phone-action"
              onClick={() => {
                dismiss()
                openTranscriptLightbox(image)
              }}
              type="button"
            >
              <ZoomIn />
              {t.desktop.openImage}
            </button>
            <button
              className="phone-action"
              disabled={saving}
              onClick={() => {
                void download()
                dismiss()
              }}
              type="button"
            >
              <Download />
              {t.desktop.downloadImage}
            </button>
            <button
              className="phone-action"
              onClick={() => {
                void copyImageFromUrl(image)
                dismiss()
              }}
              type="button"
            >
              <Copy />
              {t.contextMenu.image.copyImage}
            </button>
          </>
        ) : (
          <>
            {selecting && (
              <textarea
                aria-label={selectLabel}
                className="field-sizing-content max-h-[38dvh] min-h-24 w-full resize-none rounded-xl bg-muted p-3 text-base select-text"
                readOnly
                ref={excerpt}
                value={text}
              />
            )}
            <button className="phone-action" onClick={() => void copy()} type="button">
              <Copy />
              {selection ? (zh ? '复制选段' : 'Copy selection') : t.common.copy}
            </button>
            {!selecting && (
              <button className="phone-action" onClick={() => setSelecting(true)} type="button">
                <FileText />
                {selectLabel}
              </button>
            )}
            <button
              className="phone-action"
              onClick={() => {
                dismiss()
                const target = surface.dataset.composerTarget
                if (
                  target &&
                  surface.isConnected &&
                  surface.dataset.sessionAnchor === anchor &&
                  !surface.closest('[data-pane-hidden="true"]')
                ) {
                  quote({ text: value, target })
                }
              }}
              type="button"
            >
              <MessageSquareText />
              {selection ? (zh ? '引用选段' : 'Quote selection') : zh ? '引用回复' : 'Quote reply'}
            </button>
          </>
        )}
        <button className="phone-action mt-1 justify-center bg-muted" onClick={dismiss} type="button">
          {t.common.cancel}
        </button>
      </SheetContent>
    </Sheet>
  )
}
