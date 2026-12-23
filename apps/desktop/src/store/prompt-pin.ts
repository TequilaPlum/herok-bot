import { useStore } from '@nanostores/react'
import { computed } from 'nanostores'

import { type Codec, persistentAtom } from '@/lib/persisted'

import { $portalShell } from './shell-variant'

// Only an explicit 'true' pins: default unpinned so scrolling stays on the browser's
// compositor path without per-frame clip-path rasterization.
const pinnedCodec: Codec<boolean> = { decode: raw => raw === 'true', encode: value => String(value) }

/** Whether a prompt pins to the top of the transcript while its reply scrolls under it. Off by
 *  default for smooth compositor scrolling. The prompt's own pin button (thread/user-message.tsx)
 *  flips it. Stored in this renderer's localStorage, so it is per app/browser origin: not a
 *  machine-wide UI preference (`lib/ui-preferences/keys.ts` does not list it), so pinning on one
 *  device leaves other devices unchanged, and not per Hermes profile. */
export const $promptPinned = persistentAtom('hermes.desktop.promptPinned', false, pinnedCodec)

/** What the transcript obeys. The button lives in the redesigned shell, so the classic shell keeps
 *  its pinned prompt whatever was chosen there. Unpinned, the prompt is not sticky, its clamp lifts
 *  and the sticky-prompt clip does not run (thread/user-message.tsx, thread/use-sticky-prompt-clip.ts). */
export const $promptPinActive = computed([$promptPinned, $portalShell], (pinned, portal) => pinned || !portal)

export function usePromptPinActive(): boolean {
  return useStore($promptPinActive)
}

export function togglePromptPinned(): void {
  $promptPinned.set(!$promptPinned.get())
}
