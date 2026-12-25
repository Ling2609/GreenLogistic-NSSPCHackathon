// Every person's main screens fit a phone and a tablet: nothing wider than the screen, navigation reachable.
import { test, expect } from '@playwright/test'
import { signIn } from './helpers'

const screens = {
  'dispatcher@demo.local': ['/', '/map', '/orders', '/customers', '/fleet', '/setup', '/reports', '/statements', '/delivery-notes/1', '/settings', '/accounts', '/account'],
  'farm@demo.local': ['/', '/map', '/orders'],
  'hub@demo.local': ['/', '/orders'],
  'buyer@demo.local': ['/', '/statements', '/account'],
  'driver@demo.local': ['/', '/account'],
}
// Pixel 7-sized phone and iPad Air-sized tablet, in Chromium
const sizes = {
  phone: { viewport: { width: 412, height: 915 }, deviceScaleFactor: 2.6, isMobile: true, hasTouch: true },
  tablet: { viewport: { width: 820, height: 1180 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true },
}

for (const [size, device] of Object.entries(sizes)) {
  test.describe(size, () => {
    test.use(device)
    for (const [email, paths] of Object.entries(screens)) {
      test(`${email.split('@')[0]} screens fit`, async ({ page }) => {
        await signIn(page, email)
        for (const path of paths) {
          await page.goto(path)
          await expect(page.locator('h1')).toBeVisible()
          await page.waitForLoadState('networkidle')
          const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
          expect(overflow, `${path} is ${overflow}px wider than the screen`).toBeLessThanOrEqual(1)
          await expect(page.getByRole('navigation', { name: 'Main' })).toBeInViewport()
        }
      })
    }
  })
}
