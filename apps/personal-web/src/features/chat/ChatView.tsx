import { memo, useCallback, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import { ArrowUp, Pin } from 'lucide-react'
import { act, name, useData, type ViewProps } from '../../components/common'
import { BotAvatar } from '../../components/BotAvatar'
import { InlineImage, media } from './Files'
import { Markdown } from './Markdown'
import { PinnedBar } from './PinnedBar'
import { chatFor, type Message } from '../../state/chatSnapshots'
import { Banner, Drawer, Receipts } from './Collaboration'
import { Modal } from '../../components/controls'
import { canSend } from '../../state/composer'
import type { PinItem, Reply } from '../../hermes-client/schemas'
import { AddMenu, Attachments } from './Attachments'
import { Annotations, QuoteBar, replyFor, Selection } from './Selection'
import type { TeamEvent } from '../../state/team'

function divider(ts: number, previous?: number) {
  const date = new Date(ts)
  const today = new Date()
  const yesterday = new Date()
  yesterday.setDate(today.getDate() - 1)
  if (previous && ts - previous < 30 * 60 * 1000 && date.toDateString() === new Date(previous).toDateString()) return ''
  const day =
    date.toDateString() === today.toDateString()
      ? '今天'
      : date.toDateString() === yesterday.toDateString()
        ? '昨天'
        : date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric', weekday: 'short' })
  return day + ' ' + date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false })
}
interface BubbleProps {
  message: Message
  profile: string
  previous?: number
  pinned: boolean
  reply: (quote: Reply) => void
  onPin: (message: Message, pinned: boolean) => void
}
const Bubble = memo(
  function Bubble({ message, profile, previous, pinned, reply, onPin }: BubbleProps) {
    const label = message.timestamp ? divider(message.timestamp, previous) : ''
    const mid = message.messageId || message.id
    const [active, setActive] = useState(false)
    const showPin = (active || pinned) && !message.streaming && !!message.text.trim()
    return (
      <>
        {label && <time className="divider">{label}</time>}
        <div className={'message-shell ' + message.role + '-shell'}>
          <div
            className={'message ' + message.role}
            tabIndex={-1}
            onMouseEnter={() => setActive(true)}
            onMouseLeave={() => setActive(false)}
            onFocus={() => setActive(true)}
            onBlur={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setActive(false)
            }}
            onClick={(e) => {
              if (!(e.target as Element).closest('button, a') && window.getSelection()?.isCollapsed)
                e.currentTarget.focus({ preventScroll: true })
            }}
            data-message={message.id}
            data-message-id={mid}
            data-pinned={pinned}
            data-revision={message.revision}
            data-streaming={!!message.streaming}
          >
            {message.reply && <QuoteBar quote={message.reply} />}
            {message.images?.map((image) => (
              <InlineImage key={image.url} {...image} />
            ))}
            {message.streaming && !message.text.trim() && !message.images?.length && (
              <span className="typing-dots" role="status" aria-label="正在输入">
                <i />
                <i />
                <i />
              </span>
            )}
            {message.text.trim() && <Markdown text={message.text} profile={profile} />}
            {message.text.trim() && !message.streaming && (
              <button
                className="quick-quote"
                aria-label="引用整条消息"
                title="引用"
                onClick={() => reply(replyFor(message))}
              />
            )}
            {showPin && (
              <button
                className="quick-pin"
                aria-label={pinned ? '取消置顶消息' : '置顶消息'}
                aria-pressed={pinned}
                title={pinned ? '取消置顶' : '置顶'}
                onClick={() => onPin(message, pinned)}
              >
                <Pin size={14} />
              </button>
            )}
          </div>
        </div>
      </>
    )
  },
  (a, b) =>
    a.profile === b.profile &&
    a.pinned === b.pinned &&
    a.message.id === b.message.id &&
    a.message.revision === b.message.revision
)

interface ChatProps extends ViewProps {
  modifier: boolean
  event?: TeamEvent
  urgent?: string
  openInbox: () => void
}
export function ChatView(props: ChatProps) {
  const { bot, client, bots } = props
  const chat = useMemo(() => chatFor(bot.slug), [bot.slug])
  const view = useSyncExternalStore(chat.subscribe, chat.read)
  const area = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const [dragging, hover] = useState(false)
  const [drawer, toggle] = useState(false)
  useLayoutEffect(() => {
    const node = input.current
    if (!node) return
    node.style.height = 'auto'
    node.style.height = node.scrollHeight + 'px'
  }, [view.draft])
  const recent = useMemo(() => {
    const completed = view.busy ? view.messages.slice(0, -1) : view.messages
    return (
      completed
        .findLast((m) => m.text.includes('MEDIA:'))
        ?.text.match(media)
        ?.at(-1) || ''
    )
  }, [view.busy, view.messages])
  const showSuggestions = !view.quote && !view.annotations.length && !view.uploads.length
  const suggestions = useData(
    useCallback(() => client.suggestions(view.conversation, recent), [client, view.conversation, recent]),
    15000
  )
  const pins = useData(client.pins, 30000)
  const pinnedIds = useMemo(() => new Set((pins?.items || []).map((p) => p.message_id)), [pins])
  const togglePin = useCallback(
    (message: Message, pinned: boolean) => {
      const mid = message.messageId || message.id
      if (pinned) {
        const match = pins?.items.find((p) => p.message_id === mid || p.message_id === message.id)
        act(client.unpin(match ? match.id : mid))
      } else {
        act(client.pin({ content: message.text, message_id: mid, author: message.role }))
      }
    },
    [client, pins]
  )
  const jumpToPin = useCallback((item: PinItem) => {
    const container = area.current
    if (!container) return false
    const esc = CSS.escape(item.message_id)
    const node =
      container.querySelector(`[data-message-id="${esc}"]`) || container.querySelector(`[data-message="${esc}"]`)
    if (!(node instanceof HTMLElement)) return false
    node.scrollIntoView({ behavior: 'smooth', block: 'center' })
    node.classList.remove('pin-highlight')
    void node.offsetWidth
    node.classList.add('pin-highlight')
    window.setTimeout(() => node.classList.remove('pin-highlight'), 1800)
    return true
  }, [])
  useLayoutEffect(() => {
    const node = area.current!
    const restore = () => {
      node.scrollTop = chat.read().scrollTop ?? node.scrollHeight
    }
    const remember = () => {
      if (!node.clientHeight) return
      chat.scroll(node.scrollHeight - node.scrollTop - node.clientHeight < 12 ? null : node.scrollTop)
    }
    restore()
    node.addEventListener('scroll', remember, { passive: true })
    const resize = new ResizeObserver(restore)
    resize.observe(node.firstElementChild!)
    resize.observe(node)
    return () => {
      // The view can unmount before the browser dispatches this frame's scroll event.
      remember()
      node.removeEventListener('scroll', remember)
      resize.disconnect()
    }
  }, [chat])
  const reply = useCallback(
    (quote: Reply) => {
      chat.update({ quote })
      window.getSelection()?.removeAllRanges()
      input.current?.focus()
    },
    [chat]
  )
  function fill(text: string) {
    chat.update({ draft: text })
    input.current?.focus()
  }
  return (
    <div
      className="chat"
      data-testid="active-chat-view"
      data-profile={bot.slug}
      data-connected={view.connected}
      onPaste={(e) => {
        if (!e.clipboardData.files.length || drawer || (e.target as Element).closest('.annotate, .annotation')) return
        e.preventDefault()
        chat.attach(e.clipboardData.files)
      }}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes('Files') || drawer) return
        e.preventDefault()
        hover(true)
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) hover(false)
      }}
      onDrop={(e) => {
        hover(false)
        if (!e.dataTransfer.files.length || drawer) return
        e.preventDefault()
        chat.attach(e.dataTransfer.files)
      }}
    >
      {dragging && <div className="drop-hint">松开以添加附件</div>}
      <div className="alerts">
        {props.urgent && (
          <button className="urgent" onClick={props.openInbox}>
            紧急提醒　{props.urgent}
          </button>
        )}
        <Banner client={client} item={props.event} />
      </div>
      <PinnedBar
        profile={bot.slug}
        items={pins?.items || []}
        maxPins={pins?.max_pins || 5}
        onJump={jumpToPin}
        onUnpin={(item) => act(client.unpin(item.id))}
      />
      <div className="scroll" data-testid="messages" ref={area}>
        <div className="thread">
          {!view.messages.length && (
            <div className="empty">
              <BotAvatar slug={bot.slug} size={64} />
              <h2>{name(bot)}</h2>
              <p>{bot.blueprint?.role_summary || '今天想先做什么？'}</p>
              {!view.connected && <small className="connecting-hint">正在连接助理…</small>}
            </div>
          )}
          {view.messages.map((m, i) => (
            <Bubble
              reply={reply}
              onPin={togglePin}
              pinned={pinnedIds.has(m.messageId || m.id) || pinnedIds.has(m.id)}
              message={m}
              previous={view.messages[i - 1]?.timestamp}
              key={m.id}
              profile={bot.slug}
            />
          ))}
          <Receipts {...props} />
        </div>
      </div>
      <Selection area={area} chat={chat} reply={reply} />
      {drawer && (
        <Modal variant="handoff" title="委派给其他助理" close={() => toggle(false)}>
          <Drawer {...props} close={() => toggle(false)} />
        </Modal>
      )}
      <div className="dock">
        {view.error && <p role="alert">{view.error}</p>}
        <div className="pending">
          {view.quote && <QuoteBar quote={view.quote} remove={() => chat.update({ quote: undefined })} />}
          {!!view.annotations.length && (
            <Annotations items={view.annotations} change={(annotations) => chat.update({ annotations })} />
          )}
          {!!view.uploads.length && (
            <Attachments
              items={view.uploads}
              remove={(item) => chat.update({ uploads: view.uploads.filter((u) => u !== item) })}
            />
          )}
        </div>
        {showSuggestions && (
          <div className="chips">
            {suggestions?.map((s) => (
              <button key={s.id} title={s.reason} onClick={() => fill(view.draft + s.prompt)}>
                {s.label}
              </button>
            ))}
          </div>
        )}
        <div className="composer">
          <AddMenu attach={(files) => chat.attach(files)} delegate={bots.length > 1 ? () => toggle(true) : undefined} />
          <textarea
            aria-label="消息"
            rows={1}
            ref={input}
            value={view.draft}
            placeholder={view.connected ? '给 ' + name(bot) + ' 发消息' : '正在连接助理…'}
            onChange={(e) => chat.update({ draft: e.target.value })}
            onKeyDown={(e) => {
              if (e.nativeEvent.isComposing) return
              if (e.key === 'Tab' && !e.shiftKey && !view.draft && showSuggestions && suggestions?.length) {
                e.preventDefault()
                fill(suggestions[0].prompt)
              }
              if (
                e.key === 'Enter' &&
                !e.shiftKey &&
                !e.altKey &&
                (props.modifier
                  ? e.metaKey || e.ctrlKey
                  : !e.metaKey && !e.ctrlKey && matchMedia('(pointer:fine)').matches)
              ) {
                e.preventDefault()
                void chat.send()
              }
            }}
          />
          <button
            aria-label="发送"
            title={view.connected ? undefined : '正在连接助理…'}
            className="primary"
            disabled={view.busy || !view.connected || !canSend(view)}
            onClick={() => void chat.send()}
          >
            <ArrowUp size={18} />
          </button>
        </div>
      </div>
    </div>
  )
}
