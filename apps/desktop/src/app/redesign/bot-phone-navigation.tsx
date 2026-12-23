import { useStore } from '@nanostores/react'
import { useCallback, useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { useLocation, useNavigate } from 'react-router'

import { NEW_CHAT_ROUTE, appViewForPath } from '@/app/routes'
import { $openSheet, closeOpenSheet } from '@/app/shell/shell-sheet'
import { togglePaneReveal } from '@/components/pane-shell'
import { $layoutTree, $narrowViewport } from '@/components/pane-shell/tree/store'
import { useI18n } from '@/i18n'
import { ChevronLeft } from '@/lib/icons'
import { $focusedStoredSessionId } from '@/store/session-focus'

import { $widthClass } from './breakpoints'
import { toggleOverviewPane } from './developer-tool-panel'
import { useBotMessenger } from './use-bot-messenger'

/** State-only entries: the route and its owner still belong to the mounted chat. */
export function useBotPhoneNavigation() {
  const navigate = useNavigate()
  const location = useLocation()
  const compact = useStore($widthClass) === 'compact'
  const screen = location.state?.botScreen
  const show = useCallback(
    (botScreen: 'contacts' | 'details' | 'chat', replace = false) => {
      void navigate(
        { pathname: location.pathname, search: location.search, hash: location.hash },
        {
          replace,
          state: { ...location.state, botScreen }
        }
      )
    },
    [location, navigate]
  )
  return { compact, screen, show, back: () => void navigate(-1) }
}

export function BotPhoneController() {
  const messenger = useBotMessenger()
  const narrow = useStore($narrowViewport)
  const compact = useStore($widthClass) === 'compact'
  const { pathname } = useLocation()
  return messenger && narrow && compact && appViewForPath(pathname) === 'chat' ? <PhoneStack /> : null
}

function PhoneStack() {
  const { key, pathname, search } = useLocation()
  const ready = Boolean(useStore($layoutTree))
  const { screen, show } = useBotPhoneNavigation()
  const sheet = useStore($openSheet)
  const initial = useRef(true)
  const presented = useRef<string | null>(null)
  const previousKey = useRef(key)

  useEffect(() => {
    if (!ready) return
    const changed = previousKey.current !== key
    previousKey.current = key
    const first = initial.current
    initial.current = false
    if (first && !screen && pathname === NEW_CHAT_ROUTE && !search && !$focusedStoredSessionId.get() && !sheet) {
      show('contacts', true)
      return
    }
    const target = screen === 'contacts' ? 'sessions' : screen === 'details' ? 'pane' : null
    if (!target) {
      presented.current = null
      if (changed && sheet && $openSheet.get() === sheet) closeOpenSheet()
      return
    }
    // The utilities sheet can sit above the contact list; it does not dismiss that list.
    if (sheet === 'nav' || sheet === 'page') return
    if (sheet === target) {
      presented.current = key
      return
    }
    if (presented.current === key) {
      // Picking an already-open contact need not change URL or mint a session visit.
      presented.current = null
      show('chat', target === 'pane')
      return
    }
    const frame = requestAnimationFrame(() => {
      if ($openSheet.get() === target) return
      if (target === 'sessions') togglePaneReveal('sessions', 'open')
      else toggleOverviewPane()
    })
    return () => cancelAnimationFrame(frame)
  }, [key, pathname, ready, screen, search, sheet, show])
  const detail = sheet === 'pane' && document.querySelector('[data-narrow-overlay-side="right"]')
  return detail ? createPortal(<BotDetailBack />, detail) : null
}

function BotDetailBack() {
  const { locale } = useI18n()
  const { screen, back } = useBotPhoneNavigation()
  return (
    <button type="button" className="bot-detail-back" onClick={screen === 'details' ? back : closeOpenSheet}>
      <ChevronLeft aria-hidden />
      {locale.startsWith('zh') ? '返回聊天' : 'Back to chat'}
    </button>
  )
}
