import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorBanner } from '@/components/ui/error-state'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { Clock } from '@/lib/icons'

import { type Hub, localTime, useHubChange } from './api'
import { Notifications } from './notifications'
import { Records } from './records'

const sections = [
  { id: 'inbox', label: '消息' },
  { id: 'shared', label: '共享记忆' },
  { id: 'private', label: '业务记录' },
  { id: 'notifications', label: '通知' }
] as const

type Section = (typeof sections)[number]['id']

interface PanelsProps {
  data: Hub
  stale: boolean
  onRefresh: () => void
}

export default function Panels({ data, stale, onRefresh }: PanelsProps) {
  const [section, setSection] = useState<Section>('inbox')

  return (
    <>
      <SegmentedControl className="personal-hub-tabs" onChange={setSection} options={sections} value={section} />
      {stale && (
        <ErrorBanner>
          刷新失败，当前显示上次的内容。
          <Button onClick={onRefresh} variant="link">
            重试
          </Button>
        </ErrorBanner>
      )}
      <div className="personal-hub-scroll" key={section}>
        {section === 'inbox' ? (
          <Inbox data={data} />
        ) : section === 'notifications' ? (
          <Notifications data={data} />
        ) : (
          <Records profiles={data.profiles} shared={section === 'shared'} />
        )}
      </div>
    </>
  )
}

const priorityLabel = { high: '高优先级', normal: '普通', low: '低优先级' }
const snoozeOptions = [
  { label: '15 分钟后', minutes: 15 },
  { label: '1 小时后', minutes: 60 },
  { label: '明天 09:00（本机时间）', minutes: null }
]

function reminderTime(minutes: number | null) {
  const date = new Date()
  if (minutes === null) {
    date.setDate(date.getDate() + 1)
    date.setHours(9, 0, 0, 0)
  } else {
    date.setTime(date.getTime() + minutes * 60_000)
  }

  return Math.floor(date.getTime() / 1000)
}

function Inbox({ data }: { data: Hub }) {
  const [onlyUnread, setOnlyUnread] = useState(false)
  const [confirmAll, setConfirmAll] = useState(false)
  const change = useHubChange()
  const now = Date.now() / 1000
  const items = onlyUnread ? data.items.filter(item => !item.read && (item.snoozed_until ?? 0) <= now) : data.items

  return (
    <>
      <div className="personal-hub-line">
        <strong>{data.unread ? `${data.unread} 条未读` : '暂无未读'}</strong>
        <Button
          aria-pressed={onlyUnread}
          className="ms-auto"
          onClick={() => setOnlyUnread(!onlyUnread)}
          size="sm"
          variant={onlyUnread ? 'secondary' : 'ghost'}
        >
          只看未读
        </Button>
        <Button
          disabled={!data.unread || change.isPending}
          onClick={() => setConfirmAll(true)}
          size="sm"
          variant="outline"
        >
          全部标为已读
        </Button>
      </div>
      {change.isError && <ErrorBanner>操作失败，请刷新后重试。</ErrorBanner>}
      {!items.length && <EmptyState title={onlyUnread ? '没有未读消息' : '暂无消息'} />}
      {items.map(item => (
        <article className="personal-hub-item" key={item.id}>
          <div className="personal-hub-line personal-hub-meta">
            <Badge variant={item.priority === 'high' ? 'destructive' : 'muted'}>{priorityLabel[item.priority]}</Badge>
            <span>{item.profile}</span>
            {item.count > 1 && <span>合并 {item.count} 次</span>}
            <time className="ms-auto">{localTime(item.created_at)}</time>
          </div>
          <h3>
            {!item.read && <Badge className="me-2">{(item.snoozed_until ?? 0) > now ? '已延后' : '未读'}</Badge>}
            {item.title}
          </h3>
          <p>{item.body}</p>
          <div className="personal-hub-line">
            {item.snoozed_until && item.snoozed_until > now ? (
              <span className="personal-hub-meta">提醒时间：{localTime(item.snoozed_until)}</span>
            ) : null}
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button className="ms-auto" disabled={change.isPending} size="sm" variant="ghost">
                  <Clock aria-hidden />
                  稍后提醒
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {snoozeOptions.map(({ label, minutes }) => (
                  <DropdownMenuItem
                    key={label}
                    onSelect={() =>
                      change.mutate({ action: 'snooze', body: { id: item.id, until: reminderTime(minutes) } })
                    }
                  >
                    {label}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
            {!item.read && (
              <Button
                disabled={change.isPending}
                onClick={() => change.mutate({ action: 'read', body: { id: item.id } })}
                size="sm"
                variant="secondary"
              >
                标为已读
              </Button>
            )}
          </div>
        </article>
      ))}
      <ConfirmDialog
        cancelLabel="取消"
        confirmLabel="全部标为已读"
        description="将所有助手的未读消息标为已读，不影响已延后的提醒。"
        onClose={() => setConfirmAll(false)}
        onConfirm={async () => {
          try {
            await change.mutateAsync({ action: 'read', body: { id: '*' } })
          } catch {
            throw new Error('标记失败，请重试。')
          }
        }}
        open={confirmAll}
        title="全部标为已读？"
      />
    </>
  )
}
