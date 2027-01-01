import { useState } from 'react'
import { ChevronDown, ChevronUp, CornerDownRight, Pin, X } from 'lucide-react'
import type { PinItem } from '../../hermes-client/schemas'
import { Markdown } from './Markdown'

interface PinnedBarProps {
  profile: string
  items: PinItem[]
  maxPins: number
  onJump: (item: PinItem) => boolean
  onUnpin: (item: PinItem) => void
}

export function PinnedBar({ profile, items, maxPins, onJump, onUnpin }: PinnedBarProps) {
  const [open, setOpen] = useState(false)
  if (!items.length) return null
  const latest = items[0]
  return (
    <div className="pinned-bar" data-testid="pinned-bar">
      <div className="pinned-summary">
        <button
          className="pinned-jump"
          onClick={() => {
            if (!onJump(latest)) setOpen(true)
          }}
        >
          <Pin size={14} />
          <span className="pinned-count">
            置顶 {items.length}/{maxPins}
          </span>
          <span className="pinned-excerpt">{latest.excerpt}</span>
        </button>
        <button
          className="pinned-toggle"
          aria-expanded={open}
          aria-label={open ? '收起置顶消息' : '展开置顶消息'}
          onClick={() => setOpen((v) => !v)}
        >
          {open ? <ChevronUp size={15} /> : <ChevronDown size={15} />}
        </button>
      </div>
      {open && (
        <div className="pinned-drawer" data-testid="pinned-drawer">
          {items.map((item) => (
            <article key={item.id} className="pinned-item" data-pin-id={item.message_id}>
              <div className="pinned-item-head">
                <small>
                  {item.author === 'user' ? '我' : '助理'} · {new Date(item.pinned_at).toLocaleString()}
                </small>
                <div className="pinned-item-actions">
                  <button
                    className="plain"
                    title="定位到原消息"
                    onClick={() => {
                      if (onJump(item)) setOpen(false)
                    }}
                  >
                    <CornerDownRight size={14} /> 定位
                  </button>
                  <button
                    className="plain"
                    aria-label="取消置顶"
                    title="取消置顶"
                    onClick={() => onUnpin(item)}
                  >
                    <X size={14} /> 取消置顶
                  </button>
                </div>
              </div>
              <div className="pinned-item-body">
                <Markdown text={item.content} profile={profile} />
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  )
}
