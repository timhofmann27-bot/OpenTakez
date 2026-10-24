import { expect, test } from '@playwright/test'
import { mockApi } from './mock-api'

// From 640 px the tab bar sits in the header next to the mark, the title and the theme toggle.
// German has the longest labels and "Einstellungen" is the longest title, so that page is the
// worst case. The header must neither widen the page nor stick out of its 40rem column.
for (const width of [640, 720, 1280]) {
  test(`header fits its column at ${width} px in German`, async ({ browser }) => {
    const context = await browser.newContext({
      viewport: { width, height: 800 },
      locale: 'de-DE',
      isMobile: false,
      hasTouch: false,
    })
    const page = await context.newPage()
    await page.addInitScript(() =>
      localStorage.setItem('opentakez.settings', JSON.stringify({ lang: 'de' })),
    )
    await mockApi(page)
    await page.goto('/settings')
    await expect(page.getByRole('heading', { name: 'Einstellungen', level: 1 })).toBeVisible()

    const measured = await page.evaluate(() => {
      const header = document.querySelector('header')!.getBoundingClientRect()
      const items = [...document.querySelectorAll('header nav a, header button')]
      return {
        scrolls: document.documentElement.scrollWidth > document.documentElement.clientWidth,
        overhang: Math.max(...items.map((el) => el.getBoundingClientRect().right)) - header.right,
        height: header.height,
      }
    })

    expect(measured.scrolls).toBe(false)
    expect(measured.overhang).toBeLessThanOrEqual(0)
    // A single row: the wrap fallback must not kick in at these widths.
    expect(measured.height).toBeLessThanOrEqual(96)
    await context.close()
  })
}
