import { translateNow } from '@/i18n'
import { notify } from '@/store/notifications'

import type { SessionProfileRoute } from './session-request-router'
import { sessionOwnerOpenable } from './session-states'
import { canOpenSessionWindow, openSessionInNewWindow } from './windows'

function conflictAction(storedSessionId: string, owner?: SessionProfileRoute) {
  if (!owner || !canOpenSessionWindow()) return undefined
  return {
    label: translateNow('profiles.openInNewWindow'),
    onClick: () => void openSessionInNewWindow(storedSessionId, { ownerRoute: owner })
  }
}

export function sessionOwnerConflict(storedSessionId: string, owner?: SessionProfileRoute) {
  return Object.assign(new Error('Session owner conflict'), {
    name: 'SessionOwnerConflictError',
    openWindow: conflictAction(storedSessionId, owner)?.onClick
  })
}

/** The user's open of a chat: `sessionOwnerOpenable`, telling them why when it refuses. */
export function canOpenSessionOwner(storedSessionId: string, owner?: SessionProfileRoute): boolean {
  if (sessionOwnerOpenable(storedSessionId, owner)) {
    return true
  }

  notify({
    kind: 'error',
    title: translateNow('desktop.sessionOwnerConflictTitle'),
    message: translateNow('desktop.sessionOwnerConflictBody'),
    action: conflictAction(storedSessionId, owner)
  })

  return false
}
