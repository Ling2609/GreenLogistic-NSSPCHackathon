// What independent testers ran into, on the screens where they did. Runs after 07.
import { test, expect } from '@playwright/test'
import { allSent, audit, signIn, signOut, watchErrors } from './helpers'

test.describe.configure({ mode: 'serial' })

const API = 'http://127.0.0.1:8765'
const go = (page, name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()
const call = (page, method, path, body) => page.evaluate(async ([m, url, b]) => {
  const r = await fetch(url, { method: m, headers: { Authorization: `Bearer ${localStorage.getItem('gl-token')}`, 'Content-Type': 'application/json' }, body: b && JSON.stringify(b) })
  return r.json()
}, [method, API + path, body])

test('an order whose answer got lost is added once, and the typed order survives a reload', async ({ page }) => {
  await signIn(page, 'buyer@demo.local')
  await page.getByLabel('Product').selectOption({ index: 1 })
  await page.getByLabel('Boxes').fill('1e1')
  await page.reload()
  await expect(page.getByLabel('Boxes')).toHaveValue('1e1')
  let lost = false
  await page.route('**/api/orders/new', async route => {
    const answer = await route.fetch()
    if (lost) return route.fulfill({ response: answer })
    lost = true
    return route.abort()
  })
  await page.getByRole('button', { name: 'Add order' }).click()
  await expect(page.getByRole('status').first()).toContainText("won't add a second one")
  const before = (await call(page, 'GET', '/api/orders')).length
  await page.getByRole('button', { name: 'Add order' }).click()
  await expect(page.getByRole('status').first()).toContainText('Order added: 10 boxes')
  expect((await call(page, 'GET', '/api/orders')).length).toBe(before)
})

test('dispatcher records stops for a driver who calls, and gets asked before closing a run', async ({ page }) => {
  const errors = watchErrors(page)
  const asked = []
  page.on('dialog', d => { asked.push(d.message()); return d.accept() })
  await signIn(page, 'dispatcher@demo.local')
  await page.getByRole('button', { name: /^Confirm all/ }).click()
  await page.getByRole('button', { name: /^Plan \d+ orders/ }).click()
  await expect(page.getByText(/Plan \d+ is ready/)).toBeVisible()
  // The newest plan, with a truck of its own for the run
  const plans = await call(page, 'GET', '/api/dispatch/open')
  const plan = plans.reduce((a, b) => (b.id > a.id ? b : a))
  const run = plan.runs.find(r => r.leg !== 'linehaul' && r.stops[0].boxes > 1)
  await call(page, 'POST', '/api/trucks', { truck_id: 'T/8', vehicle_type_id: run.vehicle_type_id })
  await call(page, 'PUT', `/api/runs/${run.id}/truck`, { truck_id: 'T/8' })
  await page.reload()
  const card = page.locator('.card', { has: page.getByRole('heading', { name: new RegExp(`^Plan ${plan.id}:`) }) })
  const row = card.locator('tbody tr').filter({ has: page.getByRole('cell', { name: run.run_code, exact: true }) })
  await row.getByRole('button', { name: 'Send out' }).click()
  await row.getByRole('button', { name: /^Stops/ }).click()
  const panel = card.locator('.board-stops')
  await panel.getByText('report a problem').first().click()
  const back = panel.locator('.stop-short-lines input').first()
  await back.fill('1.5')
  await expect(panel.getByText('Use whole numbers for the boxes that came back.')).toBeVisible()
  await back.fill('1')
  await panel.getByLabel('Why they came back').first().selectOption('Wrong product')
  await audit(page, 'board with stops')
  await panel.getByRole('button', { name: 'Deliver the rest' }).first().click()
  await expect(row).toContainText('sent back 1')
  const closing = row.getByRole('button', { name: 'Mark delivered' })
  if (await closing.count()) {
    await closing.click()
    await expect.poll(() => asked.some(q => q.includes("customers' statements"))).toBe(true)
  }
  expect(errors).toEqual([])
})

test('driver: typed details go along with the big button, and a refused update stays on the screen', async ({ page }) => {
  page.on('dialog', d => d.accept())
  await signIn(page, 'dispatcher@demo.local')
  const driver = (await call(page, 'GET', '/api/users')).find(u => u.email === 'driver@demo.local')
  // Three shops in one state on one truck
  const { customers, products } = await call(page, 'GET', '/api/catalog')
  const state = customers.map(c => c.state).find((s, _, all) => all.filter(x => x === s).length > 2)
  await call(page, 'PATCH', '/api/farm/supply', { farm_id: 'F_CH01', sku_id: products[0].sku_id, daily_capacity_boxes: 5000 })
  for (const c of customers.filter(x => x.state === state).slice(0, 3)) {
    await call(page, 'POST', '/api/orders/new', { customer_id: c.customer_id, sku_id: products[0].sku_id, boxes: 4 })
  }
  await call(page, 'POST', '/api/orders/confirm-pending')
  const plan = await call(page, 'POST', '/api/dispatch', { option: 'B' })
  const run = plan.runs.find(r => r.stops.length > 1)
  await call(page, 'POST', '/api/trucks', { truck_id: 'T/9', vehicle_type_id: run.vehicle_type_id, driver_id: driver.id })
  await call(page, 'PUT', `/api/runs/${run.id}/truck`, { truck_id: 'T/9' })
  await signOut(page)

  await signIn(page, 'driver@demo.local')
  const card = page.locator('.driver-run').filter({ hasText: 'T/9' })
  await card.getByRole('button', { name: 'Start this run' }).click()
  const next = card.locator('.driver-stops li.is-next')
  await next.getByText('Add who received it').click()
  await next.locator('.stop-short-lines input').first().fill('1')
  await next.getByRole('button', { name: 'Delivered', exact: true }).click()
  await expect(card.getByText('Check the boxes sent back first.')).toBeVisible()
  await next.getByLabel('Why they came back').selectOption('Wrong product')
  await next.getByLabel('Received by').fill('Aminah')
  await next.getByRole('button', { name: 'Delivered', exact: true }).click()
  await expect(page.getByText(/received by Aminah/)).toBeVisible()
  await expect(page.getByText(/Sent back 1/)).toBeVisible()
  await allSent(page)

  // The server turns down the next one
  await page.route('**/stops/**', route => route.fulfill({ status: 422, contentType: 'application/json', body: '{"detail":"The dispatcher changed this run."}', headers: { 'Access-Control-Allow-Origin': '*' } }))
  await next.getByRole('button', { name: 'Delivered', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('The dispatcher changed this run.')
  await expect(page.getByText('No connection right now.')).toHaveCount(0)
  await page.reload()
  await expect(page.getByRole('alert')).toContainText('The dispatcher changed this run.')
  await audit(page, 'driver with a refused update')
  await page.getByRole('button', { name: "I've read this" }).click()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('a session that ends says so, and an account can be linked to another shop', async ({ page }) => {
  await signIn(page, 'dispatcher@demo.local')
  await go(page, 'Accounts')
  const row = page.locator('tbody tr', { hasText: 'buyer@demo.local' })
  await row.getByRole('button', { name: 'Change' }).click()
  await page.getByLabel('Customer', { exact: true }).selectOption({ index: 2 })
  await page.getByRole('button', { name: 'Save changes' }).click()
  await expect(page.getByText(/^Saved .*account/)).toBeVisible()
  await page.evaluate(() => localStorage.setItem('gl-token', 'gone'))
  await page.reload()
  await expect(page.getByText('Your session has ended. Sign in again to go on.')).toBeVisible()
  await expect(page.getByLabel('Email')).toHaveValue('dispatcher@demo.local')
})

test.describe('small phone', () => {
  test.use({ viewport: { width: 360, height: 740 }, isMobile: true, hasTouch: true })
  test('plan buttons, the supply form and the whole menu are on the screen', async ({ page }) => {
    const inside = async (locator) => {
      await locator.scrollIntoViewIfNeeded()
      const box = await locator.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(360)
    }
    await signIn(page, 'dispatcher@demo.local')
    await inside(page.getByRole('button', { name: 'Print run sheet' }).first())
    await inside(page.getByRole('link', { name: 'Delivery notes' }).first())
    await inside(page.getByRole('button', { name: 'More' }))
    await signOut(page)
    await signIn(page, 'farm@demo.local')
    await inside(page.locator('.supply-table').getByRole('button', { name: 'Save' }).first())
    for (const link of await page.getByRole('navigation', { name: 'Main' }).getByRole('link').all()) await inside(link)
  })
})
