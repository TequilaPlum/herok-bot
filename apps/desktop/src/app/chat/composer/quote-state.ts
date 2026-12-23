import { useStore } from '@nanostores/react'
import { atom } from 'nanostores'

import { type ComposerTarget, getActiveComposerTarget } from './focus'

export const MAX_COMPOSER_QUOTE_CHARS = 4000

export interface ComposerQuote {
  createdAt: number
  preview: string
  text: string
}

/** Staged reply-quote per composer target (`'main'`, `'tile:<id>'`, ...).
 *  Kept outside the rich editor text so quoting renders as a clean compact
 *  card above the input instead of flooding the draft with raw `> ` lines. */
export const $composerQuotes = atom<Readonly<Record<string, ComposerQuote>>>({})

function resolveTarget(target: ComposerTarget | 'active'): ComposerTarget {
  return target === 'active' ? getActiveComposerTarget() : target
}

/** Normalize raw selected text while preserving intentional paragraphs. */
export function normalizeQuoteText(raw: string): string {
  const normalized = raw
    .replace(/\r\n?/g, '\n')
    .replace(/[ \t]+\n/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .trim()

  if (!normalized) {
    return ''
  }

  return normalized.length > MAX_COMPOSER_QUOTE_CHARS
    ? `${normalized.slice(0, MAX_COMPOSER_QUOTE_CHARS).trimEnd()}…`
    : normalized
}

/** Single-line / compact preview shown inside the composer quote card. */
export function quotePreviewText(text: string): string {
  return text.replace(/\s+/g, ' ').trim()
}

/** Format a staged quote as a clean Markdown blockquote prefix for wire submit. */
export function formatQuotedBlock(raw: string): string {
  const normalized = normalizeQuoteText(raw)

  if (!normalized) {
    return ''
  }

  return normalized
    .split('\n')
    .map(line => (line.trim().length > 0 ? `> ${line}` : '>'))
    .join('\n')
}

/** Merge a staged quote with the user's typed reply body on submit. */
export function composeTextWithQuote(quoteText: string, bodyText: string): string {
  const block = formatQuotedBlock(quoteText)
  const body = bodyText.trim()

  if (!block) {
    return bodyText
  }

  return body ? `${block}\n\n${bodyText}` : block
}

/**
 * Extract clean text from a live browser Selection, replacing KaTeX math DOM
 * subtrees with their original LaTeX `<annotation encoding="application/x-tex">`
 * so subscript/superscript spans never shatter into jagged multi-line fragments.
 */
export function extractCleanSelectionText(selection: Selection | null): string {
  if (!selection || selection.isCollapsed || selection.rangeCount === 0) {
    return ''
  }

  const range = selection.getRangeAt(0)

  // Fast path: selection lies completely inside a single rendered KaTeX formula.
  const commonEl =
    range.commonAncestorContainer.nodeType === 1
      ? (range.commonAncestorContainer as Element)
      : range.commonAncestorContainer.parentElement
  const enclosingKatex = commonEl?.closest('.katex')

  if (enclosingKatex) {
    const tex = enclosingKatex.querySelector('annotation[encoding="application/x-tex"]')?.textContent?.trim()

    if (tex) {
      return enclosingKatex.closest('.katex-display') ? `$$${tex}$$` : `$${tex}$`
    }
  }

  // General path: clone range fragment and replace any embedded `.katex` nodes
  // with clean TeX while stripping duplicate hidden MathML/HTML siblings.
  try {
    const fragment = range.cloneContents()
    const hasKatex = Boolean(fragment.querySelector?.('.katex, .katex-mathml, .katex-html'))

    if (hasKatex) {
      for (const node of Array.from(fragment.querySelectorAll('.katex'))) {
        const tex = node.querySelector('annotation[encoding="application/x-tex"]')?.textContent?.trim()

        if (tex) {
          const wrapped = node.closest?.('.katex-display') ? `$$${tex}$$` : `$${tex}$`
          node.replaceWith(document.createTextNode(wrapped))
        }
      }

      // If a partial selection caught only `.katex-mathml` or `.katex-html` without
      // the outer `.katex` wrapper, prefer the TeX annotation and drop duplicate HTML.
      for (const mathml of Array.from(fragment.querySelectorAll('.katex-mathml'))) {
        const tex = mathml.querySelector('annotation[encoding="application/x-tex"]')?.textContent?.trim()

        if (tex) {
          mathml.replaceWith(document.createTextNode(`$${tex}$`))
        }
      }

      for (const katexHtml of Array.from(fragment.querySelectorAll('.katex-html'))) {
        katexHtml.remove()
      }

      const raw = (fragment.textContent ?? '').replace(/\u200b/g, '')
      const cleaned = normalizeQuoteText(raw)

      if (cleaned) {
        return cleaned
      }
    }
  } catch {
    /* fall back to native selection text */
  }

  return normalizeQuoteText(selection.toString())
}

export function setComposerQuote(target: ComposerTarget | 'active', rawText: string): boolean {
  const text = normalizeQuoteText(rawText)

  if (!text) {
    return false
  }

  const key = resolveTarget(target)
  const next: ComposerQuote = {
    createdAt: Date.now(),
    preview: quotePreviewText(text),
    text
  }

  $composerQuotes.set({
    ...$composerQuotes.get(),
    [key]: next
  })

  return true
}

export function clearComposerQuote(target: ComposerTarget): void {
  const current = $composerQuotes.get()

  if (!(target in current)) {
    return
  }

  const next = { ...current }
  delete next[target]
  $composerQuotes.set(next)
}

export function peekComposerQuote(target: ComposerTarget): ComposerQuote | null {
  return $composerQuotes.get()[target] ?? null
}

export function takeComposerQuote(target: ComposerTarget): ComposerQuote | null {
  const existing = peekComposerQuote(target)

  if (!existing) {
    return null
  }

  clearComposerQuote(target)

  return existing
}

export function useComposerQuote(target: ComposerTarget): ComposerQuote | null {
  const quotes = useStore($composerQuotes)

  return quotes[target] ?? null
}
