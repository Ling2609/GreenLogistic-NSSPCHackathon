// What keeps a co-op going week after week: repeat orders, backups, and the driver's own language.
import { test, expect } from '@playwright/test'
import { audit, signIn, signOut, watchErrors, PASSWORD } from './helpers'

test.describe.configure({ mode: 'serial' })

const go = (page, name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()

test('a shop sets up a repeat order, pauses it and removes it', async ({ page }) => {
  const errors = watchErrors(page)
  page.on('dialog', d => d.accept())
  await signIn(page, 'buyer@demo.local')
  await page.getByLabel('Product').selectOption({ index: 1 })
  await page.getByLabel('Boxes').fill('17')
  for (const d of ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']) await page.getByRole('button', { name: d, exact: true }).click()
  await expect(page.getByLabel('Delivery day')).toBeDisabled()
  await page.getByRole('button', { name: 'Add repeat order' }).click()
  await expect(page.getByRole('status')).toContainText('repeat every day')
  // Today, tomorrow and the day after
  await expect(page.locator('tbody tr', { hasText: 'Waiting to confirm' }).filter({ hasText: '17' })).toHaveCount(3)
  const row = page.locator('tbody tr', { hasText: 'Repeating' })
  await row.getByRole('button', { name: 'Pause' }).click()
  await expect(page.getByRole('status')).toContainText('Paused')
  await page.getByRole('button', { name: 'Repeat again' }).click()
  await expect(page.getByRole('status')).toContainText('repeats again')
  await row.getByRole('button', { name: 'Remove' }).click()
  await expect(row).toHaveCount(0)
  await signOut(page)

  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Orders')
  await expect(page.locator('tbody tr', { hasText: 'Repeat' }).filter({ hasText: '17' })).toHaveCount(3)
  expect(errors).toEqual([])
})

test('a driver, a farm and a hub work in Bahasa Melayu, and the dispatcher stays in English', async ({ page }) => {
  const errors = watchErrors(page)
  await page.setViewportSize({ width: 412, height: 860 })
  await page.goto('/')
  await page.getByRole('button', { name: 'Bahasa Melayu' }).click()
  await expect(page.locator('html')).toHaveAttribute('lang', 'ms')
  for (const [email, title] of [['driver', 'Perjalanan saya'], ['farm', 'Apa yang anda boleh hantar'], ['hub', 'Lori']]) {
    await page.getByLabel('E-mel').fill(`${email}@demo.local`)
    await page.getByLabel('Kata laluan').fill(PASSWORD)
    await page.getByRole('button', { name: 'Log masuk' }).click()
    await expect(page.locator('.main').getByText(title).first()).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await audit(page, `${email} in Malay`)
    await page.getByRole('button', { name: 'Log keluar' }).click()
  }
  await page.getByLabel('E-mel').fill('dispatcher@demo.local')
  await page.getByLabel('Kata laluan').fill(PASSWORD)
  await page.getByRole('button', { name: 'Log masuk' }).click()
  await expect(page.getByRole('heading', { name: "Today's dispatch" })).toBeVisible()
  await expect(page.locator('html')).toHaveAttribute('lang', 'en')
  await signOutToMalay(page)
  await page.getByRole('button', { name: 'English' }).click()
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()
  expect(errors).toEqual([])
})

// The sign-in page goes back to the language chosen on this phone
async function signOutToMalay(page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('heading', { name: 'Log masuk' })).toBeVisible()
}

test('dispatcher downloads a backup, and restoring it undoes what came after', async ({ page }, info) => {
  const errors = watchErrors(page)
  const answers = []
  page.on('dialog', d => d.accept(d.type() === 'prompt' ? answers.shift() : undefined))
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Setup')
  const [file] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Download backup' }).click()])
  const path = info.outputPath('co-op.backup')
  await file.saveAs(path)
  await expect(page.getByText(/Last downloaded/)).toBeVisible()

  await page.getByRole('button', { name: 'Products', exact: true }).click()
  await page.getByLabel('Product name').fill('After the backup')
  await page.getByLabel('Keeps cold for (hours)').fill('99')
  await page.getByLabel('Keeps without cooling for (hours)').fill('24')
  await page.getByRole('button', { name: 'Add product' }).click()
  await expect(page.getByText('Added After the backup')).toBeVisible()

  answers.push('no')
  await page.locator('#restore-file').setInputFiles(path)
  await expect(page.getByText('Nothing was changed. Type RESTORE to confirm.')).toBeVisible()
  answers.push('RESTORE')
  const [safety] = await Promise.all([page.waitForEvent('download'), page.locator('#restore-file').setInputFiles(path)])
  expect(safety.suggestedFilename()).toContain('before-restore')
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible()

  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Orders')
  await expect(page.getByLabel('Product').locator('option')).not.toHaveCount(1)
  await expect(page.getByLabel('Product').locator('option', { hasText: 'After the backup' })).toHaveCount(0)
  expect(errors).toEqual([])
})
