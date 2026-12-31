import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { changes, refresh } from '../hermes-client/ws'
import type { Bot } from '../hermes-client/schemas'
import type { Client } from '../hermes-client/rest'

export interface ViewProps {
  client: Client
  bot: Bot
  bots: Bot[]
  jump: (slug: string) => void
}
export const split = (text: string) =>
  text
    .split(/[,，\n]/)
    .map((s) => s.trim())
    .filter(Boolean)
export const localTime = (iso?: string | null) => {
  if (!iso) return ''
  const d = new Date(iso)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}
export function report(error: unknown) {
  changes.dispatchEvent(new CustomEvent('problem', { detail: error instanceof Error ? error.message : String(error) }))
}
export function clearProblem() {
  changes.dispatchEvent(new CustomEvent('problem', { detail: '' }))
}
export function useData<T>(load: () => Promise<T>, poll = 0) {
  const [data, set] = useState<T>()
  useEffect(() => {
    let serial = 0
    const read = () => {
      const version = ++serial
      load().then(
        (result) => {
          if (version === serial) set(result)
        },
        (e) => {
          if (version === serial) report(e)
        }
      )
    }
    read()
    changes.addEventListener('refresh', read)
    const timer = poll
      ? window.setInterval(() => {
          if (!document.hidden) read()
        }, poll)
      : 0
    return () => {
      serial++
      clearInterval(timer)
      changes.removeEventListener('refresh', read)
    }
  }, [load, poll])
  return data
}
export function act(work: Promise<unknown>) {
  void work.then(refresh, report)
}
interface FormProps {
  onSave: (read: (key: string) => string) => Promise<unknown>
  children: ReactNode
  reset?: boolean
  className?: string
}
export function Form({ onSave, children, reset = false, className }: FormProps) {
  const [busy, set] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    if (busy) return
    const form = e.currentTarget,
      fields = new FormData(form)
    set(true)
    try {
      await onSave((key) => {
        const value = String(fields.get(key) ?? '')
        return key === 'password' ? value : value.trim()
      })
      if (reset) form.reset()
      refresh()
    } catch (e) {
      report(e)
    } finally {
      set(false)
    }
  }
  return (
    <form onSubmit={submit} className={className}>
      <fieldset disabled={busy}>{children}</fieldset>
    </form>
  )
}
export function name(bot: Bot) {
  return bot.slug === 'default' && bot.display_name === 'default' ? '私人助理' : bot.display_name
}
