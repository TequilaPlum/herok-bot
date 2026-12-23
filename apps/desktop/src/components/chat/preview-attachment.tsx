import { useStore } from '@nanostores/react'
import { useEffect, useMemo, useRef, useState } from 'react'

import type { ItemIndexSnapshot } from '@/app/artifacts/item-index-snapshot'
import { useChatItemsCopy } from '@/app/chat/items/chat-items-copy'
import { revealChatItems } from '@/app/chat/items/chat-items-pane-id'
import { useSessionView } from '@/app/chat/session-view'
import { useChatOwner } from '@/app/chat/use-chat-owner'
import { $widthClass } from '@/app/redesign/breakpoints'
import { Codicon } from '@/components/ui/codicon'
import { FileTypeIcon } from '@/components/ui/file-type-icon'
import { useI18n } from '@/i18n'
import { isDesktopFsRemoteMode } from '@/lib/desktop-fs'
import { Download, FolderOpen, RefreshCw } from '@/lib/icons'
import { normalizeOrLocalPreviewTarget } from '@/lib/local-preview'
import { downloadGatewayMediaFile } from '@/lib/media'
import { previewArtifactKey, previewName } from '@/lib/preview-targets'
import { $activeConnectionId } from '@/store/connections'
import { $itemIndex, ownerKeyOf, peekOwnerIndex } from '@/store/item-index'
import { notifyError } from '@/store/notifications'
import { $previewTabSources, closePreviewForSource, openPreview } from '@/store/preview'

import { usePreviewAttachmentCopy } from './preview-attachment-copy'

/** What the Electron main process said about this target's LOCAL filesystem
 * state (#101683). `null` keeps the stock card — remote-backend targets keep
 * Download, and a bridge-less dev server can't classify. */
type LocalTargetState = { path: string; type: 'directory' | 'file' } | { type: 'missing' } | null

interface AttachmentActionError {
  kind: 'download' | 'preview'
  message: string
}

/** True only when `target` is indexed in the EXACT current session (matching session id,
 *  owning profile when known, and normalized path — never another session or another
 *  profile's same-named file). */
export function isTargetIndexedInSession(opts: {
  cwd: string
  profile?: string
  sessionId: null | string
  snapshot: ItemIndexSnapshot | undefined
  target: string
}): boolean {
  const { cwd, profile, sessionId, snapshot, target } = opts

  if (!sessionId || !snapshot) {
    return false
  }

  const chat = Object.values(snapshot.chats).find(
    entry => entry.sessionId === sessionId && (profile === undefined || entry.profile === (profile || 'default'))
  )

  if (!chat?.items.length) {
    return false
  }

  const wanted = previewArtifactKey(target, cwd)

  return chat.items.some(item => item.kind !== 'link' && previewArtifactKey(item.value, cwd) === wanted)
}

async function classifyLocalTarget(rawTarget: string, cwd?: string | null): Promise<LocalTargetState> {
  const bridge = window.hermesDesktop

  // Only the Electron host's filesystem is knowable here; a remote backend's
  // paths are not on this machine, so they keep the gateway-backed actions.
  if (!bridge?.normalizePreviewTarget || isDesktopFsRemoteMode()) {
    return null
  }

  try {
    const resolved = await bridge.normalizePreviewTarget(rawTarget, cwd || undefined)

    if (!resolved || resolved.previewKind === 'missing') {
      return { type: 'missing' }
    }

    if (resolved.previewKind === 'directory' && resolved.path) {
      return { path: resolved.path, type: 'directory' }
    }

    if (resolved.kind === 'file' && resolved.path) {
      return { path: resolved.path, type: 'file' }
    }
  } catch {
    // An old Electron build without the normalizer keeps the stock card.
  }

  return null
}

export function PreviewAttachment({ target }: { target: string }) {
  const { t } = useI18n()
  const copy = usePreviewAttachmentCopy()
  const chatItemsCopy = useChatItemsCopy()
  const wide = useStore($widthClass) === 'wide'
  // This link lives in one session's transcript; resolve it against THAT
  // session's cwd, not the primary chat's.
  const view = useSessionView()
  const cwd = useStore(view.$cwd)
  const storedId = useStore(view.$storedId)
  const runtimeId = useStore(view.$runtimeId)
  const sessionId = storedId || runtimeId || ''
  const owner = useChatOwner(storedId)
  const activeConnection = useStore($activeConnectionId)
  const indexOwner = ownerKeyOf(owner.connectionId ?? activeConnection)
  const ownerIndex = useStore($itemIndex)[indexOwner] ?? peekOwnerIndex(indexOwner)
  const openSources = useStore($previewTabSources)
  const [opening, setOpening] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [downloaded, setDownloaded] = useState(false)
  const [actionError, setActionError] = useState<AttachmentActionError | null>(null)
  const [localTarget, setLocalTarget] = useState<LocalTargetState>(null)
  const cwdRef = useRef(cwd)
  const mountedRef = useRef(false)
  const requestTokenRef = useRef(0)
  const targetRef = useRef(target)
  const name = previewName(target)
  const isActive = openSources.includes(target)

  const indexedInCurrentSession = useMemo(
    () =>
      isTargetIndexedInSession({
        cwd: cwd || '',
        profile: owner.profile ?? (owner.row ? owner.row.profile : undefined),
        sessionId: storedId,
        snapshot: ownerIndex?.snapshot,
        target
      }),
    [cwd, owner.profile, owner.row, ownerIndex?.snapshot, storedId, target]
  )

  cwdRef.current = cwd
  targetRef.current = target

  // eslint-disable-next-line hermes-desktop/no-atom-mirrored-ref -- legitimate non-atom ref write (see eslint rule comment)
  useEffect(() => {
    mountedRef.current = true

    return () => {
      mountedRef.current = false
      requestTokenRef.current += 1
    }
  }, [])

  // eslint-disable-next-line hermes-desktop/no-atom-mirrored-ref -- legitimate non-atom ref write (see eslint rule comment)
  useEffect(() => {
    requestTokenRef.current += 1
    setOpening(false)
    setActionError(null)
  }, [cwd, target])

  // Classify the target against the local filesystem so the card offers the
  // native action instead of a Download this machine already has (#101683).
  useEffect(() => {
    let current = true
    setLocalTarget(null)

    void classifyLocalTarget(target, cwd).then(state => {
      if (current) {
        setLocalTarget(state)
      }
    })

    return () => {
      current = false
    }
  }, [cwd, target])

  async function openInFileManager(path: string, directory: boolean) {
    if (opening) {
      return
    }

    setOpening(true)
    setActionError(null)

    try {
      if (directory) {
        const result = await window.hermesDesktop?.openDir?.(path)

        if (!result?.ok) {
          throw new Error(result?.error || `${name} — ${t.preview.unavailable}`)
        }
      } else {
        const revealed = await window.hermesDesktop?.revealPath?.(path)

        if (revealed === false) {
          throw new Error(`${name} — ${t.fileMenu.revealMissing}`)
        }
      }
    } catch {
      if (mountedRef.current) {
        notifyError(new Error(`${name} — ${copy.previewFailed}`), t.preview.unavailable)
        setActionError({ kind: 'preview', message: copy.previewFailed })
      }
    } finally {
      if (mountedRef.current) {
        setOpening(false)
      }
    }
  }

  async function togglePreview() {
    if (opening) {
      return
    }

    if (isActive) {
      closePreviewForSource(target)

      return
    }

    // The classifier already knows this path is not on this computer: report
    // using the safe filename (never raw server/disk paths) instead of
    // fabricating a broken tab.
    if (localTarget?.type === 'missing') {
      notifyError(new Error(`${name} — ${t.preview.missingTarget}`), t.preview.unavailable)
      setActionError({ kind: 'preview', message: `${name} — ${t.preview.missingTarget}` })

      return
    }

    const requestToken = ++requestTokenRef.current
    const requestTarget = target
    const requestCwd = cwd

    setOpening(true)
    setActionError(null)

    try {
      const preview = await normalizeOrLocalPreviewTarget(requestTarget, requestCwd || undefined, { sessionId })

      if (
        !mountedRef.current ||
        requestTokenRef.current !== requestToken ||
        targetRef.current !== requestTarget ||
        cwdRef.current !== requestCwd
      ) {
        return
      }

      if (!preview) {
        throw new Error(`${name} — ${t.preview.unavailable}`)
      }

      openPreview(preview)
    } catch {
      if (
        !mountedRef.current ||
        requestTokenRef.current !== requestToken ||
        targetRef.current !== requestTarget ||
        cwdRef.current !== requestCwd
      ) {
        return
      }

      notifyError(new Error(`${name} — ${copy.previewFailed}`), t.preview.unavailable)
      setActionError({ kind: 'preview', message: copy.previewFailed })
    } finally {
      if (mountedRef.current && requestTokenRef.current === requestToken) {
        setOpening(false)
      }
    }
  }

  async function downloadFile() {
    if (downloading) {
      return
    }

    setDownloading(true)
    setActionError(null)

    try {
      // Works in both modes: the Electron main process fetches the bytes
      // through the session's backend connection (local gateway or remote)
      // and prompts for a save location.
      const result = await downloadGatewayMediaFile(target, sessionId ? { sessionId } : undefined)

      if (mountedRef.current && result.saved) {
        setDownloaded(true)
        setTimeout(() => mountedRef.current && setDownloaded(false), 2000)
      }
    } catch {
      if (mountedRef.current) {
        notifyError(new Error(`${name} — ${copy.downloadFailed}`), t.fileMenu.downloadFailed)
        setActionError({ kind: 'download', message: copy.downloadFailed })
      }
    } finally {
      if (mountedRef.current) {
        setDownloading(false)
      }
    }
  }

  // A local directory is not previewable: one native folder action — no
  // Download, no preview button that used to open a broken text tab (#101683).
  if (localTarget?.type === 'directory') {
    return (
      <div
        className="flex w-full max-w-160 flex-col gap-1.5 rounded-lg border border-(--ui-stroke-tertiary) bg-card/55 px-2.5 py-2 text-sm"
        data-slot="preview-attachment"
      >
        <div className="flex items-center gap-2">
          <span className="grid size-6 shrink-0 place-items-center rounded-md bg-muted/55 text-muted-foreground/85">
            <FolderOpen className="size-3.5" />
          </span>
          <span className="min-w-0 flex-1 truncate text-[0.78rem] font-medium text-foreground/90" title={name}>
            {name}
          </span>
          <button
            className="flex shrink-0 items-center gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-background/40 px-2 py-1 text-[0.7rem] font-medium text-muted-foreground transition-colors hover:bg-accent/55 hover:text-foreground disabled:opacity-50"
            disabled={opening}
            onClick={() => void openInFileManager(localTarget.path, true)}
            type="button"
          >
            <FolderOpen className="size-3" />
            {t.fileMenu.revealFileManager}
          </button>
        </div>
      </div>
    )
  }

  const showRightPanelHint = wide && indexedInCurrentSession

  return (
    <div
      className="flex w-full max-w-160 flex-col gap-1.5 rounded-lg border border-(--ui-stroke-tertiary) bg-card/55 px-2.5 py-2 text-sm transition-colors hover:border-(--ui-stroke-secondary)"
      data-slot="preview-attachment"
    >
      <div className="flex flex-wrap items-center gap-2">
        <button
          className="group/open flex min-w-0 flex-1 items-center gap-2 rounded-md text-left focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-(--ui-accent) disabled:opacity-60"
          data-slot="preview-attachment-open"
          disabled={opening}
          onClick={() => void togglePreview()}
          title={name}
          type="button"
        >
          <span className="grid size-7 shrink-0 place-items-center rounded-md bg-muted/55 text-muted-foreground/85 transition-colors group-hover/open:bg-accent/55 group-hover/open:text-foreground">
            <FileTypeIcon path={name} size="0.95rem" />
          </span>
          <span className="flex min-w-0 flex-1 flex-col">
            <span className="truncate text-[0.8rem] font-medium text-foreground/95 group-hover/open:underline">
              {name}
            </span>
            {!wide && (
              <span className="truncate text-[0.68rem] text-muted-foreground" data-slot="preview-attachment-hint">
                {copy.tapToPreviewOrDownload}
              </span>
            )}
          </span>
        </button>
        <div className="flex shrink-0 items-center gap-1.5">
          {showRightPanelHint && (
            <button
              className="flex shrink-0 items-center gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-background/40 px-2 py-1 text-[0.7rem] font-medium text-muted-foreground transition-colors hover:bg-accent/55 hover:text-foreground"
              data-slot="preview-attachment-reveal-items"
              onClick={revealChatItems}
              type="button"
            >
              <Codicon name="layout-sidebar-right" size="0.75rem" />
              {copy.viewInRightPanel(chatItemsCopy.pane)}
            </button>
          )}
          {localTarget?.type === 'file' ? (
            // The file already exists on this machine: reveal it in the OS file
            // manager instead of offering to download it again (#101683).
            <button
              className="flex shrink-0 items-center gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-background/40 px-2 py-1 text-[0.7rem] font-medium text-muted-foreground transition-colors hover:bg-accent/55 hover:text-foreground disabled:opacity-50"
              disabled={opening}
              onClick={() => void openInFileManager(localTarget.path, false)}
              type="button"
            >
              <FolderOpen className="size-3" />
              {t.fileMenu.revealFileManager}
            </button>
          ) : (
            <button
              aria-label={t.fileMenu.download}
              className="flex shrink-0 items-center gap-1 rounded-md border border-(--ui-stroke-tertiary) bg-background/40 px-2 py-1 text-[0.7rem] font-medium text-muted-foreground transition-colors hover:bg-accent/55 hover:text-foreground disabled:opacity-50"
              disabled={downloading}
              onClick={() => void downloadFile()}
              type="button"
            >
              <Download className="size-3" />
              {downloaded ? t.fileMenu.downloadSaved : t.fileMenu.download}
            </button>
          )}
          <button
            className="shrink-0 rounded-md border border-(--ui-stroke-tertiary) bg-background/40 px-2 py-1 text-[0.7rem] font-medium text-muted-foreground transition-colors hover:bg-accent/55 hover:text-foreground disabled:opacity-50"
            disabled={opening}
            onClick={() => void togglePreview()}
            type="button"
          >
            {opening
              ? t.preview.opening
              : localTarget?.type === 'missing'
                ? t.preview.unavailable
                : isActive
                  ? t.preview.hide
                  : t.preview.openPreview}
          </button>
        </div>
      </div>
      {actionError && (
        <div
          className="flex items-center justify-between gap-2 rounded-md border border-destructive/25 bg-destructive/5 px-2 py-1 text-[0.72rem] text-destructive"
          data-slot="preview-attachment-error"
          role="alert"
        >
          <span className="min-w-0 flex-1 wrap-anywhere">{actionError.message}</span>
          <button
            className="flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 font-medium text-foreground transition-colors hover:bg-accent/60"
            disabled={actionError.kind === 'download' ? downloading : opening}
            onClick={() => void (actionError.kind === 'download' ? downloadFile() : togglePreview())}
            type="button"
          >
            <RefreshCw className="size-3" />
            {copy.retry}
          </button>
        </div>
      )}
    </div>
  )
}
