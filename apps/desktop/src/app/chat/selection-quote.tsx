/**
 * Cross-platform chat selection-to-quote overlay (Grok Bot style).
 *
 * - Desktop: floats a crisp pill right above the highlighted chat text with
 *   OS-aware shortcut hint (`⌘L` on macOS, `Ctrl+L` on Windows/Linux).
 *   Pressing the shortcut (only while a valid chat selection exists — never
 *   hijacking the browser address bar otherwise) or clicking the pill inserts
 *   the quoted block into that chat surface's composer and focuses it.
 * - Mobile / touch: renders a thumb-friendly top menu bar so it never
 *   collides with the OS native Copy/Share callout above the selection.
 */

import { useStore } from '@nanostores/react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { $touchPointer } from '@/lib/touch-interaction'

import { type ComposerTarget, requestComposerFocus } from './composer/focus'
import { extractCleanSelectionText, formatQuotedBlock, setComposerQuote } from './composer/quote-state'
import { TouchMessageActions, useTouchMessage } from './touch-message-actions'

const MAX_QUOTE_CHARS = 4000
const PILL_ESTIMATED_HEIGHT = 38
const VIEWPORT_MARGIN = 12

const EDITABLE_OR_EXCLUDED_SELECTOR = [
  'textarea',
  'input',
  '[contenteditable="true"]',
  '[data-slot="aui_composer-root"]',
  '[data-slot="aui_edit-composer-root"]',
  '.xterm',
  '[data-selection-quote-ui="true"]'
].join(',')

export interface PlatformShortcut {
  isMac: boolean
  label: string
}

export function detectPlatformShortcut(nav: { platform?: string; userAgent?: string; userAgentData?: { platform?: string } } | undefined = typeof navigator !== 'undefined' ? (navigator as unknown as { platform?: string; userAgent?: string; userAgentData?: { platform?: string } }) : undefined): PlatformShortcut {
  const hint = nav?.userAgentData?.platform || nav?.platform || nav?.userAgent || ''
  const isMac = /mac|iphone|ipad|ipod/i.test(hint)

  return isMac ? { isMac: true, label: '⌘L' } : { isMac: false, label: 'Ctrl+L' }
}

export function isQuoteShortcutEvent(event: KeyboardEvent, isMac: boolean): boolean {
  const key = (event.key || '').toLowerCase()

  // Primary cross-platform shortcut: Cmd+L (or Cmd+Shift+L) on macOS, Ctrl+L (or Ctrl+Shift+L) on Win/Linux.
  if (key === 'l') {
    if (isMac) {
      return event.metaKey && !event.ctrlKey && !event.altKey
    }

    return event.ctrlKey && !event.metaKey && !event.altKey
  }

  // Secondary zero-conflict shortcut on all platforms: Alt+Q.
  if (key === 'q' && event.altKey && !event.metaKey && !event.ctrlKey) {
    return true
  }

  return false
}

export function formatQuotedSelection(raw: string): string {
  return formatQuotedBlock(raw)
}

function elementFromNode(node: Node | null): Element | null {
  if (!node) {
    return null
  }

  return node.nodeType === 1 ? (node as Element) : node.parentElement
}

function isTouchLikeViewport(): boolean {
  if (typeof window === 'undefined') {
    return false
  }

  const coarse = typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches

  return coarse || window.innerWidth < 768
}

interface ActiveQuoteSelection {
  left: number
  placement: 'above' | 'below'
  target: ComposerTarget | 'active'
  text: string
  top: number
  touchMode: boolean
}

function readChatSelection(preferTouch: boolean): ActiveQuoteSelection | null {
  if (typeof window === 'undefined' || typeof document === 'undefined') {
    return null
  }

  const sel = window.getSelection()

  if (!sel || sel.isCollapsed || sel.rangeCount === 0) {
    return null
  }

  const text = extractCleanSelectionText(sel)

  if (!text) {
    return null
  }

  const anchorEl = elementFromNode(sel.anchorNode)
  const focusEl = elementFromNode(sel.focusNode)

  if (!anchorEl || !focusEl) {
    return null
  }

  if (anchorEl.closest(EDITABLE_OR_EXCLUDED_SELECTOR) || focusEl.closest(EDITABLE_OR_EXCLUDED_SELECTOR)) {
    return null
  }

  const surface = anchorEl.closest<HTMLElement>('[data-chat-surface], [data-composer-target]')
  const focusSurface = focusEl.closest<HTMLElement>('[data-chat-surface], [data-composer-target]')

  if (!surface || surface !== focusSurface) {
    return null
  }

  if (surface.closest('[data-pane-hidden="true"]')) {
    return null
  }

  const range = sel.getRangeAt(0)
  const rect = range.getBoundingClientRect()

  if (!rect || (rect.width === 0 && rect.height === 0)) {
    return null
  }

  const touchMode = preferTouch || isTouchLikeViewport()
  const vw = window.innerWidth || 1024
  const vh = window.innerHeight || 768
  const centerX = rect.left + rect.width / 2
  const clampedLeft = Math.max(VIEWPORT_MARGIN + 76, Math.min(vw - VIEWPORT_MARGIN - 76, centerX))
  const fitsAbove = rect.top > PILL_ESTIMATED_HEIGHT + VIEWPORT_MARGIN + 8
  const rawTop = fitsAbove ? rect.top - 10 : rect.bottom + 10
  const clampedTop = fitsAbove
    ? Math.max(PILL_ESTIMATED_HEIGHT + VIEWPORT_MARGIN, Math.min(vh - VIEWPORT_MARGIN, rawTop))
    : Math.max(VIEWPORT_MARGIN, Math.min(vh - PILL_ESTIMATED_HEIGHT - VIEWPORT_MARGIN, rawTop))
  const target = (surface.dataset.composerTarget as ComposerTarget | undefined) || 'active'

  return {
    left: clampedLeft,
    placement: fitsAbove ? 'above' : 'below',
    target,
    text,
    top: clampedTop,
    touchMode
  }
}

// Ordered owner queue so multiple keep-alive Bot Chat tiles never attach
// duplicate document listeners, and closing the earliest tab seamlessly hands
// ownership to the next live tile instead of killing selection-to-quote.
interface OverlayOwnerEntry {
  setOwner: (owner: boolean) => void
}

const overlayOwnerQueue: OverlayOwnerEntry[] = []

export function SelectionQuoteOverlay() {
  const [isOwner, setIsOwner] = useState(false)
  const [selection, setSelection] = useState<ActiveQuoteSelection | null>(null)
  const selectionRef = useRef<ActiveQuoteSelection | null>(null)
  const shortcut = detectPlatformShortcut()
  const touch = useStore($touchPointer)
  const { message, dismiss } = useTouchMessage(isOwner && touch)

  selectionRef.current = selection

  useEffect(() => {
    const entry: OverlayOwnerEntry = { setOwner: setIsOwner }
    overlayOwnerQueue.push(entry)

    if (overlayOwnerQueue[0] === entry) {
      setIsOwner(true)
    }

    return () => {
      const idx = overlayOwnerQueue.indexOf(entry)

      if (idx !== -1) {
        overlayOwnerQueue.splice(idx, 1)
      }

      if (idx === 0 && overlayOwnerQueue.length > 0) {
        overlayOwnerQueue[0].setOwner(true)
      }
    }
  }, [])

  const applyQuote = useCallback((current: Pick<ActiveQuoteSelection, 'target' | 'text'> | null) => {
    if (!current) {
      return
    }

    if (!setComposerQuote(current.target, current.text)) {
      return
    }

    requestComposerFocus(current.target)

    try {
      window.getSelection()?.removeAllRanges()
    } catch {
      /* ignore selection clear errors */
    }

    setSelection(null)
  }, [])

  useEffect(() => {
    if (!isOwner || typeof document === 'undefined' || typeof window === 'undefined') {
      return
    }

    let lastTouch = false
    let timer: ReturnType<typeof setTimeout> | undefined

    const syncSelection = (delay = 0) => {
      if (timer !== undefined) {
        clearTimeout(timer)
      }

      const run = () => {
        setSelection(readChatSelection(lastTouch))
      }

      if (delay > 0) {
        timer = setTimeout(run, delay)
      } else {
        run()
      }
    }

    const onPointerDown = (event: PointerEvent) => {
      const isTouch = event.pointerType === 'touch'
      lastTouch = isTouch
      const el = elementFromNode(event.target as Node | null)

      if (el?.closest('[data-selection-quote-ui="true"]')) {
        return
      }

      // On touch devices, dragging native selection handles emits pointerdown;
      // defer clearing to selectionchange/touchend so the toolbar doesn't flicker.
      if (!isTouch && selectionRef.current) {
        setSelection(null)
      }
    }

    const onMouseUp = (event: MouseEvent) => {
      const el = elementFromNode(event.target as Node | null)

      if (el?.closest('[data-selection-quote-ui="true"]')) {
        return
      }

      syncSelection(16)
    }

    const onTouchEnd = () => {
      lastTouch = true

      if (!selectionRef.current && window.getSelection()?.isCollapsed !== false) {
        return
      }

      syncSelection(80)
    }

    const onSelectionChange = () => {
      // Mobile browsers update selection asynchronously as drag handles move.
      syncSelection(lastTouch || isTouchLikeViewport() ? 120 : 60)
    }

    const onKeyDown = (event: KeyboardEvent) => {
      const current = selectionRef.current

      if (!current) {
        return
      }

      if (event.key === 'Escape') {
        setSelection(null)

        return
      }

      if (isQuoteShortcutEvent(event, shortcut.isMac)) {
        event.preventDefault()
        event.stopPropagation()
        applyQuote(current)
      }
    }

    const onScrollOrResize = () => {
      if (selectionRef.current) {
        syncSelection(30)
      }
    }

    document.addEventListener('pointerdown', onPointerDown, { capture: true, passive: true })
    document.addEventListener('mouseup', onMouseUp, { capture: true, passive: true })
    document.addEventListener('touchend', onTouchEnd, { capture: true, passive: true })
    document.addEventListener('selectionchange', onSelectionChange)
    window.addEventListener('keydown', onKeyDown, true)
    window.addEventListener('scroll', onScrollOrResize, { capture: true, passive: true })
    window.addEventListener('resize', onScrollOrResize, { passive: true })

    return () => {
      if (timer !== undefined) {
        clearTimeout(timer)
      }

      document.removeEventListener('pointerdown', onPointerDown, true)
      document.removeEventListener('mouseup', onMouseUp, true)
      document.removeEventListener('touchend', onTouchEnd, true)
      document.removeEventListener('selectionchange', onSelectionChange)
      window.removeEventListener('keydown', onKeyDown, true)
      window.removeEventListener('scroll', onScrollOrResize, true)
      window.removeEventListener('resize', onScrollOrResize)
    }
  }, [applyQuote, isOwner, shortcut.isMac])

  if (message) {
    return <TouchMessageActions dismiss={dismiss} message={message} quote={applyQuote} />
  }

  if (!isOwner || !selection || typeof document === 'undefined') {
    return null
  }

  const singleLinePreview = selection.text.replace(/\s+/g, ' ').trim()

  const copySelection = async (current: ActiveQuoteSelection) => {
    try {
      await navigator.clipboard.writeText(current.text)
    } catch {
      // Keep the native selection for manual copy when permission is denied.
      return
    }

    if (selectionRef.current === current) {
      window.getSelection()?.removeAllRanges()
      setSelection(null)
    }
  }

  if (selection.touchMode) {
    return createPortal(
      <div
        aria-label="引用选中内容"
        className="fixed inset-x-3 top-[calc(var(--titlebar-height,44px)+env(safe-area-inset-top,0px)+8px)] z-50 mx-auto flex max-w-md items-center gap-2 rounded-xl border border-(--border) bg-(--popover)/95 px-3 py-2 text-(--popover-foreground) shadow-2xl backdrop-blur-md"
        data-selection-quote-ui="true"
        role="toolbar"
      >
        <span className="min-w-0 flex-1 truncate text-xs text-(--muted-foreground)">
          “{singleLinePreview}”
        </span>
        <button
          className="min-h-11 shrink-0 rounded-lg bg-(--primary) px-3 py-1.5 text-xs font-medium text-(--primary-foreground) active:opacity-90"
          onClick={() => applyQuote(selection)}
          onMouseDown={e => e.preventDefault()}
          type="button"
        >
          引用回复
        </button>
        <button
          aria-label="取消引用"
          className="size-11 shrink-0 rounded-md text-sm text-(--muted-foreground) hover:bg-(--accent) hover:text-(--accent-foreground)"
          onClick={() => {
            try {
              window.getSelection()?.removeAllRanges()
            } catch {
              /* ignore */
            }
            setSelection(null)
          }}
          onMouseDown={e => e.preventDefault()}
          type="button"
        >
          ✕
        </button>
      </div>,
      document.body
    )
  }

  return createPortal(
    <div
      aria-label="引用选中内容"
      className="fixed z-50 flex items-center gap-1 rounded-full border border-(--border) bg-(--popover)/95 p-1 text-(--popover-foreground) shadow-xl backdrop-blur-md"
      data-selection-quote-ui="true"
      role="toolbar"
      style={{
        left: `${selection.left}px`,
        top: `${selection.top}px`,
        transform: selection.placement === 'above' ? 'translate(-50%, -100%)' : 'translate(-50%, 0)'
      }}
    >
      <button
        className="flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium text-(--popover-foreground) transition-colors hover:bg-(--accent) hover:text-(--accent-foreground)"
        onClick={() => applyQuote(selection)}
        onMouseDown={e => e.preventDefault()}
        title={`引用到输入框 (${shortcut.label})`}
        type="button"
      >
        <span aria-hidden="true" className="text-sm leading-none opacity-80">
          “
        </span>
        <span>引用</span>
        <kbd className="rounded bg-(--muted) px-1.5 py-0.5 font-mono text-[10px] text-(--muted-foreground)">
          {shortcut.label}
        </kbd>
      </button>
      <span aria-hidden="true" className="h-3.5 w-px bg-(--border)" />
      <button
        className="rounded-full px-2 py-1 text-xs text-(--muted-foreground) transition-colors hover:bg-(--accent) hover:text-(--accent-foreground)"
        onClick={() => void copySelection(selection)}
        onMouseDown={e => e.preventDefault()}
        title="复制选中文本"
        type="button"
      >
        复制
      </button>
    </div>,
    document.body
  )
}
