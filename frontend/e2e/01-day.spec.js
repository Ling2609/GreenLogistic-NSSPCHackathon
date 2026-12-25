// System test: one working day, done the way each person would do it in the browser.
import { test, expect } from '@playwright/test'
import { allSent, signIn, signOut, watchErrors } from './helpers'

test.describe.configure({ mode: 'serial' })

test('a wrong password is explained, and demo accounts are offered', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Email').fill('dispatcher@demo.local')
  await page.getByLabel('Password').fill('not-it')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('alert')).toContainText("don't match")
  await expect(page.getByText('Demo accounts')).toBeVisible()
  await expect(page.getByText('Forgot your password?')).toBeVisible()
})

test('buyer places an order for their shop', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'buyer@demo.local')
  await expect(page.getByRole('heading', { name: 'My orders' })).toBeVisible()
  await expect(page.getByText('Orders for Pasar Borong Selangor')).toBeVisible()
  await page.getByLabel('Product').selectOption({ label: 'Tomato' })
  await page.getByLabel('Boxes').fill('25')
  await page.getByRole('button', { name: 'Add order' }).click()
  await expect(page.getByRole('status')).toContainText('Order added: 25 boxes of Tomato')
  await expect(page.locator('tbody tr', { hasText: 'Tomato' }).filter({ hasText: '25' })).toHaveCount(1)
  expect(errors).toEqual([])
})

test('dispatcher adds a customer, takes an order, confirms and plans the day', async ({ page }) => {
  const errors = watchErrors(page)
  page.on('dialog', d => d.accept())
  await signIn(page, 'dispatcher@demo.local')
  await expect(page.getByRole('heading', { name: "Today's dispatch" })).toBeVisible()

  // A new shop
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Customers' }).click()
  await expect(page.getByRole('heading', { name: 'Customers', exact: true })).toBeVisible()
  await page.getByLabel('Name').fill('Bentong Fresh Market')
  await page.getByLabel('State', { exact: true }).fill('Pahang')
  await page.getByLabel('Latitude').fill('3.5229')
  await page.getByLabel('Longitude').fill('101.9087')
  await page.getByRole('button', { name: 'Add customer' }).click()
  await expect(page.getByRole('status')).toContainText('Added Bentong Fresh Market as C019')

  // An order for it, picked by name: no coordinates needed
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Orders', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Orders', exact: true })).toBeVisible()
  await page.getByRole('combobox', { name: 'Customer' }).selectOption({ label: 'Bentong Fresh Market, Pahang' })
  await page.getByLabel('Product').selectOption({ label: 'Lettuce' })
  await expect(page.getByLabel('Deliver refrigerated')).toBeChecked() // lettuce always travels cold
  await page.getByLabel('Boxes').fill('30')
  await page.getByRole('button', { name: 'Add order' }).click()
  await expect(page.getByRole('status')).toContainText('Order added for Bentong Fresh Market')
  await expect(page.getByRole('button', { name: /Waiting to confirm/ })).toHaveAttribute('aria-pressed', 'true')
  await page.getByRole('searchbox').fill('bentong')
  await expect(page.locator('tbody tr')).toHaveCount(1)

  // Today: confirm, pick the cheapest option, plan
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: "Today's dispatch" }).click()
  await expect(page.getByRole('heading', { name: "Today's dispatch" })).toBeVisible()
  await page.getByRole('button', { name: /Confirm all 56/ }).click()
  await expect(page.getByText('56 confirmed orders to plan')).toBeVisible()
  await expect(page.getByRole('radio', { checked: true })).toContainText('Cheapest')
  await page.getByRole('button', { name: /^Plan 56 orders/ }).click()
  await expect(page.getByRole('status')).toContainText(/Plan 1 is ready: \d+ truck runs/)
  await expect(page.getByRole('cell', { name: /Bentong Fresh Market/ }).first()).toBeVisible()
  await expect(page.getByRole('cell', { name: 'Pasar Borong Selangor' }).first()).toBeVisible()
  expect(errors).toEqual([])
})

test('farm manager sees what to pack and lowers a supply figure', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'farm@demo.local')
  await expect(page.getByRole('heading', { name: 'Cameron Highlands Co-op A' })).toBeVisible()
  await expect(page.getByText('Trucks to load')).toBeVisible()
  await expect(page.locator('.site-run').first()).toContainText('Boxes to load')
  const input = page.getByLabel('Tomato', { exact: true })
  await input.fill('120')
  await page.getByRole('row', { name: /Tomato/ }).getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('status')).toContainText('Saved')
  await page.reload()
  await expect(page.getByLabel('Tomato', { exact: true })).toHaveValue('120')
  expect(errors).toEqual([])
})

test('driver starts a run and delivers it stop by stop', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'driver@demo.local')
  await expect(page.getByRole('heading', { name: 'My runs' })).toBeVisible()
  const first = page.locator('.driver-run').first()
  const code = (await first.locator('h2').innerText()).split(' ')[0] // e.g. B16
  const card = page.locator('.driver-run', { has: page.getByRole('heading', { name: new RegExp(`^${code} from`) }) })
  await card.getByRole('button', { name: 'Start this run' }).click()
  await expect(card.getByRole('progressbar')).toBeVisible()
  const stops = await card.locator('.driver-stops li').count()
  for (let i = 0; i < stops - 1; i++) {
    await card.locator('.driver-stops li.is-next').getByRole('button', { name: 'Delivered' }).click()
    await expect(card.locator('.driver-stops li.is-done')).toHaveCount(i + 1)
  }
  // The last stop completes the run, and it moves to the completed list
  await card.locator('.driver-stops li.is-next').getByRole('button', { name: 'Delivered' }).click()
  await expect(card).toHaveCount(0)
  await expect(page.getByText(/1 completed run/)).toBeVisible()
  await allSent(page)
  expect(errors).toEqual([])
})

test('dispatcher sees delivered orders and the completed run', async ({ page }) => {
  await signIn(page, 'dispatcher@demo.local')
  await expect(page.getByRole('cell', { name: 'Completed' }).first()).toBeVisible()
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Orders', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Orders', exact: true })).toBeVisible()
  await page.getByRole('button', { name: /Delivered or cancelled/ }).click()
  await expect(page.locator('tbody tr', { hasText: 'Delivered' }).first()).toBeVisible()
})

test('people change their own password, and a dispatcher can reset one', async ({ page }) => {
  await signIn(page, 'hub@demo.local')
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'My account' }).click()
  await expect(page.getByRole('heading', { name: 'My account' })).toBeVisible()
  await page.getByLabel('Current password').fill('greenlogistics')
  await page.getByLabel('New password', { exact: true }).fill('hub-pass-2026')
  await page.getByLabel('New password again').fill('hub-pass-2026')
  await page.getByRole('button', { name: 'Change password' }).click()
  await expect(page.getByRole('status')).toContainText('Password changed')
  await signOut(page)
  await signIn(page, 'hub@demo.local', 'hub-pass-2026')
  await signOut(page)

  page.on('dialog', d => d.accept(d.type() === 'prompt' ? 'greenlogistics' : undefined))
  await signIn(page, 'dispatcher@demo.local')
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Accounts' }).click()
  await expect(page.getByRole('heading', { name: 'Accounts', exact: true })).toBeVisible()
  await page.getByRole('row', { name: /hub@demo.local/ }).getByRole('button', { name: 'Reset password' }).click()
  await expect(page.getByRole('status')).toContainText('New password set for hub@demo.local')
  await signOut(page)
  await signIn(page, 'hub@demo.local', 'greenlogistics')
})
