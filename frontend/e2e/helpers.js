import { expect } from '@playwright/test'
import AxeBuilder from '@axe-core/playwright'

export const PASSWORD = 'greenlogistics'

export async function signIn(page, email, password = PASSWORD) {
  await page.goto('/')
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible()
}

export async function signOut(page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
}

// Fail a test on any script error; map tiles from the internet are allowed to fail offline
export function watchErrors(page) {
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', m => {
    if (m.type() === 'error' && !/Failed to load resource|ERR_TUNNEL|ERR_NAME|basemaps/i.test(m.text())) errors.push(m.text())
  })
  return errors
}

// Accessibility audit (WCAG 2.1 A and AA) of the page as it is now
export async function audit(page, where) {
  // Without entrance animations, and once the last one is done, colours are measured as people see them
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.evaluate(() => Promise.all(document.getAnimations().map(a => a.finished.catch(() => {}))))
  const result = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'])
    .exclude('.leaflet-container') // the map library's own markup
    .analyze()
  const serious = result.violations.filter(v => ['serious', 'critical'].includes(v.impact))
  expect(serious.map(v => `${where}: ${v.id} ${v.help}: ${v.nodes.map(n => `${n.target.join(' ')} ${n.failureSummary.split('\n').slice(1).join(' ')}`).join(' | ')}`)).toEqual([])
}

// Every tap of the driver has reached the server, so the next person can see it
export const allSent = (page) => expect.poll(() => page.evaluate(() => Object.keys(localStorage).some(k => k.startsWith('gl-driver-queue-')))).toBe(false)
