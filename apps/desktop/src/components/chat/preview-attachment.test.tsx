import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { atom } from 'nanostores'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { ItemIndexSnapshot } from '@/app/artifacts/item-index-snapshot'
import { $widthClass } from '@/app/redesign/breakpoints'
import { isTargetIndexedInSession, PreviewAttachment } from '@/components/chat/preview-attachment'
import { I18nProvider } from '@/i18n'
import { $itemIndex } from '@/store/item-index'
import type * as PreviewStore from '@/store/preview'
import { $selectedStoredSessionId } from '@/store/session'

// #101683 + MEDIA: delivery card coverage:
// - Branches on target LOCAL filesystem state (directory / local file / remote / missing).
// - Clickable filename opens preview directly; never leaks raw absolute paths in title or errors.
// - Wide screen shows "View in right panel (项目 / Items)" ONLY when indexed in the exact current session.
// - Narrow screen never mentions "right panel", offers direct tap-to-preview + download.
// - Failures surface a clear inline alert with Retry.

const { downloadGatewayMediaFile, isDesktopFsRemoteMode, normalizeOrLocalPreviewTarget, notifyError, openPreview, revealChatItems } =
  vi.hoisted(() => ({
    downloadGatewayMediaFile: vi.fn(async () => ({ saved: true })),
    isDesktopFsRemoteMode: vi.fn(() => false),
    normalizeOrLocalPreviewTarget: vi.fn(),
    notifyError: vi.fn(),
    openPreview: vi.fn(),
    revealChatItems: vi.fn()
  }))

vi.mock('@/app/chat/items/chat-items-pane-id', () => ({ revealChatItems }))

vi.mock('@/lib/desktop-fs', () => ({
  isDesktopFsRemoteMode,
  readDesktopDir: vi.fn(),
  readDesktopFileDataUrl: vi.fn(),
  readDesktopFileText: vi.fn()
}))

vi.mock('@/lib/local-preview', () => ({
  normalizeOrLocalPreviewTarget
}))

vi.mock('@/lib/media', () => ({
  downloadGatewayMediaFile
}))

vi.mock('@/store/notifications', () => ({ notifyError }))

vi.mock('@/store/preview', async importOriginal => ({
  ...(await importOriginal<typeof PreviewStore>()),
  $previewTabSources: atom<string[]>([]),
  closePreviewForSource: vi.fn(),
  openPreview
}))

const previousDesktop = window.hermesDesktop

function fileTarget(path: string, previewKind = 'text') {
  return {
    kind: 'file' as const,
    label: path.split('/').filter(Boolean).pop() || path,
    path,
    previewKind,
    source: `file://${path}`,
    url: `file://${path}`
  }
}

function mountDesktopStub(normalizePreviewTarget: (target: string, baseDir?: string) => unknown) {
  const openDir = vi.fn(async () => ({ ok: true }))
  const revealPath = vi.fn(async () => true)

  window.hermesDesktop = {
    normalizePreviewTarget: vi.fn(normalizePreviewTarget),
    openDir,
    revealPath
  } as never

  return { openDir, revealPath }
}

async function buttons() {
  return (await screen.findAllByRole('button')).map(button => button.textContent)
}

describe('PreviewAttachment local target classification (#101683)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    isDesktopFsRemoteMode.mockReturnValue(false)
    $widthClass.set('wide')
    $selectedStoredSessionId.set(null)
    $itemIndex.set({})
    normalizeOrLocalPreviewTarget.mockImplementation(async (target: string) => fileTarget(target))
  })

  afterEach(() => {
    cleanup()
    window.hermesDesktop = previousDesktop
    $widthClass.set('wide')
    $selectedStoredSessionId.set(null)
    $itemIndex.set({})
  })

  it('opens a Windows file:///C:/... directory link natively with no Download or preview action', async () => {
    const { openDir, revealPath } = mountDesktopStub(() => fileTarget('C:/Users/E/reports/historical', 'directory'))

    render(<PreviewAttachment target="file:///C:/Users/E/reports/historical" />)

    const open = await screen.findByRole('button', { name: 'Open containing folder' })
    expect(await buttons()).toEqual(['Open containing folder'])

    await act(async () => {
      fireEvent.click(open)
    })

    expect(openDir).toHaveBeenCalledWith('C:/Users/E/reports/historical')
    expect(revealPath).not.toHaveBeenCalled()
    expect(openPreview).not.toHaveBeenCalled()
  })

  it('opens a POSIX directory link through the native folder action', async () => {
    const { openDir } = mountDesktopStub(() => fileTarget('/work/reports/historical', 'directory'))

    render(<PreviewAttachment target="/work/reports/historical" />)

    const open = await screen.findByRole('button', { name: 'Open containing folder' })

    await act(async () => {
      fireEvent.click(open)
    })

    expect(openDir).toHaveBeenCalledWith('/work/reports/historical')
    expect(openPreview).not.toHaveBeenCalled()
  })

  it('reveals an existing local file in the file manager instead of offering Download', async () => {
    const { openDir, revealPath } = mountDesktopStub(() => fileTarget('/work/report.md'))

    render(<PreviewAttachment target="/work/report.md" />)

    await screen.findByRole('button', { name: 'Open containing folder' })
    expect(await buttons()).toEqual(['report.md', 'Open containing folder', 'Open preview'])

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Open containing folder' }))
    })

    expect(revealPath).toHaveBeenCalledWith('/work/report.md')
    expect(openDir).not.toHaveBeenCalled()
  })

  it('keeps Download and the preview action for a remote-backend file and lets clicking the filename preview', async () => {
    isDesktopFsRemoteMode.mockReturnValue(true)
    const { openDir, revealPath } = mountDesktopStub(() => fileTarget('/srv/report.md'))

    render(<PreviewAttachment target="/srv/report.md" />)

    expect(await buttons()).toEqual(['report.md', 'Download', 'Open preview'])

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'report.md' }))
    })

    expect(openPreview).toHaveBeenCalledTimes(1)
    // The remote path is not on this machine: no native folder action fires.
    expect(openDir).not.toHaveBeenCalled()
    expect(revealPath).not.toHaveBeenCalled()
  })

  it('reports a missing path using only the filename (never leaking raw absolute path) and offers Retry', async () => {
    mountDesktopStub(() => fileTarget('/secret/root/gone.md', 'missing'))

    render(<PreviewAttachment target="/secret/root/gone.md" />)

    const preview = await screen.findByRole('button', { name: 'Preview unavailable' })
    expect(screen.getByRole('button', { name: 'gone.md' }).getAttribute('title')).toBe('gone.md')

    await act(async () => {
      fireEvent.click(preview)
    })

    expect(notifyError).toHaveBeenCalled()
    const errorArg = notifyError.mock.calls[0]?.[0] as Error
    expect(errorArg.message).not.toContain('/secret/root')
    expect(errorArg.message).toContain('gone.md')
    expect(screen.getByRole('alert').textContent).not.toContain('/secret/root')
    expect(screen.getByRole('button', { name: 'Retry' })).toBeTruthy()
    expect(openPreview).not.toHaveBeenCalled()
  })
})

describe('PreviewAttachment wide vs narrow guidance, session indexing, and error retry', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    isDesktopFsRemoteMode.mockReturnValue(true)
    $widthClass.set('wide')
    $selectedStoredSessionId.set('sess-1')
    normalizeOrLocalPreviewTarget.mockImplementation(async (target: string) => fileTarget(target))
  })

  afterEach(() => {
    cleanup()
    $widthClass.set('wide')
    $selectedStoredSessionId.set(null)
    $itemIndex.set({})
  })

  it('shows right-panel Items button on wide screens ONLY when indexed in the current session, and hides it on narrow screens', async () => {
    const snapshot: ItemIndexSnapshot = {
      checkedAt: 1000,
      chats: {
        'local\u0000default\u0000sess-1': {
          connectionId: 'local',
          items: [
            {
              id: 'item-1',
              kind: 'file',
              label: 'cheat-sheet.pdf',
              sessionId: 'sess-1',
              timestamp: 1000,
              value: '/root/.hermes/study/cheat-sheet.pdf'
            } as never
          ],
          key: 'local\u0000default\u0000sess-1',
          lastActive: 1000,
          marker: null,
          profile: 'default',
          sessionId: 'sess-1',
          title: 'Exam Prep',
          updatedAt: 1000
        }
      },
      removed: {}
    }

    $itemIndex.set({
      local: {
        error: null,
        failures: [],
        refreshing: false,
        snapshot
      }
    })

    const { rerender } = render(
      <I18nProvider configClient={null} initialLocale="zh">
        <PreviewAttachment target="/root/.hermes/study/cheat-sheet.pdf" />
      </I18nProvider>
    )

    // Wide screen + indexed in current session -> accurate Portal Chinese label「项目」
    const rightBtn = screen.getByRole('button', { name: '在右侧栏「项目」查看' })
    expect(screen.getByRole('button', { name: 'cheat-sheet.pdf' }).getAttribute('title')).toBe('cheat-sheet.pdf')
    expect(document.body.textContent).not.toContain('/root/.hermes')

    fireEvent.click(rightBtn)
    expect(revealChatItems).toHaveBeenCalledTimes(1)

    // Narrow screen (phone / compact): NEVER mentions right panel, shows direct tap hint instead
    act(() => $widthClass.set('compact'))
    rerender(
      <I18nProvider configClient={null} initialLocale="zh">
        <PreviewAttachment target="/root/.hermes/study/cheat-sheet.pdf" />
      </I18nProvider>
    )

    expect(screen.queryByRole('button', { name: /右侧栏/ })).toBeNull()
    expect(screen.getByText('点按预览或下载')).toBeTruthy()
  })

  it('never claims a file from another session or another profile is in the current right panel', () => {
    const snapshot: ItemIndexSnapshot = {
      checkedAt: 1000,
      chats: {
        'local\u0000work\u0000sess-1': {
          connectionId: 'local',
          items: [
            {
              id: 'item-work',
              kind: 'file',
              label: 'summary.pdf',
              sessionId: 'sess-1',
              timestamp: 1000,
              value: '/srv/work/summary.pdf'
            } as never
          ],
          key: 'local\u0000work\u0000sess-1',
          lastActive: 1000,
          marker: null,
          profile: 'work',
          sessionId: 'sess-1',
          title: 'Work',
          updatedAt: 1000
        }
      },
      removed: {}
    }

    // Same session id & filename, different profile -> false
    expect(
      isTargetIndexedInSession({
        cwd: '',
        profile: 'study',
        sessionId: 'sess-1',
        snapshot,
        target: '/srv/work/summary.pdf'
      })
    ).toBe(false)

    // Different session -> false
    expect(
      isTargetIndexedInSession({
        cwd: '',
        profile: 'work',
        sessionId: 'sess-2',
        snapshot,
        target: '/srv/work/summary.pdf'
      })
    ).toBe(false)

    // Same session & profile, different full path -> false
    expect(
      isTargetIndexedInSession({
        cwd: '',
        profile: 'work',
        sessionId: 'sess-1',
        snapshot,
        target: '/srv/other/summary.pdf'
      })
    ).toBe(false)

    // Exact match -> true
    expect(
      isTargetIndexedInSession({
        cwd: '',
        profile: 'work',
        sessionId: 'sess-1',
        snapshot,
        target: '/srv/work/summary.pdf'
      })
    ).toBe(true)
  })

  it('shows inline error with working Retry when download fails', async () => {
    downloadGatewayMediaFile.mockRejectedValueOnce(new Error('network'))
    downloadGatewayMediaFile.mockResolvedValueOnce({ saved: true })

    render(
      <I18nProvider configClient={null} initialLocale="zh">
        <PreviewAttachment target="/srv/study/guide.pdf" />
      </I18nProvider>
    )

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: '下载' }))
    })

    expect(screen.getByRole('alert').textContent).toContain('下载失败')
    const retry = screen.getByRole('button', { name: '重试' })

    await act(async () => {
      fireEvent.click(retry)
    })

    expect(downloadGatewayMediaFile).toHaveBeenCalledTimes(2)
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
