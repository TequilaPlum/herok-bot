import { act, render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import {
  clearComposerQuote,
  composeTextWithQuote,
  extractCleanSelectionText,
  setComposerQuote,
  takeComposerQuote
} from './composer/quote-state'
import {
  detectPlatformShortcut,
  formatQuotedSelection,
  isQuoteShortcutEvent,
  SelectionQuoteOverlay
} from './selection-quote'

describe('selection-quote helpers', () => {
  it('adapts shortcut label to macOS vs Windows/Linux', () => {
    expect(detectPlatformShortcut({ platform: 'MacIntel' })).toEqual({ isMac: true, label: '⌘L' })
    expect(detectPlatformShortcut({ platform: 'Win32' })).toEqual({ isMac: false, label: 'Ctrl+L' })
    expect(detectPlatformShortcut({ userAgentData: { platform: 'Linux' } })).toEqual({
      isMac: false,
      label: 'Ctrl+L'
    })
  })

  it('matches Cmd+L on macOS and Ctrl+L on Windows/Linux without cross-firing', () => {
    const cmdL = new KeyboardEvent('keydown', { key: 'l', metaKey: true })
    const ctrlL = new KeyboardEvent('keydown', { key: 'l', ctrlKey: true })
    const altQ = new KeyboardEvent('keydown', { key: 'q', altKey: true })

    expect(isQuoteShortcutEvent(cmdL, true)).toBe(true)
    expect(isQuoteShortcutEvent(ctrlL, true)).toBe(false)
    expect(isQuoteShortcutEvent(ctrlL, false)).toBe(true)
    expect(isQuoteShortcutEvent(cmdL, false)).toBe(false)
    expect(isQuoteShortcutEvent(altQ, true)).toBe(true)
    expect(isQuoteShortcutEvent(altQ, false)).toBe(true)
  })

  it('formats multiline selections as clean Markdown blockquotes', () => {
    expect(formatQuotedSelection('  第一行\r\n\r\n\r\n第二行  ')).toBe('> 第一行\n>\n> 第二行')
    expect(formatQuotedSelection('   ')).toBe('')
  })

  it('hands overlay ownership to the next live tab when the earliest tab unmounts', () => {
    const first = render(<SelectionQuoteOverlay />)
    const second = render(<SelectionQuoteOverlay />)

    const addSpy = vi.spyOn(window, 'addEventListener')

    act(() => {
      first.unmount()
    })

    const handedOverKeydown = addSpy.mock.calls.filter(([type]) => type === 'keydown').length
    expect(handedOverKeydown).toBe(1)

    second.unmount()
    addSpy.mockRestore()
  })

  it('extracts clean LaTeX from KaTeX selections instead of fragmented subscript lines', () => {
    const container = document.createElement('div')
    container.innerHTML =
      '<p>代入：<span class="katex"><span class="katex-mathml"><math><semantics><annotation encoding="application/x-tex">\\cos\\theta = \\cos\\beta\\cos(\\phi_s - \\phi_c)</annotation></semantics></math></span><span class="katex-html">cosθ=cosβcos(φ\ns\n-φ\nc\n)</span></span> 即可</p>'
    document.body.append(container)

    const range = document.createRange()
    range.selectNodeContents(container)
    const selection = window.getSelection()!
    selection.removeAllRanges()
    selection.addRange(range)

    expect(extractCleanSelectionText(selection)).toBe(
      '代入：$\\cos\\theta = \\cos\\beta\\cos(\\phi_s - \\phi_c)$ 即可'
    )

    selection.removeAllRanges()
    container.remove()
  })

  it('stages a compact quote per composer target and merges it cleanly on submit', () => {
    clearComposerQuote('tile:bot-1')
    expect(setComposerQuote('tile:bot-1', '  第一行\n\n\n第二行  ')).toBe(true)

    const staged = takeComposerQuote('tile:bot-1')
    expect(staged?.preview).toBe('第一行 第二行')
    expect(composeTextWithQuote(staged!.text, '请解释这一步')).toBe('> 第一行\n>\n> 第二行\n\n请解释这一步')
    expect(takeComposerQuote('tile:bot-1')).toBeNull()
  })
})
