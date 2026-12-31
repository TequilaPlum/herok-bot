import { useEffect, useState } from 'react'

export function usePreferences() {
  const [theme, setTheme] = useState(() => localStorage.getItem('hermes.theme') || 'dark')
  const [modifier, setModifier] = useState(() => localStorage.getItem('hermes.modifier') === 'true')
  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('hermes.theme', theme)
    const media = matchMedia('(prefers-color-scheme: light)')
    const update = () => {
      const light = theme === 'light' || (theme === 'system' && media.matches)
      document.querySelector('meta[name=theme-color]')?.setAttribute('content', light ? '#ffffff' : '#111113')
    }
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [theme])
  useEffect(() => localStorage.setItem('hermes.modifier', String(modifier)), [modifier])
  return { theme, setTheme, modifier, setModifier }
}
export type Preferences = ReturnType<typeof usePreferences>
