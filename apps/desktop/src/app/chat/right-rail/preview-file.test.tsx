import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { setSessionOwnerResolver } from '@/api/client'
import type { HermesApiRequest } from '@/global'
import { setAlwaysExternalLinks } from '@/store/external-links'
import { $previewTabs } from '@/store/preview'

import { MarkdownPreview } from './preview-file'

// Behavior tests for the .md file preview renderer: input markdown goes
// through normalizeFilePreviewMath -> Streamdown (+ KaTeX math plugin) and must
// come out as real rendered elements, matching what the chat transcript
// renderer produces. Guards the regression where the preview was a bare
// Streamdown pass with no math plugin and no table/img/a components.
describe('MarkdownPreview', () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    setSessionOwnerResolver(null)
    delete window.document.documentElement.dataset.hermesDesktopHost
  })

  it('renders block and inline math through KaTeX', () => {
    // KaTeX marks its output; raw "$" delimiters must be gone.
    const { container } = render(
      <MarkdownPreview
        text={'Formula:\n\n$$\nx = \\frac{-b \\pm \\sqrt{b^2-4ac}}{2a}\n$$\n\nInline $a^2 + b^2 = c^2$ too.'}
      />
    )

    expect(container.querySelector('.katex')).not.toBeNull()
    expect(screen.queryByText(/\$\$/)).toBeNull()
  })

  it('renders GFM tables with header and body cells', () => {
    const { container } = render(<MarkdownPreview text={'| h1 | h2 |\n| --- | --- |\n| a | b |'} />)

    const table = container.querySelector('table')
    expect(table).not.toBeNull()
    expect(table?.querySelector('thead th')?.textContent).toBe('h1')
    expect(table?.querySelector('tbody td')?.textContent).toBe('a')
  })

  it('renders images with alt text', () => {
    const { container } = render(<MarkdownPreview text={'![a chart](https://example.com/chart.png)'} />)

    const img = container.querySelector('img')
    expect(img?.getAttribute('alt')).toBe('a chart')
    expect(img?.getAttribute('src')).toBe('https://example.com/chart.png')
  })

  it('loads only visible lecture images next to the note through its owning session', async () => {
    window.document.documentElement.dataset.hermesDesktopHost = 'browser'
    setSessionOwnerResolver(id => (id === 'lecture' ? { profile: 'tutor' } : null))
    const dataUrl = 'data:image/png;base64,YQ=='
    const api = vi.fn(async (_request: HermesApiRequest) => ({ dataUrl }))
    vi.stubGlobal('hermesDesktop', { api })
    const observed = new Map<Element, IntersectionObserverCallback>()
    vi.stubGlobal(
      'IntersectionObserver',
      class {
        constructor(private callback: IntersectionObserverCallback) {}
        observe(node: Element) {
          observed.set(node, this.callback)
        }
        unobserve(node: Element) {
          observed.delete(node)
        }
        disconnect() {
          observed.clear()
        }
      }
    )

    const { container } = render(
      <MarkdownPreview
        filePath="/courses/lecture02/notes.md"
        scope={{ sessionId: 'lecture' }}
        text={'![第 1 页](Lec/p001.png)\n\n![第 2 页](./Lec/p002.png)'}
      />
    )

    expect(container.textContent).not.toContain('Image blocked')
    expect(api).not.toHaveBeenCalled()
    expect(observed.size).toBe(2)
    const [target, notify] = [...observed][0]!
    act(() => notify([{ isIntersecting: true, target } as IntersectionObserverEntry], {} as IntersectionObserver))
    expect((await screen.findByAltText('第 1 页')).getAttribute('src')).toBe(dataUrl)
    expect(api).toHaveBeenCalledOnce()
    const request = api.mock.calls[0]![0]
    expect(request.profile).toBe('tutor')
    const url = new URL(request.path, 'https://example.org')
    expect(url.pathname).toBe('/api/fs/read-data-url')
    expect(url.searchParams.get('session_id')).toBe('lecture')
    expect(url.searchParams.get('path')).toBe('/courses/lecture02/Lec/p001.png')
  })

  it('decodes a sibling image name without auto-reading parent paths or unrelated files', async () => {
    vi.stubGlobal('IntersectionObserver', undefined)
    const readFileDataUrl = vi.fn(async () => 'data:image/png;base64,YQ==')
    vi.stubGlobal('hermesDesktop', { readFileDataUrl })
    render(
      <MarkdownPreview
        filePath="/notes/lesson.md"
        text={[
          '![slide](./配图/a%20b.png)',
          '![outside](../private.png)',
          '![encoded](%2e%2e%2Fprivate.png)',
          '![host](//server/path.png)',
          '![file](file:///tmp/a.png)',
          '![other](data.txt)',
          '![absolute](/tmp/a.png)',
          '![scheme](javascript:alert.png)'
        ].join('\n\n')}
      />
    )
    await screen.findByAltText('slide')
    expect(readFileDataUrl.mock.calls).toEqual([['/notes/配图/a b.png']])
  })

  it('opens an https link in the in-app browser instead of a blank window', async () => {
    $previewTabs.set([])
    setAlwaysExternalLinks(false)
    render(<MarkdownPreview text={'[docs](https://example.com/docs)'} />)

    const anchor = screen.getByRole('link', { name: 'docs' })
    const click = new MouseEvent('click', { bubbles: true, cancelable: true })

    anchor.dispatchEvent(click)
    expect(click.defaultPrevented).toBe(true)

    await waitFor(() => {
      expect(
        $previewTabs.get().some(tab => tab.target.kind === 'url' && tab.target.url === 'https://example.com/docs')
      ).toBe(true)
    })
  })

  it('scrolls a table-of-contents link to its heading without changing the app route', () => {
    $previewTabs.set([])

    const hash = window.location.hash
    const scroll = vi.fn()

    HTMLElement.prototype.scrollIntoView = scroll

    const { container } = render(
      <MarkdownPreview text={'## Managed Tiered KV Cache\n\n[jump](#managed-tiered-kv-cache)'} />
    )

    const heading = container.querySelector('#managed-tiered-kv-cache')

    expect(heading?.tagName).toBe('H2')
    fireEvent.click(screen.getByRole('link', { name: 'jump' }))
    expect(scroll).toHaveBeenCalledTimes(1)
    expect(window.location.hash).toBe(hash)
    expect($previewTabs.get()).toEqual([])
  })

  it('scrolls to a heading whose TOC link uses a different Unicode normalization', () => {
    const scroll = vi.fn()

    HTMLElement.prototype.scrollIntoView = scroll

    render(<MarkdownPreview text={'## \u30D3\n\n[jump](#\u30D2\u3099)'} />)

    fireEvent.click(screen.getByRole('link', { name: 'jump' }))
    expect(scroll).toHaveBeenCalledTimes(1)
  })

  it('opens a relative markdown link as the sibling file', async () => {
    $previewTabs.set([])
    render(<MarkdownPreview filePath="/vault/notes/index.md" text={'[next](../other.md)'} />)

    fireEvent.click(screen.getByRole('link', { name: 'next' }))

    await waitFor(() => {
      expect($previewTabs.get().some(tab => tab.target.kind === 'file' && tab.target.path === '/vault/other.md')).toBe(
        true
      )
    })
  })

  it('does not navigate a scriptable link', () => {
    $previewTabs.set([])

    const { container } = render(<MarkdownPreview text={'[bad](javascript:alert(1))'} />)

    expect(container.querySelector('a[href^="javascript:"]')).toBeNull()
    expect($previewTabs.get()).toEqual([])
  })
})
