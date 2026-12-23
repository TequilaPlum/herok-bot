import { $pluginRecords } from '@/contrib/plugins-store'
import { isBrowserHostedDesktop } from '@/lib/platform'
import { useStoreSelector } from '@/lib/use-session-slice'

/** Keep native Desktop and installations without the Bot Mode contribution unchanged. */
export function useBotMessenger() {
  const enabled = useStoreSelector($pluginRecords, records => records['hermes-bots']?.status === 'loaded')
  return enabled && isBrowserHostedDesktop()
}
