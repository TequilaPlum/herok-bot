import { useEffect, useState } from 'react'

type KatexLike = {
  renderToString: (tex: string, options: Record<string, unknown>) => string
}

let cachedKatex: KatexLike | null = null
let loader: Promise<KatexLike> | null = null

function loadKatex(): Promise<KatexLike> {
  if (cachedKatex) return Promise.resolve(cachedKatex)
  if (!loader) {
    loader = Promise.all([import('katex'), import('katex/dist/katex.min.css')]).then(([mod]) => {
      cachedKatex = (mod.default ?? mod) as KatexLike
      return cachedKatex
    })
  }
  return loader
}

function renderTex(katex: KatexLike, expr: string, display: boolean): string {
  return katex.renderToString(expr, {
    displayMode: display,
    throwOnError: false,
    strict: false,
    trust: false,
    output: 'htmlAndMathml'
  })
}

export function MathFormula({ expr, display = false }: { expr: string; display?: boolean }) {
  const [katex, setKatex] = useState<KatexLike | null>(() => cachedKatex)
  useEffect(() => {
    if (katex) return
    let active = true
    void loadKatex().then((mod) => {
      if (active) setKatex(mod)
    })
    return () => {
      active = false
    }
  }, [katex])

  if (!katex) {
    return display ? <div className="math-block math-fallback">{expr}</div> : <span className="math-inline math-fallback">{expr}</span>
  }
  const html = renderTex(katex, expr, display)
  return display ? (
    <div className="math-block" dangerouslySetInnerHTML={{ __html: html }} />
  ) : (
    <span className="math-inline" dangerouslySetInnerHTML={{ __html: html }} />
  )
}
