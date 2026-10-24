import { useT } from '../i18n'
import { updateSettings } from '../lib/settings'
import { useResolvedMode } from '../lib/theme'
import { Icon } from './Icon'

/** One tap between light and dark; the full choice (incl. "follow system") lives in Settings. */
export function ThemeToggle() {
  const t = useT()
  const dark = useResolvedMode() === 'dark'
  return (
    <button
      type="button"
      onClick={() => updateSettings({ theme: dark ? 'light' : 'dark' })}
      aria-label={dark ? t('theme.toLight') : t('theme.toDark')}
      className="inline-flex size-11 items-center justify-center rounded-lg text-muted transition-colors hover:text-fg"
    >
      <Icon name={dark ? 'sun' : 'moon'} />
    </button>
  )
}
