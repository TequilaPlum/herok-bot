import { type FormEvent, useId, useState } from 'react'

import { useDebounced } from '@/app/hooks/use-debounced'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ConfirmDialog } from '@/components/ui/confirm-dialog'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogTitle } from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { ErrorBanner } from '@/components/ui/error-state'
import { Input } from '@/components/ui/input'
import { Loader } from '@/components/ui/loader'
import { SearchField } from '@/components/ui/search-field'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { Plus } from '@/lib/icons'

import { type HubRecord, localTime, type RecordDraft, type RecordScope, useHubChange, useRecords } from './api'

interface RecordsProps {
  profiles: string[]
  shared: boolean
}

export function Records({ profiles, shared }: RecordsProps) {
  const [owner, setOwner] = useState('')
  const profile = profiles.includes(owner) ? owner : profiles.includes('default') ? 'default' : profiles[0]
  const label = shared ? '写入身份' : '所属助手'
  const id = useId()

  if (!profile) {
    return <EmptyState title="暂无可用助手" />
  }

  return (
    <>
      <div className="personal-hub-line">
        <label htmlFor={id}>{label}</label>
        <Select onValueChange={setOwner} value={profile}>
          <SelectTrigger aria-label={label} className="min-w-0 flex-1 truncate" id={id} size="sm">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {profiles.map(name => (
              <SelectItem key={name} value={name}>
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <p className="personal-hub-meta">
        {shared
          ? '所有助手都能读取和修改共享记忆。请勿保存密码或密钥。'
          : `私有 · 仅 ${profile} 使用，不与其他助手共享。`}
      </p>
      {/* Discard the previous owner's search, results and edit target together. */}
      <RecordList key={profile} profile={profile} shared={shared} />
    </>
  )
}

function RecordList(scope: RecordScope) {
  const [search, setSearch] = useState('')
  const query = useDebounced(search.trim(), 250)
  const records = useRecords(scope, query)
  const [editor, setEditor] = useState<HubRecord | 'new' | null>(null)
  const [deleting, setDeleting] = useState<HubRecord | null>(null)
  const change = useHubChange()
  const label = scope.shared ? '共享记忆' : '业务记录'

  return (
    <>
      <div className="personal-hub-line">
        <SearchField
          aria-label={`搜索${label}`}
          containerClassName="min-w-0 flex-1"
          loading={records.isFetching}
          onChange={value => setSearch(value.slice(0, 512))}
          onClear={() => setSearch('')}
          placeholder="搜索标题、内容或字段"
          value={search}
        />
        <Button onClick={() => setEditor('new')} size="sm">
          <Plus aria-hidden />
          新建{label}
        </Button>
      </div>
      {records.isError && (
        <ErrorBanner>
          读取失败。
          <Button onClick={() => void records.refetch()} variant="link">
            重试
          </Button>
        </ErrorBanner>
      )}
      {records.isPending && <Loader className="mx-auto size-8" label="正在读取记录" />}
      {!records.isError && records.data?.records.length === 0 && (
        <EmptyState title={query ? '未找到匹配的记录' : `暂无${label}`} />
      )}
      {records.data?.records.map(record => (
        <article className="personal-hub-item" key={record.id}>
          <div className="personal-hub-line personal-hub-meta">
            <Badge variant="muted">{record.kind}</Badge>
            <span>更新人：{record.author}</span>
            <time className="ms-auto">{localTime(record.updated_at)}</time>
          </div>
          <h3>{record.title}</h3>
          {record.body && <p>{record.body}</p>}
          {Object.keys(record.fields).length > 0 && (
            <details>
              <summary>结构化字段（JSON）</summary>
              <pre>{JSON.stringify(record.fields, null, 2)}</pre>
            </details>
          )}
          <div className="personal-hub-line justify-end">
            <Button onClick={() => setDeleting(record)} size="sm" variant="ghost">
              删除
            </Button>
            <Button onClick={() => setEditor(record)} size="sm" variant="secondary">
              编辑
            </Button>
          </div>
        </article>
      ))}
      {editor && (
        <RecordEditor onClose={() => setEditor(null)} record={editor === 'new' ? null : editor} scope={scope} />
      )}
      {deleting && (
        <ConfirmDialog
          cancelLabel="取消"
          confirmLabel="确认删除"
          description={`将删除「${deleting.title}」。${scope.shared ? '所有助手都将失去这条记忆。' : `仅影响 ${scope.profile} 的私有记录。`}此操作无法撤销。`}
          destructive
          onClose={() => setDeleting(null)}
          onConfirm={async () => {
            try {
              await change.mutateAsync({ action: 'delete-record', body: { ...scope, id: deleting.id } })
            } catch {
              throw new Error('删除失败，请重试。')
            }
          }}
          open
          title={`删除${label}？`}
        />
      )}
    </>
  )
}

interface EditorProps {
  scope: RecordScope
  record: HubRecord | null
  onClose: () => void
}

function RecordEditor({ scope, record, onClose }: EditorProps) {
  const change = useHubChange()
  const [error, setError] = useState('')
  const [sharing, setSharing] = useState<RecordDraft | null>(null)
  const { profile, shared } = scope
  const label = shared ? '共享记忆' : '私有业务记录'

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const kind = String(form.get('kind')).trim()
    const title = String(form.get('title')).trim()
    const body = String(form.get('body'))
    if (!kind || !title) {
      setError('请填写类型和标题。')
      return
    }
    let fields: Record<string, unknown>
    try {
      const raw = String(form.get('fields')).trim() || '{}'
      fields = JSON.parse(raw)
      if (!fields || typeof fields !== 'object' || Array.isArray(fields)) {
        throw new Error()
      }
    } catch {
      setError('结构化字段必须是 JSON 对象，例如 {"状态":"待处理"}。')
      return
    }
    setError('')
    const draft = { ...(record ? { id: record.id } : {}), kind, title, body, fields }
    if (shared) {
      setSharing(draft)
    } else {
      change.mutate({ action: 'records', body: { ...scope, ...draft } }, { onSuccess: onClose })
    }
  }

  return (
    <Dialog onOpenChange={next => !next && !change.isPending && onClose()} open>
      <DialogContent>
        <DialogTitle>
          {record ? '编辑' : '新建'}
          {label}
        </DialogTitle>
        <DialogDescription>
          {shared ? `以 ${profile} 的身份写入，所有助手可见。` : `仅保存至 ${profile}，不会共享。`}
        </DialogDescription>
        <form className="personal-hub-stack" onSubmit={submit}>
          <label>
            类型
            <Input defaultValue={record?.kind ?? (shared ? 'memory' : 'note')} maxLength={64} name="kind" required />
          </label>
          <label>
            标题
            <Input defaultValue={record?.title} maxLength={256} name="title" required />
          </label>
          <label>
            内容
            <Textarea defaultValue={record?.body} maxLength={65536} name="body" rows={4} />
          </label>
          <label>
            结构化字段（JSON 对象）
            <Textarea
              className="font-mono"
              defaultValue={JSON.stringify(record?.fields ?? {}, null, 2)}
              name="fields"
              rows={3}
            />
          </label>
          {(error || change.isError) && (
            <div role="alert">
              <ErrorBanner>{error || '保存失败，请检查内容后重试。'}</ErrorBanner>
            </div>
          )}
          <DialogFooter>
            <Button disabled={change.isPending} onClick={onClose} type="button" variant="secondary">
              取消
            </Button>
            <Button loading={change.isPending} type="submit">
              {shared ? '保存并共享' : '保存私有记录'}
            </Button>
          </DialogFooter>
        </form>
        {sharing && (
          <ConfirmDialog
            cancelLabel="返回编辑"
            confirmLabel="确认共享"
            description={`以 ${profile} 的身份保存「${sharing.title}」后，所有助手都可以读取和修改它。`}
            onClose={() => setSharing(null)}
            onConfirm={async () => {
              try {
                await change.mutateAsync({ action: 'records', body: { ...scope, ...sharing } })
                onClose()
              } catch {
                throw new Error('共享失败，请重试。')
              }
            }}
            open
            title="共享给所有助手？"
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
