import { authExpired, type Client } from './rest'
import { Gateway, refresh } from './ws'
import type { HandoffRecord } from './schemas'

// The target gets only the server's redacted brief, in its own session.
// Keep the runner independent of the currently mounted conversation.
export function dispatch(client: Client, task: HandoffRecord) {
  return new Promise<void>((resolve, reject) => {
    let sid = '',
      stored = '',
      finished = false,
      approval = false
    let writing = Promise.resolve()
    const abort = () => finish('登录已过期')
    authExpired.addEventListener('expired', abort)
    const timer = setTimeout(() => finish('任务等待超时，请核对目标会话'), 600000)
    const finish = (error: string, result = '') => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      authExpired.removeEventListener('expired', abort)
      gateway.close()
      void (async () => {
        await writing
        if (!stored || (approval && !error)) await client.transition(task.id, 'running')
        await client.transition(task.id, error ? 'failed' : 'completed', error ? { error } : { result_summary: result })
      })().then(resolve, reject)
    }
    const gateway = new Gateway(task.target_bot, {
      ready: async () => {
        if (stored) {
          const resumed = await gateway.resume(stored)
          sid = resumed.session_id
          if (!resumed.running && !resumed.inflight?.streaming && !resumed.prompts?.length) {
            const last = resumed.messages.at(-1)
            const text = last?.text || (typeof last?.content === 'string' ? last.content : '')
            if (last?.role === 'assistant' && text) finish('', text)
            else finish('任务已中断，请核对目标会话')
          }
          return
        }
        try {
          const session = await gateway.create('协作 #' + task.id)
          sid = session.session_id
          stored = session.stored_session_id || sid
          await client.transition(task.id, 'running', { target_session_id: stored })
          refresh()
          await gateway.submit(sid, task.context_brief)
        } catch (e) {
          finish(String(e))
        }
      },
      offline: () => {},
      notice: ({ type, payload, session_id }) => {
        if (session_id !== sid) return
        if (type === 'approval' && !approval) {
          approval = true
          writing = writing.then(() => client.transition(task.id, 'needs_approval')).then(refresh)
          void writing.catch(reject)
        } else if (type === 'settled' && approval) {
          approval = false
          writing = writing.then(() => client.transition(task.id, 'running')).then(refresh)
          void writing.catch(reject)
        } else if (type === 'error' || type === 'message.complete') {
          const error = type === 'error' || (payload.status && payload.status !== 'complete')
          finish(error ? payload.error || payload.message || payload.text || '任务已中断' : '', payload.text || '')
        }
      }
    })
  })
}
