import { useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { ArrowRight, MessageSquarePlus, Quote, X } from 'lucide-react'
import type { Chat, Message } from '../../state/chatSnapshots'
import type { Reply } from '../../hermes-client/schemas'
import type { Annotation } from '../../state/composer'

export function replyFor(message: Message, text = message.text): Reply {
  return {
    author: message.role,
    excerpt: Array.from(text.trim()).slice(0, 2000).join(''),
    ...(message.rowId && message.rowId > 0
      ? { row_id: message.rowId }
      : { message_id: (message.messageId || message.id).slice(0, 256) })
  }
}
export function QuoteBar({ quote, remove }: { quote: Reply; remove?: () => void }) {
  return (
    <div className="quote-bar" data-testid={remove ? 'reply-quote' : 'reply-header'}>
      <Quote size={14} />
      <span title={quote.excerpt}>
        回复 {quote.author === 'user' ? '我' : '助理'} · “{quote.excerpt}”
      </span>
      {remove && (
        <button className="plain dismiss" aria-label="移除引用" onClick={remove}>
          <X size={15} />
        </button>
      )}
    </div>
  )
}

interface SelectionProps {
  area: RefObject<HTMLDivElement | null>
  chat: Chat
  reply: (quote: Reply) => void
}
interface Highlight {
  message: Message
  text: string
  range: Range
}
export function Selection({ area, chat, reply }: SelectionProps) {
  const floating = useRef<HTMLDivElement>(null)
  const [highlight, show] = useState<Highlight>()
  const [editing, edit] = useState(false)
  const [comment, write] = useState('')
  function dismiss() {
    show(undefined)
    edit(false)
    write('')
  }
  useLayoutEffect(() => {
    const root = area.current!
    function capture() {
      if (editing) return
      const selection = window.getSelection()
      const range = selection?.rangeCount ? selection.getRangeAt(0) : null
      if (!range || range.collapsed || !root.contains(range.commonAncestorContainer) || !root.clientHeight)
        return show(undefined)
      const node = range.commonAncestorContainer
      const bubble = (node instanceof Element ? node : node.parentElement)?.closest<HTMLElement>('[data-message]')
      const message = bubble && chat.read().messages.find((m) => m.id === bubble.dataset.message)
      const text = range.toString().trim()
      show(message && text ? { message, text, range: range.cloneRange() } : undefined)
    }
    document.addEventListener('selectionchange', capture)
    return () => document.removeEventListener('selectionchange', capture)
  }, [area, chat, editing])

  useLayoutEffect(() => {
    if (!highlight) return
    const { range } = highlight
    const root = area.current!
    const node = floating.current!
    function position() {
      if (!root.contains(range.commonAncestorContainer)) return dismiss()
      const rect = range.getBoundingClientRect()
      const bounds = root.getBoundingClientRect()
      if (!root.clientHeight || (!editing && (rect.bottom < bounds.top || rect.top > bounds.bottom))) return dismiss()
      const viewport = window.visualViewport
      const x = viewport?.offsetLeft ?? 0
      const y = viewport?.offsetTop ?? 0
      const width = viewport?.width ?? innerWidth
      const height = viewport?.height ?? innerHeight
      node.style.maxWidth = Math.max(0, width - 16) + 'px'
      node.style.maxHeight = Math.max(0, height - 16) + 'px'
      const w = node.offsetWidth,
        h = node.offsetHeight
      const left = rect.left + (rect.width - w) / 2
      const top = rect.top >= y + h + 16 ? rect.top - h - 8 : rect.bottom + 8
      node.style.left = Math.max(x + 8, Math.min(left, x + width - w - 8)) + 'px'
      node.style.top = Math.max(y + 8, Math.min(top, y + height - h - 8)) + 'px'
    }
    function outside(e: PointerEvent) {
      if (!node.contains(e.target as Node)) dismiss()
    }
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape' && !e.isComposing) dismiss()
    }
    position()
    const resize = new ResizeObserver(position)
    resize.observe(root)
    resize.observe(root.firstElementChild!)
    root.addEventListener('scroll', position)
    window.visualViewport?.addEventListener('resize', position)
    window.visualViewport?.addEventListener('scroll', position)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      resize.disconnect()
      root.removeEventListener('scroll', position)
      window.visualViewport?.removeEventListener('resize', position)
      window.visualViewport?.removeEventListener('scroll', position)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [area, highlight, editing])
  if (!highlight) return null
  const { message, text } = highlight
  return (
    <div
      ref={floating}
      className={'selection-float ' + (editing ? 'annotate' : 'selection-actions')}
      data-testid={editing ? 'annotation-popover' : 'selection-toolbar'}
    >
      {editing ? (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            if (!comment.trim()) return
            chat.update({
              annotations: [
                ...chat.read().annotations,
                { id: crypto.randomUUID(), excerpt: text, comment: comment.trim() }
              ]
            })
            dismiss()
          }}
        >
          <span title={text}>“{text}”</span>
          <input
            autoFocus
            placeholder="输入批注或修改意见…"
            aria-label="批注内容"
            value={comment}
            onChange={(e) => write(e.target.value)}
          />
          <div className="row">
            <button type="button" onClick={dismiss}>
              取消
            </button>
            <button className="primary" disabled={!comment.trim()}>
              添加批注
            </button>
          </div>
        </form>
      ) : (
        <>
          <button
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              dismiss()
              reply(replyFor(message, text))
            }}
          >
            <Quote size={15} />
            引用
          </button>
          <button onMouseDown={(e) => e.preventDefault()} onClick={() => edit(true)}>
            <MessageSquarePlus size={15} />
            批注
          </button>
        </>
      )}
    </div>
  )
}

export function Annotations({ items, change }: { items: Annotation[]; change: (items: Annotation[]) => void }) {
  const [editing, edit] = useState<string>()
  function save(item: Annotation, value: string) {
    if (value.trim()) change(items.map((a) => (a === item ? { ...a, comment: value.trim() } : a)))
    edit(undefined)
  }
  return (
    <div className="annotations" data-testid="annotations-tray">
      <header>
        <strong>{items.length} 条批注</strong>
        <button className="plain" onClick={() => change([])}>
          清空
        </button>
      </header>
      {items.map((a, i) => (
        <div className="annotation" key={a.id}>
          {editing === a.id ? (
            <input
              autoFocus
              aria-label="编辑批注"
              defaultValue={a.comment}
              onBlur={(e) => save(a, e.currentTarget.value)}
              onKeyDown={(e) => {
                if (e.nativeEvent.isComposing) return
                if (e.key === 'Enter') e.currentTarget.blur()
                if (e.key === 'Escape') {
                  e.currentTarget.value = a.comment
                  e.currentTarget.blur()
                }
              }}
            />
          ) : (
            <button className="annotation-text" onClick={() => edit(a.id)} title={a.excerpt + ' → ' + a.comment}>
              <span>“{a.excerpt}”</span>
              <ArrowRight size={13} />
              <span>{a.comment}</span>
            </button>
          )}
          <button
            className="plain dismiss"
            aria-label={'移除批注 ' + (i + 1)}
            onClick={() => change(items.filter((item) => item !== a))}
          >
            <X size={15} />
          </button>
        </div>
      ))}
    </div>
  )
}
