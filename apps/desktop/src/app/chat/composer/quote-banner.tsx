import { useI18n } from '@/i18n'
import { CornerDownRight, X } from '@/lib/icons'

import type { ComposerQuote } from './quote-state'

interface ComposerQuoteBannerProps {
  onDismiss: () => void
  quote: ComposerQuote
}

/** Compact reply-quote pill rendered above the composer input (Grok / ChatGPT style). */
export function ComposerQuoteBanner({ onDismiss, quote }: ComposerQuoteBannerProps) {
  const { locale } = useI18n()
  const zh = locale.startsWith('zh')

  return (
    <div
      className="flex min-w-0 items-start gap-2 rounded-xl border border-(--ui-stroke-tertiary) border-l-2 border-l-(--ui-accent) bg-[color-mix(in_srgb,var(--ui-text-primary)_5%,transparent)] px-2.5 py-1.5 text-xs"
      data-slot="composer-quote-banner"
      role="status"
    >
      <CornerDownRight aria-hidden className="mt-0.5 size-3.5 shrink-0 text-(--ui-accent)" />
      <div className="min-w-0 flex-1">
        <div className="line-clamp-2 break-words leading-snug text-(--ui-text-secondary)" title={quote.text}>
          {quote.preview}
        </div>
      </div>
      <button
        aria-label={zh ? '取消引用' : 'Remove quote'}
        className="mt-0.5 grid size-5 shrink-0 place-items-center rounded-md text-(--ui-text-tertiary) transition-colors hover:bg-[color-mix(in_srgb,var(--ui-text-primary)_10%,transparent)] hover:text-(--ui-text-primary)"
        onClick={onDismiss}
        onMouseDown={event => event.preventDefault()}
        type="button"
      >
        <X className="size-3.5" />
      </button>
    </div>
  )
}
