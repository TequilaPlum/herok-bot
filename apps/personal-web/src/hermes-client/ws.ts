import type { ZodType } from 'zod'
import { socketTicket, Unauthorized, uploadFile } from './rest'
import * as s from './schemas'

interface Hooks {
  ready: () => Promise<void>
  notice: (event: s.Notice) => void
  offline: (reason: string) => void
}
interface Pending {
  resolve: (value: unknown) => void
  reject: (reason: Error) => void
}
export const changes = new EventTarget()
export function refresh() {
  changes.dispatchEvent(new Event('refresh'))
}

export class Gateway {
  private socket?: WebSocket
  private closed = false
  private serial = 0
  private pending = new Map<number, Pending>()
  private interval = 0
  private timeout = 0
  private retries = 0
  private connected = false
  private profile: string
  private hooks: Hooks
  constructor(profile: string, hooks: Hooks) {
    this.profile = profile
    this.hooks = hooks
    document.addEventListener('visibilitychange', this.probe)
    window.addEventListener('online', this.probe)
    void this.dial()
  }
  private async dial() {
    try {
      const { ticket } = await socketTicket(this.profile)
      if (this.closed) return
      const url = new URL('/api/ws', location.href)
      url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
      const socket = (this.socket = new WebSocket(url, ['hermes-gateway-v1', 'hermes-gateway-ticket.' + ticket]))
      this.timeout = window.setTimeout(() => this.drop('网关连接超时'), 12000)
      socket.onclose = () => this.drop('连接中断')
      socket.onmessage = (event) => {
        try {
          this.receive(JSON.parse(event.data))
        } catch {
          this.drop('网关消息格式异常')
        }
      }
    } catch (e) {
      if (e instanceof Unauthorized) this.close()
      else this.drop('暂时无法连接网关')
    }
  }
  private receive(data: unknown) {
    const frame = s.frame.parse(data)
    if (!('method' in frame)) {
      const call = this.pending.get(frame.id)
      if ('error' in frame) call?.reject(Error(frame.error.message))
      else call?.resolve(frame.result)
      return
    }
    if ('id' in frame) {
      if (frame.method === 'approval')
        this.hooks.notice({ type: 'approval', payload: {}, session_id: frame.params.session_id })
      return
    }
    const { type, payload, session_id } = frame.params
    if (type === 'gateway.ready' && !this.connected) {
      s.ready.parse(payload)
      clearTimeout(this.timeout)
      this.connected = true
      this.interval = window.setInterval(() => this.ping(false), 25000)
      this.hooks
        .ready()
        .then(() => {
          this.retries = 0
        })
        .catch((e) => {
          if (this.connected) this.drop(e.message)
        })
    } else if (type === 'approval.request' || type === 'approval.settled') {
      s.approval.parse(payload)
      this.hooks.notice({ type: type === 'approval.request' ? 'approval' : 'settled', session_id, payload: {} })
    } else if (type === 'plugin.hermes-personal.urgent') {
      s.urgent.parse(payload)
      refresh()
    } else if (type === 'message.delta' || type === 'message.complete' || type === 'error') {
      const parsed = (type === 'message.delta' ? s.delta : s.completion).parse(payload)
      this.hooks.notice({ type, session_id, payload: parsed })
    }
  }
  private probe = () => this.ping(true)
  private ping(resume: boolean) {
    if (!document.hidden && this.connected) {
      const socket = this.socket
      this.rpc('gateway.ping', {}, s.pong, 8000)
        .then(() => {
          if (resume) refresh()
        })
        .catch(() => {
          if (socket === this.socket) this.drop('心跳超时')
        })
    }
  }
  private drop(reason: string) {
    clearInterval(this.interval)
    clearTimeout(this.timeout)
    this.connected = false
    if (this.socket) {
      this.socket.onclose = null
      this.socket.onmessage = null
      this.socket.close()
      this.socket = undefined
    }
    for (const p of this.pending.values()) p.reject(Error(reason))
    if (this.closed) return
    this.hooks.offline(reason)
    if (!this.closed)
      this.timeout = window.setTimeout(() => void this.dial(), Math.min(15000, 500 * 2 ** this.retries++))
  }
  close() {
    this.closed = true
    document.removeEventListener('visibilitychange', this.probe)
    window.removeEventListener('online', this.probe)
    this.drop('已断开')
  }
  private async rpc<T>(method: string, params: object, schema: ZodType<T>, ms = 30000) {
    const socket = this.socket
    if (!this.connected || socket?.readyState !== WebSocket.OPEN) throw Error('网关尚未连接')
    const id = ++this.serial
    let timer = 0
    try {
      const value = await new Promise<unknown>((resolve, reject) => {
        timer = window.setTimeout(() => reject(Error(method + ' 超时')), ms)
        this.pending.set(id, { resolve, reject })
        socket.send(JSON.stringify({ jsonrpc: '2.0', method, id, params }))
      })
      const parsed = schema.safeParse(value)
      if (!parsed.success) throw Error(`${method} 响应格式异常 ${parsed.error.issues[0].path.join('.')}`)
      return parsed.data
    } finally {
      clearTimeout(timer)
      this.pending.delete(id)
    }
  }
  displayStatus() {
    return this.rpc('display.status', { profile: this.profile }, s.displayStatus)
  }
  thumbnail() {
    return this.rpc('display.thumbnail', { profile: this.profile }, s.thumbnail)
  }
  startDesktop() {
    return this.rpc('display.start', { profile: this.profile }, s.displayStatus, 60000)
  }
  stopDesktop() {
    return this.rpc('display.stop', { profile: this.profile }, s.displayStopped)
  }
  catalog() {
    return this.rpc('connectors.catalog', { profile: this.profile }, s.catalog)
  }
  accounts() {
    return this.rpc('connectors.accounts', { profile: this.profile }, s.accounts)
  }
  connect(slug: string) {
    const params = s.connectParams.parse({ profile: this.profile, owner: { type: 'account' }, connectors: [slug] })
    return this.rpc('connectors.connect', params, s.connection)
  }
  transcript(session_id: string, limit: number, cursor?: string) {
    return this.rpc(
      'session.transcript',
      { profile: this.profile, session_id, order: 'latest', limit, cursor },
      s.transcript
    )
  }
  create(title: string) {
    return this.rpc('session.create', { profile: this.profile, title, source: 'desktop', hidden: true }, s.session)
  }
  resume(session_id: string, omit_messages = false) {
    const profile = this.profile
    return this.rpc('session.resume', { profile, session_id, source: 'desktop', omit_messages }, s.session)
  }
  async chat() {
    const title = 'Bot Chat'
    const {
      sessions: [row]
    } = await this.rpc('session.list', { profile: this.profile, title, include_hidden: true }, s.sessions)
    return row ? this.resume(row.resolved_id || row.id, true) : this.create(title)
  }
  async attach(session_id: string, file: File, image: boolean): Promise<s.Attachment> {
    const profile = this.profile
    if (image) {
      // The canonical owner switches to explicit attachments on runtime.describe.
      // No server queue (or image.detach) — only chips present at submit are sent.
      const socket = this.socket
      const encoded = await fileAsBase64(file)
      await this.rpc('runtime.describe', {}, s.runtime)
      if (socket !== this.socket) throw Error('连接已更换，请重新添加图片')
      return this.rpc(
        'image.attach_bytes',
        { session_id, profile, content_base64: encoded, filename: file.name },
        s.attachedImage,
        60000
      )
    }
    const { path, staged_upload } = await uploadFile(profile, file)
    return this.rpc('file.attach', { session_id, profile, path, staged_upload, name: file.name }, s.attachedFile)
  }
  async submit(session_id: string, text: string, reply_to?: s.Reply, images: { path: string; mime: string }[] = []) {
    const result = await this.rpc(
      'prompt.submit',
      {
        session_id,
        profile: this.profile,
        text,
        reply_to,
        attachments: images.length ? images : undefined,
        submission_id: crypto.randomUUID()
      },
      s.submitted
    )
    if (!('status' in result) || result.ref.session_id !== session_id) throw Error('消息未发送')
    if (result.status === 'unknown') throw Error('发送结果未确认，请先核对会话')
  }
}

function fileAsBase64(file: File) {
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(reader.error)
    reader.onload = () => resolve(String(reader.result).split(',')[1])
    reader.readAsDataURL(file)
  })
}
