// Automated accessibility audit (axe-core, WCAG 2.1 A and AA) of every screen, plus keyboard-only sign-in.
import { test, expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'
import { signIn } from './helpers'

async function audit(page, where) {
  // Let entrance animations finish so colours are measured as people see them
  await page.evaluate(() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {}))))
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .exclude('.leaflet-container') // the map library's own markup
    .analyze()
  const serious = result.violations.filter(v => ['serious', 'critical'].includes(v.impact))
  expect(serious.map(v => `${where}: ${v.id} ${v.help}: ${v.nodes.map(n => `${n.target.join(' ')} ${n.failureSummary.split('\n').slice(1).join(' ')}`).join(' | ')}`)).toEqual([])
}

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
  'dispatcher@demo.local': ['/', '/map', '/orders', '/customers', '/fleet', '/setup', '/reports', '/settings', '/accounts', '/account'],
  'farm@demo.local': ['/'],
  'hub@demo.local': ['/'],
  'buyer@demo.local': ['/'],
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
