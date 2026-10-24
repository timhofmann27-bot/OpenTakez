import { createStore, storage, useStore } from './store'
import type { AccentId, ThemeMode } from './theme'

export type Lang = 'de' | 'en'

export type Settings = {
  /** Empty means the server that serves this PWA. */
  serverUrl: string
  token: string
  lang: Lang
  theme: ThemeMode
  accent: AccentId
  /** `#rrggbb`, used when `accent` is `custom`. */
  customAccent: string
  /** Pure black background in the dark theme. */
  oled: boolean
}

const ACCENT_IDS = ['violet', 'blue', 'teal', 'green', 'rose', 'orange', 'custom']
const THEMES = ['system', 'light', 'dark']

const KEY = 'opentakez.settings'

function detectLang(): Lang {
  return navigator.language?.toLowerCase().startsWith('de') ? 'de' : 'en'
}

function load(): Settings {
  const defaults: Settings = {
    serverUrl: '',
    token: '',
    lang: detectLang(),
    theme: 'system',
    accent: 'violet',
    customAccent: '#14b8a6',
    oled: false,
  }
  try {
    const saved = JSON.parse(storage.get(KEY) ?? '{}')
    return {
      serverUrl: typeof saved?.serverUrl === 'string' ? saved.serverUrl : defaults.serverUrl,
      token: typeof saved?.token === 'string' ? saved.token : defaults.token,
      lang: saved?.lang === 'de' || saved?.lang === 'en' ? saved.lang : defaults.lang,
      theme: THEMES.includes(saved?.theme) ? saved.theme : defaults.theme,
      accent: ACCENT_IDS.includes(saved?.accent) ? saved.accent : defaults.accent,
      customAccent: /^#[0-9a-f]{6}$/i.test(saved?.customAccent) ? saved.customAccent : defaults.customAccent,
      oled: saved?.oled === true,
    }
  } catch {
    return defaults
  }
}

export const settingsStore = createStore<Settings>(load())

export function updateSettings(patch: Partial<Settings>) {
  settingsStore.set((prev) => ({ ...prev, ...patch }))
  storage.set(KEY, JSON.stringify(settingsStore.get()))
}

export const useSettings = () => useStore(settingsStore)

/** "https://dl.example.com/" → "https://dl.example.com". Returns null for invalid input. */
export function normalizeServerUrl(input: string): string | null {
  const trimmed = input.trim()
  if (!trimmed) return ''
  try {
    const url = new URL(trimmed)
    if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
    return `${url.origin}${url.pathname}`.replace(/\/+$/, '')
  } catch {
    return null
  }
}

/**
 * True when requests would go over plain http to a non-local host. `serverUrl` empty means
 * the origin serving this app.
 */
export function isInsecureServer(serverUrl: string, origin = location.origin): boolean {
  const normalized = normalizeServerUrl(serverUrl)
  const target = normalized || origin
  try {
    const { protocol, hostname } = new URL(target)
    return protocol === 'http:' && !['localhost', '127.0.0.1', '[::1]'].includes(hostname)
  } catch {
    return false
  }
}
