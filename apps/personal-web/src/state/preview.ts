import { useSyncExternalStore } from 'react'

export interface PreviewTarget {
  profile: string
  path: string
}

let current: PreviewTarget | null = null
const listeners = new Set<() => void>()

function emit() {
  for (const listener of listeners) listener()
}

export function openPreview(profile: string, path: string) {
  current = { profile, path }
  emit()
}

export function closePreview() {
  if (!current) return
  current = null
  emit()
}

export function usePreview() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => current
  )
}
