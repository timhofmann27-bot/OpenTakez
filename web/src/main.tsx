import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.tsx'
import { consumeShareTarget } from './lib/pending'
import { settingsStore } from './lib/settings'
import { initTheme } from './lib/theme'
import './index.css'

document.documentElement.lang = settingsStore.get().lang
initTheme()

// Before the first render so Home picks up the shared link immediately.
consumeShareTarget()

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
