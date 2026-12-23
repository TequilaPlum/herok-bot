import { LOCAL_CONNECTION_ID } from '@hermes/shared'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { BrowserApiError } from '@/lib/browser-transport'

export interface Message {
  id: string
  profile: string
  title: string
  body: string
  priority: 'high' | 'normal' | 'low'
  created_at: number
  count: number
  read: boolean
  snoozed_until: number | null
}

export interface QuietHours {
  enabled: boolean
  start: string
  end: string
  timezone: string
}

export interface Hub {
  profiles: string[]
  unread: number
  items: Message[]
  quiet: QuietHours
  public_key: string
}

export interface RecordScope {
  profile: string
  shared: boolean
}

export interface RecordDraft {
  id?: string
  kind: string
  title: string
  body: string
  fields: Record<string, unknown>
}

export interface HubRecord extends RecordDraft {
  id: string
  author: string
  updated_at: number
}

type Change =
  | { action: 'read'; body: { id: string } }
  | { action: 'snooze'; body: { id: string; until: number } }
  | { action: 'quiet'; body: Omit<QuietHours, 'timezone'> }
  | { action: 'records'; body: RecordScope & RecordDraft }
  | { action: 'delete-record'; body: RecordScope & { id: string } }

const root = '/api/personal'
const queryDefaults = { gcTime: 0, staleTime: 0, retry: false, refetchOnWindowFocus: true }

// Other Webapp installations do not necessarily provision the single-owner hub.
export function hubUnavailable(error: Error | null) {
  return error instanceof BrowserApiError && (error.status === 403 || error.status === 404)
}

// The browser bridge supplies the base path and authentication. Pin even after a gateway
// switch, and let React Query alone deduplicate reads: a pre-write GET must not serve a refresh.
export function useHub(open: boolean) {
  const badge = useQuery({
    ...queryDefaults,
    enabled: !open,
    queryKey: [root, 'badge'],
    queryFn: () =>
      window.hermesDesktop.api<{ unread: number }>({ connectionId: LOCAL_CONNECTION_ID, path: `${root}/badge` }),
    refetchInterval: query => (hubUnavailable(query.state.error) ? false : 30_000)
  })
  const detail = useQuery({
    enabled: open,
    ...queryDefaults,
    queryKey: [root],
    queryFn: () => window.hermesDesktop.api<Hub>({ connectionId: LOCAL_CONNECTION_ID, path: root }),
    refetchInterval: query => (hubUnavailable(query.state.error) ? false : 30_000)
  })

  return { ...detail, unread: (open ? detail.data : badge.data)?.unread ?? 0, error: open ? detail.error : badge.error }
}

export function useRecords({ profile, shared }: RecordScope, q: string) {
  const query = new URLSearchParams({ profile, shared: String(shared), q })
  const path = `${root}/records?${query}`

  return useQuery({
    ...queryDefaults,
    queryKey: [root, 'records', profile, shared, q],
    queryFn: () => window.hermesDesktop.api<{ records: HubRecord[] }>({ connectionId: LOCAL_CONNECTION_ID, path })
  })
}

export function useHubChange() {
  const client = useQueryClient()

  return useMutation({
    gcTime: 0,
    mutationFn: async ({ action, body }: Change) => {
      const reply = await window.hermesDesktop.api<{ ok: boolean }>({
        connectionId: LOCAL_CONNECTION_ID,
        method: 'POST',
        path: `${root}/${action}`,
        body
      })
      if (!reply?.ok) {
        throw new Error('操作未完成')
      }
    },
    onSuccess: () => client.invalidateQueries({ queryKey: [root] })
  })
}

export function localTime(seconds: number) {
  return new Date(seconds * 1000).toLocaleString('zh-CN', { dateStyle: 'short', timeStyle: 'short' })
}
