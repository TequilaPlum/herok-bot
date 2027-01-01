import { useEffect, useMemo, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ChevronLeft, PanelRight } from 'lucide-react'
import { api, authExpired, login, Unauthorized } from './hermes-client/rest'
import { clearChats } from './state/chatSnapshots'
import { usePreferences, type Preferences } from './state/preferences'
import { clearProblem, Form, name, report, useData } from './components/common'
import { Modal, Problem } from './components/controls'
import { AvatarRoster, BotAvatar } from './components/BotAvatar'
import { Roster } from './components/Roster'
import { Studio } from './features/studio/Studio'
import { Inbox } from './features/proactive/Inbox'
import { Settings } from './features/proactive/Settings'
import { ConnectApps } from './features/proactive/ConnectApps'
import { Inspector } from './features/inspector/Inspector'
import { ChatView } from './features/chat/ChatView'
import { FilePreview } from './features/preview/FilePreview'
import { closePreview } from './state/preview'
import { useTeam } from './state/team'
import './style.css'
import './panels.css'
import './composer.css'
import './preview.css'

const root = api('default')
type Panel = 'apps' | 'studio' | 'inbox' | 'settings' | 'manage'
function Workspace({ prefs }: { prefs: Preferences }) {
  const bots = useData(root.bots, 30000)
  const [hash, setHash] = useState(location.hash)
  const [route, slug = 'default'] = hash.slice(1).split('/')
  const [panel, show] = useState<Panel | undefined>(route === 'inbox' || route === 'studio' ? route : undefined)
  const [inspector, inspect] = useState(route === 'memory')
  const client = useMemo(() => api(slug), [slug])
  const inbox = useData(root.inbox, 20000)
  const feed = useData(root.feed, 12000)
  const [small, resize] = useState(() => matchMedia('(width < 840px)').matches)
  const list = small && route !== 'chat' && route !== 'memory'
  const bot = bots?.find((b) => b.slug === slug)
  const unreadItems = inbox?.filter((i) => !i.read_at) || []
  const urgent = unreadItems.find((i) => i.route === 'urgent')
  const unread = new Set(unreadItems.map((i) => i.bot))
  const { event, unreadBots } = useTeam(bots, feed, bot)
  for (const id of unreadBots) unread.add(id)
  function navigate(screen: string, target: string) {
    const next = '#' + screen + '/' + target
    if (location.hash !== next) location.hash = next
    setHash(next)
    inspect(false)
    show(undefined)
    clearProblem()
  }
  const jump = (target: string) => navigate('chat', target)
  useEffect(() => {
    const read = () => {
      setHash(location.hash)
      const next = location.hash.slice(1).split('/')[0]
      inspect(next === 'memory')
      show(next === 'inbox' || next === 'studio' ? next : undefined)
    }
    const notify = (e: MessageEvent) => {
      if (e.data === 'inbox') show('inbox')
    }
    const query = matchMedia('(width < 840px)')
    const adapt = () => resize(query.matches)
    window.addEventListener('hashchange', read)
    query.addEventListener('change', adapt)
    navigator.serviceWorker?.addEventListener('message', notify)
    return () => {
      window.removeEventListener('hashchange', read)
      query.removeEventListener('change', adapt)
      navigator.serviceWorker?.removeEventListener('message', notify)
    }
  }, [])
  if (!bot || !bots) return <p className="hint">正在加载助理…</p>
  const props = { bot, client, bots, jump }
  const close = () => show(undefined)
  const studio = () => show('studio')
  const toggle = () => inspect(!inspector)
  return (
    <AvatarRoster bots={bots}>
      <main className={list ? 'list-screen' : 'chat-screen'}>
        <Roster bots={bots} current={slug} unread={unread} count={unreadItems.length} jump={jump} open={show} />
        <div className="workspace">
          <header className="chat-top">
            <button className="circle back" aria-label="返回" onClick={() => navigate('list', slug)}>
              <ChevronLeft />
            </button>
            <button className="bot-pill" aria-expanded={inspector} onClick={toggle}>
              <BotAvatar slug={slug} size={22} />
              <strong>{name(bot)}</strong>
            </button>
            <button className="circle inspect-button" aria-label="详情" aria-expanded={inspector} onClick={toggle}>
              <PanelRight />
            </button>
          </header>
          <ChatView
            key={slug}
            {...props}
            modifier={prefs.modifier}
            event={event}
            urgent={urgent?.title}
            openInbox={() => show('inbox')}
          />
        </div>
        {inspector && (
          <Inspector
            key={slug}
            {...props}
            mobile={small}
            initialMemory={route === 'memory'}
            close={() => inspect(false)}
            settings={() => show('settings')}
            clone={() => show('manage')}
          />
        )}
        <FilePreview />
        {panel === 'studio' && (
          <Modal title="新建助理" variant="studio" close={close}>
            <Studio {...props} />
          </Modal>
        )}
        {panel === 'inbox' && (
          <Modal title="收件箱" variant="inbox" close={close}>
            <Inbox {...props} />
          </Modal>
        )}
        {panel === 'apps' && <ConnectApps {...props} close={close} studio={studio} />}
        {(panel === 'settings' || panel === 'manage') && (
          <Settings {...props} prefs={prefs} manage={panel === 'manage'} close={close} studio={studio} />
        )}
      </main>
    </AvatarRoster>
  )
}
function App() {
  const prefs = usePreferences()
  const [status, set] = useState<'loading' | 'login' | 'ready'>('loading')
  useEffect(() => {
    function expired() {
      closePreview()
      clearChats()
      set('login')
    }
    authExpired.addEventListener('expired', expired)
    root.health().then(
      () => set('ready'),
      (e) => {
        if (!(e instanceof Unauthorized)) {
          report(e)
          set('login')
        }
      }
    )
    return () => authExpired.removeEventListener('expired', expired)
  }, [])
  return (
    <>
      <Problem key={status === 'ready' ? 'ready' : 'auth'} />
      {status === 'ready' ? (
        <Workspace prefs={prefs} />
      ) : (
        status === 'login' && (
          <Form
            className="login"
            onSave={async (r) => {
              await login(r('username'), r('password'))
              await root.health()
              set('ready')
            }}
          >
            <div className="brand">
              <BotAvatar slug="default" size={44} />
              Hermes
            </div>
            <label>
              账号
              <input required autoComplete="username" name="username" />
            </label>
            <label>
              密码
              <input required autoComplete="current-password" type="password" name="password" />
            </label>
            <button className="primary">登录</button>
          </Form>
        )
      )}
    </>
  )
}
if ('serviceWorker' in navigator) void navigator.serviceWorker.register('/sw.js').catch(report)
createRoot(document.getElementById('root')!).render(<App />)
