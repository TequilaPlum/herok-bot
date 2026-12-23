/**
 * The Portal composer in the real chat-stage container, for the single-row alignment journey
 * (webapp-composer-single-row-alignment.spec.ts). Classic never mounts this body; the shell choice
 * below puts the app in the redesign instead.
 *
 * `[data-chat-surface]` is what `stage.css` measures for the conversation column (`chat-stage`), so
 * the dock resolves the same card width the app does; the page sets `--chat-text-scale-relative` to
 * walk the chat-text presets.
 */

import '@/app/redesign/tokens/index.css'
import '@/styles.css'
import '@/components/assistant-ui/thread/redesign.css'
import '@/app/redesign/portal-composer.css'
import '@/app/redesign/portal-controls.css'
import '@/app/chat/stage.css'
import '@/app/redesign/phone-chat.css'

import { AssistantRuntimeProvider, type ThreadMessageLike, useExternalStoreRuntime } from '@assistant-ui/react'
import { createRoot } from 'react-dom/client'
import { MemoryRouter } from 'react-router'

import { ChatBar } from '@/app/chat/composer'
import type { ChatBarState } from '@/app/chat/composer/types'
import { SelectionQuoteOverlay } from '@/app/chat/selection-quote'
import { I18nProvider } from '@/i18n'
import { $shellChoice } from '@/store/shell-variant'

document.documentElement.dataset.shell = 'portal'
document.documentElement.dataset.hermesDesktopHost = 'browser'

$shellChoice.set(true)

const state: ChatBarState = {
  model: {
    canSwitch: true,
    model: 'deepseek-v4.1-flash',
    provider: 'deepseek',
    reasoningMenuContent: <div />,
    supportsReasoning: true
  },
  tools: { enabled: false, label: '' },
  voice: { enabled: true, active: false }
}

function Harness() {
  const runtime = useExternalStoreRuntime({
    convertMessage: (message: ThreadMessageLike) => message,
    isRunning: false,
    messages: [] as ThreadMessageLike[],
    onNew: async () => {}
  })

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <MemoryRouter>
        <I18nProvider configClient={null} initialLocale="en">
          {/* The composer dock is a fixed child of the stage; the pad keeps it off the viewport top. */}
          <div data-chat-surface="" data-composer-target="main" style={{ paddingTop: '300px', width: '100%' }}>
            <SelectionQuoteOverlay />
            <div data-slot="aui_assistant-message-content" style={{ position: 'absolute', top: 80, left: 20 }}>
              <p className="aui-md">一段可以引用的文字</p>
              <span data-lightbox-src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==">
                <img
                  alt="Test"
                  height="60"
                  src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=="
                  width="60"
                />
              </span>
            </div>
            <ChatBar
              busy={false}
              disabled={false}
              gateway={null}
              onCancel={() => {}}
              onSubmit={async text => {
                document.body.dataset.submitted = text
                return true
              }}
              sessionId="portal-composer-alignment"
              state={state}
            />
          </div>
        </I18nProvider>
      </MemoryRouter>
    </AssistantRuntimeProvider>
  )
}

const root = document.getElementById('root')!

root.style.height = '100%'

createRoot(root).render(<Harness />)
