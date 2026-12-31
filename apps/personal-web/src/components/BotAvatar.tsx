import { createContext, useContext, useMemo, type ReactNode } from 'react'
import type { Bot } from '../hermes-client/schemas'

const mascots = [
  {
    color: '#ff3b5c',
    body: 'M6 24 5 13Q5 6 12 10L21 15 28 5Q32 0 36 5L43 14 53 9Q60 6 59 14L58 26C67 49 49 61 29 61S0 45 6 24Z',
    shine: 'M10 14Q9 11 13 14L21 19Q14 21 10 29Z',
    face: (
      <g transform="rotate(-17 34 34)">
        <rect x="23" y="25" width="7" height="17" rx="3.5" />
        <rect x="40" y="26" width="7" height="16" rx="3.5" />
      </g>
    )
  },
  {
    color: '#ff9500',
    body: 'M6 21Q8 12 17 9L35 4Q52 1 56 17L61 36Q65 52 48 56L27 61Q10 64 7 48L3 32Q2 26 6 21Z',
    shine: 'M8 29Q7 14 24 12L35 10Q15 17 8 29Z',
    face: (
      <path
        d="M18 34Q21 20 29 31M37 29Q40 15 48 26"
        fill="none"
        stroke="currentColor"
        strokeWidth="5.5"
        strokeLinecap="round"
      />
    )
  },
  {
    color: '#22c55e',
    body: 'M19 10Q28 -1 39 8C50 16 64 39 60 49Q57 59 33 59T4 49Q0 38 19 10Z',
    shine: 'M11 36Q19 11 30 10Q24 14 11 36Z',
    face: (
      <g>
        <ellipse cx="24" cy="34" rx="6" ry="8.5" />
        <ellipse cx="43" cy="33" rx="6" ry="8.5" />
        <g fill="white">
          <circle cx="22" cy="31" r="2.2" />
          <circle cx="41" cy="30" r="2.2" />
        </g>
      </g>
    )
  },
  {
    color: '#0a84ff',
    body: 'M23 5Q28 2 34 4L52 11Q57 13 58 19L62 36Q63 42 58 47L44 59Q40 63 33 61L14 55Q9 54 7 48L2 29Q1 23 6 19Z',
    shine: 'M7 29Q5 25 12 20L24 10Q28 6 35 9Q23 12 7 29Z',
    face: (
      <g transform="rotate(9 32 30)">
        <rect x="14" y="22" width="41" height="16" rx="8" />
        <path d="M22 32 26 27M37 32 41 27" stroke="#9eeaff" strokeWidth="3" strokeLinecap="round" />
      </g>
    )
  },
  {
    color: '#a855f7',
    body: 'M5 33C5 14 20 4 34 4S60 16 60 33L61 54Q61 63 53 59L45 54Q42 52 39 56L35 60Q31 64 26 59L21 55Q18 52 14 56L9 59Q2 63 3 53Z',
    shine: 'M10 32Q10 13 30 10Q17 16 10 32Z',
    face: (
      <g>
        <ellipse cx="25" cy="29" rx="4.5" ry="7.5" />
        <path d="M38 30 49 28" stroke="currentColor" strokeWidth="5.5" strokeLinecap="round" />
      </g>
    )
  },
  {
    color: '#ec4899',
    body: 'M20 8Q30 -1 40 7L57 22Q67 31 58 41L43 56Q33 66 23 58L6 43Q-2 34 6 24Z',
    shine: 'M8 34Q7 29 13 23L25 11Q29 8 34 9Q25 13 8 34Z',
    face: (
      <path d="M23 22Q24 31 31 32Q24 34 23 43Q21 34 15 32Q22 30 23 22M43 19Q44 28 51 29Q44 31 43 40Q41 31 35 29Q42 27 43 19" />
    )
  },
  {
    color: '#14b8a6',
    body: 'M5 26 7 10Q8 2 15 6L26 14Q32 13 38 14L49 6Q56 2 57 10L59 26C68 49 51 60 32 60S-4 49 5 26Z',
    shine: 'M10 26 12 11 21 17Q13 20 10 26Z',
    face: (
      <g>
        <ellipse cx="22" cy="34" rx="5" ry="8" />
        <ellipse cx="42" cy="34" rx="5" ry="8" />
        <path d="M29 39Q32 42 35 39" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" fill="none" />
      </g>
    )
  },
  {
    color: '#6366f1',
    body: 'M11 24C7 11 23 3 31 10C42 -1 57 9 55 23C67 26 65 46 55 48Q51 62 34 57Q17 64 12 51C0 50 -2 29 11 24Z',
    shine: 'M15 24Q12 11 27 13Q18 15 15 24Z',
    face: <path d="M15 29H29C29 42 15 42 15 29M36 29H50C50 42 36 42 36 29" />
  },
  {
    color: '#f59e0b',
    body: 'M24 5Q32 1 40 5L56 13Q63 16 61 26L57 43Q55 51 47 55L37 60Q32 63 27 60L15 54Q8 50 7 43L3 25Q1 16 9 13Z',
    shine: 'M9 29Q6 20 13 17L28 9Q31 7 36 9Q14 17 9 29Z',
    face: (
      <g>
        <path d="M16 24 27 28M39 28 50 24" stroke="currentColor" strokeWidth="4.5" strokeLinecap="round" />
        <rect x="21" y="28" width="6" height="11" rx="3" />
        <rect x="39" y="28" width="6" height="11" rx="3" />
      </g>
    )
  },
  {
    color: '#ef4444',
    body: 'M4 28C4 9 21 0 32 13C44 0 61 10 61 30C64 50 48 60 32 60S0 50 4 28Z',
    shine: 'M9 29Q10 10 25 13Q15 15 9 29Z',
    face: (
      <g>
        <path
          d="M18 27Q23 39 28 27M37 27Q42 39 47 27"
          fill="none"
          stroke="currentColor"
          strokeWidth="5"
          strokeLinecap="round"
        />
        <g fill="#ffbc9e">
          <circle cx="15" cy="39" r="3" />
          <circle cx="50" cy="39" r="3" />
        </g>
      </g>
    )
  },
  {
    color: '#06b6d4',
    body: 'M4 39Q5 16 32 16Q60 15 61 38C62 55 48 61 32 61S2 55 4 39Z',
    shine: 'M10 36Q12 22 29 21Q16 26 10 36Z',
    face: (
      <g>
        <path fill="#34c879" d="M30 19Q29 15 26 14Q16 15 13 5Q27 3 31 12Q34 1 49 2Q47 14 36 14L34 19Z" />
        <circle cx="23" cy="36" r="4" />
        <circle cx="42" cy="36" r="4" />
        <path d="M28 42Q32 47 37 42" stroke="currentColor" strokeWidth="3" strokeLinecap="round" fill="none" />
      </g>
    )
  },
  {
    color: '#64748b',
    body: 'M22 10Q32 -5 42 10Q44 13 49 13Q63 12 58 26Q57 30 60 34Q69 46 53 49Q49 49 46 55Q41 66 31 58Q28 55 22 58Q9 62 9 48Q9 44 5 41Q-3 32 7 26Q11 24 11 18Q11 10 22 10Z',
    shine: 'M16 25Q13 16 21 15Q25 15 28 10Q31 6 36 10Q29 10 27 16Q17 18 16 25Z',
    face: (
      <g transform="rotate(-10 32 32)">
        <g fill="#f3f6ff">
          <ellipse cx="24" cy="32" rx="8" ry="10" />
          <ellipse cx="43" cy="31" rx="7" ry="9" />
        </g>
        <ellipse cx="27" cy="31" rx="4" ry="6" />
        <ellipse cx="45" cy="30" rx="3.5" ry="5.5" />
      </g>
    )
  }
]

const Slots = createContext<ReadonlyMap<string, number>>(new Map())

export function AvatarRoster({ bots, children }: { bots: Bot[]; children: ReactNode }) {
  // Use the full roster, never the filtered search results or the active panel's ordering.
  const slots = useMemo(() => {
    const map = new Map([['default', 0]])
    for (const { slug } of bots) {
      if (!map.has(slug)) map.set(slug, 1 + ((map.size - 1) % (mascots.length - 1)))
    }
    return map
  }, [bots])
  return <Slots.Provider value={slots}>{children}</Slots.Provider>
}

export function BotAvatar({ slug, size = 36 }: { slug: string; size?: number }) {
  const slot = useContext(Slots).get(slug) ?? 0
  const { color, body, shine, face } = mascots[slot]
  return (
    <svg className="avatar" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <path fill={color} d={body} />
      <path fill="rgba(255,255,255,0.22)" d={shine} />
      <g color="#111113" fill="currentColor">
        {face}
      </g>
    </svg>
  )
}
