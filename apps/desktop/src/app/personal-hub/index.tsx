// Install the worker message listener before the first visit to the settings panel.
import './push'
import './personal-hub.css'

import { LOCAL_CONNECTION_ID } from '@hermes/shared'
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useLocation, useNavigate } from 'react-router'

import { closeOpenSheet } from '@/app/shell/shell-sheet'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { ErrorState } from '@/components/ui/error-state'
import { Loader } from '@/components/ui/loader'
import { Tip } from '@/components/ui/tooltip'
import { Bell } from '@/lib/icons'
import { type BrowserHostGlobals, isBrowserHostedDesktop } from '@/lib/platform'
import { useStoreSelector } from '@/lib/use-session-slice'
import { $focusedAgentOwner } from '@/store/focused-agent'
import { $connection } from '@/store/session'

import { hubUnavailable, useHub } from './api'

const Panels = lazy(() => import('./panels'))

interface RailProps {
  collapsed: boolean
}

export function PersonalHub(props: RailProps) {
  const webapp = isBrowserHostedDesktop() && (window as Window & BrowserHostGlobals).__HERMES_UI_SURFACE__ === 'webapp'

  return webapp ? <WebAppHub {...props} /> : null
}

function WebAppHub({ collapsed }: RailProps) {
  const connection = useStoreSelector($connection, current => current?.connectionId)
  const focused = useStoreSelector($focusedAgentOwner, owner => owner?.connectionId)
  const local = connection === LOCAL_CONNECTION_ID && (!focused || focused === LOCAL_CONNECTION_ID)
  const location = useLocation()
  const navigate = useNavigate()
  const previous = useRef<typeof location | null>(null)
  const [open, setOpen] = useState(false)

  // The bare worker fragment isn't a session. Keep the last real route, including owner and state.
  useLayoutEffect(() => {
    if (window.location.hash !== '#personal-hub') {
      previous.current = location
    }
  }, [location])

  // HashRouter's listener mounts in a layout effect. Wait for it on cold starts.
  useEffect(() => {
    if (window.location.hash === '#personal-hub') {
      void navigate(previous.current ?? '/', { replace: true, state: previous.current?.state })
      setOpen(true)
    }
  }, [location, navigate])

  useLayoutEffect(() => {
    if (connection && !local) {
      setOpen(false)
    } else if (local && open) {
      closeOpenSheet()
    }
  }, [connection, local, open])

  useEffect(() => {
    if (!local) {
      return
    }
    const show = () => setOpen(true)
    window.addEventListener('hermes:personal-hub', show)
    return () => window.removeEventListener('hermes:personal-hub', show)
  }, [local])

  return local ? <HubDialog collapsed={collapsed} onOpenChange={setOpen} open={open} /> : null
}

interface HubDialogProps extends RailProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

function HubDialog({ collapsed, open, onOpenChange }: HubDialogProps) {
  const hub = useHub(open)
  const unread = hub.unread
  const label = unread ? `个人中心，${unread} 条未读` : '个人中心'
  const loading = <Loader className="m-auto size-8" label="正在读取个人中心" />

  if (hubUnavailable(hub.error)) {
    return null
  }

  return (
    <Dialog onOpenChange={onOpenChange} open={open}>
      <Tip disabled={!collapsed} label={label} placement="left-rail">
        <DialogTrigger asChild>
          <button aria-label={label} className="portal-nav-row" data-context-menu-skip="" type="button">
            <span aria-hidden className="portal-nav-row-icon">
              <Bell />
              {collapsed && unread > 0 && (
                <Badge className="personal-hub-count" size="xs" variant="solid">
                  {unread > 99 ? '99+' : unread}
                </Badge>
              )}
            </span>
            <span className="portal-nav-row-label">个人中心</span>
            {!collapsed && unread > 0 && <span className="portal-nav-row-count">{unread}</span>}
          </button>
        </DialogTrigger>
      </Tip>
      <DialogContent bodyClassName="personal-hub" className="max-w-2xl" lang="zh-CN">
        <DialogTitle icon={Bell}>个人中心</DialogTitle>
        <DialogDescription className="sr-only">查看所有助手的消息、管理记忆与业务记录、设置通知。</DialogDescription>
        {hub.data ? (
          <Suspense fallback={loading}>
            <Panels data={hub.data} onRefresh={() => void hub.refetch()} stale={hub.isError} />
          </Suspense>
        ) : hub.isError ? (
          <ErrorState className="m-auto" title="暂时无法读取个人中心">
            <Button onClick={() => void hub.refetch()} variant="secondary">
              重新加载
            </Button>
          </ErrorState>
        ) : (
          loading
        )}
      </DialogContent>
    </Dialog>
  )
}
