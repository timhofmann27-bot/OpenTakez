import { useSyncExternalStore } from 'react'
import { type Settings, settingsStore, useSettings } from './settings'
import { storage } from './store'

export type ThemeMode = 'system' | 'light' | 'dark'
export type Resolved = 'light' | 'dark'

/** `violet` is the brand colour and keeps the stylesheet's own values; `custom` uses `customAccent`. */
export const ACCENTS = [
  { id: 'violet', hex: '#7c3aed' },
  { id: 'blue', hex: '#2563eb' },
  { id: 'teal', hex: '#0d9488' },
  { id: 'green', hex: '#16a34a' },
  { id: 'rose', hex: '#e11d48' },
  { id: 'orange', hex: '#ea580c' },
] as const

export type AccentId = (typeof ACCENTS)[number]['id'] | 'custom'

export const DEFAULT_ACCENT: AccentId = 'violet'

/** Where the resolved choice is kept for /theme-init.js, which runs before the app loads. */
export const THEME_KEY = 'opentakez.theme'

type Rgb = [number, number, number]

const WHITE: Rgb = [255, 255, 255]
const INK: Rgb = [0x09, 0x09, 0x0d]
const BLACK: Rgb = [0, 0, 0]
// Surfaces an accent has to stay visible on (focus ring, active tab), from index.css.
const SURFACES: Record<Resolved, Rgb[]> = {
  dark: [
    [0x09, 0x09, 0x0d],
    [0x14, 0x14, 0x1a],
  ],
  light: [
    [0xf5, 0xf5, 0xf8],
    [0xff, 0xff, 0xff],
  ],
}
// Text also sits on the raised surface and on the error card (danger at 10 % over the page).
const TEXT_SURFACES: Record<Resolved, Rgb[]> = {
  dark: [...SURFACES.dark, [0x1e, 0x1e, 0x26], [0x21, 0x13, 0x17]],
  light: [...SURFACES.light, [0xec, 0xec, 0xf1], [0xef, 0xdf, 0xe2]],
}
/** WCAG 1.4.11: the focus ring and active state need 3:1 against their surroundings. */
export const MIN_UI_CONTRAST = 3
/** WCAG 1.4.3: small text needs 4.5:1. */
export const MIN_TEXT_CONTRAST = 4.5

export const isHex = (value: unknown): value is string =>
  typeof value === 'string' && /^#[0-9a-f]{6}$/i.test(value)

function parse(hex: string): Rgb {
  return [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as Rgb
}

function toHex(rgb: Rgb): string {
  return `#${rgb.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('')}`
}

function luminance(rgb: Rgb): number {
  const [r, g, b] = rgb.map((v) => {
    const c = v / 255
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4
  }) as Rgb
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

export function contrast(a: Rgb | string, b: Rgb | string): number {
  const la = luminance(typeof a === 'string' ? parse(a) : a)
  const lb = luminance(typeof b === 'string' ? parse(b) : b)
  return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05)
}

// Whole channel values, so the colour that gets checked is the colour that gets shown.
const mix = (a: Rgb, b: Rgb, amount: number): Rgb =>
  [0, 1, 2].map((i) => Math.round(a[i]! + (b[i]! - a[i]!) * amount)) as Rgb

/**
 * The accent for one mode: nudged towards white (dark) or black (light) until it stands out from
 * the surfaces, plus whichever of white or near-black reads best on it (`fg`, always ≥ 4.5:1 on
 * it). Any colour works, so a custom pick can never produce an invisible focus ring. `text` is the
 * accent nudged further, for use as a text colour on the surfaces (links, the active tab label).
 */
export function resolveAccent(
  hex: string,
  mode: Resolved,
): { accent: string; fg: string; text: string } {
  const base = parse(isHex(hex) ? hex : ACCENTS[0].hex)
  const toward = mode === 'dark' ? WHITE : BLACK
  // The first mix towards white or black that reaches `min` on every surface.
  const nudge = (surfaces: Rgb[], min: number): Rgb => {
    let color = base
    for (let step = 0; step <= 20; step++) {
      color = mix(base, toward, step * 0.05)
      if (surfaces.every((surface) => contrast(color, surface) >= min)) break
    }
    return color
  }
  const color = nudge(SURFACES[mode], MIN_UI_CONTRAST)
  const fg = contrast(color, WHITE) >= contrast(color, INK) ? WHITE : INK
  return {
    accent: toHex(color),
    fg: toHex(fg),
    text: toHex(nudge(TEXT_SURFACES[mode], MIN_TEXT_CONTRAST)),
  }
}

export const accentHex = (s: Pick<Settings, 'accent' | 'customAccent'>): string =>
  s.accent === 'custom'
    ? s.customAccent
    : (ACCENTS.find((a) => a.id === s.accent)?.hex ?? ACCENTS[0].hex)

/** Same rule as the stylesheet had: light only when the system asks for it. */
export const systemMode = (): Resolved =>
  typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: light)').matches
    ? 'light'
    : 'dark'

export const resolveMode = (theme: ThemeMode): Resolved => (theme === 'system' ? systemMode() : theme)

function subscribeSystem(listener: () => void) {
  const query = typeof matchMedia === 'function' ? matchMedia('(prefers-color-scheme: light)') : null
  query?.addEventListener('change', listener)
  return () => query?.removeEventListener('change', listener)
}

/** The mode in effect now; follows the system setting while the theme is "system". */
export function useResolvedMode(): Resolved {
  const { theme } = useSettings()
  const system = useSyncExternalStore(subscribeSystem, systemMode)
  return theme === 'system' ? system : theme
}

type Prefs = Pick<Settings, 'theme' | 'accent' | 'customAccent' | 'oled'>

export function applyTheme(prefs: Prefs, root: HTMLElement = document.documentElement) {
  const mode = resolveMode(prefs.theme)
  const custom = prefs.accent !== DEFAULT_ACCENT
  const picks = {
    light: custom ? resolveAccent(accentHex(prefs), 'light') : null,
    dark: custom ? resolveAccent(accentHex(prefs), 'dark') : null,
  }
  const pick = picks[mode]

  root.dataset.theme = mode
  if (prefs.oled && mode === 'dark') root.dataset.oled = 'true'
  else delete root.dataset.oled
  if (pick) {
    root.style.setProperty('--accent', pick.accent)
    root.style.setProperty('--accent-fg', pick.fg)
    root.style.setProperty('--accent-text', pick.text)
  } else {
    root.style.removeProperty('--accent')
    root.style.removeProperty('--accent-fg')
    root.style.removeProperty('--accent-text')
  }

  // The browser bar follows the accent, like the installed app's manifest colour does.
  const bar = pick?.accent ?? (mode === 'dark' ? ACCENTS[0].hex : '#6d28d9')
  let meta = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (!meta) {
    meta = document.createElement('meta')
    meta.name = 'theme-color'
    document.head.append(meta)
  }
  meta.content = bar

  storage.set(THEME_KEY, JSON.stringify({ mode: prefs.theme, oled: prefs.oled, ...picks }))
}

/** Applies the saved look now and keeps it in step with the settings and the system setting. */
export function initTheme() {
  const apply = () => applyTheme(settingsStore.get())
  apply()
  const unsubscribe = settingsStore.subscribe(apply)
  const unsubscribeSystem = subscribeSystem(apply)
  return () => {
    unsubscribe()
    unsubscribeSystem()
  }
}
