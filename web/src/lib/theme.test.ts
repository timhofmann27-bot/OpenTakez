import { beforeEach, describe, expect, it } from 'vitest'
import stylesheet from '../index.css?raw'
import { settingsStore, updateSettings } from './settings'
import {
  ACCENTS,
  MIN_TEXT_CONTRAST,
  MIN_UI_CONTRAST,
  THEME_KEY,
  applyTheme,
  contrast,
  initTheme,
  resolveAccent,
} from './theme'

const SURFACES = {
  dark: ['#09090d', '#14141a'],
  light: ['#f5f5f8', '#ffffff'],
} as const
// Text also sits on the raised surface and on the error card (danger at 10 % over the page).
const TEXT_ONLY = {
  dark: ['#1e1e26', '#211317'],
  light: ['#ececf1', '#efdfe2'],
} as const

const prefs = { theme: 'dark', accent: 'violet', customAccent: '#14b8a6', oled: false } as const

beforeEach(() => {
  const root = document.documentElement
  root.removeAttribute('data-theme')
  root.removeAttribute('data-oled')
  root.removeAttribute('style')
  localStorage.clear()
  updateSettings({ theme: 'system', accent: 'violet', customAccent: '#14b8a6', oled: false })
})

describe('resolveAccent', () => {
  const samples = [
    ...ACCENTS.map((a) => a.hex),
    '#000000',
    '#ffffff',
    '#ffff00',
    '#808080',
    '#0000ff',
    '#ff00ff',
    '#123456',
    '#fedcba',
  ]

  it.each(samples.flatMap((hex) => (['dark', 'light'] as const).map((mode) => [hex, mode] as const)))(
    '%s stays visible and readable in %s',
    (hex, mode) => {
      const { accent, fg, text } = resolveAccent(hex, mode)

      for (const surface of SURFACES[mode]) expect(contrast(accent, surface)).toBeGreaterThanOrEqual(MIN_UI_CONTRAST)
      expect(contrast(accent, fg)).toBeGreaterThanOrEqual(4.5)
      for (const surface of [...SURFACES[mode], ...TEXT_ONLY[mode]])
        expect(contrast(text, surface)).toBeGreaterThanOrEqual(MIN_TEXT_CONTRAST)
    },
  )

  it('keeps a colour that already works', () => {
    expect(resolveAccent('#2563eb', 'light').accent).toBe('#2563eb')
  })

  it('falls back to the brand colour for invalid input', () => {
    expect(resolveAccent('nope', 'dark')).toEqual(resolveAccent('#7c3aed', 'dark'))
  })
})

describe('stylesheet', () => {
  /** The custom properties declared by one rule of index.css. */
  function declared(selector: string): Record<string, string> {
    const start = stylesheet.indexOf(`${selector} {`)
    const block = stylesheet.slice(start, stylesheet.indexOf('}', start))
    return Object.fromEntries(
      [...block.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((match) => [match[1]!, match[2]!.trim()] as const),
    )
  }
  const tokens = {
    dark: declared(':root'),
    light: { ...declared(':root'), ...declared(":root[data-theme='light']") },
  }

  it.each(['dark', 'light'] as const)('the brand accent is readable as text in %s', (mode) => {
    const t = tokens[mode]
    for (const surface of [t.bg!, t.surface!, t['surface-2']!, TEXT_ONLY[mode][1]])
      expect(contrast(t['accent-text']!, surface)).toBeGreaterThanOrEqual(MIN_TEXT_CONTRAST)
    expect(contrast(t.accent!, t['accent-fg']!)).toBeGreaterThanOrEqual(4.5)
  })

  it('has the dark text colour resolveAccent works out for the brand accent', () => {
    expect(tokens.dark['accent-text']).toBe(resolveAccent(ACCENTS[0].hex, 'dark').text)
  })
})

describe('applyTheme', () => {
  const root = document.documentElement

  it('sets the resolved theme', () => {
    applyTheme({ ...prefs, theme: 'light' })
    expect(root.dataset.theme).toBe('light')
    applyTheme({ ...prefs, theme: 'dark' })
    expect(root.dataset.theme).toBe('dark')
  })

  it('leaves the stylesheet colours alone for the brand accent', () => {
    applyTheme({ ...prefs, accent: 'blue' })
    expect(root.style.getPropertyValue('--accent')).not.toBe('')

    applyTheme(prefs)
    expect(root.style.getPropertyValue('--accent')).toBe('')
    expect(root.style.getPropertyValue('--accent-fg')).toBe('')
    expect(root.style.getPropertyValue('--accent-text')).toBe('')
  })

  it('sets a readable accent and text colour for a custom pick', () => {
    applyTheme({ ...prefs, accent: 'custom', customAccent: '#ffff00' })

    const accent = root.style.getPropertyValue('--accent')
    const fg = root.style.getPropertyValue('--accent-fg')
    expect(contrast(accent, fg)).toBeGreaterThanOrEqual(4.5)
    expect(contrast(accent, '#14141a')).toBeGreaterThanOrEqual(MIN_UI_CONTRAST)
    expect(contrast(root.style.getPropertyValue('--accent-text'), '#14141a')).toBeGreaterThanOrEqual(
      MIN_TEXT_CONTRAST,
    )
  })

  it('uses pure black only in the dark theme', () => {
    applyTheme({ ...prefs, oled: true })
    expect(root.dataset.oled).toBe('true')

    applyTheme({ ...prefs, theme: 'light', oled: true })
    expect(root.dataset.oled).toBeUndefined()
  })

  it('follows the accent in the browser bar', () => {
    applyTheme({ ...prefs, accent: 'custom', customAccent: '#e11d48' })
    const bar = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')!
    expect(bar.content).toBe(root.style.getPropertyValue('--accent'))
  })

  it('saves the resolved choice for the early script', () => {
    applyTheme({ ...prefs, theme: 'light', accent: 'green', oled: true })

    const saved = JSON.parse(localStorage.getItem(THEME_KEY)!)
    expect(saved.mode).toBe('light')
    expect(saved.oled).toBe(true)
    expect(saved.light.accent).toMatch(/^#[0-9a-f]{6}$/)
    expect(saved.dark.fg).toMatch(/^#[0-9a-f]{6}$/)
    expect(saved.dark.text).toMatch(/^#[0-9a-f]{6}$/)
  })

  it('stores nothing to override for the brand accent', () => {
    applyTheme(prefs)
    expect(JSON.parse(localStorage.getItem(THEME_KEY)!)).toMatchObject({ light: null, dark: null })
  })
})

describe('initTheme', () => {
  it('applies the saved look and follows later changes', () => {
    const stop = initTheme()
    expect(document.documentElement.dataset.theme).toBeDefined()

    updateSettings({ theme: 'light' })
    expect(document.documentElement.dataset.theme).toBe('light')
    updateSettings({ theme: 'dark', accent: 'rose' })
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(document.documentElement.style.getPropertyValue('--accent')).not.toBe('')

    stop()
    updateSettings({ theme: 'light' })
    expect(document.documentElement.dataset.theme).toBe('dark')
  })
})

describe('settings', () => {
  it('persists the look', () => {
    updateSettings({ theme: 'light', accent: 'teal', oled: true })

    const saved = JSON.parse(localStorage.getItem('opentakez.settings')!)
    expect(saved).toMatchObject({ theme: 'light', accent: 'teal', oled: true })
    expect(settingsStore.get().theme).toBe('light')
  })
})
