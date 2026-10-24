import { type MessageKey, useT } from '../i18n'
import { updateSettings, useSettings } from '../lib/settings'
import { ACCENTS, type AccentId, type ThemeMode, resolveAccent, useResolvedMode } from '../lib/theme'
import { Icon } from './Icon'

const THEMES: { id: ThemeMode; label: MessageKey }[] = [
  { id: 'system', label: 'appearance.theme.system' },
  { id: 'light', label: 'appearance.theme.light' },
  { id: 'dark', label: 'appearance.theme.dark' },
]

const accentLabel = (id: AccentId) => `appearance.accent.${id}` as MessageKey

export function AppearanceSettings() {
  const t = useT()
  const { theme, accent, customAccent, oled } = useSettings()
  const mode = useResolvedMode()

  return (
    <section
      aria-labelledby="appearance-title"
      className="flex flex-col gap-4 rounded-2xl border border-line bg-surface p-4 shadow-card"
    >
      <h2 id="appearance-title" className="text-xs font-medium tracking-wide text-muted uppercase">
        {t('appearance.title')}
      </h2>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1.5 text-sm font-medium">{t('appearance.theme')}</legend>
        <div className="grid grid-cols-3 gap-1 rounded-xl bg-surface-2 p-1">
          {THEMES.map((option) => (
            <label key={option.id} className="relative">
              <input
                type="radio"
                name="theme"
                value={option.id}
                checked={theme === option.id}
                onChange={() => updateSettings({ theme: option.id })}
                className="peer sr-only"
              />
              <span className="flex min-h-10 cursor-pointer items-center justify-center rounded-lg text-sm font-medium text-muted transition-colors peer-checked:bg-surface peer-checked:text-fg peer-checked:shadow-card peer-focus-visible:outline-2 peer-focus-visible:outline-offset-2 peer-focus-visible:outline-accent">
                {t(option.label)}
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1.5 text-sm font-medium">{t('appearance.accent')}</legend>
        <div className="grid grid-cols-7 gap-2">
          {ACCENTS.map((option) => (
            <Swatch
              key={option.id}
              id={option.id}
              {...resolveAccent(option.hex, mode)}
              checked={accent === option.id}
              onSelect={() => updateSettings({ accent: option.id })}
            />
          ))}
          <Swatch
            id="custom"
            {...resolveAccent(customAccent, mode)}
            checked={accent === 'custom'}
            onSelect={() => updateSettings({ accent: 'custom' })}
          />
        </div>
        {accent === 'custom' && (
          <div className="flex flex-col gap-1.5">
            <label htmlFor="custom-accent" className="text-sm text-muted">
              {t('appearance.custom')}
            </label>
            <input
              id="custom-accent"
              type="color"
              value={customAccent}
              onChange={(e) => updateSettings({ customAccent: e.target.value, accent: 'custom' })}
              className="h-11 w-24 cursor-pointer rounded-lg border border-field-line bg-bg p-1"
            />
            <p className="text-xs text-muted">{t('appearance.customHint')}</p>
          </div>
        )}
      </fieldset>

      <div className="flex items-start gap-3">
        <input
          id="oled"
          type="checkbox"
          checked={oled}
          onChange={(e) => updateSettings({ oled: e.target.checked })}
          aria-describedby="oled-hint"
          className="mt-0.5 size-5 accent-accent"
        />
        <div className="flex flex-col gap-0.5">
          <label htmlFor="oled" className="text-sm font-medium">
            {t('appearance.oled')}
          </label>
          <p id="oled-hint" className="text-xs text-muted">
            {t('appearance.oledHint')}
          </p>
        </div>
      </div>

      <button
        type="button"
        onClick={() => updateSettings({ theme: 'system', accent: 'violet', oled: false })}
        className="min-h-11 self-start rounded-lg px-4 text-sm font-medium text-muted hover:bg-surface-2"
      >
        {t('appearance.reset')}
      </button>
    </section>
  )
}

function Swatch({
  id,
  accent,
  fg,
  checked,
  onSelect,
}: {
  id: AccentId
  accent: string
  fg: string
  checked: boolean
  onSelect: () => void
}) {
  const t = useT()
  return (
    <label className="relative">
      <input
        type="radio"
        name="accent"
        value={id}
        checked={checked}
        onChange={onSelect}
        aria-label={t(accentLabel(id))}
        className="peer sr-only"
      />
      <span
        aria-hidden="true"
        style={{ backgroundColor: accent, color: fg }}
        className="flex aspect-square w-full cursor-pointer items-center justify-center rounded-full text-lg leading-none ring-offset-2 ring-offset-surface transition-shadow peer-checked:ring-2 peer-checked:ring-fg peer-focus-visible:outline-2 peer-focus-visible:outline-offset-4 peer-focus-visible:outline-accent"
      >
        {checked ? <Icon name="check" className="size-5" /> : id === 'custom' ? '+' : null}
      </span>
    </label>
  )
}
