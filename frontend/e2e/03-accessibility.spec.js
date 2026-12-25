// Automated accessibility audit (axe-core, WCAG 2.1 A and AA) of every screen, plus keyboard-only sign-in.
import { test, expect } from '@playwright/test'
import { audit, signIn } from './helpers'

test('sign-in page', async ({ page }) => {
  await page.goto('/')
  await audit(page, 'sign in')
})

test('sign in with the keyboard alone', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByLabel('Email')).toBeFocused() // the cursor starts in the email box
  await page.keyboard.type('buyer@demo.local')
  await page.keyboard.press('Tab')
  await page.keyboard.type('greenlogistics')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'My orders' })).toBeVisible()
})

const screens = {
  'dispatcher@demo.local': ['/', '/map', '/orders', '/customers', '/fleet', '/setup', '/reports', '/statements', '/delivery-notes/1', '/settings', '/accounts', '/account'],
  'farm@demo.local': ['/'],
  'hub@demo.local': ['/'],
  'buyer@demo.local': ['/', '/statements'],
  'driver@demo.local': ['/'],
}
for (const [email, paths] of Object.entries(screens)) {
  test(`${email.split('@')[0]} screens`, async ({ page }) => {
    await signIn(page, email)
    for (const path of paths) {
      await page.goto(path)
      await expect(page.locator('h1')).toBeVisible()
      await page.waitForLoadState('networkidle')
      await audit(page, `${email.split('@')[0]} ${path}`)
    }
  })
}
