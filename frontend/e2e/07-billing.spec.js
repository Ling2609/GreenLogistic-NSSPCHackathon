// From the shop's door to its statement: calling the shop, boxes sent back, prices, delivery notes and the month's total.
// It makes its own plan, and drives it.
import { test, expect } from '@playwright/test'
import { allSent, audit, signIn, signOut, watchErrors } from './helpers'

test.describe.configure({ mode: 'serial' })

const API = 'http://127.0.0.1:8765'
const go = (page, name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()

// Straight to the API, to set up the day
async function call(page, method, path, data) {
  const token = await page.evaluate(() => localStorage.getItem('gl-token'))
  const r = await page.request.fetch(API + path, { method, data, headers: { Authorization: `Bearer ${token}` } })
  expect(r.ok(), `${method} ${path}: ${await r.text()}`).toBe(true)
  return r.json()
}

let shop
test('driver messages the shop and records the boxes it sent back', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'dispatcher@demo.local')
  await call(page, 'POST', '/api/orders/new', { customer_id: 'C001', sku_id: 'SKU_TOM', boxes: 20 })
  await call(page, 'POST', '/api/orders/confirm-pending')
  const plan = await call(page, 'POST', '/api/dispatch', { option: 'A' })
  const run = plan.runs.find(r => r.stops.some(s => s.customer_id === 'C001' && s.lines.some(l => l.sku_id === 'SKU_TOM')))
  const truck = (await call(page, 'GET', '/api/trucks')).find(t => t.driver_id)
  await call(page, 'PUT', `/api/runs/${run.id}/truck`, { truck_id: truck.truck_id })
  shop = run.stops[0]
  await go(page, 'Customers')
  await page.locator('tbody tr', { hasText: shop.name }).getByRole('button', { name: 'Edit' }).click()
  await page.getByLabel('Phone (optional)').fill('012-345 6789')
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByRole('status')).toContainText('Saved')
  await signOut(page)

  await signIn(page, 'driver@demo.local')
  const card = page.locator('.driver-run', { has: page.getByRole('heading', { name: new RegExp(`^${run.run_code} from`) }) }).filter({ hasText: shop.name }).first()
  const link = card.getByRole('link', { name: `WhatsApp ${shop.name}` })
  await expect(link).toHaveAttribute('href', /^https:\/\/wa\.me\/60123456789\?text=Hello/)
  await card.getByRole('button', { name: 'Start this run' }).click()
  const next = card.locator('li.is-next')
  await expect(next).toContainText(shop.name)
  await next.getByText('report a problem').click()
  const product = shop.lines.find(l => l.sku_id === 'SKU_TOM')
  const save = next.getByRole('button', { name: 'Deliver the rest' })
  await next.getByLabel(`${product.name}, of`).fill('2')
  await expect(save).toBeDisabled() // no reason yet
  await next.getByLabel('Why they came back').selectOption('Boxes were damaged or spoiled')
  await audit(page, 'driver, boxes sent back')
  await save.click()
  await expect(page.getByRole('status').first()).toContainText('is finished')
  await allSent(page)
  expect(errors).toEqual([])
})

test('dispatcher sees the boxes, prints delivery notes and corrects a price on the statement', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Setup')
  await page.getByLabel("Your co-op's name").fill('Koperasi Kea Farm')
  await page.getByLabel('How shops pay you').fill('Maybank 1234 5678')
  await page.getByRole('button', { name: 'Save details' }).click()
  await expect(page.getByText('Saved. Delivery notes and statements now show it.')).toBeVisible()

  await go(page, 'Orders')
  await expect(page.locator('tbody tr', { hasText: shop.name }).filter({ hasText: 'Boxes were damaged or spoiled' }).first()).toContainText('2')
  await go(page, "Today's dispatch")
  await page.getByRole('link', { name: 'Delivery notes' }).first().click()
  await expect(page.getByRole('heading', { name: /^Delivery note / }).first()).toBeVisible()
  await expect(page.locator('.note').first()).toContainText('Koperasi Kea Farm')

  await go(page, 'Statements')
  await page.getByRole('button', { name: `Open the statement of ${shop.name}` }).click()
  await expect(page.getByText('Maybank 1234 5678')).toBeVisible()
  await expect(page.getByRole('link', { name: 'Send the total on WhatsApp' })).toHaveAttribute('href', /wa\.me\/60123456789/)
  const row = page.locator('tbody tr').first()
  await row.getByRole('button', { name: /Change the price/ }).click()
  await page.getByLabel('Price a box (RM)').fill('10.5')
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(row).toContainText('RM 10.50')
  await audit(page, 'statement')
  expect(errors).toEqual([])
})

test('a shop sees its own statement', async ({ page }) => {
  const errors = watchErrors(page)
  await signIn(page, 'buyer@demo.local')
  await go(page, 'My statement')
  await expect(page.getByRole('heading', { name: /^Statement for/ })).toBeVisible()
  await expect(page.getByText('Koperasi Kea Farm')).toBeVisible()
  await expect(page.getByRole('button', { name: /Change the price/ })).toHaveCount(0)
  expect(errors).toEqual([])
})
