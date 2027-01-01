import type { z, ZodType } from 'zod'
import * as s from './schemas'

export const authExpired = new EventTarget()
export class Unauthorized extends Error {}
export class PluginNotFound extends Error {}
export class SourceError extends Error {
  constructor(readonly problem: s.ConnectorError) {
    super(problem.user_action)
  }
}
const attaching = new Map<string, Promise<z.infer<typeof s.attachPlugin> | null>>()
async function request<T>(url: string, schema: ZodType<T>, method = 'GET', body?: unknown, signal?: AbortSignal) {
  const timeout = AbortSignal.timeout(
    body instanceof FormData || url.includes('/connectors/') || url.includes('/distill/run') ? 120000 : 20000
  )
  const response = await fetch(url, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    ...(body instanceof FormData
      ? { body }
      : body === undefined
        ? {}
        : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  })
  if (response.status === 401) {
    if (!url.startsWith('/auth/')) authExpired.dispatchEvent(new Event('expired'))
    throw new Unauthorized('请检查账号和密码后重新登录')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const problem = s.connectorError.safeParse(data)
    if (problem.success) throw new SourceError(problem.data)
    if (response.status === 404 && data?.detail === 'Plugin not found') throw new PluginNotFound('Plugin not found')
    throw Error(typeof data?.detail === 'string' ? data.detail : `请求失败（${response.status}）`)
  }
  const parsed = schema.safeParse(data)
  if (!parsed.success) throw Error(`响应格式异常 ${url.split('?')[0]} ${parsed.error.issues[0].path.join('.')}`)
  return parsed.data
}
export const login = (username: string, password: string) =>
  request('/auth/password-login', s.login, 'POST', { provider: 'basic', username, password })
export const socketTicket = (profile: string) =>
  request('/api/webapp/socket-ticket?' + new URLSearchParams({ socket: 'gateway', profile }), s.ticket, 'POST')
export async function uploadFile(profile: string, file: File) {
  const form = new FormData()
  form.append('file', file)
  const receipt = await request('/api/chat/file-upload?' + new URLSearchParams({ profile }), s.upload, 'POST', form)
  if (receipt.size !== file.size) throw Error('文件上传不完整，请重试')
  return receipt
}
export async function previewImage(profile: string, path: string, signal?: AbortSignal) {
  const { dataUrl } = await request('/api/fs/read-data-url?' + new URLSearchParams({ profile, path }), s.imagePreview, 'GET', undefined, signal)
  return dataUrl
}
export async function mediaUrl(profile: string, path: string, route: 'stream' | 'download') {
  const { ticket } = await request('/api/files/ticket', s.ticket, 'POST', { route, path, profile })
  return (
    (route === 'download' ? '/api/fs/download?' : '/api/files/stream?') + new URLSearchParams({ path, profile, ticket })
  )
}
export function fileRawUrl(profile: string, path: string, base?: string, opt = false) {
  // Always serve via the in-process default gateway scope with explicit owner to avoid secondary plugin-host IPC serialization.
  const params = new URLSearchParams({ profile: 'default', path })
  if (profile && profile !== 'default') params.set('owner', profile)
  if (base) params.set('base', base)
  if (opt) params.set('opt', '1')
  return '/api/plugins/hermes-personal/files/raw?' + params
}

async function healProfilePlugin(profile: string) {
  let job = attaching.get(profile)
  if (!job) {
    job = request(
      `/api/plugins/hermes-personal/studio/bots/${encodeURIComponent(profile)}/attach-plugin?profile=default`,
      s.attachPlugin,
      'POST',
      { force: false }
    )
      .catch(() => null)
      .finally(() => {
        attaching.delete(profile)
      })
    attaching.set(profile, job)
  }
  return job
}

export function api(profile: string) {
  const call = async <T>(
    path: string,
    schema: ZodType<T>,
    method = 'GET',
    body?: unknown,
    query?: Record<string, string>
  ): Promise<T> => {
    const url = '/api/plugins/hermes-personal/' + path + '?' + new URLSearchParams({ ...query, profile })
    try {
      return await request(url, schema, method, body)
    } catch (err) {
      if (err instanceof PluginNotFound && profile !== 'default') {
        const result = await healProfilePlugin(profile)
        if (result?.disabled) throw Error('该助理已禁用 hermes-personal 插件，请先在配置中启用后再试')
        if (result?.plugin_enabled) return await request(url, schema, method, body)
      }
      throw err
    }
  }
  return {
    chatHistory: (limit = 80) => call('chat/history', s.chatHistory, 'GET', undefined, { limit: String(limit) }),
    chatBootstrap: (limit = 30) => call('chat/bootstrap', s.chatBootstrap, 'GET', undefined, { limit: String(limit) }),
    pins: () => call('chat/pins', s.pinsResponse),
    pin: (body: { content: string; message_id?: string; author?: 'user' | 'assistant' }) =>
      call('chat/pins', s.pinItem, 'POST', body),
    unpin: (key: string | number) => call(`chat/pins/${encodeURIComponent(String(key))}`, s.removedPin, 'DELETE'),
    fileTree: (dir = '', q = '') =>
      request(
        '/api/plugins/hermes-personal/files/tree?' +
          new URLSearchParams({ dir, q, profile: 'default', ...(profile !== 'default' ? { owner: profile } : {}) }),
        s.fileTree
      ),
    filePreview: (path: string) =>
      request(
        '/api/plugins/hermes-personal/files/preview?' +
          new URLSearchParams({ path, profile: 'default', ...(profile !== 'default' ? { owner: profile } : {}) }),
        s.filePreview
      ),
    health: () => call('health', s.health),
    bots: () => call('studio/bots', s.bot.array()),
    presets: () => call('studio/presets', s.presets),
    preview: (prompt: string, preset_id?: string) =>
      call('studio/blueprint', s.blueprint, 'POST', { prompt, preset_id }),
    forge: (blueprint: s.Blueprint) => call('studio/bots', s.blueprint, 'POST', { blueprint, inherit_model: true }),
    attachPlugin: (slug: string, force = false) =>
      call(`studio/bots/${encodeURIComponent(slug)}/attach-plugin`, s.attachPlugin, 'POST', { force }),
    clone: (new_slug: string, new_display_name?: string) =>
      call(`studio/bots/${encodeURIComponent(profile)}/clone`, s.blueprint, 'POST', { new_slug, new_display_name }),
    distillStatus: () => call('memory/distill/status', s.distillation.array()),
    distill: (force = false) => call('memory/distill/run', s.distillation, 'POST', { force }),
    core: () => call('memory/shared-core', s.core, 'GET', undefined, { all_scopes: 'true' }),
    saveFact: (body: object) => call('memory/shared-core/facts', s.fact, 'POST', body),
    saveEvent: (body: object) => call('memory/shared-core/events', s.event, 'POST', body),
    remove: (kind: 'facts' | 'events', id: number) => call(`memory/shared-core/${kind}/${id}`, s.revoked, 'DELETE'),
    feed: () => call('memory/team-events', s.team.array()),
    publish: (body: object) => call('memory/team-events', s.team, 'POST', body),
    revoke: (id: number) => call(`memory/team-events/${id}/revoke`, s.team, 'POST'),
    privateData: () => call('memory/private', s.privateData),
    remember: (body: object) => call('memory/private/facts', s.memory, 'POST', body),
    forget: (id: number) => call(`memory/private/facts/${id}/forget`, s.forgotten, 'POST'),
    rollback: (version: number) => call('memory/private/rollback', s.rollback, 'POST', { version }),
    suggestions: (conversation_id: string, recent_media: string) =>
      call('suggestions', s.suggestions, 'GET', undefined, { conversation_id, recent_media }),
    tasks: () => call('handoffs', s.handoff.array()),
    assign: (todo: boolean, body: { target_bot: string; goal: string; known_facts: string; artifacts: string }) =>
      call('handoffs/' + (todo ? 'todo' : 'dispatch'), s.handoff, 'POST', body),
    transition: (
      id: number,
      status: Exclude<s.HandoffRecord['status'], 'queued'>,
      fields: Record<string, string> = {}
    ) => call(`handoffs/${id}/status`, s.handoff, 'POST', { status, ...fields }),
    bring: (id: number) => call(`handoffs/${id}/bring-back`, s.card, 'POST'),
    inbox: () => call('proactive/inbox', s.item.array()),
    mark: (id: number, action: 'read' | 'dismiss') => call(`proactive/inbox/${id}/${action}`, s.item, 'POST'),
    evaluate: (title: string, body: string) => call('proactive/evaluate', s.decision, 'POST', { title, body }),
    platforms: () => call('connectors/platforms', s.platformInfo.array()),
    fetchMedia: (url: string, refresh = false) => call('connectors/fetch', s.mediaItem, 'POST', { url, refresh }),
    mediaCache: () => call('connectors/cache', s.mediaItem.array()),
    sources: () => call('connectors/subscriptions', s.source.array()),
    addSource: (body: s.NewSource) => call('connectors/subscriptions', s.source, 'POST', body),
    deleteSource: (id: number) => call(`connectors/subscriptions/${id}`, s.source, 'DELETE'),
    pollSources: () => call('connectors/subscriptions/poll', s.pollResult, 'POST'),
    lamps: () => call('proactive/health', s.lamps),
    preferences: () => call('proactive/preferences', s.prefs),
    configure: (body: object) => call('proactive/preferences', s.prefs, 'PUT', body),
    routines: () => call('proactive/routines', s.routine.array()),
    setRoutine: (id: number, enabled: boolean, schedule: string) =>
      call(`proactive/routines/${id}`, s.routine, 'PATCH', { enabled, schedule }),
    push: () => call('proactive/push/status', s.push),
    subscribe: (sub: PushSubscription) => call('proactive/push/subscribe', s.push, 'POST', sub.toJSON()),
    unsubscribe: (endpoint: string) => call('proactive/push/subscribe', s.push, 'DELETE', { endpoint }),
    testPush: () => call('proactive/push/test', s.testPush, 'POST')
  }
}
export type Client = ReturnType<typeof api>
