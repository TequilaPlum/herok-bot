// @vitest-environment jsdom
import { AssistantRuntimeProvider, MessagePrimitive, ThreadPrimitive, useExternalStoreRuntime } from '@assistant-ui/react'
import type { ThreadMessageLike } from '@assistant-ui/react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PortalPrimaryActions } from '@/app/chat/composer/portal/portal-actions'
import { I18nProvider } from '@/i18n'
import { setSessionCompacting } from '@/store/compaction'
import { setInterfaceMode } from '@/store/interface-mode'
import { $showReasoning } from '@/store/reasoning-disclosure'
import { $activeSessionId, $busy, $turnStartedAt } from '@/store/session'
import { $shellChoice } from '@/store/shell-variant'
import { $showToolActivity } from '@/store/tool-activity'

import { ChangedFilesCard } from './changed-files-card'
import { ResponseLoadingIndicator, TurnActivityIndicator } from './status'
import { CRONJOB_DELIVERY_RE, UserMessage } from './user-message'

afterEach(() => {
  cleanup()
  setInterfaceMode('advanced')
  $shellChoice.set(null)
  $showToolActivity.set(true)
  $showReasoning.set(true)
  $busy.set(false)
  setSessionCompacting('rt-study', false)
  $activeSessionId.set(null)
  $turnStartedAt.set(null)
})

describe('Simple mode personal chat UX', () => {
  it('hides coding-only ChangedFilesCard in Simple mode and shows it in Advanced mode', () => {
    const parts = [
      {
        args: { path: '/work/notes.md' },
        result: { diff: '--- a/notes.md\n+++ b/notes.md\n@@ -1 +1 @@\n-old\n+new\n' },
        toolCallId: 'tc-1',
        toolName: 'patch',
        type: 'tool-call'
      }
    ]

    setInterfaceMode('simple')
    const { container, rerender } = render(
      <I18nProvider configClient={null} initialLocale="zh">
        <ChangedFilesCard parts={parts} />
      </I18nProvider>
    )
    expect(container.querySelector('[data-slot="aui_changed-files"]')).toBeNull()

    setInterfaceMode('advanced')
    rerender(
      <I18nProvider configClient={null} initialLocale="zh">
        <ChangedFilesCard parts={parts} />
      </I18nProvider>
    )
    expect(container.querySelector('[data-slot="aui_changed-files"]')).not.toBeNull()
  })

  it('replaces the debugger steer glyph with a friendly adjust action in Simple mode while keeping Stop and Queue working', () => {
    const onSteer = vi.fn()
    const onStop = vi.fn()
    const onQueue = vi.fn()

    $shellChoice.set(true)
    setInterfaceMode('simple')

    render(
      <MemoryRouter>
        <I18nProvider configClient={null} initialLocale="zh">
          <PortalPrimaryActions
            busy
            canSteer
            canSubmit
            cardWaiting={false}
            disabled={false}
            hasComposerPayload
            onQueue={onQueue}
            onStartConversation={vi.fn()}
            onSteer={onSteer}
            onStop={onStop}
          />
        </I18nProvider>
      </MemoryRouter>
    )

    const adjust = screen.getByRole('button', { name: '插话调整' })
    expect(adjust.querySelector('.codicon-debug-step-over')).toBeNull()
    fireEvent.click(adjust)
    expect(onSteer).toHaveBeenCalledTimes(1)

    const stop = screen.getByRole('button', { name: '停止' })
    fireEvent.click(stop)
    expect(onStop).toHaveBeenCalledTimes(1)
  })

  it('keeps natural progress visible during hidden tools when display.tool_progress is off and show_reasoning is false', () => {
    setInterfaceMode('simple')
    $shellChoice.set(true)
    $showToolActivity.set(false)
    $showReasoning.set(false)
    $activeSessionId.set('rt-study')
    $busy.set(true)
    $turnStartedAt.set(Date.now())

    const messages: ThreadMessageLike[] = [
      {
        content: [
          { text: '先帮你核对两张卷子的重点。', type: 'text' },
          { args: { path: '/study/exam.pdf' }, toolCallId: 'call-1', toolName: 'read_file', type: 'tool-call' }
        ],
        id: 'msg-1',
        role: 'assistant',
        status: { type: 'running' }
      }
    ]

    function Harness() {
      const runtime = useExternalStoreRuntime({
        convertMessage: (m: ThreadMessageLike) => m,
        isRunning: true,
        messages,
        onNew: async () => {}
      })

      return (
        <AssistantRuntimeProvider runtime={runtime}>
          <I18nProvider configClient={null} initialLocale="zh">
            <ThreadPrimitive.Messages
              components={{
                AssistantMessage: () => (
                  <MessagePrimitive.Root>
                    <TurnActivityIndicator />
                  </MessagePrimitive.Root>
                ),
                UserMessage: () => null
              }}
            />
          </I18nProvider>
        </AssistantRuntimeProvider>
      )
    }

    render(<Harness />)

    expect(screen.getByRole('status', { name: '正在查阅资料' })).toBeTruthy()
  })

  it('hides Cronjob delivery prompts, ChangedFilesCard, and raw compaction labels when tool progress is off', () => {
    const cronText =
      '[Cronjob "canvas-daily-ddl" output — scheduled job, not the user. Review it, act on anything that needs action, and summarize for the chat.]\n\nAll clear'
    expect(CRONJOB_DELIVERY_RE.test(cronText)).toBe(true)

    $showToolActivity.set(false)
    $activeSessionId.set('rt-study')
    setSessionCompacting('rt-study', true)
    $turnStartedAt.set(Date.now())

    const patchParts = [
      {
        args: { path: '/root/.hermes/profiles/study-assistant/state.json' },
        result: { diff: '--- a/state.json\n+++ b/state.json\n@@ -1 +1 @@\n-old\n+new\n' },
        toolCallId: 'tc-state',
        toolName: 'patch',
        type: 'tool-call'
      }
    ]
    const messages: ThreadMessageLike[] = [
      { content: [{ text: cronText, type: 'text' }], id: 'cron-1', role: 'user' }
    ]

    function Harness() {
      const runtime = useExternalStoreRuntime({
        convertMessage: (m: ThreadMessageLike) => m,
        isRunning: true,
        messages,
        onNew: async () => {}
      })

      return (
        <AssistantRuntimeProvider runtime={runtime}>
          <I18nProvider configClient={null} initialLocale="zh">
            <ThreadPrimitive.Messages
              components={{
                AssistantMessage: () => null,
                UserMessage: () => <UserMessage />
              }}
            />
            <ChangedFilesCard parts={patchParts} />
            <ResponseLoadingIndicator />
          </I18nProvider>
        </AssistantRuntimeProvider>
      )
    }

    const { container } = render(<Harness />)
    expect(container.querySelector('[data-slot="aui_user-message-root"]')).toBeNull()
    expect(container.querySelector('[data-slot="aui_changed-files"]')).toBeNull()
    expect(screen.queryByText(/Cronjob/)).toBeNull()
    expect(screen.getByText('正在整理回复')).toBeTruthy()
    expect(screen.queryByText('Summarizing thread')).toBeNull()
  })
})
