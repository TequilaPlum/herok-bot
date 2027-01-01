import { z } from 'zod'

const str = z.string(),
  id = z.int(),
  flag = z.boolean(),
  list = str.array(),
  date = str.nullable()
const lamp = z.object({ status: z.enum(['ok', 'warn', 'error']), message: str })
export const lamps = z.object({
  cron: lamp,
  inbox: lamp,
  push: lamp,
  review: lamp,
  event_bus: lamp,
  distiller: lamp,
  studio: lamp,
  connectors: lamp
})
export const distillation = z.object({
  bot_slug: str,
  last_run_at: date,
  last_status: z.enum(['ok', 'skipped', 'error']).nullable(),
  last_summary: str,
  last_counts: z.object({ shared_facts: id, key_events: id, private_memories: id, team_shares: id, pruned: id }),
  last_error: str
})
export const health = z.object({
  status: z.literal('ok'),
  plugin: z.literal('hermes-personal'),
  api_version: str,
  process_role: str,
  subsystems: list,
  health: lamps
})
export const login = z.object({ ok: z.literal(true), next: str })
export const ticket = z.object({ ticket: str.min(1) })
export const presets = z.array(
  z.object({ id: str, name: str, role: str, tags: list, skills: list, connectors: list, reminder: str })
)
export const blueprint = z.object({
  slug: str,
  display_name: str,
  role_summary: str,
  soul_markdown: str,
  recommended_skills: list,
  allowed_connectors: list,
  approval_policy: z.enum(['ask', 'read-only']),
  shared_memory_tags: list,
  share_targets: list,
  proactive_triggers: z.array(z.object({ title: str, schedule: str, enabled: flag })),
  opening_greeting: str.optional()
})
export const attachPlugin = z.object({
  slug: str,
  plugin_enabled: flag,
  changed: flag,
  disabled: flag.optional()
})
export const bot = z.object({
  slug: str,
  display_name: str,
  blueprint: blueprint.nullable(),
  has_soul: flag,
  skills_count: id,
  trigger_count: id,
  plugin_enabled: flag.optional()
})
export type Bot = z.infer<typeof bot>
export type Blueprint = z.infer<typeof blueprint>

export const handoff = z.object({
  id,
  action: z.enum(['dispatch_task', 'queue_todo']),
  source_bot: str,
  target_bot: str,
  goal: str,
  context_brief: str,
  artifacts: list,
  status: z.enum(['queued', 'running', 'completed', 'failed', 'needs_approval']),
  result_summary: str,
  error: str,
  target_session_id: str,
  brought_back_at: date,
  created_at: str,
  updated_at: str
})
export type HandoffRecord = z.infer<typeof handoff>
export const card = z.object({ id, brought_back_at: str, source_bot: str, card: str })
export const suggestions = z.array(z.object({ id: str, label: str, prompt: str, reason: str, source: str })).max(3)
const importance = z.enum(['low', 'normal', 'high', 'urgent'])
export const category = z.enum(['identity', 'schedule', 'health', 'goal', 'preference', 'constraint'])
export const fact = z.object({ id, category, title: str, content: str, tags: list, allowed_bots: list })
export const event = z.object({
  id,
  title: str,
  summary: str,
  event_time: str,
  importance,
  tags: list,
  source_bot: str
})
export const core = z.object({ facts: fact.array(), events: event.array() })
export const revoked = z.object({ id, revoked: z.literal(true) })
export const team = z.object({
  id,
  source_bot: str,
  topic: str,
  summary: str,
  target_bots: list,
  target_tags: list,
  event_time: str,
  importance,
  ttl_days: id,
  expires_at: str,
  created_at: str,
  revoked_at: date
})
export const memory = z.object({
  id,
  tier: z.enum(['P1', 'P2']),
  topic_key: str,
  content: str,
  version: id,
  expires_at: date
})
export const privateData = z.object({
  facts: memory.array(),
  versions: z.array(z.object({ version: id, created_at: str })),
  styles: z.array(z.object({ scope: str, rule_key: str, instruction: str })),
  focus: z.object({ task: str, status: str }).nullable()
})
export const forgotten = z.object({ version: id, forgotten: z.literal(true) })
export const rollback = z.object({ version: id, restored_from: id })
export const decision = z.object({
  route: z.enum(['suppressed', 'inbox', 'urgent']),
  reason: str,
  matched_event_ids: id.array(),
  bypass_quiet_hours: flag,
  fingerprint: str,
  item_id: id.nullable(),
  push_status: str
})
export const item = z.object({
  id,
  source: str,
  bot: str,
  title: str,
  body: str,
  tags: list,
  route: z.enum(['urgent', 'inbox']),
  reason: str,
  created_at: str,
  read_at: date,
  dismissed_at: date,
  push_status: str
})
export const prefs = z.object({
  start_hour: id,
  end_hour: id,
  timezone: str,
  snooze_until: date,
  muted_topics: list,
  muted_bots: list
})
export const routine = z.object({
  id,
  bot: str,
  title: str,
  schedule: str,
  enabled: flag,
  state: str,
  next_run_at: date,
  last_result: date,
  last_run_at: date
})
export const push = z.object({ public_key: str, subscriptions: id, configured: flag })
export const testPush = z.object({
  status: z.enum(['delivered', 'error', 'no_subscriptions']),
  delivered: id,
  failed: id
})

const stagedUpload = z.object({ install_id: str.min(1), path: str.min(1), profile_home: str.min(1) })
export const upload = z.object({
  ok: z.literal(true),
  path: str.min(1),
  size: id.nonnegative(),
  staged_upload: stagedUpload.optional()
})
export const attachedFile = z.object({
  attached: z.literal(true),
  path: str.min(1),
  name: str.min(1),
  ref_text: str.startsWith('@file:').min(7)
})
export const runtime = z.object({ instance_id: str, profile_id: str, capabilities: list })
export const attachedImage = z.object({
  attached: z.literal(true),
  path: str.min(1),
  mime: z.enum(['image/png', 'image/jpeg', 'image/gif', 'image/webp'])
})
export type Attachment = z.infer<typeof attachedFile> | z.infer<typeof attachedImage>
const reply = z
  .object({
    author: z.enum(['assistant', 'user']),
    excerpt: str.trim().min(1),
    message_id: str.min(1).optional(),
    row_id: id.positive().optional()
  })
  .refine((r) => r.message_id || r.row_id)
export type Reply = z.infer<typeof reply>

const row = z.object({
  message_id: str.nullish(),
  display_metadata: z.object({ reply_to: reply.nullish().catch(undefined) }).nullish(),
  role: str,
  text: str.nullish(),
  content: z.unknown().optional(),
  timestamp: z.number().nullish(),
  row_id: id.nullish(),
  id: z.union([str, id]).nullish(),
  display_content: z.unknown().optional(),
  display_kind: str.nullish()
})
export const chatHistory = z.object({
  session_id: str,
  root_session_id: str,
  messages: z.array(
    z.object({
      id: str.min(1),
      row_id: id.nullish(),
      role: z.enum(['user', 'assistant']),
      display_kind: str.nullish(),
      display_metadata: z.object({ reply_to: reply.nullish().catch(undefined) }).nullish(),
      text: str,
      timestamp: z.number(),
      message_id: str.nullable()
    })
  ),
  preview: str
})
export const chatBootstrap = z.object({
  bots: z.record(str, chatHistory)
})
export const pinItem = z.object({
  id,
  message_id: str,
  author: z.enum(['user', 'assistant']),
  excerpt: str,
  content: str,
  pinned_by: str,
  pinned_at: str
})
export const pinsResponse = z.object({
  items: pinItem.array(),
  max_pins: id
})
export const removedPin = z.object({
  removed: z.literal(true),
  item: pinItem
})
export type PinItem = z.infer<typeof pinItem>
export const fileEntry = z.object({
  name: str,
  path: str,
  rel_path: str,
  kind: z.enum(['dir', 'file']),
  size: id.nonnegative(),
  mtime: z.number(),
  preview_kind: str
})
export const fileTree = z.object({
  dir: str,
  parent: str,
  entries: fileEntry.array()
})
export const filePreview = z.object({
  name: str,
  path: str,
  kind: z.enum(['markdown', 'html', 'pdf', 'image', 'audio', 'video', 'code', 'binary']),
  language: str,
  mime: str,
  size: id.nonnegative(),
  mtime: z.number(),
  truncated: flag,
  content: str,
  toc: z.array(z.object({ depth: id, text: str, index: id }))
})
export type FileEntry = z.infer<typeof fileEntry>
export type FilePreviewData = z.infer<typeof filePreview>
export const approval = z.object({ prompt_id: str, execution_generation: id })
export const session = z.object({
  session_id: str,
  stored_session_id: str.nullish(),
  resumed: str.nullish(),
  messages: row.array(),
  running: flag.nullish(),
  prompts: z.array(z.object({ kind: str })).optional(),
  inflight: z.object({ assistant: str.optional(), streaming: flag.optional(), user: str.optional() }).nullish()
})
export type Session = z.infer<typeof session>
export const transcript = z.object({ session_id: str, rows: row.array(), next_cursor: str.nullable(), reset: flag })
export const sessions = z.object({
  sessions: z.array(z.object({ id: str, resolved_id: str.nullish(), message_count: id.optional() }))
})
export const submitted = z.union([
  z.object({
    admission_id: str,
    ref: z.object({ profile_id: str, session_id: str }),
    sequence: id,
    status: z.enum(['queued', 'started', 'unknown', 'terminal']),
    outcome: str.nullable(),
    authority_epoch: id,
    execution_generation: id.nullable()
  }),
  z.object({ voice_stopped: z.literal(true) })
])
export const pong = z.object({ ok: z.literal(true) })
const envelope = z.object({ jsonrpc: z.literal('2.0') })
const payload = z.object({
  text: str.nullish(),
  status: str.nullish(),
  error: str.nullish(),
  message: str.nullish(),
  item_id: id.optional(),
  event_id: id.optional(),
  offset: id.nullish(),
  segment: id.nullish()
})
export const notice = z.object({ type: str, session_id: str.nullish(), payload: z.unknown().optional() })
export const frame = z.union([
  envelope.extend({ method: z.literal('event'), params: notice }),
  envelope.extend({ id, result: z.unknown() }).refine((value) => 'result' in value),
  envelope.extend({ id, error: z.object({ code: id, message: str }) }),
  envelope.extend({ method: str, id: z.union([id, str]), params: z.object({ session_id: str.optional() }) })
])
export const delta = payload.extend({ text: str.nullable() })
export const urgent = z.union([z.object({ item_id: id }), z.object({ event_id: id })])
export const ready = z.object({ heartbeat: flag.optional() })
export const completion = payload
export type Notice = { type: string; session_id?: string | null; payload: z.infer<typeof payload> }

export const platform = z.enum(['x', 'reddit', 'bilibili', 'douyin'])
export const platformInfo = z.object({ platform, description: str })
const errorCode = z.enum([
  'auth_expired',
  'rate_limited',
  'blocked',
  'network_error',
  'not_found',
  'unsupported_url',
  'policy_denied'
])
export const connectorError = z.object({
  detail: str,
  code: errorCode,
  platform: str,
  user_action: str,
  retryable: flag
})
export type ConnectorError = z.infer<typeof connectorError>
export const mediaItem = z.object({
  platform,
  external_id: str,
  author: str,
  title: str,
  published_at: str,
  text_or_transcript: str,
  top_comments: list,
  media_urls: list,
  canonical_url: z.url({ protocol: /^https$/ }),
  content_hash: str,
  fetched_at: str,
  from_cache: flag
})
export type MediaItem = z.infer<typeof mediaItem>
const newSource = z.object({ platform, target: str, label: str, tags: list })
export type NewSource = z.infer<typeof newSource>
export const source = newSource.extend({
  id,
  bot_slug: str,
  enabled: flag,
  created_at: str,
  last_checked_at: date,
  last_error_code: errorCode.nullable(),
  last_error_action: str.nullable()
})
export const pollResult = z.object({
  checked: id,
  new_items: id,
  routed: z.object({ urgent: id, inbox: id, suppressed: id }),
  errors: connectorError.extend({ subscription_id: id }).array()
})

export const displayStatus = z.object({
  profile: str,
  profile_key: str,
  supported: flag,
  installed: flag,
  running: flag,
  missing: list,
  geometry: str,
  blocker: str.nullish(),
  placement: str,
  lease: z.object({ holder: z.enum(['agent', 'human']), epoch: id })
})
export type DisplayStatus = z.infer<typeof displayStatus>
export const displayStopped = displayStatus.extend({ stopped: flag })
export const thumbnail = z.object({
  data_url: str.regex(/^data:image\/jpeg;base64,[A-Za-z0-9+/]+=*$/).nullable(),
  suppressed: str.optional()
})
const slug = str.regex(/^[a-z0-9][a-z0-9_-]*$/)
const https = z.url({ protocol: /^https$/ })
export const catalog = z.object({
  connectors: z.array(z.object({ slug, name: str, description: str, category: str, logo_url: str.nullish() }))
})
export type Connector = z.infer<typeof catalog>['connectors'][number]
export const accounts = z.object({
  accounts: z.array(
    z.object({
      connector: slug,
      connection_id: str,
      active: flag,
      disabled: flag.optional(),
      status: z.enum(['pending', 'active', 'failed', 'expired', 'revoked', 'inactive'])
    })
  )
})
export const connectParams = z.object({
  profile: str,
  owner: z.object({ type: z.literal('account') }),
  connectors: slug.array().min(1)
})
export const connection = z.object({
  op_id: str,
  seq: id,
  settled: flag,
  deadline_at: z.number(),
  targets: z.array(
    z.object({
      name: str,
      kind: str,
      state: z.enum(['pending', 'initiated', 'connected', 'skipped', 'failed', 'expired', 'not_connected']),
      connect_url: https.nullish(),
      detail: str.nullish()
    })
  )
})
export const imagePreview = z.object({
  dataUrl: str.regex(/^data:image\/(png|jpeg|gif|webp|avif);base64,[A-Za-z0-9+/]+=*$/i)
})
