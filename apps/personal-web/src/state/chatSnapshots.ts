import { api } from '../hermes-client/rest'
import { Gateway, refresh } from '../hermes-client/ws'
import { displayText } from './displayText'
import { canSend, prompt, type Composer, type Upload } from './composer'
import type { Notice, Session, Reply } from '../hermes-client/schemas'

export interface Message {
  id: string
  timestamp?: number
  revision: number
  streaming?: boolean
  role: Reply['author']
  text: string
  reply?: Reply
  images?: { name: string; url: string }[]
  rowId?: number
  messageId?: string
}
interface Snapshot extends Composer {
  messages: Message[]
  scrollTop: number | null
  lastMessageId?: string
  conversation: string
  busy: boolean
  connected: boolean
  error: string
}
const snapshots = new Map<string, Snapshot>()
const live = new Map<string, Chat>()
const idle = new Set<Chat>()
const limit = 128
const freshMs = 15000
const cacheKey = 'herok:chat-snapshots:v1'
const cacheLimit = 30
const cacheBots = 20
let saveTimer = 0
let sequence = 0

function emptySnapshot(): Snapshot {
  return {
    messages: [],
    draft: '',
    uploads: [],
    annotations: [],
    scrollTop: null,
    conversation: '',
    busy: false,
    connected: false,
    error: ''
  }
}

interface CachedBot {
  conversation: string
  preview: string
  lastTimestamp?: number
  messages: Pick<Message, 'id' | 'role' | 'text' | 'timestamp' | 'reply' | 'rowId' | 'messageId'>[]
}

function scheduleSave() {
  if (saveTimer || typeof localStorage === 'undefined') return
  saveTimer = window.setTimeout(() => {
    saveTimer = 0
    try {
      const payload: Record<string, CachedBot> = {}
      let count = 0
      for (const [slug, snap] of snapshots) {
        const saved = snap.messages
          .filter((m) => !m.streaming && !m.id.startsWith('live-') && m.text.trim())
          .slice(-cacheLimit)
          .map(({ id, role, text, timestamp, reply, rowId, messageId }) => ({
            id,
            role,
            text,
            timestamp,
            ...(reply ? { reply } : {}),
            ...(rowId !== undefined ? { rowId } : {}),
            ...(messageId !== undefined ? { messageId } : {})
          }))
        const preview = previews.get(slug) || ''
        const lastTimestamp = lastActivity.get(slug)
        if (!saved.length && !preview) continue
        payload[slug] = {
          conversation: snap.conversation,
          preview,
          ...(lastTimestamp ? { lastTimestamp } : {}),
          messages: saved
        }
        if (++count >= cacheBots) break
      }
      localStorage.setItem(cacheKey, JSON.stringify(payload))
    } catch {
      // Ignore storage quota or private-mode failures.
    }
  }, 250)
}
function line(role: Message['role'], text: string, reply?: Reply, images?: Message['images']): Message {
  const id = 'live-' + ++sequence
  return Object.freeze({
    role,
    text,
    id,
    reply,
    images,
    streaming: role === 'assistant',
    revision: 0,
    timestamp: Date.now()
  })
}
function history(rows: Session['messages'], previous: Message[]): Message[] {
  const cache = new Map(previous.map((m) => [m.id, m]))
  const excluded = new Set<string>()
  const messages = rows
    .map((m, i) => {
      const id = 'row-' + (m.row_id ?? m.id ?? 'index-' + i)
      const old = cache.get(id)
      const text = displayText(m)
      if (old && !text.trim()) excluded.add(id)
      const reply = m.display_metadata?.reply_to ?? old?.reply
      if (old && old.text === text && old.role === m.role && JSON.stringify(old.reply) === JSON.stringify(reply))
        return old
      return Object.freeze({
        id,
        text,
        role: m.role as Message['role'],
        reply,
        rowId: m.row_id ?? (typeof m.id === 'string' && /^\d+$/.test(m.id) ? Number(m.id) : undefined),
        messageId: m.message_id || (typeof m.id === 'string' ? m.id : undefined),
        timestamp: m.timestamp ? m.timestamp * 1000 : undefined,
        revision: old ? old.revision + 1 : 0
      })
    })
    .filter((m) => m.text.trim())
  // The SDK can omit display_kind. Remove matching cached rows even at either edge of a WS page.
  if (excluded.size) previous = previous.filter((m) => !excluded.has(m.id))
  if (!messages.length) return previous
  // The display transcript and the SDK have different page sizes and count tool rows differently.
  // Retain any older prefix already on screen, preserving row identities and enriched replies.
  const first = previous.findIndex((m) => m.id === messages[0].id)
  const last = previous.findIndex((m) => m.id === messages.at(-1)?.id)
  const newer = last < 0 ? [] : previous.slice(last + 1).filter((m) => !m.id.startsWith('live-'))
  return [...previous.slice(0, Math.max(0, first)), ...messages, ...newer].slice(-limit)
}
function releaseImages(messages: Message[], retained: Message[] = []) {
  for (const m of messages) {
    if (m.images && !retained.includes(m)) {
      for (const { url } of m.images) URL.revokeObjectURL(url)
    }
  }
}

export class Chat {
  private listeners = new Set<() => void>()
  private gateway?: Gateway
  private sid = ''
  private profile: string
  private view: Snapshot
  private segment = 0
  private expiry = 0
  private loadedAt = 0
  private loading = false
  private generation = 0
  constructor(profile: string) {
    this.profile = profile
    this.view = snapshots.get(profile) ?? emptySnapshot()
  }
  read = () => this.view
  connection = () => (this.view.connected ? this.gateway : undefined)
  update = (patch: Partial<Snapshot>) => {
    if (patch.messages) {
      patch.lastMessageId = patch.messages.at(-1)?.id
      releaseImages(this.view.messages, patch.messages)
    }
    this.view = { ...this.view, ...patch }
    snapshots.set(this.profile, this.view)
    if (patch.messages && (!this.view.busy || patch.draft !== undefined)) {
      const last = patch.messages.findLast((m) => m.text.trim() || m.images?.length)
      setPreview(
        this.profile,
        last?.images?.length && !last.text.trim() ? '[图片]' : plainPreview(last?.text || ''),
        last?.timestamp
      )
      scheduleSave()
    }
    for (const listener of this.listeners) listener()
  }
  hydrate = (rows: Session['messages'], conversation: string) => {
    if (this.view.busy || (!conversation && !rows.length)) return
    const next = history(rows, this.view.messages)
    if (next !== this.view.messages || (conversation && conversation !== this.view.conversation)) {
      this.update({ messages: next, conversation: conversation || this.view.conversation })
    }
  }
  scroll = (scrollTop: number | null) => {
    this.view = { ...this.view, scrollTop }
    snapshots.set(this.profile, this.view)
  }
  private async loadHistory() {
    if (this.loading || this.view.busy || Date.now() - this.loadedAt < freshMs) return
    this.loading = true
    const version = this.generation
    try {
      const result = await api(this.profile).chatHistory(80)
      if (version !== this.generation || (!result.session_id && !result.messages.length)) return
      this.loadedAt = Date.now()
      this.update({
        messages: history(result.messages, this.view.messages),
        conversation: result.session_id || this.view.conversation
      })
    } catch {
      // A server mid-upgrade can still supply the display transcript via the gateway.
    } finally {
      this.loading = false
    }
  }
  private ready = async () => {
    const gateway = this.gateway!
    const session = await gateway.chat()
    if (this.gateway !== gateway) return
    this.sid = session.session_id
    const busy = !!(session.running || session.inflight?.streaming)
    const saved = this.view.messages.filter((m) => !m.streaming)
    const tail = busy ? [line('assistant', session.inflight?.assistant || '')] : []
    if (busy) this.generation++
    this.update({
      connected: true,
      error: session.prompts?.some((p) => p.kind === 'approval') ? '等待审批，请在原生客户端确认' : '',
      busy,
      messages: [...saved, ...tail],
      conversation: session.stored_session_id || session.resumed || this.sid
    })
    this.release()
    // The SDK lacks reply_to. Enrich the same rows without depending on agent boot for first paint.
    const version = this.generation
    const page = await gateway.transcript(this.sid, limit).catch(() => undefined)
    if (version !== this.generation || this.gateway !== gateway) return
    if (!page) {
      if (!this.view.messages.length && !this.loading) this.update({ error: '暂时无法读取历史消息' })
      return
    }
    const rows = this.view.messages.filter((m) => !m.streaming)
    const messages = history(page.rows, rows)
    if (messages !== rows) {
      this.generation++
      this.loadedAt = Date.now()
      this.update({ messages: [...messages, ...tail] })
    }
  }
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    clearTimeout(this.expiry)
    idle.delete(this)
    void this.loadHistory()
    if (!this.gateway) {
      this.gateway = new Gateway(this.profile, {
        ready: this.ready,
        notice: this.receive,
        offline: (reason) => this.update({ connected: false, error: reason + '，正在重连' })
      })
      this.trim()
    }
    return () => {
      this.listeners.delete(listener)
      this.release()
    }
  }
  private trim() {
    for (const chat of idle) {
      if (live.size <= 3) break
      chat.close()
    }
  }
  private release() {
    if (this.listeners.size || !this.gateway) return
    if (this.view.busy || this.view.uploads.some((u) => !u.result && !u.error)) {
      idle.delete(this)
      clearTimeout(this.expiry)
    } else if (!idle.has(this)) {
      idle.add(this)
      this.expiry = window.setTimeout(() => this.close(), 30000)
      this.trim()
    }
  }
  close() {
    this.generation++
    clearTimeout(this.expiry)
    idle.delete(this)
    this.gateway?.close()
    this.gateway = undefined
    live.delete(this.profile)
    this.update({ connected: false })
  }
  private receive = ({ session_id, type, payload }: Notice) => {
    if (session_id !== this.sid) return
    if (type === 'approval') {
      this.update({ error: '等待审批，请在原生客户端确认' })
      return
    }
    if (type === 'settled') {
      this.update({ error: '' })
      return
    }
    const rows = this.view.messages
    const last = rows.at(-1)
    const streaming = last?.streaming
    const bubble = streaming ? last : line('assistant', '')
    const done = type !== 'message.delta'
    if (!done && !payload.text) return
    const error = type === 'error' || payload.status === 'error'
    const segment = payload.segment ?? 0
    const start = segment === this.segment ? bubble.text : ''
    this.segment = segment
    const text = done
      ? payload.text || bubble.text || payload.error || payload.message || ''
      : start + (payload.text ?? '').slice(Math.max(0, start.length - (payload.offset ?? start.length)))
    this.generation++
    const message = Object.freeze({ ...bubble, text, streaming: !done, revision: bubble.revision + 1 })
    const prior = streaming ? rows.slice(0, -1) : rows
    this.update({
      busy: !done,
      error: error ? payload.error || payload.message || '回复失败' : '',
      messages: done && !text.trim() ? prior : [...prior, message].slice(-limit)
    })
    if (done) refresh()
    this.release()
  }
  attach(files: FileList) {
    if (!files.length) return
    const gateway = this.connection()
    if (!gateway) {
      this.update({ error: '请在连接恢复后重新添加附件' })
      return
    }
    const uploads: Upload[] = Array.from(files, (file) => ({
      id: crypto.randomUUID(),
      file,
      image:
        /^image\/(png|jpeg|gif|webp|bmp)$/i.test(file.type) ||
        (!file.type && /\.(png|jpe?g|gif|webp|bmp)$/i.test(file.name))
    }))
    this.update({ uploads: [...this.view.uploads, ...uploads] })
    for (const upload of uploads) void this.stage(gateway, upload)
  }
  private async stage(gateway: Gateway, upload: Upload) {
    let patch: Partial<Upload>
    try {
      if (upload.file.size > (upload.image ? 25 : 16) * 1024 * 1024)
        throw Error('超过 ' + (upload.image ? 25 : 16) + ' MiB')
      if (upload.image && !upload.file.size) throw Error('图片为空')
      patch = { result: await gateway.attach(this.sid, upload.file, upload.image) }
    } catch (e) {
      patch = { error: e instanceof Error ? e.message : '上传失败' }
    }
    if (this.gateway !== gateway || !this.view.uploads.includes(upload)) return
    this.update({ uploads: this.view.uploads.map((u) => (u === upload ? { ...u, ...patch } : u)) })
    this.release()
  }
  async send() {
    const { draft, messages, busy, connected, quote, annotations, uploads } = this.view
    if (!canSend(this.view) || busy || !connected || !this.gateway) return
    const { text, images } = prompt(this.view)
    if (images.length > 10) {
      this.update({ error: '每条消息最多添加 10 张图片' })
      return
    }
    this.generation++
    this.scroll(null)
    const previews = uploads
      .filter((u) => u.image)
      .map(({ file }) => ({
        name: file.name,
        url: URL.createObjectURL(file)
      }))
    this.segment = 0
    this.update({
      draft: '',
      quote: undefined,
      annotations: [],
      uploads: [],
      error: '',
      busy: true,
      messages: [...messages, line('user', text, quote, previews.length ? previews : undefined), line('assistant', '')]
    })
    const gateway = this.gateway
    try {
      await gateway.submit(this.sid, text, quote, images)
    } catch (e) {
      if (this.gateway !== gateway) return
      this.update({
        draft: [draft, this.view.draft].filter(Boolean).join('\n'),
        quote: this.view.quote ?? quote,
        annotations: [...annotations, ...this.view.annotations],
        uploads: [...uploads, ...this.view.uploads],
        messages,
        busy: false,
        error: String(e)
      })
      this.release()
    }
  }
}
export function chatFor(profile: string) {
  let chat = live.get(profile)
  if (!chat) {
    chat = new Chat(profile)
    live.set(profile, chat)
  }
  return chat
}
export function clearChats() {
  clearTimeout(saveTimer)
  saveTimer = 0
  for (const chat of live.values()) chat.close()
  for (const snapshot of snapshots.values()) releaseImages(snapshot.messages)
  snapshots.clear()
  previews.clear()
  lastActivity.clear()
  bootstrapped.clear()
  previewEpoch++
  try {
    localStorage.removeItem(cacheKey)
  } catch {
    // Ignore restricted storage.
  }
}

const previews = new Map<string, string>()
const lastActivity = new Map<string, number>()
const previewListeners = new Set<() => void>()
const bootstrapped = new Set<string>()
let previewEpoch = 0
try {
  const raw = typeof localStorage !== 'undefined' ? localStorage.getItem(cacheKey) : null
  if (raw) {
    const parsed = JSON.parse(raw) as Record<string, CachedBot>
    if (parsed && typeof parsed === 'object') {
      for (const [slug, item] of Object.entries(parsed)) {
        if (!item || typeof item !== 'object' || !Array.isArray(item.messages)) continue
        const messages: Message[] = item.messages
          .filter(
            (m) =>
              m &&
              typeof m.id === 'string' &&
              (m.role === 'user' || m.role === 'assistant') &&
              typeof m.text === 'string' &&
              m.text.trim()
          )
          .slice(-cacheLimit)
          .map((m) => Object.freeze({ ...m, revision: 0 }))
        if (messages.length) {
          snapshots.set(slug, {
            ...emptySnapshot(),
            messages,
            lastMessageId: messages.at(-1)?.id,
            conversation: typeof item.conversation === 'string' ? item.conversation : ''
          })
        }
        if (typeof item.preview === 'string' && item.preview) previews.set(slug, item.preview)
        const ts =
          typeof item.lastTimestamp === 'number' && Number.isFinite(item.lastTimestamp)
            ? item.lastTimestamp
            : (messages.at(-1)?.timestamp ?? 0)
        if (ts > 0) lastActivity.set(slug, ts)
      }
    }
  }
} catch {
  // Ignore malformed or inaccessible local cache.
}

export function subscribePreviews(listener: () => void) {
  previewListeners.add(listener)
  return () => {
    previewListeners.delete(listener)
  }
}
export const previewFor = (slug: string) => previews.get(slug)
export const lastActivityFor = (slug: string) => lastActivity.get(slug) ?? 0
export const previewVersion = () => previewEpoch

export function plainPreview(text: string) {
  return Array.from(
    text
      .replace(/MEDIA:(?:"[^"\n]+"|[^\s`]+)/g, '')
      .replace(/!?\[([^\]\n]*)\]\([^\n)]*\)/g, '$1')
      .replace(/^\s*(?:```[^\n]*|---+\s*$|(?:#{1,6}|>+|[-*+]|\d+[.)])\s+)/gm, '')
      .replace(/`+|\*+|__+|~~+/g, '')
      .replace(/\s+/g, ' ')
      .trim()
  )
    .slice(0, 160)
    .join('')
}
function setPreview(slug: string, text: string, timestampMs?: number) {
  const prevText = previews.get(slug)
  const prevTs = lastActivity.get(slug) ?? 0
  const nextTs = timestampMs && Number.isFinite(timestampMs) ? Math.max(prevTs, timestampMs) : prevTs
  if (prevText === text && nextTs === prevTs) return
  previews.set(slug, text)
  if (nextTs > 0) lastActivity.set(slug, nextTs)
  previewEpoch++
  for (const listener of previewListeners) listener()
}

export function bootstrapChats(slugs: string[], force = false) {
  const missing = force ? slugs : slugs.filter((slug) => !bootstrapped.has(slug))
  if (!missing.length) return () => {}
  let cancelled = false
  void api('default')
    .chatBootstrap(cacheLimit)
    .then(
      (result) => {
        if (cancelled) return
        for (const [slug, data] of Object.entries(result.bots)) {
          bootstrapped.add(slug)
          const last = data.messages.at(-1)
          const tsMs = last?.timestamp ? last.timestamp * 1000 : 0
          setPreview(slug, last && displayText(last) ? data.preview : '', tsMs)
          const active = live.get(slug)
          if (active) {
            active.hydrate(data.messages, data.session_id)
          } else if (data.messages.length || data.session_id) {
            const existing = snapshots.get(slug) ?? emptySnapshot()
            const messages = history(data.messages, existing.messages)
            snapshots.set(slug, {
              ...existing,
              messages,
              lastMessageId: messages.at(-1)?.id,
              conversation: data.session_id || existing.conversation
            })
          }
        }
        scheduleSave()
      },
      () => {
        if (!cancelled) void prefetchPreviews(missing)
      }
    )
  return () => {
    cancelled = true
  }
}

export function prefetchPreviews(slugs: string[]) {
  let cancelled = false
  async function read(batch: string[]) {
    for (const slug of batch) {
      if (cancelled) return
      if (live.has(slug) || previews.has(slug)) continue
      const result = await api(slug)
        .chatHistory(1)
        .catch(() => undefined)
      if (!cancelled && result && !previews.has(slug)) {
        const last = result.messages.at(-1)
        setPreview(slug, last && displayText(last) ? result.preview : '', last?.timestamp ? last.timestamp * 1000 : 0)
      }
    }
  }
  // Bound concurrency even on large rosters, leaving browser connections for the active chat.
  for (let i = 0; i < 2; i++) void read(slugs.filter((_, index) => index % 2 === i))
  return () => {
    cancelled = true
  }
}
