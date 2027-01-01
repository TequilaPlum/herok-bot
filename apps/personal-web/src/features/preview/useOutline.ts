import { useLayoutEffect, useRef, useState } from 'react'
import type { ParsedDocument } from './markdownWorker'

export function useOutline(toc: ParsedDocument['toc'], open: boolean) {
  const bodyRef = useRef<HTMLDivElement>(null)
  const tocRef = useRef<HTMLElement>(null)
  const jump = useRef<(index: number) => void>(null)
  const [active, setActive] = useState(0)

  useLayoutEffect(() => {
    const body = bodyRef.current
    const article = body?.querySelector('.preview-doc')
    if (!body || !article || !toc.length) return
    const headings = article.querySelectorAll<HTMLElement>('[id^="doc-heading-"]')
    let target: HTMLElement | undefined
    let timer: number | undefined
    let frame = 0
    let alignedTop = 0

    const track = () => {
      frame = 0
      if (target) return
      const top = body.getBoundingClientRect().top + 32
      let lo = 0
      let hi = headings.length
      // Avoid forcing layout in every offscreen content-visibility subtree.
      while (lo + 1 < hi) {
        const mid = (lo + hi) >> 1
        if (headings[mid].getBoundingClientRect().top <= top) lo = mid
        else hi = mid
      }
      const bottom = body.scrollTop > 0 && body.scrollHeight - body.clientHeight - body.scrollTop < 2
      setActive(bottom ? headings.length - 1 : lo)
    }
    const cancel = () => {
      window.clearTimeout(timer)
      target = undefined
      body.classList.remove('seeking')
      if (!frame) frame = requestAnimationFrame(track)
    }
    const settle = () => {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => {
        body.classList.remove('seeking')
        // Re-align after intrinsic chunk estimates and lazy image sizes have changed.
        target?.scrollIntoView({ block: 'start', behavior: 'instant' })
        alignedTop = body.scrollTop
      }, 150)
    }
    const scroll = () => {
      if (body.classList.contains('seeking')) settle()
      else if (target && body.scrollTop !== alignedTop) cancel()
      else if (!frame) frame = requestAnimationFrame(track)
    }
    jump.current = (index) => {
      target = headings[index]
      setActive(index)
      body.classList.add('seeking')
      const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
      target.scrollIntoView({ block: 'start', behavior: reduced ? 'instant' : 'smooth' })
      settle()
    }
    const observer = new ResizeObserver(() => {
      if (target) settle()
      else if (!frame) frame = requestAnimationFrame(track)
    })
    observer.observe(article)
    body.addEventListener('scroll', scroll)
    body.addEventListener('wheel', cancel)
    body.addEventListener('pointerdown', cancel)
    body.addEventListener('keydown', cancel)
    track()
    return () => {
      jump.current = null
      observer.disconnect()
      body.removeEventListener('scroll', scroll)
      body.removeEventListener('wheel', cancel)
      body.removeEventListener('pointerdown', cancel)
      body.removeEventListener('keydown', cancel)
      window.clearTimeout(timer)
      cancelAnimationFrame(frame)
    }
  }, [toc])

  useLayoutEffect(() => {
    if (open) tocRef.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest' })
  }, [open, active])

  return { active, tocRef, bodyRef, jump: (index: number) => jump.current?.(index) }
}
