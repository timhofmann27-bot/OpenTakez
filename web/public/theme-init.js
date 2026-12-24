// Sets the saved theme before the first paint, so a light or custom look doesn't flash dark.
// Plain script on purpose: the CSP only allows scripts from this origin. The app (lib/theme.ts)
// writes the same choice under this key and applies it again once it has loaded.
;(function () {
  var root = document.documentElement
  try {
    var saved = JSON.parse(localStorage.getItem('opentakez.theme') || 'null') || {}
    var light =
      saved.mode === 'light' ||
      (saved.mode !== 'dark' && window.matchMedia && matchMedia('(prefers-color-scheme: light)').matches)
    root.dataset.theme = light ? 'light' : 'dark'
    if (saved.oled && !light) root.dataset.oled = 'true'
    var pick = saved[light ? 'light' : 'dark']
    if (pick && pick.accent && pick.fg) {
      root.style.setProperty('--accent', pick.accent)
      root.style.setProperty('--accent-fg', pick.fg)
      root.style.setProperty('--accent-text', pick.text || pick.accent)
    }
  } catch {
    root.dataset.theme = 'dark'
  }
})()
