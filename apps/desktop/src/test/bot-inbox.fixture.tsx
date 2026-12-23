import '@/styles.css'
import '@/app/redesign/tokens/index.css'
import '@/app/redesign/portal-shell.css'
import '@/app/chat/sidebar/portal/portal-sidebar.css'
import '@/app/redesign/phone-chat.css'
import '@/app/redesign/bot-messenger.css'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { HashRouter, useNavigate } from 'react-router'

import { PortalSidebar } from '@/app/chat/sidebar/portal/portal-sidebar'
import { BotPhoneController } from '@/app/redesign/bot-phone-navigation'
import { $widthClass, widthClassFor } from '@/app/redesign/breakpoints'
import { usePortalZoneHeader } from '@/app/redesign/portal-conversation-header'
import { useSessionHistoryReplay } from '@/app/shell/session-history'
import { installShellSheetAttribute } from '@/app/shell/shell-sheet'
import { ShellSheetController } from '@/app/shell/shell-sheet-view'
import { StableNavigateProvider } from '@/app/stable-navigate'
import { group, split } from '@/components/pane-shell/tree/model'
import { LayoutTreeRoot } from '@/components/pane-shell/tree/renderer'
import { provideZoneHeader } from '@/components/pane-shell/tree/renderer/zone-header-provider'
import { $layoutTree, $narrowViewport } from '@/components/pane-shell/tree/store'
import { SidebarProvider } from '@/components/ui/sidebar'
import { RootTooltipProvider } from '@/components/ui/tooltip'
import { $pluginRecords } from '@/contrib/plugins-store'
import { registry } from '@/contrib/registry'
import { I18nProvider } from '@/i18n/context'
import { $fleetRoster } from '@/store/fleet-roster'
import { OVERVIEW_PANE_ID } from '@/store/overview-pane'
import { $shellChoice, installShellAttribute } from '@/store/shell-variant'

const names = location.search.includes('large')
  ? Array.from({ length: 500 }, (_, i) => 'Contact ' + i)
  : ['Study', 'Fitness', 'Mail']
$fleetRoster.set({
  agents: names.map(profile => ({
    connectionId: 'local',
    connectionKind: 'local',
    connectionLabel: 'Local',
    handle: profile,
    profile
  })),
  sources: [{ connectionId: 'local', kind: 'local', label: 'Local', reachable: true }]
})
$pluginRecords.set({ 'hermes-bots': { id: 'hermes-bots', kind: 'bundled', status: 'loaded', name: 'Bots' } })
$shellChoice.set(true)
installShellAttribute()
installShellSheetAttribute()
provideZoneHeader(usePortalZoneHeader)
$widthClass.set(widthClassFor(innerWidth))
$narrowViewport.set(innerWidth < 1024)

function List() {
  const noop = () => undefined
  return (
    <SidebarProvider className="h-full min-h-0">
      <PortalSidebar
        currentView="chat"
        onArchiveSession={noop}
        onBranchSession={noop}
        onDeleteSession={noop}
        onLoadMoreSessions={noop}
        onManageCronJob={noop}
        onNavigate={noop}
        onNewSessionInWorkspace={noop}
        onNewSessionSplit={noop}
        onResumeSession={noop}
        onRetrySessions={noop}
        onTriggerCronJob={async () => undefined}
      />
    </SidebarProvider>
  )
}

registry.register({
  area: 'panes',
  id: 'sessions',
  title: 'Chats',
  data: { placement: 'left', collapsible: true, width: '18rem' },
  render: () => <List />
})
registry.register({
  area: 'panes',
  id: 'workspace',
  title: 'Study',
  data: { placement: 'main', uncloseable: true },
  render: () => <textarea aria-label="Draft" />
})
registry.register({
  area: 'panes',
  id: 'session-tile:other',
  title: 'Fitness',
  data: { placement: 'main' },
  render: () => <div>Fitness</div>
})
registry.register({
  area: 'panes',
  id: OVERVIEW_PANE_ID,
  title: 'Overview',
  data: { placement: 'right', collapsible: true, width: '20rem' },
  render: () => <div>Study files</div>
})
$layoutTree.set(
  split(
    'row',
    [
      group(['sessions'], { id: 'contacts' }),
      group(['workspace', 'session-tile:other'], { active: 'workspace', id: 'center' }),
      group([OVERVIEW_PANE_ID], { id: 'details' })
    ],
    [0.3, 1, 0.35],
    'shell'
  )
)

function Shell() {
  useSessionHistoryReplay(useNavigate())
  return (
    <div data-contrib-shell="" className="flex h-full min-h-0 w-screen flex-col">
      <ShellSheetController />
      <BotPhoneController />
      <div className="flex min-h-0 min-w-0 flex-1" data-slot="layout-cover">
        <LayoutTreeRoot titlebar />
      </div>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <QueryClientProvider client={new QueryClient()}>
    <HashRouter>
      <StableNavigateProvider>
        <I18nProvider configClient={null} initialLocale="en">
          <RootTooltipProvider>
            <Shell />
          </RootTooltipProvider>
        </I18nProvider>
      </StableNavigateProvider>
    </HashRouter>
  </QueryClientProvider>
)
